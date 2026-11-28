# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Seiten für alle Benutzer:innen."""
from datetime import date, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, g, abort, request

from .models import (db, Activity, Document, User, Lookup, DataCategory, Partner, Confirmation,
                     FRISTEN, REFERENZEN, ROLES)
from .core import (can_read, can_read_contents, can_edit, can_create_vt, can_choose_any_responsible,
                   visible_activity_ids, next_activity_seq, log_change, touch_activity, is_locked,
                   eff, eff_lookups, eff_partners, eff_betroffene, eff_list_text, eff_datenkategorie,
                   eff_projektende, eff_art9_grund, get_setting, setting_bool)
from .models import now

bp = Blueprint("main", __name__)


def get_activity(aid):
    a = db.session.get(Activity, aid)
    if a is None or a.deleted_at:
        abort(404)
    return a


def open_documents_query(user, only_mine=False):
    q = (Document.query.join(Activity, Document.activity_id == Activity.id)
         .filter(Document.removed_at.is_(None), Document.status == "offen", Activity.deleted_at.is_(None)))
    docs = q.all()
    # Dokumente unter gelöschten VTs ausblenden
    docs = [d for d in docs if not (d.activity.parent_id and d.activity.parent.deleted_at)]
    vis = visible_activity_ids(user)
    if vis is not None:
        docs = [d for d in docs if d.activity_id in vis]
    if only_mine:
        from .core import responsible_users
        docs = [d for d in docs if user in responsible_users(d.activity)]
    docs.sort(key=lambda d: (d.loeschdatum is None, d.loeschdatum or date.max, d.number))
    return docs


@bp.route("/")
def index():
    u = g.user
    today = date.today()
    mine = open_documents_query(u, only_mine=True)
    due = [d for d in mine if d.loeschdatum and d.loeschdatum <= today]
    upcoming = [d for d in mine if d.loeschdatum and today < d.loeschdatum <= today + timedelta(days=90)]
    my_acts = [a for a in Activity.query.filter(Activity.deleted_at.is_(None)).all()
               if (a.responsible_id == u.id or u in a.co_responsible)]
    my_acts.sort(key=lambda a: a.number)
    overdue_all = []
    warnings = []
    if u.role in ("admin", "verwaltung"):
        overdue_all = [d for d in open_documents_query(u) if d.escalated_at and d.loeschdatum and d.loeschdatum <= today]
    if u.is_admin:
        from .mailer import smtp_configured
        from .models import Outbox
        if not smtp_configured():
            warnings.append("Der Mailversand ist noch nicht eingerichtet – Erinnerungen werden nicht verschickt.")
        if not get_setting("backup_passphrase"):
            warnings.append("Es ist keine Sicherungs-Passphrase gesetzt – es werden keine Sicherungen erstellt.")
        if get_setting("state_last_backup_error"):
            warnings.append("Letzte Sicherung fehlgeschlagen: " + get_setting("state_last_backup_error"))
        failed = Outbox.query.filter(Outbox.sent_at.is_(None), Outbox.error != "").count()
        if failed:
            warnings.append(f"{failed} Mail(s) konnten noch nicht verschickt werden (siehe Einstellungen → Mailversand).")
        if u.is_emergency and User.query.filter_by(role="admin", active=True, is_emergency=False).count() == 0:
            warnings.append(f"Bitte lege mindestens eine persönliche Administrationsrolle an und nutze {u.username} nur im Notfall.")
    return render_template("index.html", due=due, upcoming=upcoming, my_acts=my_acts,
                           overdue_all=overdue_all, warnings=warnings)


@bp.route("/verzeichnis")
def directory():
    u = g.user
    q = (request.args.get("q") or "").strip().lower()
    vts = Activity.query.filter(Activity.parent_id.is_(None), Activity.deleted_at.is_(None)).order_by(Activity.seq).all()
    rows = []
    for vt in vts:
        insts = [i for i in vt.live_instances if can_read(u, i)]
        if q:
            hit_vt = q in vt.title.lower() or q in vt.number
            insts_hit = [i for i in insts if q in (i.title or "").lower() or q in i.number]
            if not hit_vt and not insts_hit:
                continue
            if not hit_vt:
                insts = insts_hit
        rows.append((vt, insts))
    return render_template("directory.html", rows=rows, q=q, can_create_vt=can_create_vt(u))


@bp.route("/vt/neu", methods=["POST"])
def create_vt():
    u = g.user
    if not can_create_vt(u):
        abort(403)
    a = Activity(seq=next_activity_seq(None), title=request.form.get("title") or "Neue Verarbeitungstätigkeit",
                 responsible_id=u.id, created_by_id=u.id, updated_by_id=u.id)
    db.session.add(a)
    db.session.flush()
    log_change("VT", a.id, f"{a.number} {a.title}", "angelegt", activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    return redirect(url_for("main.activity", aid=a.id))


@bp.route("/vt/<int:aid>/instanz/neu", methods=["POST"])
def create_instance(aid):
    u = g.user
    vt = get_activity(aid)
    if vt.parent_id:
        abort(400)
    a = Activity(parent_id=vt.id, seq=next_activity_seq(vt.id),
                 title=request.form.get("title") or "Neue Instanz",
                 responsible_id=u.id, created_by_id=u.id, updated_by_id=u.id)
    db.session.add(a)
    db.session.flush()
    log_change("Instanz", a.id, f"{a.number} {a.title}", "angelegt", activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    return redirect(url_for("main.activity", aid=a.id))


@bp.route("/vt/<int:aid>")
def activity(aid):
    u = g.user
    a = get_activity(aid)
    if a.parent_id and a.parent.deleted_at:
        abort(404)
    if not can_read(u, a):
        abort(403)
    editable = can_edit(u, a)
    show_contents = can_read_contents(u, a)
    lookups = {k: Lookup.query.filter_by(kind=k).order_by(Lookup.sort, Lookup.name).all()
               for k in ("zweck", "rechtsgrundlage", "tom", "betroffene_kat", "art9", "doc_art", "partner_kat")}
    partners = Partner.query.all()
    partners.sort(key=lambda p: ((p.category.name if p.category else "~"), p.name.lower()))
    categories = DataCategory.query.order_by(DataCategory.name).all()
    users = User.query.filter_by(active=True).filter(User.is_emergency.is_(False)).order_by(User.last_name, User.first_name).all()
    instances = [i for i in a.live_instances if can_read(u, i)] if not a.parent_id else []
    docs = a.live_documents if show_contents else []
    ctx = dict(
        a=a, editable=editable, show_contents=show_contents, lookups=lookups, partners=partners,
        categories=categories, users=users, instances=instances, docs=docs, FRISTEN=FRISTEN,
        REFERENZEN=REFERENZEN, locked=lambda f: is_locked(a, f), eff=lambda f: eff(a, f),
        eff_lookups=lambda k: eff_lookups(a, k), eff_partners=eff_partners(a),
        eff_betroffene=eff_betroffene(a), eff_list_text=lambda f: eff_list_text(a, f),
        eff_kat=eff_datenkategorie(a), eff_pe=eff_projektende(a), eff_art9_grund=eff_art9_grund(a),
        any_responsible=can_choose_any_responsible(u),
        can_create_instance=True, has_share=bool(_shares()),
    )
    return render_template("activity.html", **ctx)


def _shares():
    from .models import ShareMapping
    return ShareMapping.query.all()


@bp.route("/vt/<int:aid>/loeschen", methods=["POST"])
def delete_activity(aid):
    u = g.user
    a = get_activity(aid)
    if not can_edit(u, a):
        abort(403)
    open_docs = Document.query.filter_by(activity_id=a.id, removed_at=None, status="offen").count()
    if not a.parent_id and a.live_instances:
        flash("Die Verarbeitungstätigkeit hat noch Instanzen. Bitte diese zuerst löschen.", "error")
        return redirect(url_for("main.activity", aid=a.id))
    if open_docs:
        flash(f"Es gibt noch {open_docs} Dokument(e) ohne bestätigte Löschung. Bitte zuerst löschen und bestätigen "
              "oder als Fehleingabe entfernen.", "error")
        return redirect(url_for("main.activity", aid=a.id))
    a.deleted_at = now()
    a.deleted_by_id = u.id
    log_change(a.kind_label, a.id, f"{a.number} {a.title}", "gelöscht", activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    flash(f"{a.kind_label} {a.number} wurde gelöscht.", "ok")
    if a.parent_id:
        return redirect(url_for("main.activity", aid=a.parent_id))
    return redirect(url_for("main.directory"))


@bp.route("/loeschliste")
def deletion_list():
    u = g.user
    only_mine = request.args.get("alle") != "1"
    docs = open_documents_query(u, only_mine=only_mine)
    recent = (Confirmation.query.order_by(Confirmation.confirmed_at.desc()).limit(30).all())
    vis = visible_activity_ids(u)
    if vis is not None:
        recent = [c for c in recent if db.session.get(Document, c.document_id)
                  and db.session.get(Document, c.document_id).activity_id in vis]
    return render_template("deletion_list.html", docs=docs, only_mine=only_mine, recent=recent,
                           can_edit=lambda d: can_edit(u, d.activity))


@bp.route("/loeschung/<int:did>")
def confirm_page(did):
    u = g.user
    d = db.session.get(Document, did)
    if d is None or d.removed_at:
        abort(404)
    if not can_read_contents(u, d.activity) and not can_edit(u, d.activity):
        abort(403)
    last = Confirmation.query.filter_by(document_id=d.id).order_by(Confirmation.confirmed_at.desc()).first()
    return render_template("confirm.html", d=d, editable=can_edit(u, d.activity), last=last)


@bp.route("/partner")
def partners():
    cats = Lookup.query.filter_by(kind="partner_kat").order_by(Lookup.name).all()
    items = Partner.query.all()
    items.sort(key=lambda p: ((p.category.name if p.category else "~"), p.name.lower()))
    new_id = request.args.get("neu", type=int)
    if new_id:
        items.sort(key=lambda p: p.id != new_id)  # neu angelegter Eintrag oben
    used = {pid for (pid,) in db.session.execute(db.text("SELECT DISTINCT partner_id FROM activity_partner"))}
    return render_template("partners.html", items=items, cats=cats, used=used, new_id=new_id)


@bp.route("/profil")
def profile():
    from .models import CHANGE_MAIL
    return render_template("profile.html", u=g.user, CHANGE_MAIL=CHANGE_MAIL)
