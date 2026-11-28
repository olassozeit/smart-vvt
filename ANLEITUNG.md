# SMART-VVT – Installation, Betrieb und Anwendung

SMART-VVT führt das Verzeichnis der Verarbeitungstätigkeiten (Art. 30 DSGVO) mit Instanzen und Dokumenten/Daten, berechnet Löschdaten, erinnert die Verantwortlichen per Mail und informiert die Administration, wenn Löschungen ausbleiben.

Diese Anleitung beschreibt die Installation von SMART-VVT mit Docker Compose und die Anwendung. Den vorgeschalteten Reverse-Proxy mit HTTPS (Caddy) und die Verteilung des Stammzertifikats beschreibt die gesonderte **PROXY-ANLEITUNG.md**.

---

## Teil A – Installation und Betrieb

### A1. Voraussetzungen

- Linux-Server mit Docker und dem Compose-Plugin (`docker compose version`)
- Ein Reverse-Proxy, der HTTPS bereitstellt und an den Container `smartvvt` auf Port 8000 weiterleitet. Er muss das Docker-Netz **`proxy`** anlegen bzw. nutzen (siehe PROXY-ANLEITUNG.md). SMART-VVT erlaubt die Anmeldung nur über HTTPS.
- Ein DNS-Name für die Anwendung, z. B. `vvt.example.local`
- Optional: Mailserver (SMTP), Verzeichnisdienst für die Anmeldung mit Domänenkonten (LDAP/LDAPS), Netzlaufwerke für den Ordnerbrowser

Alle Docker-Befehle unten mit `sudo`, sofern der Benutzer nicht zur Gruppe `docker` gehört („permission denied … docker.sock“).

### A2. Inhalt des Repositorys

```
smartvvt/
├── README.md, LICENSE, NOTICE   Überblick, Lizenz (AGPL-3.0), verwendete Bibliotheken
├── ANLEITUNG.md                 diese Datei
├── PROXY-ANLEITUNG.md           Caddy, Zertifikate, Gruppenrichtlinie
├── Dockerfile, requirements.txt Bauanleitung des Containers
├── docker-compose.yml           SMART-VVT (Webanwendung + Hintergrunddienst)
├── docker-compose.shares.yml    optional: Netzlaufwerke für den Ordnerbrowser
├── .env.example                 Vorlage für Freigaben und deren Zugangsdaten
├── app/                         die Anwendung (Python/Flask)
└── proxy/                       Vorlage für Caddy (siehe PROXY-ANLEITUNG.md)
```

Laufende Daten liegen in `data/` (Datenbank, Anwendungsschlüssel, Logo), Sicherungen in `backups/`.

### A3. Installation

```bash
sudo git clone https://github.com/olassozeit/smart-vvt.git /opt/smartvvt
cd /opt/smartvvt
sudo git checkout v1.3.0                   # gewünschte Version (Releases auf GitHub)
sudo mkdir -p data backups
sudo chown -R 1000:1000 data backups      # der Container läuft mit UID 1000
sudo docker compose up -d --build
sudo docker compose ps                     # smartvvt „healthy“, smartvvt-worker „Up“
```

Der erste Build lädt Python-Pakete und dauert einige Minuten. Ohne Git: das ZIP eines Releases herunterladen, nach `/opt/smartvvt` entpacken und dort weitermachen.

### A4. Ersteinrichtung

1. `https://vvt.example.local` öffnen und mit **notfalladmin / notfalladmin** anmelden. SMART-VVT verlangt sofort ein neues Passwort (mindestens 10 Zeichen). Dieser Systembenutzer meldet sich immer lokal an und ist für den Notfall gedacht, etwa wenn der Verzeichnisdienst ausfällt.
2. **Einstellungen → Organisation:** Name, Anschrift, Kontakt, Datenschutzbeauftragte:r, Adresse der Anwendung (für Links in Mails), Links für Logo und Bezeichnung in der Kopfzeile, eigenes Logo.
3. **Einstellungen → Mailversand:** SMTP-Daten eintragen, **Testmail senden**.
4. **Einstellungen → Sicherung:** Passphrase setzen und zusätzlich außerhalb von SMART-VVT aufbewahren.
5. **Einstellungen → Anmeldung:** Verzeichnisdienst eintragen und **Anmeldung testen** (A5).
6. **Benutzer:innen:** sich selbst mit Rolle „Administration“ und Anmeldung „Windows-Domäne“ anlegen, abmelden, mit dem eigenen Konto anmelden.
7. Weitere Benutzer:innen anlegen, Rollen und Änderungsmails festlegen.
8. Optional: Netzlaufwerke (A6), CSV-Exporte (Einstellungen → CSV-Exporte).

### A5. Anmeldung mit Domänenkonten (LDAP)

SMART-VVT prüft Loginnamen und Passwort per LDAP-Bind als `loginname@domäne` am Verzeichnisdienst und speichert das Passwort nicht. Benutzer:innen müssen vorher in SMART-VVT angelegt sein.

Voreinstellung: LDAPS, Port 636, Server-Zertifikat **nicht** prüfen. Server und Domäne unter *Einstellungen → Anmeldung* eintragen; „Standard für neue Benutzer:innen“ dort auf „Windows-Domäne“ stellen. Das ist richtig für Verzeichnisdienste mit selbst ausgestelltem Zertifikat (z. B. Synology Directory Server); die Verbindung ist trotzdem verschlüsselt.

Erreichbarkeit vom Docker-Server aus prüfen:

```bash
nc -zv 192.168.1.10 636
openssl s_client -connect 192.168.1.10:636 -brief </dev/null    # „CONNECTION ESTABLISHED“
```

„unable to verify the first certificate“ ist bei selbst ausgestellten Zertifikaten normal. Ist Port 636 nicht erreichbar: Firewall des Servers prüfen (Synology: *Systemsteuerung → Sicherheit → Firewall*), ersatzweise in SMART-VVT **STARTTLS, Port 389** einstellen.

| Meldung beim Test | Ursache |
|---|---|
| `CERTIFICATE_VERIFY_FAILED` | „Server-Zertifikat prüfen“ ist eingeschaltet – ausschalten |
| `Connection refused` / Zeitüberschreitung | Port oder Adresse falsch, Firewall |
| „Loginname oder Passwort falsch“ | Zugangsdaten, gesperrtes Konto oder falsche Windows-Domäne |
| „… verlangt eine verschlüsselte Verbindung“ | LDAPS oder STARTTLS wählen |

### A6. Netzlaufwerke für den Ordnerbrowser (optional)

Der Ordnerbrowser zeigt beim Feld „Pfad/Link/Standort“ die Dateien eines Netzlaufwerks. Gespeichert wird der Pfad, wie ihn die Mitarbeitenden kennen (z. B. `F:\Projekte\2027\Teilnehmerliste.xlsx`). Bei der Bestätigung einer Löschung prüft SMART-VVT, ob die Datei noch existiert. SMART-VVT löscht nie Dateien.

Ist „Löschdatum in Office-Dateien hinterlegen“ eingeschaltet (B9), ändert SMART-VVT in verknüpften Writer-, Calc-, Word- und Excel-Dateien drei Dokumenteigenschaften. Welche Dateien es ändern darf, bestimmen allein die Rechte des Kontos `SMB_USER` auf dem Server. Empfehlung: diesem Konto nur in den Ordnern Schreibrechte geben, in denen Dateien mit Personendaten liegen (z. B. Projekte), sonst nur Leserechte. Soll SMART-VVT nie schreiben, in `docker-compose.shares.yml` bei den Optionen `rw` durch `ro` ersetzen – dann bietet SMART-VVT die Datei zum Selbstspeichern an.

1. Auf dem Server: `sudo apt install cifs-utils`
2. Auf einem Windows-PC `net use` ausführen – dort steht, wohin der Laufwerksbuchstabe zeigt (z. B. `F:  \\192.168.1.10\DATEN`).
3. In `docker-compose.shares.yml` bei `device:` und `addr=` Server und Freigabe eintragen. Weitere Laufwerke nach dem Muster `share_g` ergänzen.
4. `.env` anlegen und schützen:
   ```bash
   cd /opt/smartvvt
   sudo cp .env.example .env
   sudo nano .env        # # vor COMPOSE_FILE, SMB_USER, SMB_PASSWORD, SMB_DOMAIN entfernen, Passwort eintragen
   sudo chmod 600 .env
   ```
   Das Passwort steht in einfachen Anführungszeichen und darf kein Komma und kein `$` enthalten. Docker bindet CIFS ohne `mount.cifs` ein und kann deshalb **keine** credentials-Datei lesen. Mit Docker-Rechten ist das Passwort über `docker volume inspect` sichtbar.
5. Für das Dienstkonto im Verzeichnisdienst „Passwort läuft nie ab“ setzen.
6. Starten und prüfen:
   ```bash
   sudo docker compose up -d
   sudo docker compose exec smartvvt ls /shares/f
   ```
7. **Einstellungen → Freigaben:** Anzeigepfad `F:\`, Pfad im Container `/shares/f`; Status „eingebunden“.

Nach jeder Änderung an `device`, Optionen oder Passwort das Volume neu anlegen:

```bash
sudo docker compose down && sudo docker volume rm smartvvt_share_f && sudo docker compose up -d
```

**„key has been revoked“** beim Start bedeutet: Der Server lehnt die Anmeldung ab (falsches Passwort, Konto gesperrt oder deaktiviert). Test von Hand mit `mount.cifs`:

```bash
sudo mkdir -p /tmp/smbtest
sudo mount -t cifs //192.168.1.10/DATEN /tmp/smbtest -o username=smartvvt,domain=BEISPIEL,ro,vers=3.0
ls /tmp/smbtest && sudo umount /tmp/smbtest
```

Bis das geklärt ist, startet SMART-VVT ohne Laufwerke mit `sudo docker compose -f docker-compose.yml up -d`. Wiederholte Fehlversuche können das Konto sperren.

### A7. Sicherung und Wiederherstellung

SMART-VVT sichert täglich zur eingestellten Uhrzeit ein ZIP mit AES-256-Verschlüsselung nach `backups/` (Datenbank mit Einstellungen und Historie, Anwendungsschlüssel, Logo) und bewahrt die eingestellte Anzahl auf. Das ZIP lässt sich mit 7-Zip und der Passphrase öffnen.

Zusätzlich einmalig und nach Änderungen sichern: `docker-compose*.yml` und `.env`.

Wiederherstellen:

```bash
cd /opt/smartvvt
sudo docker compose stop
sudo docker compose run --rm smartvvt python -m app.backup restore /backups/smartvvt-backup-JJJJ-MM-TT_HHMM.zip
sudo docker compose up -d
```

Die Passphrase wird abgefragt; die bisherigen Dateien bleiben als `….vor-restore-<Zeitstempel>` in `data/`.

### A8. Update

Vorher in SMART-VVT **Einstellungen → Sicherung → Jetzt sichern**. `data/`, `backups/` und `.env` stehen nicht im Repository und bleiben beim Update unberührt. Eigene Änderungen an `docker-compose.shares.yml` oder am `Caddyfile` vorher sichern.

```bash
cd /opt/smartvvt
sudo git fetch --tags
sudo git checkout v1.3.0                   # neue Version
sudo docker compose up -d --build
```

Neue Datenbankfelder legt SMART-VVT beim Start selbst an. Bestehende Benutzer:innen erhalten bei neuen Einstellungen den Standardwert (z. B. Änderungsmails „nach Änderung“). Der Name eines vorhandenen Systembenutzers bleibt unverändert.

### A9. Betrieb und Fehlersuche

| Frage | Befehl / Ort |
|---|---|
| Laufen die Container? | `sudo docker compose ps` |
| Fehler der Webanwendung | `sudo docker compose logs --tail 100 smartvvt` |
| Mails, Fristprüfung, Sicherung | `sudo docker compose logs --tail 100 smartvvt-worker` |
| Nicht verschickte Mails | Einstellungen → Mailversand |
| Wer hat was geändert? | Historie |
| Doppeltes Image beim Bauen („already exists“) | `sudo docker rmi -f smartvvt:1.3.0`, dann neu bauen |

---

## Teil B – Anwendung

### B1. Begriffe

- **Verarbeitungstätigkeit (VT):** abstrakte Beschreibung einer Verarbeitung, z. B. „Veranstaltungen und Teilnehmendenverwaltung“. Sie legt fest, was zulässig ist.
- **Instanz:** konkrete Ausprägung einer VT, z. B. eine Veranstaltungsreihe oder ein Projekt. Sie übernimmt die Vorgaben der VT und ergänzt sie.
- **Dokument/Daten:** konkrete Datei, Anwendung oder Papierablage mit Personendaten. Für jedes Dokument berechnet SMART-VVT ein Löschdatum.

Pro VT/Instanz gibt es genau ein Verfahren und eine Datenkategorie. Mehrere Verfahren zu einer VT bildet man über mehrere Instanzen ab.

### B2. Nummern

VT vierstellig (`0001`), Instanz VT + dreistellig (`0001001`), Dokument VT + Instanz + dreistellig (`0001001003`); Dokumente direkt unter der VT haben `000` als Instanzteil (`0004000003`). Nummern werden nie neu vergeben.

### B3. Vererbung VT → Instanz

Einzelfelder (Projektende, Art. 9, Ausnahmegrund, Verfahren, Datenkategorie) sind in der Instanz gesperrt, wenn die VT sie ausfüllt. Listen (Zwecke, Rechtsgrundlagen, TOM, Empfänger:innen, Betroffene, Daten, Drittländer) übernimmt die Instanz und kann ergänzen. Bezeichnung, Beschreibung und Zuständigkeiten hat jede Instanz selbst.

### B4. Löschdatum

| Referenz der Datenkategorie | Bezugsdatum | Beispiel |
|---|---|---|
| nach Erstellung | Erstellungsdatum + Frist | 03.05.2022 + 8 J. → 03.05.2030 |
| nach dem auf die Erstellung folgenden Jahresende | 31.12. des Erstellungsjahres + Frist, fällig am Folgetag | 03.05.2026 + 8 J. → 01.01.2035 |
| nach Projektende | Projektende der VT/Instanz + Frist | – |
| nach dem auf das Projektende folgenden Jahresende | 31.12. des Projektendjahres + Frist, fällig am Folgetag | 31.03.2027 + 1 J. → 01.01.2029 |
| nach Ablauf | Feld „Ablauf“ des Dokuments + Frist | Vertragsende 30.06.2027 + 6 J. → 30.06.2033 |
| nach dem auf den Ablauf folgenden Jahresende | 31.12. des Ablaufjahres + Frist, fällig am Folgetag | 30.06.2027 + 6 J. → 01.01.2034 |

„unverzüglich“ = fällig am Bezugstag, „unbegrenzt“ = kein Löschdatum. Fehlt das Bezugsdatum, zeigt SMART-VVT einen Hinweis („Projektende fehlt“, „Ablauf fehlt“).

**Jährliche Löschprüfung** für fortlaufende Bestände (z. B. Kundenstamm in einer Warenwirtschaft): Der erste Termin ergibt sich aus Datenkategorie und Bezugsdatum, danach wird jährlich ab diesem Termin geprüft. Liefert die Kategorie keinen Termin (z. B. „unbegrenzt“), ist die erste Prüfung ein Jahr nach Erstellung. Für Kategorien mit Bezug auf den Ablauf gibt es keine jährliche Prüfung.

Ändern sich Projektende, Ablauf oder die Frist einer Kategorie, berechnet SMART-VVT die offenen Löschdaten neu.

### B5. Mails

| Mail | Empfänger:innen | Zeitpunkt |
|---|---|---|
| Änderungszusammenfassung | Administration und (mit)verantwortliche Personen der VT/Instanz | nach der eingestellten Ruhezeit seit der letzten Eingabe (Richtwert 10 Minuten) – je nach persönlicher Einstellung sofort, als tägliche oder montägliche Sammelmail oder nie |
| Löschung fällig | (mit)verantwortliche Personen | am Löschdatum, zur Uhrzeit der täglichen Fristprüfung; enthält den Link zur Bestätigung mit einem Klick |
| Ausbleibende Löschung | Administration | wenn die Löschung die eingestellte Zahl an Tagen nach der Fälligkeitsmail nicht bestätigt ist, danach wöchentlich |

Sammelmails gehen zur Uhrzeit der täglichen Fristprüfung raus. Die Einstellung für Änderungsmails legt die Administration fest; jede Person kann sie unter „Eigene Daten“ ändern. Fälligkeitsmails kommen unabhängig davon immer.

### B6. Rollen

| | Bearbeitung | Verwaltung | Administration |
|---|---|---|---|
| eigene VTs/Instanzen bearbeiten | ✓ (einschränkbar auf Instanzen) | ✓ | ✓ |
| alle VTs/Instanzen bearbeiten | – | ✓ | ✓ |
| andere lesen | einstellbar | ✓ | ✓ |
| andere als verantwortlich eintragen | – (nur sich selbst) | ✓ | ✓ |
| Empfänger:innen pflegen | ✓ | ✓ | ✓ |
| Einstellungen, Benutzer:innen, Historie | – | – | ✓ |

### B7. Berichte

| Bericht | Formate | Inhalt |
|---|---|---|
| Verzeichnis der Verarbeitungstätigkeiten | PDF, HTML, CSV | alle VTs mit eingerückten Instanzen; CSV zusätzlich mit Beschreibungen |
| Einzelbericht | PDF | eine VT mit Beschreibung, Instanzen und Dokumenten |
| Dokumente/Daten | PDF, HTML, CSV | offene Löschungen oder alle, nächste Löschung zuerst |
| Technische und organisatorische Maßnahmen | PDF, HTML, CSV | alle TOM mit Beschreibung; die Link-Spalte erscheint nur, wenn mindestens eine Maßnahme einen Link hat |

In jedem HTML-Bericht stehen neben „Drucken“ ein Button „PDF“, der denselben Bericht als PDF öffnet.

Trennzeichen und Kodierung aller CSV-Dateien: *Einstellungen → CSV-Exporte*.

### B8. Aufbewahrung

Die Änderungshistorie wird nach acht Jahren gelöscht. Gelöschte Einträge werden endgültig entfernt, wenn unter *Einstellungen → Prozesse* eine Jahreszahl eingetragen ist: am Ende des Jahres der letzten Bearbeitung plus diese Anzahl Jahre.

### B9. Löschdatum in Office-Dateien

Mit dem Schalter *Einstellungen → Freigaben → „Löschdatum und VT-Dokumentennummer in Writer-, Calc-, Word- und Excel-Dateien hinterlegen“* trägt SMART-VVT in verknüpfte Dateien (`.odt`, `.ods`, `.docx`, `.xlsx`) drei benutzerdefinierte Dokumenteigenschaften ein:

| Feld | Inhalt |
|---|---|
| Löschdatum | Löschdatum des Dokuments (Typ Datum). Gibt es keins (z. B. „unbegrenzt“, Bezugsdatum fehlt), wird das Feld entfernt. |
| VVT-Anwendung | immer `SMARTVVT` |
| VVT-Doc-Nr | Dokumentnummer, z. B. `0001001002` |

Vorhandene Felder werden überschrieben, nicht doppelt angelegt; alles andere in der Datei bleibt unverändert. SMART-VVT schreibt

- sofort, wenn der Pfad eingetragen oder ein Feld des Dokuments geändert wird,
- im Hintergrund, wenn sich das Löschdatum anders ändert (Projektende, Frist der Kategorie, jährliche Prüfung bestätigt) und beim Einschalten des Schalters für alle vorhandenen Verknüpfungen.

Ist die Datei gerade geöffnet (Sperrdatei von LibreOffice oder Office), wartet SMART-VVT und schreibt, sobald sie geschlossen ist. Passwortgeschützte oder digital signierte Dateien bleiben unverändert. Jede Änderung steht in der Historie.

Kann SMART-VVT die Datei nicht schreiben, erscheint beim Dokument „Datei mit Löschdatum speichern …“. In **Chrome und Edge** öffnet sich ein Speichern-Dialog; SMART-VVT kopiert vorher den Pfad in die Zwischenablage – im Dialog ins Feld „Dateiname“ einfügen und die vorhandene Datei ersetzen. Die Datei wird so mit den eigenen Windows-Rechten gespeichert. **Firefox** lädt die Datei in den Download-Ordner; von dort an den Ursprungsort verschieben.

Bei Kategorien mit Bezug auf den Ablauf öffnet sich der Ordnerbrowser erst, wenn ein Ablaufdatum eingetragen ist.

**Löschdatum im Dokument anzeigen:**
- *LibreOffice Writer:* Einfügen → Feldbefehl → Weitere Feldbefehle … → Reiter „Dokumentinfo“ → Typ „Benutzerdefiniert“ → „Löschdatum“ → Einfügen. Ein Feld in einer Vorlage zeigt nach dem Speichern durch SMART-VVT automatisch das Datum.
- *LibreOffice Calc:* Einfügen → Feldbefehl → Weitere Feldbefehle … (bzw. in Kopf-/Fußzeile) → Dokumentinfo → Benutzerdefiniert.
- *Word:* Einfügen → Schnellbausteine → Feld → DocProperty → „Löschdatum“.
- *Excel* zeigt benutzerdefinierte Eigenschaften unter Datei → Informationen → Eigenschaften → Erweiterte Eigenschaften → Anpassen.

Felder werden beim Öffnen bzw. mit F9 (Word) aktualisiert.

### B10. SMART-VVT selbst im Verzeichnis

Die Anwendung verarbeitet Namen, Mailadressen und Telefonnummern der Mitarbeitenden sowie die Historie. Dafür eine eigene VT anlegen (Zweck z. B. „Geschäftsbetrieb“, TOM z. B. „Vom Internet getrennte, lokale Webanwendung“, „Verschlüsselte Datensicherung“).
