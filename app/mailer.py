# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Mailversand über eine Warteschlange (Outbox), damit nichts verloren geht."""
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from .models import db, Outbox, now
from .core import get_setting

MAX_TRIES = 12


def queue_mail(to, subject, body_text, body_html=None):
    to = [t for t in (to or []) if t]
    if not to:
        return None
    m = Outbox(to=",".join(sorted(set(to))), subject=f"[SMART-VVT] {subject}", body_text=body_text,
               body_html=body_html)
    db.session.add(m)
    return m


def smtp_configured():
    return bool(get_setting("smtp_host") and get_setting("smtp_from"))


def _connect():
    host = get_setting("smtp_host")
    port = int(get_setting("smtp_port") or 587)
    sec = get_setting("smtp_security")
    ctx = ssl.create_default_context()
    if sec == "ssl":
        s = smtplib.SMTP_SSL(host, port, timeout=20, context=ctx)
    else:
        s = smtplib.SMTP(host, port, timeout=20)
        s.ehlo()
        if sec == "starttls":
            s.starttls(context=ctx)
            s.ehlo()
    user = get_setting("smtp_user")
    if user:
        s.login(user, get_setting("smtp_password"))
    return s


def _build(to, subject, text, html=None):
    msg = EmailMessage()
    msg["From"] = get_setting("smtp_from")
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(get_setting("mail_domain") or "smartvvt.local"))
    msg.set_content(text or "")
    if html:
        msg.add_alternative(html, subtype="html")
    return msg


def send_test(to):
    s = _connect()
    try:
        s.send_message(_build(to, "[SMART-VVT] Testmail", "Der Mailversand von SMART-VVT funktioniert."))
    finally:
        s.quit()


def send_pending(logger=None):
    pending = Outbox.query.filter(Outbox.sent_at.is_(None), Outbox.tries < MAX_TRIES).order_by(Outbox.id).limit(50).all()
    if not pending:
        return 0
    if not smtp_configured():
        for m in pending:
            m.error = "Mailversand ist nicht konfiguriert (Einstellungen → Mailversand)."
        db.session.commit()
        return 0
    sent = 0
    try:
        s = _connect()
    except Exception as e:
        for m in pending:
            m.tries += 1
            m.error = f"Verbindung zum Mailserver fehlgeschlagen: {e}"
        db.session.commit()
        if logger:
            logger.warning("SMTP-Verbindung fehlgeschlagen: %s", e)
        return 0
    try:
        for m in pending:
            try:
                s.send_message(_build(m.to, m.subject, m.body_text, m.body_html))
                m.sent_at = now()
                m.error = ""
                sent += 1
            except Exception as e:
                m.tries += 1
                m.error = str(e)
            db.session.commit()
    finally:
        try:
            s.quit()
        except Exception:
            pass
    return sent
