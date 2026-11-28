# Reverse-Proxy (Caddy) mit internen Zertifikaten

SMART-VVT erlaubt die Anmeldung nur über HTTPS. Diese Anleitung richtet auf dem Docker-Server **Caddy** als Reverse-Proxy ein:

- HTTPS für interne Webanwendungen mit einer eigenen Zertifizierungsstelle (CA),
- Verteilung des Stammzertifikats an Windows-PCs per Gruppenrichtlinie,
- Anbindung von SMART-VVT und weiteren Anwendungen.

Caddy legt das Docker-Netz `proxy` an, in das sich die Anwendungen einhängen. Wer bereits einen Reverse-Proxy betreibt, kann diesen verwenden: Er muss HTTPS bereitstellen und an den Container `smartvvt` auf Port 8000 im Netz `proxy` weiterleiten.

In den Beispielen steht `vvt.example.local` für den Hostnamen von SMART-VVT, `192.168.1.20` für den Docker-Server und `example.local` für die Windows-Domäne. Bitte durch die eigenen Werte ersetzen.

Alle Docker-Befehle mit `sudo`, sofern der Benutzer nicht zur Gruppe `docker` gehört.

---

## 1. Dateien

```bash
sudo mkdir -p /opt/proxy
sudo cp -r smartvvt/proxy/. /opt/proxy/      # aus dem SMART-VVT-Verzeichnis
sudo nano /opt/proxy/Caddyfile              # Hostnamen anpassen
```

- `/opt/proxy/docker-compose.yml` – Caddy, Ports 80 und 443, Netz `proxy`
- `/opt/proxy/Caddyfile` – Zuordnung Hostname → Container

Caddy braucht die Ports 80 und 443. Belegt eine andere Anwendung diese Ports, muss sie zuerst auf einen anderen Port umziehen und kann dann ebenfalls über Caddy erreichbar gemacht werden (Abschnitt 7).

## 2. DNS-Eintrag

Im internen DNS (z. B. auf dem Domänencontroller oder Router) einen A-Eintrag `vvt.example.local` auf die Adresse des Docker-Servers anlegen. Prüfen: `nslookup vvt.example.local`.

## 3. Caddy starten

```bash
cd /opt/proxy
sudo docker compose up -d
sudo docker compose logs -f caddy      # Strg+C beendet die Anzeige
```

Caddy legt dabei die interne Zertifizierungsstelle und das Netz `proxy` an. Danach kann SMART-VVT gestartet werden (siehe ANLEITUNG.md).

Test vom Server aus: `curl -kI https://vvt.example.local --resolve vvt.example.local:443:127.0.0.1`

Bis das Stammzertifikat verteilt ist, zeigen Browser eine Zertifikatswarnung.

## 4. Stammzertifikat exportieren

```bash
cd /opt/proxy
sudo docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./Interne-Root-CA.crt
sudo chmod 644 Interne-Root-CA.crt
```

`chmod 644` ist nötig, damit z. B. WinSCP (angemeldet als normaler Benutzer) die Datei herunterladen kann. Das Stammzertifikat ist öffentlich, der geheime Schlüssel der CA bleibt im Caddy-Volume.

Prüfen unter Windows per Doppelklick: „Ausgestellt für/von: Caddy Local Authority – … ECC Root“, gültig 10 Jahre. Die eigentlichen Serverzertifikate erneuert Caddy selbständig.

## 5. Verteilung per Gruppenrichtlinie

Active Directory, Samba AD oder Synology Directory Server werden mit der **Gruppenrichtlinienverwaltung** (`gpmc.msc`) verwaltet. Unter Windows 11: *Einstellungen → System → Optionale Features → „RSAT: Tools für die Gruppenrichtlinienverwaltung“*.

1. Als Domänen-Administrator `gpmc.msc` starten.
2. *Gesamtstruktur → Domänen → example.local* → Rechtsklick **„Gruppenrichtlinienobjekt hier erstellen und verknüpfen …“** → Name z. B. `Zertifikat interne CA`.
3. Rechtsklick auf das neue Objekt → **Bearbeiten**.
4. *Computerkonfiguration → Richtlinien → Windows-Einstellungen → Sicherheitseinstellungen → Richtlinien für öffentliche Schlüssel → **Vertrauenswürdige Stammzertifizierungsstellen***.
5. Rechtsklick → **Importieren …** → `Interne-Root-CA.crt` → Speicher „Vertrauenswürdige Stammzertifizierungsstellen“ → Fertig stellen.
6. Auf den PCs `gpupdate /force` oder neu starten. Prüfen: `certlm.msc` → *Vertrauenswürdige Stammzertifizierungsstellen → Zertifikate* → „Caddy Local Authority …“.

Ohne Domäne lässt sich das Zertifikat auf jedem PC per Doppelklick → *Zertifikat installieren → Lokaler Computer → Vertrauenswürdige Stammzertifizierungsstellen* einspielen.

Edge und Chrome nutzen danach sofort das Zertifikat. **Firefox:** falls noch eine Warnung erscheint, `about:config` → `security.enterprise_roots.enabled` = `true` (oder Firefox-Richtlinie `Certificates → ImportEnterpriseRoots`).

### Linux-Clients

```bash
sudo cp Interne-Root-CA.crt /usr/local/share/ca-certificates/
sudo update-ca-certificates
```

Firefox und Chromium unter Linux zusätzlich in den Browser-Einstellungen unter *Zertifikate → Importieren* hinzufügen.

### Hinweis zu „.local“

Linux- und macOS-Rechner lösen `.local` teils per mDNS statt DNS auf. Findet ein Linux-Client die Adresse nicht, in `/etc/nsswitch.conf` bei `hosts:` `dns` vor `mdns4_minimal` setzen.

### Alternative: öffentliches Zertifikat (Let's Encrypt mit DNS-Challenge)

Wer eine eigene öffentliche Domain hat, kann statt der internen CA ein Zertifikat von Let's Encrypt verwenden, z. B. für `vvt.example.org`. Der Server muss dafür nicht aus dem Internet erreichbar sein, wenn die DNS-Challenge genutzt wird. Caddy braucht dann das passende DNS-Plugin des DNS-Anbieters (Build mit `xcaddy`) und einen API-Token. Die Verteilung des Stammzertifikats entfällt; der Hostname erscheint allerdings in den öffentlichen Certificate-Transparency-Protokollen.

## 6. Sicherung der Zertifizierungsstelle

Geht das Caddy-Volume verloren, entsteht eine neue CA und das Stammzertifikat muss neu verteilt werden. Deshalb einmalig sichern (der Punkt am Ende gehört dazu):

```bash
sudo docker run --rm -v proxy_caddy_data:/d -v /opt/proxy:/b alpine tar czf /b/caddy-data.tgz -C /d .
ls -l /opt/proxy/caddy-data.tgz
```

Wiederherstellen (vor dem ersten Start von Caddy auf einem neuen Server):

```bash
sudo docker volume create proxy_caddy_data
sudo docker run --rm -v proxy_caddy_data:/d -v /opt/proxy:/b alpine tar xzf /b/caddy-data.tgz -C /d
```

## 7. Weitere Anwendung anbinden

1. DNS-Eintrag anlegen (Abschnitt 2).
2. Den Container der Anwendung in das Netz `proxy` hängen:
   ```yaml
   networks:
     proxy:
       external: true
   ```
   und beim Dienst `networks: [proxy]`. Keine Ports nach außen freigeben.
3. Im `Caddyfile` einen Block ergänzen (Port laut Doku der Anwendung):
   ```
   app2.example.local {
   	reverse_proxy anwendung2:8080
   }
   ```
4. `cd /opt/proxy && sudo docker compose restart caddy`

Neue Hostnamen erhalten automatisch ein Zertifikat der internen CA – an den Clients ist nichts zu tun.

## 8. Fehlersuche

| Problem | Prüfen |
|---|---|
| „Port 80 already in use“ beim Start von Caddy | Eine andere Anwendung belegt Port 80 oder 443 (Abschnitt 1) |
| 502 Bad Gateway | Läuft der Zielcontainer? Ist er im Netz `proxy`? `sudo docker compose logs caddy` |
| Zertifikatswarnung im Browser | Stammzertifikat auf dem PC vorhanden (`certlm.msc`)? Firefox-Einstellung (Abschnitt 5) |
| Name nicht gefunden | DNS-Eintrag, `nslookup`; bei Linux `.local`-Hinweis |
