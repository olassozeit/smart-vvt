# SMART-VVT

**Verzeichnis der Verarbeitungstätigkeiten (Art. 30 DSGVO) mit Löschfristen, Erinnerungen und Eskalation – als schlanke, selbst gehostete Webanwendung.**

SMART-VVT richtet sich an Vereine, gemeinnützige Organisationen und kleine Unternehmen, in denen viele Personen Daten verarbeiten (z. B. Teilnehmendenlisten in Projekten) und die Löschpflichten trotzdem zuverlässig einhalten wollen. Statt einer Tabelle, die niemand pflegt, erinnert SMART-VVT die Verantwortlichen am Löschdatum per Mail, lässt die Löschung mit einem Klick bestätigen und meldet ausbleibende Löschungen an die Administration.

![Startseite](docs/screenshots/start.png)

## Funktionen

- **Verzeichnis nach Art. 30 DSGVO** mit abstrakten Verarbeitungstätigkeiten (VT) und konkreten **Instanzen** (z. B. Projekte, Veranstaltungsreihen), die Vorgaben der VT erben und ergänzen
- **Dokumente/Daten** je VT/Instanz mit automatisch berechnetem **Löschdatum** aus Datenkategorie und Bezugsdatum (Erstellung, Projektende, Ablauf, jeweils auch zum Jahresende) und optionaler jährlicher Löschprüfung
- **Mails:** Fälligkeit, Eskalation an die Administration, Änderungszusammenfassungen (sofort, täglich, wöchentlich)
- **Berichte** als PDF, HTML und CSV: Gesamtverzeichnis, Einzelbericht, Dokumente/Daten, technische und organisatorische Maßnahmen (TOM)
- **Ordnerbrowser** für Netzlaufwerke; auf Wunsch schreibt SMART-VVT Löschdatum und Dokumentnummer als Eigenschaften in `.odt`, `.ods`, `.docx` und `.xlsx`
- **Anmeldung** mit Domänenkonten (LDAP/LDAPS, z. B. Active Directory, Samba AD, Synology Directory Server) oder lokalen Konten; Rollen Administration, Verwaltung, Bearbeitung
- **Automatisches Speichern** mit „rückgängig“, vollständige Änderungshistorie
- **Verschlüsselte Sicherungen** (AES-256-ZIP) mit Wiederherstellung per Befehl
- Mitgelieferte Basisdaten: Datenkategorien mit Fristen, Zwecke, Rechtsgrundlagen und ein Katalog von TOM mit Beschreibungen – alles anpassbar

Die Oberfläche ist deutschsprachig und duzt die Nutzer:innen.

| Verzeichnis | Instanz mit Dokumenten/Daten |
|---|---|
| ![Verzeichnis](docs/screenshots/verzeichnis.png) | ![Instanz](docs/screenshots/instanz.png) |

## Technik

Python 3 · Flask · SQLite · WeasyPrint · Docker Compose. Zwei Container: Webanwendung (gunicorn) und Hintergrunddienst für Fristen, Mails und Sicherungen. Für HTTPS wird ein Reverse-Proxy vorausgesetzt; eine Vorlage für Caddy mit interner Zertifizierungsstelle liegt bei.

## Schnellstart

Voraussetzungen: Linux-Server mit Docker und Compose-Plugin, ein Reverse-Proxy mit HTTPS im Docker-Netz `proxy` (siehe [PROXY-ANLEITUNG.md](PROXY-ANLEITUNG.md)).

```bash
sudo git clone https://github.com/olassozeit/smart-vvt.git /opt/smartvvt
cd /opt/smartvvt
sudo mkdir -p data backups && sudo chown -R 1000:1000 data backups
sudo docker compose up -d --build
```

Dann `https://<hostname>` öffnen, mit **notfalladmin / notfalladmin** anmelden und das Passwort ändern. Alles Weitere – Organisation, Mailversand, Sicherung, Domänenanmeldung, Netzlaufwerke – steht in der [ANLEITUNG.md](ANLEITUNG.md).

## Dokumentation

- [ANLEITUNG.md](ANLEITUNG.md) – Installation, Betrieb, Update, Anwendung
- [PROXY-ANLEITUNG.md](PROXY-ANLEITUNG.md) – Caddy, Zertifikate, Gruppenrichtlinie
- [CHANGELOG.md](CHANGELOG.md) – Änderungen je Version
- [SECURITY.md](SECURITY.md) – Sicherheitslücken melden

## Hinweis

SMART-VVT unterstützt die Dokumentation und Einhaltung von Löschpflichten, ersetzt aber keine rechtliche Prüfung. Datenkategorien, Fristen und Maßnahmen sind Beispiele und müssen an die eigene Organisation angepasst werden.

Das Projekt ist mit Unterstützung des KI-Assistenten Claude (Anthropic) entstanden; Anforderungen, Tests und Betrieb stammen vom Autor.

## Lizenz

Copyright (C) 2026 Olaf Sosath

SMART-VVT ist freie Software unter der **GNU Affero General Public License v3.0 oder später** ([LICENSE](LICENSE)). Wer eine veränderte Fassung im Netz für andere betreibt, muss ihnen den Quellcode dieser Fassung zugänglich machen; dafür verweist der Fuß jeder Seite auf den Quellcode (`SOURCE_URL` in `app/__init__.py`). Verwendete Bibliotheken und ihre Lizenzen: [NOTICE](NOTICE).
