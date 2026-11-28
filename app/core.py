# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Gemeinsame Logik: Einstellungen, Verschlüsselung, Fristen, Vererbung, Rechte, Historie."""
import base64
import hashlib
import os
from datetime import date, datetime, timedelta

from cryptography.fernet import Fernet, InvalidToken
from dateutil.relativedelta import relativedelta
from flask import current_app, g

from .models import (db, Setting, User, Activity, Document, Confirmation, ChangeLog,
                     FRIST_MONATE, PROJEKT_REFERENZEN, ABLAUF_REFERENZEN, now)

# ---------------------------------------------------------------- Einstellungen

DEFAULTS = {
    "org_name": "Meine Organisation",
    "org_street": "",
    "org_city": "",
    "org_phone": "",
    "org_email": "",
    "mail_domain": "example.org",
    "org_web": "",
    "org_register": "",
    "org_dsb": "",
    "base_url": "https://vvt.example.local",
    "logo_file": "",
    "header_logo_link": "/",
    "header_title_link": "/",
    "csv_delimiter": ";",
    "csv_encoding": "utf-8-sig",
    "office_meta_enabled": "0",
    "smtp_host": "",
    "smtp_port": "587",
    "smtp_security": "starttls",
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    "backup_passphrase": "",
    "backup_time": "02:00",
    "backup_keep": "30",
    "job_time": "06:00",
    "role_projekt_only_instances": "0",
    "role_projekt_read_others": "1",
    "purge_years": "",
    "escalation_days": "14",
    "summary_minutes": "10",
    "auth_default": "local",
    "ldap_host": "",
    "ldap_port": "636",
    "ldap_mode": "ldaps",
    "ldap_verify": "0",
    "ldap_domain": "example.local",
    # interner Zustand
    "state_last_job": "",
    "state_last_backup": "",
    "state_last_backup_file": "",
    "state_last_backup_error": "",
}
SECRET_SETTINGS = {"smtp_password", "backup_passphrase"}


def get_setting(key):
    s = db.session.get(Setting, key)
    if s is None:
        return DEFAULTS.get(key, "")
    if key in SECRET_SETTINGS:
        return decrypt(s.value)
    return s.value


def set_setting(key, value):
    value = "" if value is None else str(value)
    stored = encrypt(value) if (key in SECRET_SETTINGS and value) else value
    s = db.session.get(Setting, key)
    if s is None:
        s = Setting(key=key, value=stored)
        db.session.add(s)
    else:
        s.value = stored


def setting_bool(key):
    return get_setting(key) in ("1", "true", "True", "on")


def setting_int(key, default=0):
    try:
        return int(str(get_setting(key)).strip())
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- Verschlüsselung

def _fernet():
    key = current_app.config["SECRET_KEY"]
    digest = hashlib.sha256(("smartvvt-settings:" + key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt(text):
    return "enc:" + _fernet().encrypt(text.encode()).decode()


def decrypt(value):
    if not value or not value.startswith("enc:"):
        return value or ""
    try:
        return _fernet().decrypt(value[4:].encode()).decode()
    except InvalidToken:
        return ""


def load_or_create_secret(data_dir):
    path = os.path.join(data_dir, "secret.key")
    if not os.path.exists(path):
        os.makedirs(data_dir, exist_ok=True)
        with open(path, "w") as f:
            f.write(base64.urlsafe_b64encode(os.urandom(48)).decode())
        os.chmod(path, 0o600)
    with open(path) as f:
        return f.read().strip()


# ---------------------------------------------------------------- Vererbung VT → Instanz

SINGLE_INHERITED = ["projektende", "art9", "art9_grund_id", "verfahren", "datenkategorie_id"]
LIST_TEXT_INHERITED = ["betroffene_daten", "drittland"]


def split_list(text):
    return [p.strip() for p in (text or "").split(",") if p.strip()]


def vt_value_set(vt, field):
    v = getattr(vt, field)
    if field == "art9":
        return bool(v)
    return v not in (None, "")


def eff(act, field):
    """Wirksamer Wert eines Feldes (Instanz erbt gesetzte Einzelfelder der VT)."""
    if act.parent_id and field in SINGLE_INHERITED and vt_value_set(act.parent, field):
        return getattr(act.parent, field)
    return getattr(act, field)


def is_locked(act, field):
    return bool(act.parent_id) and field in SINGLE_INHERITED and vt_value_set(act.parent, field)


def eff_projektende(act):
    return eff(act, "projektende")


def eff_datenkategorie(act):
    if act.parent_id and act.parent.datenkategorie_id:
        return act.parent.datenkategorie
    return act.datenkategorie


def eff_art9_grund(act):
    if act.parent_id and act.parent.art9:
        return act.parent.art9_grund
    return act.art9_grund


def eff_list_text(act, field):
    own = split_list(getattr(act, field))
    if act.parent_id:
        inherited = split_list(getattr(act.parent, field))
        return inherited + [x for x in own if x not in inherited], inherited
    return own, []


def eff_lookups(act, kind):
    own = act.lookups_of(kind)
    if act.parent_id:
        inh = act.parent.lookups_of(kind)
        ids = {l.id for l in inh}
        return sorted(inh + [l for l in own if l.id not in ids], key=lambda l: l.name.lower()), ids
    return own, set()


def eff_partners(act):
    own = list(act.partners)
    if act.parent_id:
        inh = list(act.parent.partners)
        ids = {p.id for p in inh}
        allp = inh + [p for p in own if p.id not in ids]
        return sorted(allp, key=lambda p: ((p.category.name if p.category else ""), p.name.lower())), ids
    return sorted(own, key=lambda p: ((p.category.name if p.category else ""), p.name.lower())), set()


def eff_betroffene(act):
    rows = list(act.betroffene)
    if act.parent_id:
        return list(act.parent.betroffene) + rows, {b.id for b in act.parent.betroffene}
    return rows, set()


# ---------------------------------------------------------------- Fristen

def add_months(d, months):
    return d + relativedelta(months=months)


def category_date(doc):
    """Löschdatum aus Datenkategorie und Bezugsdatum: (Datum, Hinweis)."""
    cat = doc.datenkategorie
    if cat is None:
        return None, "keine Datenkategorie"
    months = FRIST_MONATE.get(cat.frist)
    if months is None:
        return None, "unbegrenzt"
    if cat.referenz in PROJEKT_REFERENZEN:
        base = eff_projektende(doc.activity)
        if not base:
            return None, "Projektende fehlt"
    elif cat.referenz in ABLAUF_REFERENZEN:
        base = doc.ablauf
        if not base:
            return None, "Ablauf fehlt"
    else:
        base = doc.erstellungsdatum
        if not base:
            return None, "Erstellungsdatum fehlt"
    if cat.referenz.endswith("_je"):
        end = add_months(date(base.year, 12, 31), months)
        if months % 12 == 0:
            end = date(end.year, 12, 31)
        return end + timedelta(days=1), ""
    return add_months(base, months), ""


def compute_loeschdatum(doc):
    """Liefert (Löschdatum, Hinweis). Löschdatum None = kein Termin.

    Jährliche Löschprüfung: Der erste Termin ergibt sich aus Datenkategorie und Bezugsdatum
    (ohne Termin aus der Kategorie: ein Jahr nach Erstellung), danach jährlich ab diesem Termin.
    """
    if not doc.wiederkehrend:
        return category_date(doc)
    first, _hint = category_date(doc)
    if first is None:
        first = add_months(doc.erstellungsdatum or date.today(), 12)
    last = None
    if doc.id:
        last_due, last_conf = (db.session.query(db.func.max(Confirmation.loeschdatum),
                                                db.func.max(Confirmation.confirmed_at))
                               .filter(Confirmation.document_id == doc.id).one())
        cands = [x for x in (last_due, last_conf.date() if last_conf else None) if x]
        last = max(cands) if cands else None
    k = 0
    d = first
    while last and d <= last:
        k += 1
        d = add_months(first, 12 * k)
    return d, "jährliche Prüfung"


def recalc_document(doc):
    old = doc.loeschdatum
    doc.loeschdatum, doc.loeschhinweis = compute_loeschdatum(doc)
    if doc.loeschdatum != old:
        doc.escalated_at = None
        if doc.location:
            from .officemeta import is_supported
            if is_supported(doc.location):
                doc.meta_dirty = True
    return old != doc.loeschdatum


def recalc_activity(act):
    """Löschdaten aller Dokumente einer VT/Instanz (inkl. Instanzen einer VT) neu berechnen."""
    acts = [act] + (act.live_instances if not act.parent_id else [])
    for a in acts:
        for d in Document.query.filter_by(activity_id=a.id, removed_at=None, status="offen"):
            recalc_document(d)


# ---------------------------------------------------------------- Nummern

def next_activity_seq(parent_id):
    q = db.session.query(db.func.max(Activity.seq))
    q = q.filter(Activity.parent_id == parent_id) if parent_id else q.filter(Activity.parent_id.is_(None))
    return (q.scalar() or 0) + 1


def next_document_seq(activity_id):
    return (db.session.query(db.func.max(Document.seq)).filter(Document.activity_id == activity_id).scalar() or 0) + 1


# ---------------------------------------------------------------- Rechte

def current_user():
    return getattr(g, "user", None)


def is_member(user, act):
    if user is None or act is None:
        return False
    return (act.responsible_id == user.id or act.created_by_id == user.id
            or any(u.id == user.id for u in act.co_responsible))


def can_read(user, act):
    if user is None:
        return False
    if user.role in ("admin", "verwaltung"):
        return True
    if act.parent_id is None:
        return True  # Stammdaten von VTs sind für die Bearbeitung immer lesbar
    return setting_bool("role_projekt_read_others") or is_member(user, act) or is_member(user, act.parent)


def can_read_contents(user, act):
    """Dokumente einer VT/Instanz sehen."""
    if user.role in ("admin", "verwaltung"):
        return True
    return setting_bool("role_projekt_read_others") or is_member(user, act)


def can_edit(user, act):
    if user is None:
        return False
    if user.role in ("admin", "verwaltung"):
        return True
    if act.parent_id is None and setting_bool("role_projekt_only_instances"):
        return False
    return is_member(user, act)


def can_create_vt(user):
    if user.role in ("admin", "verwaltung"):
        return True
    return not setting_bool("role_projekt_only_instances")


def can_choose_any_responsible(user):
    return user.role in ("admin", "verwaltung")


def visible_activity_ids(user):
    """IDs aller VT/Instanzen, deren Inhalte der Benutzer sehen darf (None = alle)."""
    if user.role in ("admin", "verwaltung") or setting_bool("role_projekt_read_others"):
        return None
    ids = set()
    for a in Activity.query.filter(Activity.deleted_at.is_(None)):
        if is_member(user, a):
            ids.add(a.id)
    return ids


# ---------------------------------------------------------------- Empfänger:innen von Mails

def admins():
    return User.query.filter_by(role="admin", active=True).all()


def responsible_users(act):
    users = []
    if act.responsible and act.responsible.active:
        users.append(act.responsible)
    for u in act.co_responsible:
        if u.active and u not in users:
            users.append(u)
    return users


def addresses(users):
    dom = get_setting("mail_domain")
    out = []
    for u in users:
        e = u.email(dom)
        if e and e not in out and not u.is_emergency:
            out.append(e)
    return out


# ---------------------------------------------------------------- Historie

def fmt(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "ja" if v else "nein"
    if isinstance(v, (date, datetime)):
        return v.strftime("%d.%m.%Y") if isinstance(v, date) and not isinstance(v, datetime) else v.strftime("%d.%m.%Y %H:%M")
    return str(v)


def log_change(entity, obj_id, label, action, field="", old="", new="", activity_id=None):
    u = current_user()
    db.session.add(ChangeLog(
        user_id=u.id if u else None, username=u.username if u else "System",
        entity=entity, entity_id=obj_id, entity_label=label[:400] if label else "",
        activity_id=activity_id, action=action, field=field, old=fmt(old), new=fmt(new)))


def touch_activity(act, user=None):
    """Änderung an VT/Instanz vermerken: Änderungsdatum, Mail-Zusammenfassung vormerken."""
    act.updated_at = now()
    u = user or current_user()
    if u:
        act.updated_by_id = u.id
    act.last_edit_at = now()
    act.notify_pending = True
