# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Olaf Sosath
"""Verschlüsselte Sicherung (ZIP mit AES-256, mit 7-Zip zu öffnen) und Wiederherstellung."""
import os
import sqlite3
import sys
import tempfile
from datetime import datetime

import pyzipper
from flask import current_app

from .core import get_setting, set_setting, setting_int
from .models import db

README = """SMART-VVT – Sicherung vom {ts}

Inhalt:
  smartvvt.db   Datenbank (alle Einträge, Einstellungen, Historie)
  secret.key    Schlüssel der Anwendung (nötig für gespeicherte Passwörter)
  uploads/      hochgeladenes Logo

Wiederherstellung: siehe Anleitung, Abschnitt „Sicherung wiederherstellen“.
Kurzform auf dem Docker-Server:
  docker compose run --rm smartvvt python -m app.backup restore /backups/<datei>.zip
"""


def create_backup():
    passphrase = get_setting("backup_passphrase")
    if not passphrase:
        raise RuntimeError("Keine Sicherungs-Passphrase gesetzt.")
    data_dir = current_app.config["DATA_DIR"]
    backup_dir = current_app.config["BACKUP_DIR"]
    os.makedirs(backup_dir, exist_ok=True)
    ts = datetime.now()
    name = f"smartvvt-backup-{ts:%Y-%m-%d_%H%M}.zip"
    target = os.path.join(backup_dir, name)
    db.session.commit()
    with tempfile.TemporaryDirectory() as tmp:
        snap = os.path.join(tmp, "smartvvt.db")
        src = sqlite3.connect(os.path.join(data_dir, "smartvvt.db"))
        dst = sqlite3.connect(snap)
        with dst:
            src.backup(dst)
        dst.close()
        src.close()
        partial = target + ".part"
        with pyzipper.AESZipFile(partial, "w", compression=pyzipper.ZIP_DEFLATED,
                                 encryption=pyzipper.WZ_AES) as zf:
            zf.setpassword(passphrase.encode("utf-8"))
            zf.setencryption(pyzipper.WZ_AES, nbits=256)
            zf.write(snap, "smartvvt.db")
            zf.write(os.path.join(data_dir, "secret.key"), "secret.key")
            up = os.path.join(data_dir, "uploads")
            for n in os.listdir(up) if os.path.isdir(up) else []:
                zf.write(os.path.join(up, n), f"uploads/{n}")
            zf.writestr("LIESMICH.txt", README.format(ts=ts.strftime("%d.%m.%Y %H:%M")))
        os.replace(partial, target)
        os.chmod(target, 0o640)
    keep = max(setting_int("backup_keep", 30), 1)
    files = sorted(n for n in os.listdir(backup_dir) if n.startswith("smartvvt-backup-") and n.endswith(".zip"))
    for old in files[:-keep]:
        os.remove(os.path.join(backup_dir, old))
    set_setting("state_last_backup", ts.strftime("%d.%m.%Y %H:%M"))
    set_setting("state_last_backup_file", name)
    set_setting("state_last_backup_error", "")
    db.session.commit()
    return name


def restore(zip_path, passphrase, data_dir):
    """Stellt Datenbank, Schlüssel und Uploads wieder her (Anwendung muss gestoppt sein)."""
    with pyzipper.AESZipFile(zip_path) as zf:
        zf.setpassword(passphrase.encode("utf-8"))
        names = zf.namelist()
        if "smartvvt.db" not in names:
            raise RuntimeError("Die Datei enthält keine SMART-VVT-Datenbank.")
        zf.testzip()
        ts = datetime.now().strftime("%Y%m%d%H%M%S")
        for f in ("smartvvt.db", "smartvvt.db-wal", "smartvvt.db-shm", "secret.key"):
            p = os.path.join(data_dir, f)
            if os.path.exists(p):
                os.replace(p, p + f".vor-restore-{ts}")
        for n in names:
            if n == "LIESMICH.txt" or n.endswith("/"):
                continue
            out = os.path.normpath(os.path.join(data_dir, n))
            if not out.startswith(os.path.normpath(data_dir)):
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as fh:
                fh.write(zf.read(n))
    os.chmod(os.path.join(data_dir, "secret.key"), 0o600)


if __name__ == "__main__":
    import getpass
    if len(sys.argv) != 3 or sys.argv[1] != "restore":
        print("Aufruf: python -m app.backup restore /backups/smartvvt-backup-....zip")
        sys.exit(2)
    path = sys.argv[2]
    data_dir = os.environ.get("SMARTVVT_DATA", "/data")
    pw = os.environ.get("SMARTVVT_RESTORE_PASSPHRASE") or getpass.getpass("Sicherungs-Passphrase: ")
    restore(path, pw, data_dir)
    print(f"Wiederhergestellt nach {data_dir}. Bitte die Container neu starten: docker compose up -d")
