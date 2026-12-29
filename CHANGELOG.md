# Changelog

All notable changes to **UniFi Limit Manager** will be documented in this file.

## [1.2.0] - 2026-12-29

### Added
- **Konfigurierbares Prüfintervall in den UniFi Gateway Einstellungen:** Das Abfrageintervall lässt sich jetzt direkt in den Gateway-Einstellungen in Sekunden festlegen (Bereich 30–3600 Sek., Standard: 300 Sek. = 5 Min.).
- **App-Icon & Favicon:** Neues SVG-Icon (`favicon.svg`), das sowohl als Browser-Favicon als auch vor dem Titel im Header verwendet wird.
- **Versions-Pill:** Die aktuelle Version (`v1.2.0`) wird nun als Pill direkt neben dem Titel „UniFi Limit Manager“ angezeigt.

### Changed
- Die Subheadline „Lokal gehostet · Prüft alle 5 Min. · Upload + Download kombiniert“ wurde aus dem Header entfernt.

## [1.1.1] - 2026-12-29

### Added
- Account-Dropdown-Menü im Header mit E-Mail-Änderung, Passwort-Änderung und Abmeldung.
- Live-Validierung bei der Passwortänderung.

### Changed
- Branding in UI und Backend auf „UniFi Limit Manager“ vereinheitlicht.

## [1.1.0] - 2026-12-28

### Added
- Initiales Release als Home Assistant Add-on für tägliche Upload+Download-Datenlimits pro UniFi-Gerätegruppe mit automatischem Reset, Bonus MB und 30-Tage-Verlauf.
