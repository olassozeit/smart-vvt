# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""JSON-Endpunkte für das automatische Speichern einzelner Felder."""
import os
import re
from datetime import date

from flask import Blueprint, request, g, jsonify, abort

from .models import (db, Activity, Document, Betroffene, Lookup, DataCategory, Partner, User, Confirmation,
                     ShareMapping, Setting, FRIST_LABEL, REFERENZ_LABEL, PROJEKT_REFERENZEN, ROLES, LOOKUP_KINDS,
                     CHANGE_MAIL, now)
from .core import (can_edit, can_choose_any_responsible, is_locked, eff_projektende, eff_datenkategorie,
                   recalc_document, recalc_activity, next_document_seq, log_change, touch_activity, fmt,
                   get_setting, set_setting, SECRET_SETTINGS, split_list)

bp = Blueprint("api", __name__, url_prefix="/api")


class ApiError(Exception):
    pass


@bp.errorhandler(ApiError)
def _api_error(e):
    db.session.rollback()
    return jsonify(ok=False, error=str(e)), 400


def payload():
    return request.get_json(silent=True) or {}


def parse_date(v):
    if v in (None, ""):
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        raise ApiError("Ungültiges Datum.")


def parse_id(v):
    if v in (None, "", "null"):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        raise ApiError("Ungültige Auswahl.")


def parse_ids(v):
    if not isinstance(v, list):
        raise ApiError("Ungültige Auswahl.")
    return sorted({int(x) for x in v if str(x).strip()})


def require_admin():
    if not g.user.is_admin:
        abort(403)


ACTIVITY_LABELS = {
    "title": "Bezeichnung", "description": "Beschreibung", "responsible_id": "Verantwortliche Bearbeitung",
    "co_responsible": "Mitverantwortliche", "projektende": "Projektende", "art9": "Art. 9 DSGVO",
    "art9_grund_id": "Ausnahmegrund Art. 9", "verfahren": "Verfahren (Software)",
    "betroffene_daten": "Betroffene Daten", "drittland": "Drittlandtransfers",
    "datenkategorie_id": "Datenkategorie", "zweck": "Zwecke", "rechtsgrundlage": "Rechtsgrundlagen",
    "tom": "Technische und organisatorische Maßnahmen", "partners": "Empfänger:innen/Partner:innen",
}
DOC_LABELS = {"title": "Bezeichnung", "datenkategorie_id": "Datenkategorie", "art_id": "Art",
              "location": "Pfad/Link/Standort", "erstellungsdatum": "Erstellungsdatum",
              "wiederkehrend": "Jährliche Löschprüfung", "ablauf": "Ablauf"}


def _names(objs):
    return ", ".join(sorted(getattr(o, "name", None) or getattr(o, "display_name", "") for o in objs))


def _doc_dates(act):
    """Löschdaten aller Dokumente einer VT (inkl. Instanzen) für die Anzeige."""
    acts = [act] + (act.live_instances if not act.parent_id else [])
    out = {}
    for a in acts:
        for d in Document.query.filter_by(activity_id=a.id, removed_at=None):
            out[d.id] = doc_state(d)
    return out


def doc_state(d):
    return {"loeschdatum": d.loeschdatum.strftime("%d.%m.%Y") if d.loeschdatum else "",
            "hinweis": d.loeschhinweis or "", "status": d.status,
            "overdue": bool(d.loeschdatum and d.loeschdatum <= date.today() and d.status == "offen")}


def _uses_project_ref(act):
    """Gibt es Dokumente (oder die Kategorie der VT/Instanz), die das Projektende benötigen?"""
    acts = [act] + ([i for i in act.live_instances if not i.projektende] if not act.parent_id else [])
    for a in acts:
        kat = eff_datenkategorie(a) if a is not act else act.datenkategorie
        if kat and kat.referenz in PROJEKT_REFERENZEN:
            return True
        for d in Document.query.filter_by(activity_id=a.id, removed_at=None, status="offen"):
            if d.datenkategorie and d.datenkategorie.referenz in PROJEKT_REFERENZEN and not d.wiederkehrend:
                return True
    return False


# ------------------------------------------------------------------ VT / Instanz

@bp.post("/activity/<int:aid>")
def activity_field(aid):
    u = g.user
    a = db.session.get(Activity, aid)
    if a is None or a.deleted_at:
        abort(404)
    if not can_edit(u, a):
        raise ApiError("Keine Berechtigung zum Bearbeiten.")
    p = payload()
    field, value = p.get("field"), p.get("value")
    if field not in ACTIVITY_LABELS:
        raise ApiError("Unbekanntes Feld.")
    if is_locked(a, field):
        raise ApiError("Dieser Wert wird von der Verarbeitungstätigkeit vorgegeben.")
    extra = {}
    label = ACTIVITY_LABELS[field]

    if field in ("title", "description", "verfahren", "betroffene_daten", "drittland"):
        value = (value or "").strip()
        if field == "title" and not value:
            raise ApiError("Die Bezeichnung darf nicht leer sein.")
        if field in ("betroffene_daten", "drittland"):
            value = ", ".join(split_list(value))
        old = getattr(a, field) or ""
        setattr(a, field, value)
        old_disp, new_disp = old, value
    elif field == "responsible_id":
        new_id = parse_id(value)
        if new_id is None:
            raise ApiError("Es muss eine verantwortliche Person ausgewählt sein.")
        if not can_choose_any_responsible(u) and new_id not in (u.id, a.responsible_id):
            raise ApiError("Du kannst nur dich selbst als verantwortlich eintragen.")
        nu = db.session.get(User, new_id)
        if not nu or not nu.active:
            raise ApiError("Unbekannte Person.")
        old = a.responsible_id
        old_disp = a.responsible.display_name if a.responsible else ""
        a.responsible_id = new_id
        new_disp = nu.display_name
        if nu in a.co_responsible:
            a.co_responsible.remove(nu)
            extra["reload"] = True
    elif field == "co_responsible":
        ids = parse_ids(value)
        users = User.query.filter(User.id.in_(ids), User.active.is_(True)).all() if ids else []
        users = [x for x in users if x.id != a.responsible_id]
        old = sorted(x.id for x in a.co_responsible)
        old_disp = _names(a.co_responsible)
        a.co_responsible = users
        new_disp = _names(users)
    elif field == "projektende":
        new = parse_date(value)
        old = a.projektende.isoformat() if a.projektende else ""
        old_disp = fmt(a.projektende)
        if new is None and a.projektende and _uses_project_ref(a):
            raise ApiError("Das Projektende wird von Datenkategorien benötigt (Löschfrist „nach Projektende“). "
                           "Bitte zuerst die Kategorien ändern.")
        a.projektende = new
        new_disp = fmt(new)
        db.session.flush()
        recalc_activity(a)
        extra["docs"] = True
    elif field == "art9":
        new = bool(value)
        old = bool(a.art9)
        old_disp, new_disp = fmt(old), fmt(new)
        a.art9 = new
        if not new:
            a.art9_grund_id = None
        extra["reload_section"] = True
    elif field == "art9_grund_id":
        new_id = parse_id(value)
        if new_id is not None:
            lk = db.session.get(Lookup, new_id)
            if not lk or lk.kind != "art9":
                raise ApiError("Ungültiger Ausnahmegrund.")
        old = a.art9_grund_id
        old_disp = a.art9_grund.name if a.art9_grund else ""
        a.art9_grund_id = new_id
        new_disp = db.session.get(Lookup, new_id).name if new_id else ""
    elif field == "datenkategorie_id":
        new_id = parse_id(value)
        kat = db.session.get(DataCategory, new_id) if new_id else None
        if new_id and not kat:
            raise ApiError("Unbekannte Datenkategorie.")
        if kat and kat.needs_projektende and not eff_projektende(a):
            raise ApiError("Diese Datenkategorie benötigt ein Projektende.")
        old = a.datenkategorie_id
        old_disp = a.datenkategorie.name if a.datenkategorie else ""
        a.datenkategorie_id = new_id
        new_disp = kat.name if kat else ""
        extra["frist"] = kat.label if kat else ""
    elif field in ("zweck", "rechtsgrundlage", "tom"):
        ids = parse_ids(value)
        inherited = {l.id for l in a.parent.lookups_of(field)} if a.parent_id else set()
        ids = [i for i in ids if i not in inherited]
        new_items = Lookup.query.filter(Lookup.id.in_(ids), Lookup.kind == field).all() if ids else []
        current = a.lookups_of(field)
        old = sorted(l.id for l in current)
        old_disp = _names(current)
        a.lookups = [l for l in a.lookups if l.kind != field] + new_items
        new_disp = _names(new_items)
    elif field == "partners":
        ids = parse_ids(value)
        inherited = {p.id for p in a.parent.partners} if a.parent_id else set()
        ids = [i for i in ids if i not in inherited]
        items = Partner.query.filter(Partner.id.in_(ids)).all() if ids else []
        old = sorted(x.id for x in a.partners)
        old_disp = _names(a.partners)
        a.partners = items
        new_disp = _names(items)
    else:
        raise ApiError("Unbekanntes Feld.")

    if old_disp == new_disp:
        db.session.rollback()
        return jsonify(ok=True, old=old, unchanged=True, **extra)
    log_change(a.kind_label, a.id, f"{a.number} {a.title}", "geändert", label, old_disp, new_disp, activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    if extra.pop("docs", False):
        extra["docs"] = _doc_dates(a)
    return jsonify(ok=True, old=old, updated=a.updated_at.strftime("%d.%m.%Y %H:%M"), **extra)


# ------------------------------------------------------------------ Betroffene Personen

@bp.post("/activity/<int:aid>/betroffene")
def betroffene_add(aid):
    a = db.session.get(Activity, aid)
    if a is None or not can_edit(g.user, a):
        raise ApiError("Keine Berechtigung.")
    b = Betroffene(activity_id=a.id)
    db.session.add(b)
    log_change(a.kind_label, a.id, f"{a.number} {a.title}", "geändert", "Betroffene Personen", "", "(Zeile hinzugefügt)", activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    return jsonify(ok=True, id=b.id)


@bp.post("/betroffene/<int:bid>")
def betroffene_field(bid):
    b = db.session.get(Betroffene, bid)
    if b is None:
        abort(404)
    a = db.session.get(Activity, b.activity_id)
    if not can_edit(g.user, a):
        raise ApiError("Keine Berechtigung.")
    p = payload()
    field = p.get("field")
    if field == "kategorie_id":
        new_id = parse_id(p.get("value"))
        if new_id and (not db.session.get(Lookup, new_id) or db.session.get(Lookup, new_id).kind != "betroffene_kat"):
            raise ApiError("Ungültige Kategorie.")
        old = b.kategorie_id
        old_label = b.label
        b.kategorie_id = new_id
    elif field == "freitext":
        old = b.freitext or ""
        old_label = b.label
        b.freitext = (p.get("value") or "").strip()[:300]
    else:
        raise ApiError("Unbekanntes Feld.")
    db.session.flush()
    db.session.refresh(b)
    log_change(a.kind_label, a.id, f"{a.number} {a.title}", "geändert", "Betroffene Personen", old_label, b.label, activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    return jsonify(ok=True, old=old)


@bp.delete("/betroffene/<int:bid>")
def betroffene_delete(bid):
    b = db.session.get(Betroffene, bid)
    if b is None:
        abort(404)
    a = db.session.get(Activity, b.activity_id)
    if not can_edit(g.user, a):
        raise ApiError("Keine Berechtigung.")
    log_change(a.kind_label, a.id, f"{a.number} {a.title}", "geändert", "Betroffene Personen", b.label, "(entfernt)", activity_id=a.id)
    db.session.delete(b)
    touch_activity(a)
    db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ Dokumente / Daten

@bp.post("/activity/<int:aid>/document")
def document_add(aid):
    a = db.session.get(Activity, aid)
    if a is None or a.deleted_at or not can_edit(g.user, a):
        raise ApiError("Keine Berechtigung.")
    kat = eff_datenkategorie(a)
    if kat and kat.needs_projektende and not eff_projektende(a):
        kat = None
    d = Document(activity_id=a.id, seq=next_document_seq(a.id), title="Neues Dokument",
                 datenkategorie_id=kat.id if kat else None, erstellungsdatum=date.today(),
                 created_by_id=g.user.id, updated_by_id=g.user.id)
    db.session.add(d)
    db.session.flush()
    recalc_document(d)
    log_change("Dokument", d.id, f"{d.number} {d.title}", "angelegt", activity_id=a.id)
    touch_activity(a)
    db.session.commit()
    return jsonify(ok=True, id=d.id)


def _get_doc_for_edit(did):
    d = db.session.get(Document, did)
    if d is None or d.removed_at:
        abort(404)
    if not can_edit(g.user, d.activity):
        raise ApiError("Keine Berechtigung zum Bearbeiten.")
    return d


@bp.post("/document/<int:did>")
def document_field(did):
    d = _get_doc_for_edit(did)
    p = payload()
    field, value = p.get("field"), p.get("value")
    if field not in DOC_LABELS:
        raise ApiError("Unbekanntes Feld.")
    if d.status != "offen":
        raise ApiError("Die Löschung dieses Dokuments ist bereits bestätigt.")
    extra_reload = False
    if field in ("title", "location"):
        value = (value or "").strip()
        if field == "title" and not value:
            raise ApiError("Die Bezeichnung darf nicht leer sein.")
        old = getattr(d, field) or ""
        setattr(d, field, value[:1000])
        old_disp, new_disp = old, value
    elif field == "datenkategorie_id":
        new_id = parse_id(value)
        kat = db.session.get(DataCategory, new_id) if new_id else None
        if kat and kat.needs_projektende and not eff_projektende(d.activity):
            raise ApiError("Diese Datenkategorie benötigt ein Projektende (bei der VT oder Instanz eintragen).")
        old = d.datenkategorie_id
        old_disp = d.datenkategorie.name if d.datenkategorie else ""
        was_ablauf = bool(d.datenkategorie and d.datenkategorie.needs_ablauf)
        d.datenkategorie_id = new_id
        new_disp = kat.name if kat else ""
        if kat and kat.needs_ablauf and d.wiederkehrend:
            d.wiederkehrend = False
            log_change("Dokument", d.id, f"{d.number} {d.title}", "geändert", DOC_LABELS["wiederkehrend"], "ja", "nein",
                       activity_id=d.activity_id)
        if was_ablauf != bool(kat and kat.needs_ablauf):
            extra_reload = True
    elif field == "art_id":
        new_id = parse_id(value)
        art = db.session.get(Lookup, new_id) if new_id else None
        if new_id and (not art or art.kind != "doc_art"):
            raise ApiError("Ungültige Art.")
        old = d.art_id
        old_disp = d.art.name if d.art else ""
        d.art_id = new_id
        new_disp = art.name if art else ""
    elif field == "erstellungsdatum":
        new = parse_date(value)
        if new is None:
            raise ApiError("Das Erstellungsdatum wird für die Fristberechnung benötigt.")
        old = d.erstellungsdatum.isoformat() if d.erstellungsdatum else ""
        old_disp = fmt(d.erstellungsdatum)
        d.erstellungsdatum = new
        new_disp = fmt(new)
    elif field == "ablauf":
        new = parse_date(value)
        old = d.ablauf.isoformat() if d.ablauf else ""
        old_disp = fmt(d.ablauf)
        d.ablauf = new
        new_disp = fmt(new)
    elif field == "wiederkehrend":
        new = bool(value)
        if new and d.datenkategorie and d.datenkategorie.needs_ablauf:
            raise ApiError("Bei Datenkategorien mit Bezug auf den Ablauf gibt es keine jährliche Löschprüfung.")
        old = bool(d.wiederkehrend)
        old_disp, new_disp = fmt(old), fmt(new)
        d.wiederkehrend = new
    db.session.flush()
    db.session.refresh(d)
    recalc_document(d)
    if old_disp == new_disp:
        db.session.rollback()
        return jsonify(ok=True, old=old, unchanged=True)
    log_change("Dokument", d.id, f"{d.number} {d.title}", "geändert", DOC_LABELS[field], old_disp, new_disp,
               activity_id=d.activity_id)
    touch_activity(d.activity)
    if field == "location":
        from .filesync import mark_dirty
        mark_dirty(d)
    db.session.commit()
    meta = None
    if d.meta_dirty:
        from .filesync import sync_document
        meta = sync_document(d)
        db.session.commit()
    return jsonify(ok=True, old=old, doc=doc_state(d), reload=extra_reload and not meta, meta=meta)


@bp.get("/document/<int:did>/datei")
def document_office_file(did):
    """Datei mit eingetragenem Löschdatum herunterladen (wenn SMART-VVT nicht schreiben darf)."""
    from flask import send_file
    import io as _io
    from .filesync import modified_bytes
    from .officemeta import MetaError
    d = _get_doc_for_edit(did)
    try:
        data, name = modified_bytes(d)
    except MetaError as e:
        return jsonify(ok=False, error=str(e)), 400
    mimes = {".odt": "application/vnd.oasis.opendocument.text",
             ".ods": "application/vnd.oasis.opendocument.spreadsheet",
             ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    log_change("Dokument", d.id, f"{d.number} {d.title}", "geändert", "Datei-Metadaten", "",
               "Datei mit Löschdatum zum Speichern heruntergeladen", activity_id=d.activity_id)
    db.session.commit()
    return send_file(_io.BytesIO(data), as_attachment=True, download_name=name,
                     mimetype=mimes.get(os.path.splitext(name)[1].lower(), "application/octet-stream"))


@bp.post("/document/<int:did>/remove")
def document_remove(did):
    d = _get_doc_for_edit(did)
    d.removed_at = now()
    d.removed_by_id = g.user.id
    log_change("Dokument", d.id, f"{d.number} {d.title}", "entfernt", activity_id=d.activity_id)
    touch_activity(d.activity)
    db.session.commit()
    return jsonify(ok=True)


def map_location_to_container(location):
    """Wandelt einen Anzeigepfad (z. B. F:\\Ordner\\Datei.pdf) in einen Pfad im Container um."""
    if not location:
        return None
    loc = location.replace("/", "\\")
    for m in ShareMapping.query.all():
        prefix = m.display_prefix.replace("/", "\\").rstrip("\\")
        if loc.lower().startswith(prefix.lower() + "\\") or loc.lower() == prefix.lower():
            rest = loc[len(prefix):].lstrip("\\").split("\\")
            path = os.path.realpath(os.path.join(m.container_path, *[r for r in rest if r]))
            if path.startswith(os.path.realpath(m.container_path)):
                return path
    return None


@bp.post("/document/<int:did>/confirm")
def document_confirm(did):
    d = db.session.get(Document, did)
    if d is None or d.removed_at:
        abort(404)
    if not can_edit(g.user, d.activity):
        raise ApiError("Keine Berechtigung zum Bestätigen.")
    if d.status != "offen":
        return jsonify(ok=True, already=True, doc=doc_state(d))
    file_check = ""
    path = map_location_to_container(d.location)
    if path is not None:
        file_check = "Datei/Ordner war bei der Bestätigung noch vorhanden" if os.path.exists(path) \
            else "Datei/Ordner nicht mehr vorhanden (geprüft)"
    c = Confirmation(document_id=d.id, loeschdatum=d.loeschdatum, user_id=g.user.id, username=g.user.username,
                     file_check=file_check)
    db.session.add(c)
    if d.wiederkehrend:
        db.session.flush()
        recalc_document(d)
        d.escalated_at = None
        msg = f"Löschprüfung bestätigt. Nächste Prüfung: {fmt(d.loeschdatum)}."
    else:
        d.status = "geloescht"
        d.confirmed_at = now()
        d.confirmed_by_id = g.user.id
        msg = "Löschung bestätigt."
    if file_check.startswith("Datei/Ordner war"):
        msg += f" Achtung: Unter „{d.location}“ ist noch etwas vorhanden – bitte prüfen."
    log_change("Dokument", d.id, f"{d.number} {d.title}", "bestätigt", "Löschung", "", msg, activity_id=d.activity_id)
    touch_activity(d.activity)
    db.session.commit()
    return jsonify(ok=True, message=msg, warn=file_check.startswith("Datei/Ordner war"), doc=doc_state(d), confirmation=c.id)


@bp.post("/document/<int:did>/unconfirm")
def document_unconfirm(did):
    d = _get_doc_for_edit_any(did)
    c = Confirmation.query.filter_by(document_id=d.id).order_by(Confirmation.id.desc()).first()
    if c is None:
        raise ApiError("Keine Bestätigung vorhanden.")
    db.session.delete(c)
    d.status = "offen"
    d.confirmed_at = None
    d.confirmed_by_id = None
    db.session.flush()
    recalc_document(d)
    log_change("Dokument", d.id, f"{d.number} {d.title}", "geändert", "Löschung", "bestätigt", "Bestätigung zurückgenommen",
               activity_id=d.activity_id)
    touch_activity(d.activity)
    db.session.commit()
    return jsonify(ok=True, doc=doc_state(d))


def _get_doc_for_edit_any(did):
    d = db.session.get(Document, did)
    if d is None or d.removed_at:
        abort(404)
    if not can_edit(g.user, d.activity):
        raise ApiError("Keine Berechtigung.")
    return d


# ------------------------------------------------------------------ Ordnerbrowser

@bp.get("/browse")
def browse():
    path = request.args.get("path") or ""
    shares = ShareMapping.query.order_by(ShareMapping.display_prefix).all()
    if not path:
        return jsonify(ok=True, path="", parent=None,
                       entries=[{"name": s.display_prefix, "path": s.display_prefix, "dir": True} for s in shares])
    real = map_location_to_container(path)
    if real is None or not os.path.isdir(real):
        raise ApiError("Ordner nicht gefunden oder nicht freigegeben.")
    disp = path.replace("/", "\\").rstrip("\\")
    entries = []
    try:
        with os.scandir(real) as it:
            for e in it:
                if e.name.startswith(".") or e.name.startswith("~$"):
                    continue
                try:
                    is_dir = e.is_dir()
                except OSError:
                    continue
                entries.append({"name": e.name, "path": disp + "\\" + e.name, "dir": is_dir})
    except PermissionError:
        raise ApiError("Keine Leseberechtigung für diesen Ordner.")
    entries.sort(key=lambda x: (not x["dir"], x["name"].lower()))
    parent = None
    for s in shares:
        pre = s.display_prefix.replace("/", "\\").rstrip("\\")
        if disp.lower() == pre.lower():
            parent = ""
    if parent is None:
        parent = disp.rsplit("\\", 1)[0]
    return jsonify(ok=True, path=disp, parent=parent, entries=entries[:2000])


# ------------------------------------------------------------------ Empfänger:innen / Partner:innen (alle)

@bp.post("/partner")
def partner_add():
    data = payload()
    name = (data.get("name") or "").strip()[:200] or "Neue:r Empfänger:in"
    p = Partner(name=name, created_by_id=g.user.id)
    cat_id = parse_id(data.get("category_id"))
    if cat_id and (db.session.get(Lookup, cat_id) is None or db.session.get(Lookup, cat_id).kind != "partner_kat"):
        cat_id = None
    if cat_id is None:
        first = Lookup.query.filter_by(kind="partner_kat").order_by(Lookup.name).first()
        cat_id = first.id if first else None
    p.category_id = cat_id
    db.session.add(p)
    db.session.flush()
    log_change("Empfänger:in", p.id, p.name, "angelegt")
    db.session.commit()
    return jsonify(ok=True, id=p.id)


@bp.post("/partner/<int:pid>")
def partner_field(pid):
    p = db.session.get(Partner, pid)
    if p is None:
        abort(404)
    f, v = payload().get("field"), payload().get("value")
    if f == "name":
        v = (v or "").strip()
        if not v:
            raise ApiError("Die Bezeichnung darf nicht leer sein.")
        old = p.name
        p.name = v[:200]
        log_change("Empfänger:in", p.id, p.name, "geändert", "Bezeichnung", old, v)
    elif f == "category_id":
        new_id = parse_id(v)
        if new_id and (not db.session.get(Lookup, new_id) or db.session.get(Lookup, new_id).kind != "partner_kat"):
            raise ApiError("Ungültige Kategorie.")
        old = p.category_id
        oldname = p.category.name if p.category else ""
        p.category_id = new_id
        log_change("Empfänger:in", p.id, p.name, "geändert", "Kategorie", oldname,
                   db.session.get(Lookup, new_id).name if new_id else "")
    else:
        raise ApiError("Unbekanntes Feld.")
    db.session.commit()
    return jsonify(ok=True, old=old)


@bp.delete("/partner/<int:pid>")
def partner_delete(pid):
    p = db.session.get(Partner, pid)
    if p is None:
        abort(404)
    used = db.session.execute(db.text("SELECT COUNT(*) FROM activity_partner WHERE partner_id=:i"), {"i": pid}).scalar()
    if used:
        raise ApiError("Wird noch in Verarbeitungstätigkeiten oder Instanzen verwendet.")
    log_change("Empfänger:in", p.id, p.name, "gelöscht")
    db.session.delete(p)
    db.session.commit()
    return jsonify(ok=True)


# ------------------------------------------------------------------ Benutzerdaten

USER_FIELDS_SELF = {"first_name": "Vorname", "last_name": "Nachname", "phone": "Telefonnummer",
                    "email_override": "Abweichende Mailadresse", "change_mail": "Änderungsmails"}
USER_FIELDS_ADMIN = dict(USER_FIELDS_SELF, role="Rolle", auth_source="Anmeldung", active="Aktiv")


@bp.post("/user/<int:uid>")
def user_field(uid):
    u = db.session.get(User, uid)
    if u is None:
        abort(404)
    allowed = USER_FIELDS_ADMIN if g.user.is_admin else (USER_FIELDS_SELF if g.user.id == u.id else {})
    f, v = payload().get("field"), payload().get("value")
    if f not in allowed:
        raise ApiError("Keine Berechtigung für dieses Feld.")
    old = u.change_mail_mode if f == "change_mail" else getattr(u, f)
    if f == "role":
        if v not in ROLES:
            raise ApiError("Unbekannte Rolle.")
        if u.role == "admin" and v != "admin" and User.query.filter_by(role="admin", active=True).count() <= 1:
            raise ApiError("Es muss mindestens eine aktive Administration geben.")
        if u.is_emergency and v != "admin":
            raise ApiError("Der Notfallzugang bleibt Administration.")
    elif f == "auth_source":
        if v not in ("ldap", "local"):
            raise ApiError("Ungültige Anmeldeart.")
        if u.is_emergency:
            raise ApiError("Der Notfallzugang meldet sich immer lokal an.")
    elif f == "change_mail":
        if v not in CHANGE_MAIL:
            raise ApiError("Ungültige Auswahl.")
    elif f == "active":
        v = bool(v)
        if u.id == g.user.id and not v:
            raise ApiError("Du kannst dich nicht selbst deaktivieren.")
    else:
        v = (v or "").strip()[:200]
        if f == "email_override" and v and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ApiError("Ungültige Mailadresse.")
    setattr(u, f, v)
    u.updated_by_id = g.user.id
    log_change("Benutzer:in", u.id, u.username, "geändert", allowed[f], fmt(old), fmt(v))
    db.session.commit()
    return jsonify(ok=True, old=old, email=u.email(get_setting("mail_domain")))


# ------------------------------------------------------------------ Einstellungen (Administration)

SETTING_KEYS = {
    "org_name": "Name", "org_street": "Straße und Hausnummer", "org_city": "PLZ, Ort", "org_phone": "Telefonnummer",
    "org_email": "Zentrale Mail-Adresse", "mail_domain": "Mail-Domain", "org_web": "Website",
    "org_register": "Registernummer", "org_dsb": "Datenschutzbeauftragte:r", "base_url": "Adresse der Anwendung",
    "smtp_host": "SMTP-Server", "smtp_port": "SMTP-Port", "smtp_security": "Verschlüsselung",
    "smtp_user": "SMTP-Loginname", "smtp_password": "SMTP-Passwort", "smtp_from": "Absender-Mailadresse",
    "backup_passphrase": "Sicherungs-Passphrase", "backup_time": "Sicherungszeitpunkt", "backup_keep": "Anzahl Sicherungen",
    "job_time": "Zeitpunkt der täglichen Fristprüfung",
    "role_projekt_only_instances": "Bearbeitung auf Instanzen beschränken",
    "role_projekt_read_others": "Bearbeitung darf andere lesen",
    "purge_years": "Bereinigung nach Jahren", "escalation_days": "Tage bis Eskalation",
    "summary_minutes": "Minuten bis zur Mail-Zusammenfassung",
    "auth_default": "Standard-Anmeldung neuer Benutzer:innen",
    "header_logo_link": "Link des Logos in der Kopfzeile", "header_title_link": "Link der Bezeichnung SMART-VVT",
    "csv_delimiter": "CSV-Trennzeichen", "csv_encoding": "CSV-Kodierung",
    "office_meta_enabled": "Löschdatum und Dokumentnummer in Office-Dateien hinterlegen", "ldap_host": "LDAP-Server", "ldap_port": "LDAP-Port",
    "ldap_mode": "LDAP-Verschlüsselung", "ldap_verify": "Zertifikat prüfen", "ldap_domain": "Windows-Domäne",
}


@bp.post("/setting")
def setting_update():
    require_admin()
    p = payload()
    key, value = p.get("key"), p.get("value")
    if key not in SETTING_KEYS:
        raise ApiError("Unbekannte Einstellung.")
    if isinstance(value, bool):
        value = "1" if value else "0"
    value = "" if value is None else str(value).strip()
    if key in ("backup_time", "job_time") and not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", value):
        raise ApiError("Bitte eine Uhrzeit im Format HH:MM angeben.")
    if key in ("purge_years", "escalation_days", "summary_minutes", "backup_keep", "smtp_port", "ldap_port") and value:
        if not value.isdigit():
            raise ApiError("Bitte eine Zahl angeben.")
        if key in ("purge_years", "escalation_days") and len(value) > 2:
            raise ApiError("Höchstens zweistellig.")
    if key == "csv_delimiter" and value not in (";", ",", "tab", "|"):
        raise ApiError("Ungültiges Trennzeichen.")
    if key == "csv_encoding" and value not in ("utf-8-sig", "utf-8", "cp1252", "iso-8859-15"):
        raise ApiError("Ungültige Kodierung.")
    if key in ("header_logo_link", "header_title_link"):
        if value and not (value.startswith("/") or value.startswith("http://") or value.startswith("https://") or value.startswith("file:///")):
            raise ApiError("Bitte einen Link mit http://, https://, file:/// oder / beginnend angeben.")
        value = value or "/"
    if key == "org_register" and len(value) > 60:
        raise ApiError("Höchstens 60 Zeichen.")
    if key in ("escalation_days", "summary_minutes", "backup_keep") and not value:
        raise ApiError("Bitte einen Wert angeben.")
    old = get_setting(key)
    set_setting(key, value)
    if key == "office_meta_enabled" and value == "1" and old != "1":
        from .filesync import mark_dirty
        for d in Document.query.filter(Document.status == "offen", Document.removed_at.is_(None),
                                       Document.location != "").all():
            mark_dirty(d)  # vorhandene Verknüpfungen arbeitet der Hintergrunddienst ab
    secret = key in SECRET_SETTINGS
    log_change("Einstellung", None, SETTING_KEYS[key], "geändert", SETTING_KEYS[key],
               "***" if secret and old else old, "***" if secret and value else value)
    db.session.commit()
    return jsonify(ok=True, old="" if secret else old)


@bp.post("/lookup/<kind>")
def lookup_add(kind):
    require_admin()
    if kind not in LOOKUP_KINDS:
        abort(404)
    mx = db.session.query(db.func.max(Lookup.sort)).filter(Lookup.kind == kind).scalar() or 0
    lk = Lookup(kind=kind, name="Neuer Eintrag", sort=mx + 1, created_by_id=g.user.id)
    db.session.add(lk)
    db.session.flush()
    log_change(LOOKUP_KINDS[kind], lk.id, lk.name, "angelegt")
    db.session.commit()
    return jsonify(ok=True, id=lk.id)


LOOKUP_LIMITS = {"name": 200, "description": 1000, "link": 260}


@bp.post("/lookup/item/<int:lid>")
def lookup_field(lid):
    require_admin()
    lk = db.session.get(Lookup, lid)
    if lk is None:
        abort(404)
    f, v = payload().get("field"), payload().get("value")
    if f in LOOKUP_LIMITS:
        v = (v or "").strip()
        if f == "name" and not v:
            raise ApiError("Die Bezeichnung darf nicht leer sein.")
        if f == "name" and lk.kind == "tom" and len(v) > 100:
            raise ApiError("Höchstens 100 Zeichen.")
        if len(v) > LOOKUP_LIMITS[f]:
            raise ApiError(f"Höchstens {LOOKUP_LIMITS[f]} Zeichen.")
    elif f == "flag":
        v = bool(v)
    else:
        raise ApiError("Unbekanntes Feld.")
    old = getattr(lk, f)
    setattr(lk, f, v)
    log_change(LOOKUP_KINDS.get(lk.kind, lk.kind), lk.id, lk.name, "geändert", f, fmt(old), fmt(v))
    db.session.commit()
    return jsonify(ok=True, old=old)


def lookup_usage(lk):
    q = db.session.execute
    n = q(db.text("SELECT COUNT(*) FROM activity_lookup WHERE lookup_id=:i"), {"i": lk.id}).scalar()
    n += Betroffene.query.filter_by(kategorie_id=lk.id).count()
    n += Activity.query.filter_by(art9_grund_id=lk.id).count()
    n += Document.query.filter_by(art_id=lk.id).count()
    n += Partner.query.filter_by(category_id=lk.id).count()
    return n


@bp.delete("/lookup/item/<int:lid>")
def lookup_delete(lid):
    require_admin()
    lk = db.session.get(Lookup, lid)
    if lk is None:
        abort(404)
    if lookup_usage(lk):
        raise ApiError("Der Eintrag wird noch verwendet und kann nicht gelöscht werden.")
    log_change(LOOKUP_KINDS.get(lk.kind, lk.kind), lk.id, lk.name, "gelöscht")
    db.session.delete(lk)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/category")
def category_add():
    require_admin()
    c = DataCategory(name="Neue Kategorie", frist="1j", referenz="erstellung_je", created_by_id=g.user.id)
    db.session.add(c)
    db.session.flush()
    log_change("Datenkategorie", c.id, c.name, "angelegt")
    db.session.commit()
    return jsonify(ok=True, id=c.id)


@bp.post("/category/<int:cid>")
def category_field(cid):
    require_admin()
    c = db.session.get(DataCategory, cid)
    if c is None:
        abort(404)
    f, v = payload().get("field"), payload().get("value")
    if f == "name":
        v = (v or "").strip()
        if not v:
            raise ApiError("Die Bezeichnung darf nicht leer sein.")
    elif f == "frist":
        if v not in FRIST_LABEL:
            raise ApiError("Ungültige Löschfrist.")
    elif f == "referenz":
        if v not in REFERENZ_LABEL:
            raise ApiError("Ungültige Referenz.")
    else:
        raise ApiError("Unbekanntes Feld.")
    old = getattr(c, f)
    setattr(c, f, v)
    disp = {"frist": FRIST_LABEL, "referenz": REFERENZ_LABEL}.get(f, {})
    log_change("Datenkategorie", c.id, c.name, "geändert", {"name": "Bezeichnung", "frist": "Löschfrist",
               "referenz": "Referenz"}[f], disp.get(old, old), disp.get(v, v))
    db.session.flush()
    changed = 0
    if f in ("frist", "referenz"):
        for d in Document.query.filter_by(datenkategorie_id=c.id, removed_at=None, status="offen"):
            if recalc_document(d):
                changed += 1
    db.session.commit()
    return jsonify(ok=True, old=old, recalculated=changed)


@bp.delete("/category/<int:cid>")
def category_delete(cid):
    require_admin()
    c = db.session.get(DataCategory, cid)
    if c is None:
        abort(404)
    if Activity.query.filter_by(datenkategorie_id=c.id).count() or Document.query.filter_by(datenkategorie_id=c.id).count():
        raise ApiError("Die Kategorie ist mit VTs, Instanzen oder Dokumenten verknüpft.")
    log_change("Datenkategorie", c.id, c.name, "gelöscht")
    db.session.delete(c)
    db.session.commit()
    return jsonify(ok=True)


@bp.post("/share")
def share_add():
    require_admin()
    s = ShareMapping(display_prefix="X:\\", container_path="/shares/x")
    db.session.add(s)
    db.session.commit()
    return jsonify(ok=True, id=s.id)


@bp.post("/share/<int:sid>")
def share_field(sid):
    require_admin()
    s = db.session.get(ShareMapping, sid)
    if s is None:
        abort(404)
    f, v = payload().get("field"), (payload().get("value") or "").strip()
    if f not in ("display_prefix", "container_path") or not v:
        raise ApiError("Ungültiger Wert.")
    if f == "container_path" and not v.startswith("/shares"):
        raise ApiError("Der Pfad im Container muss unter /shares liegen.")
    old = getattr(s, f)
    setattr(s, f, v)
    log_change("Freigabe", s.id, s.display_prefix, "geändert", f, old, v)
    db.session.commit()
    exists = os.path.isdir(s.container_path)
    return jsonify(ok=True, old=old, exists=exists)


@bp.delete("/share/<int:sid>")
def share_delete(sid):
    require_admin()
    s = db.session.get(ShareMapping, sid)
    if s:
        db.session.delete(s)
        db.session.commit()
    return jsonify(ok=True)
