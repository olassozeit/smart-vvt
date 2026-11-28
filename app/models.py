# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Datenmodell von SMART-VVT.

Verarbeitungstätigkeiten (VT) und Instanzen liegen in derselben Tabelle
``activity``: Eine VT hat kein ``parent_id``, eine Instanz verweist auf ihre VT.
Dokumente/Daten hängen an einer VT oder an einer Instanz.
"""
from datetime import datetime, date

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    cur.execute("PRAGMA busy_timeout=10000")
    cur.close()


def now():
    return datetime.now().replace(microsecond=0)


ROLES = {
    "admin": "Administration",
    "verwaltung": "Verwaltung",
    "projekt": "Bearbeitung",
}

FRISTEN = [  # (Code, Anzeige, Monate) – None = unbegrenzt
    ("sofort", "unverzüglich", 0),
    ("1m", "1 Monat", 1),
    ("3m", "3 Monate", 3),
    ("6m", "6 Monate", 6),
    ("1j", "1 Jahr", 12),
    ("2j", "2 Jahre", 24),
    ("3j", "3 Jahre", 36),
    ("4j", "4 Jahre", 48),
    ("5j", "5 Jahre", 60),
    ("6j", "6 Jahre", 72),
    ("7j", "7 Jahre", 84),
    ("8j", "8 Jahre", 96),
    ("10j", "10 Jahre", 120),
    ("30j", "30 Jahre", 360),
    ("unbegrenzt", "unbegrenzt", None),
]
FRIST_LABEL = {c: l for c, l, _ in FRISTEN}
FRIST_MONATE = {c: m for c, _, m in FRISTEN}

REFERENZEN = [
    ("erstellung", "nach Erstellung"),
    ("erstellung_je", "nach dem auf die Erstellung folgenden Jahresende"),
    ("projektende", "nach Projektende"),
    ("projektende_je", "nach dem auf das Projektende folgenden Jahresende"),
    ("ablauf", "nach Ablauf"),
    ("ablauf_je", "nach dem auf den Ablauf folgenden Jahresende"),
]
REFERENZ_LABEL = dict(REFERENZEN)
ABLAUF_REFERENZEN = {"ablauf", "ablauf_je"}

CHANGE_MAIL = {
    "sofort": "nach Änderung",
    "taeglich": "täglich",
    "montags": "montags",
    "nie": "nie",
}
PROJEKT_REFERENZEN = {"projektende", "projektende_je"}

LOOKUP_KINDS = {
    "zweck": "Zwecke der Verarbeitung",
    "rechtsgrundlage": "Rechtsgrundlagen",
    "tom": "Technische und organisatorische Maßnahmen",
    "betroffene_kat": "Kategorien betroffener Personen",
    "partner_kat": "Kategorien von Empfänger:innen/Partner:innen",
    "art9": "Ausnahmegründe nach Art. 9",
    "doc_art": "Arten von Dokumenten/Daten",
}


class TimestampMixin:
    created_at = db.Column(db.DateTime, default=now, nullable=False)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now, nullable=False)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    updated_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))


class User(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    first_name = db.Column(db.String(80), default="")
    last_name = db.Column(db.String(80), default="")
    phone = db.Column(db.String(60), default="")
    email_override = db.Column(db.String(200), default="")
    role = db.Column(db.String(20), default="projekt", nullable=False)
    auth_source = db.Column(db.String(10), default="ldap", nullable=False)  # ldap | local
    password_hash = db.Column(db.String(300))
    must_change_pw = db.Column(db.Boolean, default=False)
    is_emergency = db.Column(db.Boolean, default=False)
    active = db.Column(db.Boolean, default=True)
    last_login = db.Column(db.DateTime)
    failed_logins = db.Column(db.Integer, default=0)
    change_mail = db.Column(db.String(10), default="sofort")  # Änderungsmails: sofort | taeglich | montags | nie
    locked_until = db.Column(db.DateTime)

    def set_password(self, pw):
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw):
        return bool(self.password_hash) and check_password_hash(self.password_hash, pw)

    @property
    def display_name(self):
        n = f"{self.first_name or ''} {self.last_name or ''}".strip()
        return n or self.username

    @property
    def role_label(self):
        return ROLES.get(self.role, self.role)

    def email(self, domain):
        if self.email_override:
            return self.email_override
        if domain:
            return f"{self.username}@{domain.lstrip('@')}"
        return ""

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def change_mail_mode(self):
        return self.change_mail if self.change_mail in CHANGE_MAIL else "sofort"


class Setting(db.Model):
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.Text, default="")


class Lookup(TimestampMixin, db.Model):
    """Gepflegte Auswahllisten (Zwecke, TOM, Kategorien …)."""
    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(30), index=True, nullable=False)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.String(1000), default="")
    link = db.Column(db.String(260), default="")
    flag = db.Column(db.Boolean, default=False)  # doc_art: Dateiauswahl anbieten
    sort = db.Column(db.Integer, default=0)


class DataCategory(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    frist = db.Column(db.String(20), nullable=False, default="1j")
    referenz = db.Column(db.String(20), nullable=False, default="erstellung")

    @property
    def needs_projektende(self):
        return self.referenz in PROJEKT_REFERENZEN

    @property
    def needs_ablauf(self):
        return self.referenz in ABLAUF_REFERENZEN

    @property
    def label(self):
        return f"{FRIST_LABEL.get(self.frist, self.frist)}, {REFERENZ_LABEL.get(self.referenz, self.referenz)}"


class Partner(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("lookup.id"))
    category = db.relationship("Lookup")


class ShareMapping(db.Model):
    """Freigaben für den Ordnerbrowser: Anzeigepfad (z. B. F:\\) ↔ Pfad im Container."""
    id = db.Column(db.Integer, primary_key=True)
    display_prefix = db.Column(db.String(200), nullable=False)
    container_path = db.Column(db.String(300), nullable=False)


activity_co = db.Table(
    "activity_co",
    db.Column("activity_id", db.Integer, db.ForeignKey("activity.id", ondelete="CASCADE"), primary_key=True),
    db.Column("user_id", db.Integer, db.ForeignKey("user.id"), primary_key=True),
)
activity_lookup = db.Table(
    "activity_lookup",
    db.Column("activity_id", db.Integer, db.ForeignKey("activity.id", ondelete="CASCADE"), primary_key=True),
    db.Column("lookup_id", db.Integer, db.ForeignKey("lookup.id"), primary_key=True),
)
activity_partner = db.Table(
    "activity_partner",
    db.Column("activity_id", db.Integer, db.ForeignKey("activity.id", ondelete="CASCADE"), primary_key=True),
    db.Column("partner_id", db.Integer, db.ForeignKey("partner.id"), primary_key=True),
)


class Activity(TimestampMixin, db.Model):
    """Verarbeitungstätigkeit (parent_id leer) oder Instanz (parent_id gesetzt)."""
    id = db.Column(db.Integer, primary_key=True)
    parent_id = db.Column(db.Integer, db.ForeignKey("activity.id"), index=True)
    seq = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(300), default="")
    description = db.Column(db.Text, default="")
    responsible_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    projektende = db.Column(db.Date)
    art9 = db.Column(db.Boolean, default=False)
    art9_grund_id = db.Column(db.Integer, db.ForeignKey("lookup.id"))
    verfahren = db.Column(db.Text, default="")
    betroffene_daten = db.Column(db.Text, default="")
    drittland = db.Column(db.Text, default="")
    datenkategorie_id = db.Column(db.Integer, db.ForeignKey("data_category.id"))
    deleted_at = db.Column(db.DateTime)
    deleted_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    # Mail-Zusammenfassung nach 10 Minuten Ruhe
    last_edit_at = db.Column(db.DateTime)
    notify_pending = db.Column(db.Boolean, default=False)
    last_notified_at = db.Column(db.DateTime)
    is_new_unnotified = db.Column(db.Boolean, default=True)

    parent = db.relationship("Activity", remote_side=[id], backref=db.backref("instances", lazy="dynamic"))
    responsible = db.relationship("User", foreign_keys=[responsible_id])
    created_by = db.relationship("User", foreign_keys="Activity.created_by_id")
    co_responsible = db.relationship("User", secondary=activity_co, lazy="selectin")
    lookups = db.relationship("Lookup", secondary=activity_lookup, lazy="selectin")
    partners = db.relationship("Partner", secondary=activity_partner, lazy="selectin")
    art9_grund = db.relationship("Lookup", foreign_keys=[art9_grund_id])
    datenkategorie = db.relationship("DataCategory")
    betroffene = db.relationship("Betroffene", cascade="all, delete-orphan", lazy="selectin",
                                 order_by="Betroffene.id")

    __table_args__ = (db.UniqueConstraint("parent_id", "seq", name="uq_activity_seq"),)

    @property
    def is_instance(self):
        return self.parent_id is not None

    @property
    def number(self):
        if self.parent_id:
            return f"{self.parent.seq:04d}{self.seq:03d}"
        return f"{self.seq:04d}"

    @property
    def kind_label(self):
        return "Instanz" if self.parent_id else "Verarbeitungstätigkeit"

    def lookups_of(self, kind):
        return sorted([l for l in self.lookups if l.kind == kind], key=lambda l: l.name.lower())

    @property
    def live_instances(self):
        return self.instances.filter(Activity.deleted_at.is_(None)).order_by(Activity.seq).all()

    @property
    def live_documents(self):
        return Document.query.filter_by(activity_id=self.id, removed_at=None).order_by(Document.seq).all()


class Betroffene(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    activity_id = db.Column(db.Integer, db.ForeignKey("activity.id", ondelete="CASCADE"), nullable=False)
    kategorie_id = db.Column(db.Integer, db.ForeignKey("lookup.id"))
    freitext = db.Column(db.String(300), default="")
    kategorie = db.relationship("Lookup")

    @property
    def label(self):
        parts = [self.kategorie.name if self.kategorie else "", self.freitext or ""]
        return " – ".join(p for p in parts if p)


class Document(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    activity_id = db.Column(db.Integer, db.ForeignKey("activity.id"), nullable=False, index=True)
    seq = db.Column(db.Integer, nullable=False)
    title = db.Column(db.String(300), default="")
    datenkategorie_id = db.Column(db.Integer, db.ForeignKey("data_category.id"))
    art_id = db.Column(db.Integer, db.ForeignKey("lookup.id"))
    location = db.Column(db.String(1000), default="")
    erstellungsdatum = db.Column(db.Date, default=date.today)
    ablauf = db.Column(db.Date)  # optional, z. B. Vertragsende; Bezug für Kategorien „nach Ablauf“
    wiederkehrend = db.Column(db.Boolean, default=False)
    loeschdatum = db.Column(db.Date, index=True)
    loeschhinweis = db.Column(db.String(200), default="")  # z. B. "Projektende fehlt"
    status = db.Column(db.String(12), default="offen")  # offen | geloescht
    confirmed_at = db.Column(db.DateTime)
    confirmed_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    due_notified_for = db.Column(db.Date)  # Löschdatum, für das die Fälligkeitsmail ging
    due_notified_at = db.Column(db.Date)  # Tag, an dem die Fälligkeitsmail ging
    escalated_at = db.Column(db.Date)
    removed_at = db.Column(db.DateTime)  # Eintrag entfernt (Fehleingabe)
    removed_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    meta_dirty = db.Column(db.Boolean, default=False)  # Löschdatum in Office-Datei eintragen
    meta_status = db.Column(db.String(20), default="")

    activity = db.relationship("Activity", backref=db.backref("documents", lazy="dynamic"))
    datenkategorie = db.relationship("DataCategory")
    art = db.relationship("Lookup")
    confirmed_by = db.relationship("User", foreign_keys=[confirmed_by_id])

    __table_args__ = (db.UniqueConstraint("activity_id", "seq", name="uq_document_seq"),)

    @property
    def number(self):
        a = self.activity
        if a.parent_id:
            return f"{a.parent.seq:04d}{a.seq:03d}{self.seq:03d}"
        return f"{a.seq:04d}000{self.seq:03d}"

    @property
    def vt(self):
        return self.activity.parent if self.activity.parent_id else self.activity

    @property
    def instance(self):
        return self.activity if self.activity.parent_id else None


class Confirmation(db.Model):
    """Protokoll jeder bestätigten Löschung (auch wiederkehrender Prüfungen)."""
    id = db.Column(db.Integer, primary_key=True)
    document_id = db.Column(db.Integer, db.ForeignKey("document.id", ondelete="CASCADE"), index=True)
    loeschdatum = db.Column(db.Date)
    confirmed_at = db.Column(db.DateTime, default=now)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    username = db.Column(db.String(80))
    file_check = db.Column(db.String(200), default="")
    user = db.relationship("User")
    document = db.relationship("Document")


class ChangeLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    ts = db.Column(db.DateTime, default=now, index=True)
    user_id = db.Column(db.Integer)
    username = db.Column(db.String(80))
    entity = db.Column(db.String(30))
    entity_id = db.Column(db.Integer)
    entity_label = db.Column(db.String(400))
    activity_id = db.Column(db.Integer, index=True)  # zuständige VT/Instanz für Mail-Zusammenfassungen
    action = db.Column(db.String(20))  # angelegt | geändert | entfernt | gelöscht | bestätigt
    field = db.Column(db.String(80), default="")
    old = db.Column(db.Text, default="")
    new = db.Column(db.Text, default="")


class DigestItem(db.Model):
    """Gesammelte Änderungsmitteilungen für Benutzer:innen mit täglichen/wöchentlichen Mails."""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), index=True)
    created_at = db.Column(db.DateTime, default=now)
    subject = db.Column(db.String(300))
    body = db.Column(db.Text)


class Outbox(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=now)
    to = db.Column(db.Text, nullable=False)  # Komma-getrennt
    subject = db.Column(db.String(300))
    body_text = db.Column(db.Text)
    body_html = db.Column(db.Text)
    sent_at = db.Column(db.DateTime)
    tries = db.Column(db.Integer, default=0)
    error = db.Column(db.Text, default="")
