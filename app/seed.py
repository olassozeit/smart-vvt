# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Erstbefüllung der Datenbank (läuft nur, wenn die Tabellen leer sind)."""
from .models import db, User, Lookup, DataCategory

CATEGORIES = [
    ("Arbeitszeiterfassung", "2j", "erstellung_je"),
    ("Beendigung Betrieblicher Altersvorsorge", "30j", "erstellung_je"),
    ("Bewerberdaten", "6m", "projektende"),
    ("Buchungsbeleg", "8j", "erstellung_je"),
    ("DSGVO-Anfrage", "4j", "erstellung"),
    ("Gehaltsabrechnung", "8j", "erstellung_je"),
    ("Jahresabschluss", "10j", "erstellung_je"),
    ("Korrespondenz", "6j", "erstellung_je"),
    ("Kundendaten", "8j", "erstellung_je"),
    ("Newsletterabmeldung", "sofort", "erstellung"),
    ("Personalaktenschluss", "3j", "erstellung_je"),
    ("Teilnehmendendaten", "1j", "projektende_je"),
    ("Verträge", "6j", "erstellung_je"),
]

LOOKUPS = {
    "zweck": ["Außendarstellung", "Gehaltsabrechnung", "Geschäftsbetrieb", "Projektbearbeitung",
              "Rechtsschutz", "Vereinsverwaltung"],
    "rechtsgrundlage": [
        "Art. 6 Abs. 1 lit. a – Einwilligung",
        "Art. 6 Abs. 1 lit. b – Vertrag / Mitgliedschaft",
        "Art. 6 Abs. 1 lit. c – rechtliche Verpflichtung",
        "Art. 6 Abs. 1 lit. d – lebenswichtige Interessen",
        "Art. 6 Abs. 1 lit. e – öffentliche Aufgabe",
        "Art. 6 Abs. 1 lit. f – berechtigtes Interesse",
    ],
    "betroffene_kat": ["Beschäftigte", "Interessent:innen", "Kund:innen", "Lieferant:innen", "Mitglieder",
                       "Projektpartner:innen", "Veranstaltungsteilnehmer:innen"],
    "partner_kat": ["Auftraggeber", "Externer Dienstleister", "Projektpartner"],
    "art9": ["Ausdrückliche Einwilligung", "Erforderliche Verarbeitung für die Sozialsysteme",
             "Person hat Daten selbst veröffentlicht"],
}
TOMS = [
    ('Aktenvernichtung',
     'Papierdokumente mit Personendaten werden mit einem Kreuzschnitt-Aktenvernichter der Sicherheitsstufe P-4 nach ISO/IEC 21964 vernichtet oder einem zertifizierten Entsorgungsbetrieb zugeführt.'),
    ('Auftragsverarbeitungsvertrag',
     'Ein Vertrag mit dem Dienstleister (Auftragsverarbeiter) regelt, wie Personendaten im Auftrag und nach unserer Weisung verarbeitet werden.'),
    ('Elektronische Zugangskontrolle',
     'Zentral verwaltete Benutzerkonten beschränken den Zugang zum System generell.'),
    ('Elektronische Zugriffskontrolle',
     'Zentral verwaltete Benutzerrechte beschränken den Zugriff auf berechtigte Benutzer:innen.'),
    ('Kooperationsvertrag mit AV-Vertrag',
     'In einer Kooperationsvereinbarung sind der Austausch von Personendaten, deren Verarbeitung und Löschung explizit geregelt (in der Regel über einen gesonderten AV-Vertrag).'),
    ('PGP-verschlüsselter E-Mail-Austausch',
     'E-Mails mit Personendaten werden PGP-verschlüsselt ausgetauscht.'),
    ('Regelmäßige Mitarbeitendenschulung',
     'Mitarbeitende, die Personendaten verarbeiten, werden in IT-Sicherheit und Datenschutz regelmäßig geschult.'),
    ('Revisionssichere Speicherung in DMS',
     'Personendaten werden in einem Dokumentenmanagement-System revisionssicher gespeichert.'),
    ('S/MIME-verschlüsselter E-Mail-Austausch',
     'E-Mails mit Personendaten werden S/MIME-verschlüsselt ausgetauscht.'),
    ('Speicherung in besonders geschützten Ordnern',
     'Die Daten sind in besonderem Maß auf den Zugriff durch berechtigte Mitarbeitende beschränkt.'),
    ('Speicherung in DB mit Änderungskontrolle',
     'Personendaten werden in einer Datenbankanwendung gespeichert, die Änderungen in einer Historie nachvollziehbar festhält.'),
    ('Teilautomatisierte Löschregelung',
     'Im Verzeichnis der Verarbeitungstätigkeiten sind Daten/Dokumente explizit erfasst und mit Löschfristen versehen. Das VVT-System fordert nach Fristende zur Löschung auf und kann ausstehende Löschungen eskalieren.'),
    ('Verpflichtung auf das Datengeheimnis',
     'Die Mitarbeitenden sind über den Arbeitsvertrag hinaus mit einer zusätzlichen Vereinbarung auf das Datengeheimnis verpflichtet.'),
    ('Verschlossener Aktenschrank',
     'Papierordner oder physische Datenträger werden in einem verschlossenen Aktenschrank verwahrt, zu dem nur Berechtigte Zutritt haben.'),
    ('Verschlüsselte Datensicherung',
     'Datensicherungen mit Personendaten werden verschlüsselt abgelegt.'),
    ('Verschlüsselter Datenaustausch über NextCloud',
     'Personendaten werden über eine eigene NextCloud-Instanz HTTPS-verschlüsselt ausgetauscht.'),
    ('Vollautomatische Löschregelung',
     'Ein zeitgesteuertes Löschsystem löscht automatisch Personendaten, die ihre Haltedauer überschritten haben. In der Regel handelt es sich dabei um ein serverseitig ausgeführtes Skript.'),
    ('Vom Internet getrennte, lokale Webanwendung',
     'Personendaten werden in einer lokalen Webanwendung verarbeitet, die vom Internet durch NAT-Router und Firewall getrennt ist.'),
]
DOC_ARTS = [("Datei", True), ("Web-Anwendung", False), ("Lokale Datenbank-Anwendung", False), ("Papier", False)]


def seed():
    if User.query.count() == 0:
        u = User(username="notfalladmin", first_name="Notfall", last_name="Administration", role="admin",
                 auth_source="local", is_emergency=True, must_change_pw=True, change_mail="nie")
        u.set_password("notfalladmin")
        db.session.add(u)
    if DataCategory.query.count() == 0:
        for name, frist, ref in CATEGORIES:
            db.session.add(DataCategory(name=name, frist=frist, referenz=ref))
    if Lookup.query.count() == 0:
        for kind, names in LOOKUPS.items():
            for i, n in enumerate(names):
                db.session.add(Lookup(kind=kind, name=n, sort=i))
        for i, (n, desc) in enumerate(TOMS):
            db.session.add(Lookup(kind="tom", name=n, description=desc, sort=i))
        for i, (n, flag) in enumerate(DOC_ARTS):
            db.session.add(Lookup(kind="doc_art", name=n, flag=flag, sort=i))
    db.session.commit()
