# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""SMART-VVT – Verzeichnis der Verarbeitungstätigkeiten mit Löschfristen."""
import fcntl
import os
from datetime import date, datetime, timedelta

from flask import Flask, g, session, redirect, url_for, request
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from .models import db, User, ROLES, FRIST_LABEL, REFERENZ_LABEL
from .core import load_or_create_secret, get_setting, setting_bool

csrf = CSRFProtect()
VERSION = "1.3.0"
# Quellcode der laufenden Fassung (AGPL-3.0 §13). Wer SMART-VVT verändert und
# im Netz anbietet, trägt hier die Adresse des eigenen, veränderten Quellcodes ein.
SOURCE_URL = "https://github.com/olassozeit/smart-vvt"


def _add_missing_columns():
    """Einfache Schema-Aktualisierung: neue Spalten in bestehenden Tabellen ergänzen."""
    insp = db.inspect(db.engine)
    for table in db.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name not in existing:
                ddl = col.type.compile(dialect=db.engine.dialect)
                with db.engine.begin() as conn:
                    conn.execute(db.text(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}'))


def create_app(init_db=True):
    data_dir = os.environ.get("SMARTVVT_DATA", "/data")
    backup_dir = os.environ.get("SMARTVVT_BACKUPS", "/backups")
    os.makedirs(os.path.join(data_dir, "uploads"), exist_ok=True)

    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=load_or_create_secret(data_dir),
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{os.path.join(data_dir, 'smartvvt.db')}",
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"timeout": 15}},
        DATA_DIR=data_dir,
        BACKUP_DIR=backup_dir,
        PERMANENT_SESSION_LIFETIME=timedelta(hours=10),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SMARTVVT_COOKIE_SECURE", "1") == "1",
        SESSION_COOKIE_NAME="smartvvt_session",
        WTF_CSRF_TIME_LIMIT=None,
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    db.init_app(app)
    csrf.init_app(app)

    from .auth import bp as auth_bp
    from .views import bp as main_bp
    from .api import bp as api_bp
    from .admin import bp as admin_bp
    from .reports import bp as reports_bp
    for b in (auth_bp, main_bp, api_bp, admin_bp, reports_bp):
        app.register_blueprint(b)

    if init_db:
        with app.app_context():
            lock_path = os.path.join(data_dir, ".init.lock")
            with open(lock_path, "w") as lf:
                fcntl.flock(lf, fcntl.LOCK_EX)
                db.create_all()
                _add_missing_columns()
                with db.engine.begin() as conn:  # Hinweistext ab 1.1.1 verkürzt
                    conn.execute(db.text("UPDATE document SET loeschhinweis='jährliche Prüfung' "
                                         "WHERE loeschhinweis='jährliche Löschprüfung'"))
                from .seed import seed
                seed()
                fcntl.flock(lf, fcntl.LOCK_UN)

    @app.before_request
    def load_user():
        g.user = None
        uid = session.get("uid")
        if uid:
            u = db.session.get(User, uid)
            if u and u.active and session.get("pwv") == (u.password_hash or "")[-12:]:
                g.user = u
        open_endpoints = {"auth.login", "auth.set_password", "static", "auth.logout", "auth.logo"}
        if request.endpoint in open_endpoints or request.endpoint is None:
            return
        if g.user is None:
            if request.path.startswith("/api/"):
                return {"ok": False, "error": "Nicht angemeldet."}, 401
            return redirect(url_for("auth.login", next=request.full_path))
        if g.user.must_change_pw and request.endpoint not in ("auth.change_password",):
            return redirect(url_for("auth.change_password"))

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.context_processor
    def inject():
        return dict(setting=get_setting, setting_bool=setting_bool, ROLES=ROLES,
                    FRIST_LABEL=FRIST_LABEL, REFERENZ_LABEL=REFERENZ_LABEL,
                    today=date.today(), app_version=VERSION, source_url=SOURCE_URL)

    @app.template_filter("d")
    def fmt_date(v):
        if not v:
            return ""
        if isinstance(v, datetime):
            return v.strftime("%d.%m.%Y %H:%M")
        return v.strftime("%d.%m.%Y")

    @app.template_filter("dshort")
    def fmt_dshort(v):
        if not v:
            return ""
        return v.strftime("%d.%m.%y %H:%M") if isinstance(v, datetime) else v.strftime("%d.%m.%y")

    @app.template_filter("iso")
    def fmt_iso(v):
        return v.isoformat() if v else ""

    return app
