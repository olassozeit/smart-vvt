# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Anmeldung: Domäne (LDAP-Bind am Verzeichnisdienst, z. B. Active Directory, Samba AD, Synology Directory Server) oder lokale Konten."""
import ssl
from datetime import timedelta

from flask import Blueprint, render_template, request, redirect, url_for, session, flash, g, current_app
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

from .models import db, User, now
from .core import get_setting, setting_bool, log_change

bp = Blueprint("auth", __name__)

MAX_FAILS = 10
LOCK_MINUTES = 15


def ldap_authenticate(username, password, host=None, port=None, mode=None, verify=None, domain=None):
    """Prüft Loginname/Passwort per LDAP-Bind. Liefert (ok, meldung)."""
    if not password:
        return False, "Leeres Passwort."
    from ldap3 import Server, Connection, Tls, SIMPLE
    from ldap3.core.exceptions import LDAPException
    host = host or get_setting("ldap_host")
    port = int(port or get_setting("ldap_port") or 636)
    mode = mode or get_setting("ldap_mode")
    verify = setting_bool("ldap_verify") if verify is None else verify
    domain = domain or get_setting("ldap_domain")
    tls = Tls(validate=ssl.CERT_REQUIRED if verify else ssl.CERT_NONE)
    try:
        server = Server(host, port=port, use_ssl=(mode == "ldaps"), tls=tls, connect_timeout=6)
        principal = username if any(c in username for c in "@\\=") else f"{username}@{domain}"
        conn = Connection(server, user=principal, password=password, authentication=SIMPLE,
                          receive_timeout=8, raise_exceptions=False)
        conn.open()  # liefert keinen Rückgabewert; Fehler kommen als Ausnahme
        if mode == "starttls" and not conn.start_tls():
            return False, f"STARTTLS fehlgeschlagen: {conn.result}"
        if conn.bind():
            conn.unbind()
            return True, "Anmeldung am Verzeichnisdienst erfolgreich."
        res = conn.result or {}
        msg = res.get("message") or res.get("description") or str(res)
        if "strong" in str(msg).lower() or "confidentiality" in str(msg).lower():
            msg += " – der Server verlangt eine verschlüsselte Verbindung (LDAPS oder STARTTLS)."
        if res.get("description") == "invalidCredentials":
            msg = "Loginname oder Passwort falsch (vom Verzeichnisdienst abgelehnt)."
        conn.unbind()
        return False, f"Anmeldung abgelehnt: {msg}"
    except LDAPException as e:
        return False, f"LDAP-Fehler: {e}"
    except Exception as e:  # Netzwerkfehler o. Ä.
        return False, f"Verbindung fehlgeschlagen ({type(e).__name__}): {e}"


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="smartvvt-setpw")


def make_password_token(user):
    return _serializer().dumps({"u": user.id, "h": (user.password_hash or "")[-12:]})


def send_invitation(user):
    """Mail mit Link zum Setzen des Startpassworts (7 Tage gültig)."""
    from .mailer import queue_mail
    token = make_password_token(user)
    link = f"{get_setting('base_url').rstrip('/')}{url_for('auth.set_password', token=token)}"
    body = render_template("mail/invitation.txt", user=user, link=link)
    queue_mail([user.email(get_setting("mail_domain"))], "Dein Zugang zu SMART-VVT", body)


def login_user(user):
    session.clear()
    session.permanent = True
    session["uid"] = user.id
    session["pwv"] = (user.password_hash or "")[-12:]
    user.last_login = now()
    user.failed_logins = 0
    user.locked_until = None
    db.session.commit()


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if "\\" in username:
            username = username.split("\\", 1)[1]
        if "@" in username:
            username = username.split("@", 1)[0]
        user = User.query.filter(db.func.lower(User.username) == username.lower()).first()
        ok = False
        if user and user.active:
            if user.locked_until and user.locked_until > now():
                flash("Zu viele Fehlversuche. Bitte in einigen Minuten erneut versuchen.", "error")
                return render_template("login.html", username=username)
            if user.auth_source == "local":
                ok = user.check_password(password)
            else:
                ok, msg = ldap_authenticate(user.username, password)
                if not ok:
                    current_app.logger.warning("LDAP-Anmeldung %s: %s", user.username, msg)
            if ok:
                login_user(user)
                nxt = request.args.get("next") or ""
                if not nxt.startswith("/") or nxt.startswith("//"):
                    nxt = url_for("main.index")
                return redirect(nxt)
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= MAX_FAILS:
                user.locked_until = now() + timedelta(minutes=LOCK_MINUTES)
                user.failed_logins = 0
            db.session.commit()
        flash("Loginname oder Passwort ist falsch.", "error")
        return render_template("login.html", username=username)
    return render_template("login.html", username="")


@bp.route("/logo")
def logo():
    import os
    from flask import send_file
    from .reports import logo_path
    p = logo_path()
    resp = send_file(p, max_age=300)
    return resp


@bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


def _password_ok(pw):
    return len(pw) >= 10


@bp.route("/passwort", methods=["GET", "POST"])
def change_password():
    u = g.user
    if u.auth_source != "local":
        flash("Dein Passwort wird in der Windows-Domäne verwaltet.", "info")
        return redirect(url_for("main.profile"))
    if request.method == "POST":
        old = request.form.get("old") or ""
        new = request.form.get("new") or ""
        new2 = request.form.get("new2") or ""
        if not u.check_password(old):
            flash("Das bisherige Passwort ist falsch.", "error")
        elif new != new2:
            flash("Die neuen Passwörter stimmen nicht überein.", "error")
        elif not _password_ok(new) or new == old:
            flash("Das neue Passwort muss mindestens 10 Zeichen haben und sich vom alten unterscheiden.", "error")
        else:
            u.set_password(new)
            u.must_change_pw = False
            log_change("Benutzer:in", u.id, u.username, "geändert", "Passwort", "", "(neu gesetzt)")
            db.session.commit()
            login_user(u)
            flash("Passwort geändert.", "ok")
            return redirect(url_for("main.index"))
    return render_template("change_password.html")


@bp.route("/passwort-setzen/<token>", methods=["GET", "POST"])
def set_password(token):
    try:
        data = _serializer().loads(token, max_age=7 * 24 * 3600)
    except SignatureExpired:
        flash("Der Link ist abgelaufen. Bitte bei der Administration einen neuen anfordern.", "error")
        return redirect(url_for("auth.login"))
    except BadSignature:
        flash("Der Link ist ungültig.", "error")
        return redirect(url_for("auth.login"))
    user = db.session.get(User, data.get("u"))
    if not user or (user.password_hash or "")[-12:] != data.get("h") or user.auth_source != "local":
        flash("Der Link ist ungültig oder wurde bereits verwendet.", "error")
        return redirect(url_for("auth.login"))
    if request.method == "POST":
        new = request.form.get("new") or ""
        if new != (request.form.get("new2") or ""):
            flash("Die Passwörter stimmen nicht überein.", "error")
        elif not _password_ok(new):
            flash("Das Passwort muss mindestens 10 Zeichen haben.", "error")
        else:
            user.set_password(new)
            user.must_change_pw = False
            db.session.commit()
            login_user(user)
            flash("Passwort gesetzt. Willkommen bei SMART-VVT!", "ok")
            return redirect(url_for("main.index"))
    return render_template("set_password.html", user=user)
