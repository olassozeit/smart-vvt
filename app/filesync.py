# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Löschdatum und Dokumentnummer in verknüpfte Office-Dateien eintragen (Einstellung „Datei-Metadaten“)."""
import os


from . import officemeta as om
from .core import setting_bool, log_change, fmt

MSG_OK = "Löschdatum und Dokumentnummer wurden in der Datei eingetragen."
MSG_LOCKED = ("Die Datei ist gerade geöffnet. SMART-VVT trägt Löschdatum und Dokumentnummer ein, "
              "sobald sie geschlossen ist.")
MSG_READONLY = ("SMART-VVT darf diese Datei nicht ändern. Speichere die Datei mit Löschdatum und "
                "Dokumentnummer selbst an ihrem Ort:")
MSG_NOTFOUND = "Die Datei wurde nicht gefunden – Löschdatum und Dokumentnummer konnten nicht eingetragen werden."


def enabled():
    return setting_bool("office_meta_enabled")


def target_path(doc):
    from .api import map_location_to_container
    if not doc.location or not om.is_supported(doc.location):
        return None
    return map_location_to_container(doc.location)


def mark_dirty(doc):
    if doc.location and om.is_supported(doc.location) and doc.status == "offen" and not doc.removed_at:
        doc.meta_dirty = True


def sync_document(doc):
    """Schreibt die Felder in die Datei. Liefert None (nichts zu tun) oder ein Ergebnis für die Oberfläche."""
    if not enabled() or doc.status != "offen" or doc.removed_at:
        doc.meta_dirty = False
        return None
    path = target_path(doc)
    if path is None:
        doc.meta_dirty = False
        return None
    if not os.path.isfile(path):
        doc.meta_dirty = False
        doc.meta_status = "notfound"
        return {"status": "notfound", "message": MSG_NOTFOUND}
    if om.lock_file(path):
        doc.meta_status = "locked"  # bleibt vorgemerkt, der Hintergrunddienst versucht es erneut
        return {"status": "locked", "message": MSG_LOCKED}
    fields = om.desired_fields(doc.loeschdatum, doc.number)
    try:
        with open(path, "rb") as fh:
            data = fh.read()
        new, changed = om.update_bytes(data, os.path.splitext(path)[1].lower(), fields)
    except om.MetaError as e:
        doc.meta_dirty = False
        doc.meta_status = "invalid"
        return {"status": "invalid", "message": f"Löschdatum nicht eingetragen: {e}"}
    except OSError as e:
        doc.meta_dirty = False
        doc.meta_status = "error"
        return {"status": "error", "message": f"Die Datei konnte nicht gelesen werden: {e}"}
    if not changed:
        doc.meta_dirty = False
        doc.meta_status = "ok"
        return None
    try:
        om.write_file(path, new)
    except om.ReadOnly:
        doc.meta_dirty = False
        doc.meta_status = "readonly"
        return readonly_result(doc)
    except OSError as e:
        doc.meta_dirty = False
        doc.meta_status = "error"
        return {"status": "error", "message": f"Die Datei konnte nicht geschrieben werden: {e}"}
    doc.meta_dirty = False
    doc.meta_status = "ok"
    log_change("Dokument", doc.id, f"{doc.number} {doc.title}", "geändert", "Datei-Metadaten", "",
               f"Löschdatum {fmt(doc.loeschdatum) or '(keins)'}, Dokumentnummer in Datei eingetragen",
               activity_id=doc.activity_id)
    return {"status": "ok", "message": MSG_OK}


def readonly_result(doc):
    return {"status": "readonly", "message": MSG_READONLY,
            "download": f"/api/document/{doc.id}/datei",
            "filename": os.path.basename(doc.location.replace("\\", "/")), "path": doc.location}


def modified_bytes(doc):
    """Für den Download: Datei mit eingetragenen Feldern, ohne sie auf dem Laufwerk zu ändern."""
    path = target_path(doc)
    if path is None or not os.path.isfile(path):
        raise om.MetaError("Die Datei wurde nicht gefunden.")
    with open(path, "rb") as fh:
        data = fh.read()
    new, _changed = om.update_bytes(data, os.path.splitext(path)[1].lower(),
                                    om.desired_fields(doc.loeschdatum, doc.number))
    return new, os.path.basename(path)


def process_pending(limit=25):
    """Hintergrunddienst: vorgemerkte Dateien abarbeiten (z. B. nach Änderung des Projektendes)."""
    from .models import Document, db
    if not enabled():
        return 0
    n = 0
    for doc in Document.query.filter(Document.meta_dirty.is_(True)).limit(limit).all():
        sync_document(doc)
        db.session.commit()
        n += 1
    return n
