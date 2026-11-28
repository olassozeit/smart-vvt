# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Administration: Einstellungen, Benutzer:innen, Änderungshistorie."""
import os
from datetime import datetime, timedelta

from flask import (Blueprint, render_template, request, redirect, url_for, flash, g, abort, Response,
                   send_from_directory, current_app)

from .models import (db, User, Activity, Document, Lookup, DataCategory, ShareMapping, ChangeLog, Outbox,
                     FRISTEN, REFERENZEN, ROLES, LOOKUP_KINDS, CHANGE_MAIL, activity_co)
from .core import get_setting, set_setting, log_change, fmt
from .api import lookup_usage

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
def only_admin():
    if g.user is None or not g.user.is_admin:
        abort(403)


LOOKUP_INTRO = {
    "zweck": "Zwecke nach Art. 30 Abs. 1 S. 2 lit. b DSGVO.",
    "rechtsgrundlage": "Rechtsgrundlagen der Verarbeitung (Art. 6 Abs. 1 DSGVO). Die Angabe ist freiwillig.",
    "tom": "Technische und organisatorische Maßnahmen (TOM) nach Art. 32 DSGVO sind konkrete Schutzvorkehrungen, "
           "um Personendaten vor Verlust, unbefugtem Zugriff oder Manipulation zu schützen.",
    "betroffene_kat": "Kategorien der Personen, deren Daten verarbeitet werden.",
    "partner_kat": "Kategorien, denen die konkreten Empfänger:innen/Partner:innen zugeordnet werden.",
    "art9": "Ausnahmegründe für die Zulässigkeit der Verarbeitung besonders schützenswerter Daten nach Art. 9 DSGVO.",
    "doc_art": "Arten von Dokumenten/Daten. Bei Arten mit „Dateiauswahl“ wird der Ordnerbrowser angeboten, um die Dateien dem VT oder der Instanz hinzuzufügen.",
}


@bp.route("/einstellungen")
def settings():
    lookups = {k: Lookup.query.filter_by(kind=k).order_by(Lookup.sort, Lookup.name).all() for k in LOOKUP_KINDS}
    usage = {lk.id: lookup_usage(lk) for items in lookups.values() for lk in items}
    cats = DataCategory.query.order_by(DataCategory.name).all()
    cat_used = {c.id for c in cats if Activity.query.filter_by(datenkategorie_id=c.id).count()
                or Document.query.filter_by(datenkategorie_id=c.id).count()}
    shares = ShareMapping.query.order_by(ShareMapping.display_prefix).all()
    share_ok = {s.id: os.path.isdir(s.container_path) for s in shares}
    mounted = sorted(os.listdir("/shares")) if os.path.isdir("/shares") else []
    outbox_pending = Outbox.query.filter(Outbox.sent_at.is_(None)).order_by(Outbox.id.desc()).limit(20).all()
    outbox_count = Outbox.query.filter(Outbox.sent_at.is_(None)).count()
    backups = list_backups()
    return render_template("admin/settings.html", lookups=lookups, usage=usage, LOOKUP_KINDS=LOOKUP_KINDS,
                           LOOKUP_INTRO=LOOKUP_INTRO, cats=cats, cat_used=cat_used, FRISTEN=FRISTEN,
                           REFERENZEN=REFERENZEN, shares=shares, share_ok=share_ok, mounted=mounted,
                           outbox_pending=outbox_pending, outbox_count=outbox_count, backups=backups,
                           has_pass=bool(get_setting("backup_passphrase")),
                           has_smtp_pw=bool(get_setting("smtp_password")))


@bp.post("/logo")
def upload_logo():
    f = request.files.get("logo")
    if not f or not f.filename:
        flash("Keine Datei ausgewählt.", "error")
        return redirect(url_for("admin.settings") + "#organisation")
    ext = os.path.splitext(f.filename)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg"):
        flash("Bitte eine PNG- oder JPG-Datei hochladen.", "error")
        return redirect(url_for("admin.settings") + "#organisation")
    name = "logo" + ext
    path = os.path.join(current_app.config["DATA_DIR"], "uploads", name)
    f.save(path)
    set_setting("logo_file", name)
    log_change("Einstellung", None, "Logo", "geändert", "Logo", "", name)
    db.session.commit()
    flash("Logo gespeichert.", "ok")
    return redirect(url_for("admin.settings") + "#organisation")


@bp.post("/logo/entfernen")
def remove_logo():
    set_setting("logo_file", "")
    db.session.commit()
    flash("Eigenes Logo entfernt – es wird wieder das mitgelieferte Logo verwendet.", "ok")
    return redirect(url_for("admin.settings") + "#organisation")


@bp.post("/mailtest")
def mail_test():
    from .mailer import send_test
    to = request.form.get("to") or get_setting("org_email")
    try:
        send_test(to)
        flash(f"Testmail an {to} verschickt.", "ok")
    except Exception as e:
        flash(f"Testmail fehlgeschlagen: {e}", "error")
    return redirect(url_for("admin.settings") + "#mail")


@bp.post("/outbox/leeren")
def outbox_clear():
    n = Outbox.query.filter(Outbox.sent_at.is_(None)).delete()
    log_change("Einstellung", None, "Mail-Warteschlange", "gelöscht", "", "", f"{n} Mail(s) verworfen")
    db.session.commit()
    flash(f"{n} wartende Mail(s) verworfen.", "ok")
    return redirect(url_for("admin.settings") + "#mail")


@bp.post("/ldaptest")
def ldap_test():
    from .auth import ldap_authenticate
    ok, msg = ldap_authenticate(request.form.get("username", ""), request.form.get("password", ""))
    flash(msg, "ok" if ok else "error")
    return redirect(url_for("admin.settings") + "#anmeldung")


# ------------------------------------------------------------------ Sicherung

def list_backups():
    d = current_app.config["BACKUP_DIR"]
    if not os.path.isdir(d):
        return []
    out = []
    for n in sorted(os.listdir(d), reverse=True):
        if n.startswith("smartvvt-backup-") and n.endswith(".zip"):
            st = os.stat(os.path.join(d, n))
            out.append({"name": n, "size": st.st_size, "mtime": datetime.fromtimestamp(st.st_mtime)})
    return out


@bp.post("/sicherung")
def backup_now():
    from .backup import create_backup
    try:
        name = create_backup()
        flash(f"Sicherung erstellt: {name}", "ok")
    except Exception as e:
        flash(f"Sicherung fehlgeschlagen: {e}", "error")
    return redirect(url_for("admin.settings") + "#sicherung")


@bp.get("/sicherung/<name>")
def backup_download(name):
    if not (name.startswith("smartvvt-backup-") and name.endswith(".zip")) or "/" in name:
        abort(404)
    return send_from_directory(current_app.config["BACKUP_DIR"], name, as_attachment=True)


# ------------------------------------------------------------------ Benutzer:innen

def user_references(u):
    acts = Activity.query.filter(Activity.deleted_at.is_(None)).all()
    resp = [a for a in acts if a.responsible_id == u.id]
    co = [a for a in acts if u in a.co_responsible]
    return resp, co


@bp.route("/benutzer")
def users():
    items = User.query.order_by(User.is_emergency.desc(), User.last_name, User.first_name, User.username).all()
    refs = {u.id: user_references(u) for u in items}
    return render_template("admin/users.html", items=items, refs=refs, ROLES=ROLES, CHANGE_MAIL=CHANGE_MAIL,
                           domain=get_setting("mail_domain"))


@bp.post("/benutzer/neu")
def user_create():
    from .auth import send_invitation
    username = (request.form.get("username") or "").strip()
    if "\\" in username:
        username = username.split("\\", 1)[1]
    if not username or not all(c.isalnum() or c in "._-" for c in username):
        flash("Bitte einen gültigen Loginnamen angeben (Buchstaben, Ziffern, Punkt, Binde- oder Unterstrich).", "error")
        return redirect(url_for("admin.users"))
    if User.query.filter(db.func.lower(User.username) == username.lower()).first():
        flash("Diesen Loginnamen gibt es bereits.", "error")
        return redirect(url_for("admin.users"))
    role = request.form.get("role") if request.form.get("role") in ROLES else "projekt"
    auth = request.form.get("auth_source") if request.form.get("auth_source") in ("ldap", "local") else get_setting("auth_default")
    u = User(username=username, first_name=request.form.get("first_name", "").strip(),
             last_name=request.form.get("last_name", "").strip(), phone=request.form.get("phone", "").strip(),
             email_override=request.form.get("email_override", "").strip(), role=role, auth_source=auth,
             change_mail=request.form.get("change_mail") if request.form.get("change_mail") in CHANGE_MAIL else "sofort",
             created_by_id=g.user.id, updated_by_id=g.user.id)
    if auth == "local":
        u.set_password(os.urandom(16).hex())
        u.must_change_pw = False
    db.session.add(u)
    db.session.flush()
    log_change("Benutzer:in", u.id, u.username, "angelegt", "Rolle", "", ROLES[role])
    if auth == "local":
        send_invitation(u)
        flash(f"{u.display_name} angelegt. Eine Mail mit dem Link zum Setzen des Passworts wird verschickt.", "ok")
    else:
        flash(f"{u.display_name} angelegt. Die Anmeldung erfolgt mit dem Domänen-Passwort.", "ok")
    db.session.commit()
    return redirect(url_for("admin.users"))


@bp.post("/benutzer/<int:uid>/einladung")
def user_invite(uid):
    from .auth import send_invitation
    u = db.session.get(User, uid) or abort(404)
    if u.auth_source != "local":
        flash("Nur für lokale Konten.", "error")
    else:
        u.set_password(os.urandom(16).hex())  # alte Links ungültig
        send_invitation(u)
        log_change("Benutzer:in", u.id, u.username, "geändert", "Passwort", "", "Einladung neu verschickt")
        db.session.commit()
        flash("Einladung mit neuem Link verschickt.", "ok")
    return redirect(url_for("admin.users"))


@bp.post("/benutzer/<int:uid>/loeschen")
def user_delete(uid):
    u = db.session.get(User, uid) or abort(404)
    if u.is_emergency:
        flash("Der Notfallzugang kann nicht gelöscht werden.", "error")
        return redirect(url_for("admin.users"))
    if u.id == g.user.id:
        flash("Du kannst dich nicht selbst löschen.", "error")
        return redirect(url_for("admin.users"))
    resp, co = user_references(u)
    if resp or co:
        flash(f"{u.display_name} ist noch in {len(resp)} VT/Instanz(en) verantwortlich und in {len(co)} "
              "mitverantwortlich eingetragen. Bitte zuerst die Zuständigkeiten übertragen.", "error")
        return redirect(url_for("admin.users"))
    if u.role == "admin" and User.query.filter_by(role="admin", active=True).count() <= 1:
        flash("Es muss mindestens eine aktive Administration geben.", "error")
        return redirect(url_for("admin.users"))
    log_change("Benutzer:in", u.id, u.username, "gelöscht")
    # Verweise in Zeitstempelfeldern lösen
    for model in (Activity, Document, Lookup, DataCategory, User):
        model.query.filter_by(created_by_id=u.id).update({"created_by_id": None})
        model.query.filter_by(updated_by_id=u.id).update({"updated_by_id": None})
    Activity.query.filter_by(deleted_by_id=u.id).update({"deleted_by_id": None})
    Document.query.filter_by(confirmed_by_id=u.id).update({"confirmed_by_id": None})
    Document.query.filter_by(removed_by_id=u.id).update({"removed_by_id": None})
    from .models import Confirmation, Partner
    Confirmation.query.filter_by(user_id=u.id).update({"user_id": None})
    Partner.query.filter_by(created_by_id=u.id).update({"created_by_id": None})
    Partner.query.filter_by(updated_by_id=u.id).update({"updated_by_id": None})
    db.session.delete(u)
    db.session.commit()
    flash("Benutzer:in gelöscht.", "ok")
    return redirect(url_for("admin.users"))


@bp.post("/benutzer/uebertragen")
def transfer():
    src = db.session.get(User, int(request.form.get("from") or 0))
    dst = db.session.get(User, int(request.form.get("to") or 0))
    if not src or not dst or src.id == dst.id:
        flash("Bitte zwei verschiedene Personen auswählen.", "error")
        return redirect(url_for("admin.users"))
    from .core import touch_activity
    n = 0
    for a in Activity.query.filter(Activity.deleted_at.is_(None)).all():
        changed = False
        if a.responsible_id == src.id:
            a.responsible_id = dst.id
            if dst in a.co_responsible:
                a.co_responsible.remove(dst)
            changed = True
        if src in a.co_responsible:
            a.co_responsible.remove(src)
            if dst.id != a.responsible_id and dst not in a.co_responsible:
                a.co_responsible.append(dst)
            changed = True
        if changed:
            n += 1
            log_change(a.kind_label, a.id, f"{a.number} {a.title}", "geändert", "Zuständigkeit",
                       src.display_name, dst.display_name, activity_id=a.id)
            touch_activity(a)
    db.session.commit()
    flash(f"Zuständigkeiten in {n} VT/Instanz(en) von {src.display_name} auf {dst.display_name} übertragen.", "ok")
    return redirect(url_for("admin.users"))


# ------------------------------------------------------------------ Änderungshistorie

def _history_query():
    q = ChangeLog.query
    text = (request.args.get("q") or "").strip()
    if text:
        like = f"%{text}%"
        q = q.filter(db.or_(ChangeLog.entity_label.ilike(like), ChangeLog.username.ilike(like),
                            ChangeLog.field.ilike(like), ChangeLog.old.ilike(like), ChangeLog.new.ilike(like)))
    for arg, op in (("von", ">="), ("bis", "<")):
        v = request.args.get(arg)
        if v:
            try:
                d = datetime.fromisoformat(v)
                if arg == "bis":
                    d += timedelta(days=1)
                q = q.filter(ChangeLog.ts >= d if op == ">=" else ChangeLog.ts < d)
            except ValueError:
                pass
    return q.order_by(ChangeLog.ts.desc(), ChangeLog.id.desc())


@bp.route("/historie")
def history():
    items = _history_query().limit(500).all()
    return render_template("admin/history.html", items=items, total=ChangeLog.query.count())


@bp.route("/historie.txt")
def history_txt():
    lines = [f"SMART-VVT – Änderungshistorie (Export vom {datetime.now():%d.%m.%Y %H:%M})", ""]
    for c in _history_query().all():
        line = f"{c.ts:%d.%m.%Y %H:%M:%S} | {c.username or '-'} | {c.entity or ''} {c.entity_label or ''} | {c.action}"
        if c.field:
            line += f" | {c.field}: „{c.old}“ → „{c.new}“"
        lines.append(line)
    disp = "attachment" if request.args.get("download") else "inline"
    return Response("\n".join(lines) + "\n", mimetype="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f"{disp}; filename=smartvvt-historie-{datetime.now():%Y%m%d}.txt"})
