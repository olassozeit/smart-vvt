# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Benutzerdefinierte Dokumenteigenschaften in Office-Dateien setzen.

Unterstützt LibreOffice (.odt, .ods: meta.xml) und Microsoft Office (.docx, .xlsx: docProps/custom.xml).
Gesetzt werden die Felder „Löschdatum“ (Datum), „VVT-Anwendung“ (immer SMARTVVT) und „VVT-Doc-Nr“.
Ohne Löschdatum wird ein vorhandenes Feld „Löschdatum“ entfernt. Alles andere in der Datei bleibt unverändert.
"""
import io
import os
import zipfile
from datetime import date

from lxml import etree

SUPPORTED = {".odt", ".ods", ".docx", ".xlsx"}
APP_NAME = "SMARTVVT"
F_DATE, F_APP, F_NR = "Löschdatum", "VVT-Anwendung", "VVT-Doc-Nr"

NS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
NS_META = "urn:oasis:names:tc:opendocument:xmlns:meta:1.0"
NS_CP = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
NS_VT = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
FMTID = "{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"
REL_CUSTOM = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/custom-properties"
CT_CUSTOM = "application/vnd.openxmlformats-officedocument.custom-properties+xml"

_PARSER = etree.XMLParser(resolve_entities=False, no_network=True, remove_blank_text=False)


class MetaError(Exception):
    """Datei kann nicht bearbeitet werden (verschlüsselt, signiert, beschädigt …)."""


def is_supported(path):
    return os.path.splitext(path or "")[1].lower() in SUPPORTED


def desired_fields(loeschdatum, number):
    return {F_DATE: loeschdatum, F_APP: APP_NAME, F_NR: number}


def _xml(data):
    try:
        return etree.fromstring(data, _PARSER)
    except etree.XMLSyntaxError as e:
        raise MetaError(f"Die Datei ist beschädigt ({e}).")


def _dump(root):
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


# ------------------------------------------------------------------ LibreOffice (ODF)

def _odf_update(zf, fields):
    names = zf.namelist()
    if "meta.xml" not in names:
        raise MetaError("Die Datei enthält keine Metadaten (meta.xml).")
    manifest = zf.read("META-INF/manifest.xml") if "META-INF/manifest.xml" in names else b""
    if b"encryption-data" in manifest:
        raise MetaError("Die Datei ist mit einem Passwort geschützt.")
    if any(n.startswith("META-INF/") and "signature" in n.lower() for n in names):
        raise MetaError("Die Datei ist digital signiert – eine Änderung würde die Signatur ungültig machen.")
    root = _xml(zf.read("meta.xml"))
    meta = root.find(f"{{{NS_OFFICE}}}meta")
    if meta is None:
        meta = etree.SubElement(root, f"{{{NS_OFFICE}}}meta")
    q_ud, q_name, q_type = f"{{{NS_META}}}user-defined", f"{{{NS_META}}}name", f"{{{NS_META}}}value-type"
    changed = False
    for name, value in fields.items():
        existing = [e for e in meta.findall(q_ud) if e.get(q_name) == name]
        if value is None:
            for e in existing:
                meta.remove(e)
                changed = True
            continue
        text = value.isoformat() if isinstance(value, date) else str(value)
        vtype = "date" if isinstance(value, date) else None
        if existing:
            el = existing[0]
            for extra in existing[1:]:
                meta.remove(extra)
                changed = True
        else:
            el = etree.SubElement(meta, q_ud)
            el.set(q_name, name)
            changed = True
        if (el.text or "") != text:
            el.text = text
            changed = True
        if el.get(q_type) != vtype:
            if vtype:
                el.set(q_type, vtype)
            else:
                el.attrib.pop(q_type, None)
            changed = True
    return ({"meta.xml": _dump(root)} if changed else {}), {}


# ------------------------------------------------------------------ Microsoft Office (OOXML)

def _ooxml_update(zf, fields):
    names = zf.namelist()
    if "[Content_Types].xml" not in names:
        if "EncryptionInfo" in names or not names:
            raise MetaError("Die Datei ist mit einem Passwort geschützt.")
        raise MetaError("Die Datei ist keine gültige Word- oder Excel-Datei.")
    if any(n.startswith("_xmlsignatures/") for n in names):
        raise MetaError("Die Datei ist digital signiert – eine Änderung würde die Signatur ungültig machen.")
    replace, add = {}, {}
    part = "docProps/custom.xml"
    if part in names:
        root = _xml(zf.read(part))
    else:
        root = etree.Element(f"{{{NS_CP}}}Properties", nsmap={None: NS_CP, "vt": NS_VT})
    props = root.findall(f"{{{NS_CP}}}property")
    changed = part not in names
    for name, value in fields.items():
        existing = [p for p in props if p.get("name") == name]
        if value is None:
            for p in existing:
                root.remove(p)
                changed = True
            continue
        if isinstance(value, date):
            tag, text = f"{{{NS_VT}}}filetime", f"{value.isoformat()}T00:00:00Z"
        else:
            tag, text = f"{{{NS_VT}}}lpwstr", str(value)
        if existing:
            p = existing[0]
            for extra in existing[1:]:
                root.remove(extra)
                changed = True
        else:
            pids = [int(x.get("pid")) for x in root.findall(f"{{{NS_CP}}}property") if (x.get("pid") or "").isdigit()]
            p = etree.SubElement(root, f"{{{NS_CP}}}property", fmtid=FMTID, pid=str(max(pids + [1]) + 1), name=name)
            changed = True
        children = list(p)
        if len(children) != 1 or children[0].tag != tag or (children[0].text or "") != text:
            for c in children:
                p.remove(c)
            v = etree.SubElement(p, tag)
            v.text = text
            changed = True
    if not changed:
        return {}, {}
    if part in names:
        replace[part] = _dump(root)
        return replace, add
    # Teil neu anlegen: Content-Type und Beziehung ergänzen
    add[part] = _dump(root)
    ct = _xml(zf.read("[Content_Types].xml"))
    if not any(o.get("PartName") == "/docProps/custom.xml" for o in ct.findall(f"{{{NS_CT}}}Override")):
        etree.SubElement(ct, f"{{{NS_CT}}}Override", PartName="/docProps/custom.xml", ContentType=CT_CUSTOM)
    replace["[Content_Types].xml"] = _dump(ct)
    rels = _xml(zf.read("_rels/.rels"))
    if not any(r.get("Type") == REL_CUSTOM for r in rels.findall(f"{{{NS_REL}}}Relationship")):
        ids = {r.get("Id") for r in rels.findall(f"{{{NS_REL}}}Relationship")}
        n = 1
        while f"rId{n}" in ids:
            n += 1
        etree.SubElement(rels, f"{{{NS_REL}}}Relationship", Id=f"rId{n}", Type=REL_CUSTOM, Target="docProps/custom.xml")
    replace["_rels/.rels"] = _dump(rels)
    return replace, add


# ------------------------------------------------------------------ gemeinsam

def update_bytes(data, ext, fields):
    """Liefert (neue Bytes, geändert?)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        if ext in (".docx", ".xlsx") and data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
            raise MetaError("Die Datei ist mit einem Passwort geschützt.")
        raise MetaError("Die Datei ist beschädigt oder kein Office-Dokument.")
    with zf:
        if ext in (".odt", ".ods"):
            replace, add = _odf_update(zf, fields)
        else:
            replace, add = _ooxml_update(zf, fields)
        if not replace and not add:
            return data, False
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as zout:
            for info in zf.infolist():
                content = replace.get(info.filename)
                if content is None:
                    content = zf.read(info.filename)
                ni = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                ni.compress_type = info.compress_type  # „mimetype“ bleibt unkomprimiert an erster Stelle
                ni.external_attr = info.external_attr
                ni.create_system = info.create_system
                zout.writestr(ni, content)
            for name, content in add.items():
                zout.writestr(zipfile.ZipInfo(name, date_time=zf.infolist()[0].date_time), content,
                              compress_type=zipfile.ZIP_DEFLATED)
    new = out.getvalue()
    _verify(new, ext, fields)
    return new, True


def read_fields(data, ext):
    """Aktuelle Werte der drei Felder (für Tests und Vergleich)."""
    zf = zipfile.ZipFile(io.BytesIO(data))
    out = {}
    if ext in (".odt", ".ods"):
        root = _xml(zf.read("meta.xml"))
        for e in root.iter(f"{{{NS_META}}}user-defined"):
            out[e.get(f"{{{NS_META}}}name")] = e.text
    elif "docProps/custom.xml" in zf.namelist():
        root = _xml(zf.read("docProps/custom.xml"))
        for p in root.findall(f"{{{NS_CP}}}property"):
            out[p.get("name")] = p[0].text if len(p) else None
    return out


def _verify(data, ext, fields):
    zf = zipfile.ZipFile(io.BytesIO(data))
    if zf.testzip() is not None:
        raise MetaError("Prüfung der geänderten Datei fehlgeschlagen.")
    got = read_fields(data, ext)
    for name, value in fields.items():
        if value is None:
            if name in got:
                raise MetaError("Prüfung der geänderten Datei fehlgeschlagen.")
        elif not (got.get(name) or "").startswith(value.isoformat() if isinstance(value, date) else str(value)):
            raise MetaError("Prüfung der geänderten Datei fehlgeschlagen.")


def lock_file(path):
    """Ist die Datei gerade in LibreOffice oder Microsoft Office geöffnet?"""
    d, name = os.path.split(path)
    candidates = [f".~lock.{name}#", f"~${name}"]
    if len(name) > 2:
        candidates.append(f"~${name[2:]}")
    for c in candidates:
        if os.path.exists(os.path.join(d, c)):
            return c
    return None


class ReadOnly(Exception):
    """SMART-VVT darf die Datei nicht schreiben."""


def write_file(path, new_bytes):
    """Sicher ersetzen: temporäre Datei schreiben und umbenennen; geht das nicht, Inhalt direkt ersetzen.

    Löst ReadOnly aus, wenn weder das eine noch das andere erlaubt ist.
    """
    d, name = os.path.split(path)
    tmp = os.path.join(d, f".~smartvvt-{os.getpid()}-{name}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(new_bytes)
        os.replace(tmp, path)
        return
    except OSError:
        pass  # keine Rechte zum Anlegen/Umbenennen im Ordner – direkt schreiben versuchen
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    with open(path, "rb") as fh:
        original = fh.read()
    try:
        fh = open(path, "r+b")
    except OSError as e:
        raise ReadOnly() from e
    try:
        with fh:
            fh.write(new_bytes)
            fh.truncate()
    except OSError:
        with open(path, "wb") as fh2:  # ursprünglichen Inhalt wiederherstellen
            fh2.write(original)
        raise
