# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Berichte: Gesamtverzeichnis (PDF), Einzelbericht (PDF), Löschliste (CSV), TOM (PDF/CSV)."""
import csv
import io
import os
from datetime import date, datetime

from flask import Blueprint, render_template, g, abort, Response, current_app, request, url_for

from .models import db, Activity, Document, Lookup, Confirmation
from .core import (can_read, can_read_contents, visible_activity_ids, setting_bool, get_setting, fmt,
                   eff, eff_lookups, eff_partners, eff_betroffene, eff_list_text, eff_datenkategorie,
                   eff_projektende, eff_art9_grund, responsible_users)

bp = Blueprint("reports", __name__, url_prefix="/berichte")


def logo_path():
    name = get_setting("logo_file")
    if name:
        p = os.path.join(current_app.config["DATA_DIR"], "uploads", name)
        if os.path.exists(p):
            return p
    return os.path.join(current_app.root_path, "static", "logo-default.svg")


def logo_uri():
    return "file://" + logo_path()


def may_see_full_directory(user):
    return user.role in ("admin", "verwaltung") or setting_bool("role_projekt_read_others")


def view_model(a):
    """Aufbereitete Werte einer VT/Instanz für Berichte."""
    kat = eff_datenkategorie(a)
    contacts, contact_lines = [], []
    for u in responsible_users(a):
        parts = [u.display_name]
        if u.phone:
            parts.append(u.phone)
        mail = "" if u.is_emergency else u.email(get_setting("mail_domain"))
        if mail:
            parts.append(mail)
        contact_lines.append(parts)
        contacts.append(", ".join(parts))
    betroffene = [b.label for b in eff_betroffene(a)[0]]
    daten = eff_list_text(a, "betroffene_daten")[0]
    if eff(a, "art9"):
        grund = eff_art9_grund(a)
        daten.append("besondere Kategorien nach Art. 9 DSGVO" + (f" (Ausnahmegrund: {grund.name})" if grund else ""))
    partners = [f"{p.category.name}: {p.name}" if p.category else p.name for p in eff_partners(a)[0]]
    return dict(
        a=a, number=a.number, title=a.title, description=a.description, contacts=contacts,
        contact_lines=contact_lines, created=fmt(a.created_at.date()), created_short=a.created_at.strftime("%d.%m.%y"), updated=fmt(a.updated_at), projektende=fmt(eff_projektende(a)),
        zwecke=[l.name for l in eff_lookups(a, "zweck")[0]],
        rechtsgrundlagen=[l.name for l in eff_lookups(a, "rechtsgrundlage")[0]],
        betroffene=betroffene, daten=daten, partners=partners,
        drittland=eff_list_text(a, "drittland")[0],
        loeschfrist=f"{kat.name}: {kat.label}" if kat else "",
        toms=[l.name for l in eff_lookups(a, "tom")[0]],
        verfahren=eff(a, "verfahren") or "",
    )


def render_html(template, **ctx):
    from flask import url_for
    from urllib.parse import urlencode
    # Gleicher Bericht als PDF (gleiche Auswahl, im Browser anzeigen) für den PDF-Button
    args = dict(request.args.items(multi=False))
    args["anzeigen"] = "1"
    pdf_url = request.path.rsplit(".", 1)[0] + ".pdf?" + urlencode(args)
    return render_template(template, logo=url_for("auth.logo"), org=org(), generated=datetime.now(), html_mode=True,
                           pdf_url=pdf_url, **ctx)


def render_pdf(template, filename, **ctx):
    from weasyprint import HTML
    html = render_template(template, logo=logo_uri(), org=org(), generated=datetime.now(), **ctx)
    pdf = HTML(string=html, base_url=current_app.root_path).write_pdf()
    disp = "inline" if request.args.get("anzeigen") else "attachment"
    return Response(pdf, mimetype="application/pdf",
                    headers={"Content-Disposition": f'{disp}; filename="{filename}"'})


def org():
    keys = ["org_name", "org_street", "org_city", "org_phone", "org_email", "org_web", "org_register", "org_dsb"]
    return {k[4:]: get_setting(k) for k in keys}


@bp.route("/")
def index():
    u = g.user
    vts = Activity.query.filter(Activity.parent_id.is_(None), Activity.deleted_at.is_(None)).order_by(Activity.seq).all()
    return render_template("reports.html", vts=vts, full=may_see_full_directory(u))


def directory_rows():
    rows = []
    for vt in Activity.query.filter(Activity.parent_id.is_(None), Activity.deleted_at.is_(None)).order_by(Activity.seq):
        rows.append(view_model(vt))
        for i in vt.live_instances:
            rows.append(view_model(i))
    return rows


@bp.route("/verzeichnis.html")
def directory_html():
    if not may_see_full_directory(g.user):
        abort(403)
    return render_html("reports/directory.html", rows=directory_rows())


@bp.route("/verzeichnis.csv")
def directory_csv():
    if not may_see_full_directory(g.user):
        abort(403)
    header = ["Nummer", "Art", "Bezeichnung", "Beschreibung", "Gehört zu VT", "Verantwortliche", "Datum der Einführung",
              "Zuletzt geändert", "Projektende", "Zwecke", "Rechtsgrundlagen", "Betroffene Personen",
              "Personenbezogene Daten", "Empfänger:innen", "Drittlandtransfer", "Verfahren", "Löschfrist", "TOM"]
    rows = []
    for r in directory_rows():
        a = r["a"]
        rows.append([r["number"], a.kind_label, r["title"], r["description"] or "",
                     f"{a.parent.number} {a.parent.title}" if a.parent_id else "",
                     "; ".join(r["contacts"]), r["created"], r["updated"], r["projektende"],
                     "; ".join(r["zwecke"]), "; ".join(r["rechtsgrundlagen"]), "; ".join(r["betroffene"]),
                     "; ".join(r["daten"]), "; ".join(r["partners"]), "; ".join(r["drittland"]), r["verfahren"],
                     r["loeschfrist"], "; ".join(r["toms"])])
    return csv_response(header, rows, f"verzeichnis-{date.today():%Y-%m-%d}.csv")


@bp.route("/verzeichnis.pdf")
def directory_pdf():
    u = g.user
    if not may_see_full_directory(u):
        abort(403)
    rows = directory_rows()
    return render_pdf("reports/directory.html", f"Verzeichnis-der-Verarbeitungstaetigkeiten-{date.today():%Y-%m-%d}.pdf",
                      rows=rows)


@bp.route("/vt/<int:aid>.pdf")
def single_pdf(aid):
    u = g.user
    a = db.session.get(Activity, aid)
    if a is None or a.deleted_at or not can_read(u, a):
        abort(404)
    blocks = []
    acts = [a] + ([i for i in a.live_instances if can_read(u, i)] if not a.parent_id else [])
    for x in acts:
        vm = view_model(x)
        vm["docs"] = (Document.query.filter_by(activity_id=x.id, removed_at=None).order_by(Document.seq).all()
                      if can_read_contents(u, x) else None)
        blocks.append(vm)
    return render_pdf("reports/single.html", f"VT-{a.number}-{date.today():%Y-%m-%d}.pdf", blocks=blocks, main=a)


def _docs_for_export(u, include_closed):
    q = (Document.query.join(Activity, Document.activity_id == Activity.id)
         .filter(Document.removed_at.is_(None), Activity.deleted_at.is_(None)))
    if not include_closed:
        q = q.filter(Document.status == "offen")
    docs = [d for d in q.all() if not (d.activity.parent_id and d.activity.parent.deleted_at)]
    vis = visible_activity_ids(u)
    if vis is not None:
        docs = [d for d in docs if d.activity_id in vis]
    docs.sort(key=lambda d: (d.status != "offen", d.loeschdatum is None, d.loeschdatum or date.max, d.number))
    return docs


DOC_HEADER = ["Löschdatum", "Status", "Dokumentnummer", "Bezeichnung", "Art", "Pfad/Link/Standort", "Datenkategorie",
              "Löschfrist", "Erstellungsdatum", "Ablauf", "Jährliche Prüfung", "Hinweis", "VT-Nummer", "VT-Bezeichnung",
              "Instanznummer", "Instanzbezeichnung", "Projektende", "Verantwortliche", "Bestätigt am", "Bestätigt von"]


def doc_row(d):
    vt, inst = d.vt, d.instance
    kat = d.datenkategorie
    return [
        fmt(d.loeschdatum), "offen" if d.status == "offen" else "gelöscht", d.number, d.title,
        d.art.name if d.art else "", d.location, kat.name if kat else "", kat.label if kat else "",
        fmt(d.erstellungsdatum), fmt(d.ablauf), "ja" if d.wiederkehrend else "nein", d.loeschhinweis,
        vt.number, vt.title, inst.number if inst else "", inst.title if inst else "",
        fmt(eff_projektende(d.activity)),
        "; ".join(x.display_name for x in responsible_users(d.activity)),
        fmt(d.confirmed_at), d.confirmed_by.display_name if d.confirmed_by else "",
    ]


@bp.route("/dokumente.csv")
def documents_csv():
    include_closed = request.args.get("alle") == "1"
    docs = _docs_for_export(g.user, include_closed)
    name = "dokumente-alle" if include_closed else "loeschliste"
    return csv_response(DOC_HEADER, [doc_row(d) for d in docs], f"{name}-{date.today():%Y-%m-%d}.csv")


def _documents_context():
    include_closed = request.args.get("alle") == "1"
    docs = _docs_for_export(g.user, include_closed)
    resp = {d.id: ", ".join(x.display_name for x in responsible_users(d.activity)) for d in docs}
    return dict(docs=docs, resp=resp, include_closed=include_closed)


@bp.route("/dokumente.pdf")
def documents_pdf():
    return render_pdf("reports/documents.html", f"dokumente-{date.today():%Y-%m-%d}.pdf", **_documents_context())


@bp.route("/dokumente.html")
def documents_html():
    return render_html("reports/documents.html", **_documents_context())


def _toms():
    return sorted(Lookup.query.filter_by(kind="tom").all(), key=lambda l: l.name.lower())


def _tom_context():
    toms = _toms()
    # Die Link-Spalte erscheint nur, wenn mindestens eine Maßnahme einen Link hat
    return dict(toms=toms, has_link=any((t.link or "").strip() for t in toms))


@bp.route("/tom.pdf")
def tom_pdf():
    return render_pdf("reports/tom.html", f"TOM-{date.today():%Y-%m-%d}.pdf", **_tom_context())


@bp.route("/tom.html")
def tom_html():
    return render_html("reports/tom.html", **_tom_context())


@bp.route("/tom.csv")
def tom_csv():
    ctx = _tom_context()
    if ctx["has_link"]:
        rows = [[t.name, t.description or "", t.link or ""] for t in ctx["toms"]]
        header = ["Bezeichnung", "Beschreibung", "Link"]
    else:
        rows = [[t.name, t.description or ""] for t in ctx["toms"]]
        header = ["Bezeichnung", "Beschreibung"]
    return csv_response(header, rows, f"tom-{date.today():%Y-%m-%d}.csv")


def csv_response(header, rows, filename):
    """CSV mit Trennzeichen und Kodierung aus den Einstellungen."""
    delim = get_setting("csv_delimiter") or ";"
    delim = "\t" if delim == "tab" else delim
    enc = get_setting("csv_encoding") or "utf-8-sig"
    out = io.StringIO()
    w = csv.writer(out, delimiter=delim, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else str(v) for v in r])
    data = out.getvalue().encode(enc, errors="replace")
    charset = {"utf-8-sig": "utf-8", "cp1252": "windows-1252"}.get(enc, enc)
    return Response(data, mimetype=f"text/csv; charset={charset}",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
