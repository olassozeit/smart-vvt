# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Hintergrunddienst: Mails, Zusammenfassungen, Fristprüfung, Eskalation, Sicherung, Bereinigung.

Start: python -m app.worker  (läuft im Container „smartvvt-worker“)
"""
import logging
import time
import traceback
from datetime import date, datetime, timedelta

from flask import render_template

from . import create_app
from .models import db, Activity, Document, ChangeLog, Confirmation, Outbox, DigestItem, User, now
from .core import (get_setting, set_setting, setting_int, admins, responsible_users, addresses, fmt,
                   eff_datenkategorie, eff_lookups, eff_partners, eff_betroffene, eff_list_text, eff_projektende)
from .mailer import queue_mail, send_pending

log = logging.getLogger("smartvvt.worker")


def _base():
    return get_setting("base_url").rstrip("/")


# ------------------------------------------------------------------ Zusammenfassungen

def activity_summary(a):
    kat = eff_datenkategorie(a)
    lines = [
        f"{a.kind_label} {a.number}: {a.title}",
        f"Verantwortlich: {a.responsible.display_name if a.responsible else '-'}",
        f"Mitverantwortlich: {', '.join(u.display_name for u in a.co_responsible) or '-'}",
    ]
    if a.parent_id:
        lines.insert(1, f"Gehört zu VT {a.parent.number}: {a.parent.title}")
    pe = eff_projektende(a)
    if pe:
        lines.append(f"Projektende: {fmt(pe)}")
    lines += [
        f"Zwecke: {', '.join(l.name for l in eff_lookups(a, 'zweck')[0]) or '-'}",
        f"Betroffene Personen: {', '.join(b.label for b in eff_betroffene(a)[0]) or '-'}",
        f"Betroffene Daten: {', '.join(eff_list_text(a, 'betroffene_daten')[0]) or '-'}",
        f"Empfänger:innen: {', '.join(p.name for p in eff_partners(a)[0]) or '-'}",
        f"Datenkategorie/Löschfrist: {(kat.name + ' – ' + kat.label) if kat else '-'}",
        f"Dokumente/Daten: {Document.query.filter_by(activity_id=a.id, removed_at=None).count()}",
    ]
    return "\n".join(lines)


def send_summaries():
    minutes = max(setting_int("summary_minutes", 10), 1)
    limit = now() - timedelta(minutes=minutes)
    acts = Activity.query.filter(Activity.notify_pending.is_(True), Activity.last_edit_at <= limit).all()
    for a in acts:
        q = ChangeLog.query.filter(ChangeLog.activity_id == a.id)
        if a.last_notified_at:
            q = q.filter(ChangeLog.ts > a.last_notified_at)
        changes = q.order_by(ChangeLog.ts).all()
        new = a.is_new_unnotified
        if a.deleted_at:
            subject = f"Gelöscht: {a.kind_label} {a.number} {a.title}"
        elif new:
            subject = f"Neu angelegt: {a.kind_label} {a.number} {a.title}"
        else:
            subject = f"Geändert: {a.kind_label} {a.number} {a.title}"
        body = render_template("mail/summary.txt", a=a, changes=changes, new=new, summary=activity_summary(a),
                               link=f"{_base()}/vt/{a.id}")
        deliver_change_mail(admins() + responsible_users(a), subject, body)
        a.notify_pending = False
        a.is_new_unnotified = False
        a.last_notified_at = now()
        db.session.commit()
        log.info("Zusammenfassung %s", subject)


def deliver_change_mail(users, subject, body):
    """Änderungsmail je nach Einstellung der Person sofort verschicken oder für Sammelmails vormerken."""
    seen, sofort = set(), []
    for u in users:
        if u.id in seen or not u.active or u.is_emergency:
            continue
        seen.add(u.id)
        mode = u.change_mail_mode
        if mode == "sofort":
            sofort.append(u)
        elif mode in ("taeglich", "montags"):
            db.session.add(DigestItem(user_id=u.id, subject=subject, body=body))
    if sofort:
        queue_mail(addresses(sofort), subject, body)


def send_digests(today):
    """Sammelmails: täglich bzw. montags (zur Uhrzeit der täglichen Fristprüfung)."""
    modes = ["taeglich"] + (["montags"] if today.weekday() == 0 else [])
    for u in User.query.filter(User.change_mail.in_(modes), User.active.is_(True)).all():
        items = DigestItem.query.filter_by(user_id=u.id).order_by(DigestItem.created_at).all()
        if not items:
            continue
        sep = "\n\n" + "=" * 70 + "\n\n"
        body = (f"Hallo {u.display_name},\n\nhier sind die Änderungen in SMART-VVT seit der letzten Sammelmail "
                f"({len(items)} Mitteilung{'en' if len(items) != 1 else ''}).\n\n" + sep.join(
                    f"{i.subject}\n{'-' * len(i.subject)}\n{i.body}" for i in items))
        queue_mail(addresses([u]), f"Änderungen ({len(items)}) – Sammelmail vom {today:%d.%m.%Y}", body)
        for i in items:
            db.session.delete(i)
    # Vormerkungen von Personen, die inzwischen „nach Änderung“ oder „nie“ gewählt haben, verwerfen
    stale = [i for i in DigestItem.query.all()
             if (u := db.session.get(User, i.user_id)) is None or u.change_mail_mode in ("sofort", "nie")]
    for i in stale:
        db.session.delete(i)
    db.session.commit()


# ------------------------------------------------------------------ Tägliche Fristprüfung

def open_docs():
    docs = (Document.query.join(Activity, Document.activity_id == Activity.id)
            .filter(Document.removed_at.is_(None), Document.status == "offen", Document.loeschdatum.isnot(None),
                    Activity.deleted_at.is_(None)).all())
    return [d for d in docs if not (d.activity.parent_id and d.activity.parent.deleted_at)]


def due_mails(today):
    """Fälligkeitsmail je Dokument – erst bei Eintritt des Löschdatums."""
    by_recipient = {}
    for d in open_docs():
        if d.loeschdatum > today or d.due_notified_for == d.loeschdatum:
            continue
        users = responsible_users(d.activity) or admins()
        key = tuple(addresses(users))
        by_recipient.setdefault(key, []).append(d)
    for to, docs in by_recipient.items():
        if not to:
            continue
        docs.sort(key=lambda d: (d.loeschdatum, d.number))
        subject = (f"Löschung fällig: {docs[0].number} {docs[0].title}" if len(docs) == 1
                   else f"{len(docs)} Löschungen fällig")
        body = render_template("mail/due.txt", docs=docs, base=_base(),
                               esc=setting_int("escalation_days", 14))
        queue_mail(list(to), subject, body)
        for d in docs:
            d.due_notified_for = d.loeschdatum
            d.due_notified_at = today
    db.session.commit()


def escalations(today):
    esc_days = setting_int("escalation_days", 14)
    docs = [d for d in open_docs()
            if d.loeschdatum <= today and d.due_notified_for == d.loeschdatum and d.due_notified_at
            and d.due_notified_at + timedelta(days=esc_days) <= today
            and (d.escalated_at is None or d.escalated_at <= today - timedelta(days=7))]
    if not docs:
        return
    docs.sort(key=lambda d: (d.loeschdatum, d.number))
    body = render_template("mail/escalation.txt", docs=docs, base=_base(), esc=esc_days,
                           responsible=lambda d: ", ".join(u.display_name for u in responsible_users(d.activity)) or "-")
    queue_mail(addresses(admins()), f"Eskalation: {len(docs)} überfällige Löschung(en)", body)
    for d in docs:
        d.escalated_at = today
    db.session.commit()


def purge(today):
    """Historie nach 8 Jahren und – falls eingestellt – abgeschlossene Einträge bereinigen."""
    cutoff = datetime(today.year - 8, today.month, min(today.day, 28))
    n_hist = ChangeLog.query.filter(ChangeLog.ts < cutoff).delete()
    years = setting_int("purge_years", 0)
    n_docs = n_acts = 0
    if years > 0:
        def expired(ts):
            return ts is not None and date(ts.year + years, 12, 31) < today
        for d in Document.query.filter(db.or_(Document.status == "geloescht", Document.removed_at.isnot(None))).all():
            if expired(d.updated_at):
                Confirmation.query.filter_by(document_id=d.id).delete()
                db.session.delete(d)
                n_docs += 1
        db.session.flush()
        acts = Activity.query.filter(Activity.deleted_at.isnot(None)).all()
        acts.sort(key=lambda a: a.parent_id is None)  # Instanzen vor VTs
        for a in acts:
            if not expired(a.updated_at):
                continue
            if a.instances.count() or a.documents.count():
                continue
            db.session.delete(a)
            n_acts += 1
            db.session.flush()
    Outbox.query.filter(Outbox.sent_at.isnot(None), Outbox.sent_at < datetime.now() - timedelta(days=90)).delete()
    db.session.commit()
    if n_hist or n_docs or n_acts:
        log.info("Bereinigung: %s Historieneinträge, %s Dokumente, %s VT/Instanzen", n_hist, n_docs, n_acts)


def daily(today):
    send_digests(today)
    due_mails(today)
    escalations(today)
    purge(today)


# ------------------------------------------------------------------ Schleife

def _due(time_key, state_key, now_dt):
    hhmm = get_setting(time_key) or "06:00"
    return now_dt.strftime("%H:%M") >= hhmm and get_setting(state_key) != now_dt.date().isoformat()


def tick(app):
    with app.app_context():
        now_dt = datetime.now()
        try:
            send_summaries()
        except Exception:
            db.session.rollback()
            log.error("Zusammenfassungen: %s", traceback.format_exc())
        if _due("job_time", "state_last_job", now_dt):
            try:
                daily(now_dt.date())
            except Exception:
                db.session.rollback()
                log.error("Tägliche Prüfung: %s", traceback.format_exc())
            set_setting("state_last_job", now_dt.date().isoformat())
            db.session.commit()
        if _due("backup_time", "state_last_backup_day", now_dt):
            from .backup import create_backup
            if get_setting("backup_passphrase"):
                try:
                    name = create_backup()
                    log.info("Sicherung erstellt: %s", name)
                except Exception as e:
                    db.session.rollback()
                    set_setting("state_last_backup_error", f"{now_dt:%d.%m.%Y %H:%M}: {e}")
                    log.error("Sicherung: %s", traceback.format_exc())
            set_setting("state_last_backup_day", now_dt.date().isoformat())
            db.session.commit()
        try:
            from .filesync import process_pending
            process_pending()
        except Exception:
            db.session.rollback()
            log.error("Datei-Metadaten: %s", traceback.format_exc())
        try:
            send_pending(log)
        except Exception:
            db.session.rollback()
            log.error("Mailversand: %s", traceback.format_exc())
        db.session.remove()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = create_app()
    log.info("SMART-VVT-Hintergrunddienst gestartet")
    while True:
        tick(app)
        time.sleep(30)


if __name__ == "__main__":
    main()
