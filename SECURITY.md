# Sicherheit

SMART-VVT verarbeitet personenbezogene Daten und ist für den Betrieb im internen Netz gedacht
(hinter einem Reverse-Proxy mit HTTPS, nicht direkt aus dem Internet erreichbar).

## Sicherheitslücken melden

Bitte Sicherheitslücken **nicht** als öffentliches Issue melden, sondern über
**GitHub → Security → „Report a vulnerability“** (private Meldung) in diesem Repository.
Ich bestätige den Eingang in der Regel innerhalb einer Woche. Es handelt sich um ein
ehrenamtlich gepflegtes Projekt ohne Gewährleistung (siehe LICENSE).

## Unterstützte Versionen

Sicherheitskorrekturen gibt es für die jeweils aktuelle Version.

## Hinweise für den Betrieb

- Das Startpasswort des Kontos `notfalladmin` sofort ändern (SMART-VVT verlangt das).
- `.env` mit `chmod 600` schützen; sie enthält ggf. Zugangsdaten für Netzlaufwerke.
- Die Sicherungs-Passphrase außerhalb von SMART-VVT aufbewahren.
- Dem Konto für Netzlaufwerke nur dort Schreibrechte geben, wo SMART-VVT Dateieigenschaften setzen soll.
