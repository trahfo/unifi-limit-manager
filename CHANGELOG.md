# Changelog

All notable changes to **UniFi Limit Manager** will be documented in this file.

## [1.3.0] - 2026-12-29

### Added
- **Read-only Mini-Status-UI (Port `8098`):** Öffentliche, nicht anmeldepflichtige Statusseite für das Kinder-VLAN mit Sliding-Window Rate-Limiting (Standard: 30 Req/60s pro IP).
- **Gruppen-Slugs:** Jede Gruppe erhält automatisch einen eindeutigen, URL-sicheren Slug (z. B. `Vitus` → `/vitus`), optional im Bearbeiten-Modal anpassbar. DB-Migration `003_group_slug` erzeugt Slugs für bestehende Gruppen.
- **PWA-Unterstützung:** Dynamisches Web-App-Manifest pro Gruppe (`/manifest/<slug>.webmanifest`), Service Worker (`/sw.js`), PNG-Icons (`192×192`, `512×512`), `apple-mobile-web-app-*` Meta-Tags und `App installieren`-Button.
- **Lokale Benachrichtigungen (50% / 90%):** Warnt lokal bei 50% und 90% Tagesverbrauch (pro Reset-Zyklus dedupliziert in `localStorage`), solange die App/Seite geöffnet ist.
- **Admin-UI:** Zeigt den Status-URL-Slug direkt auf der Gruppenkarte an.

### Changed
- Einheiten-Formatierung auf der Statusseite wechselt erst ab `1024 MB` auf `GB` (statt `1000 MB`).
- `config.yaml`, `run.sh` und `DOCS.md` um Port `8098` sowie die Rate-Limit-Optionen erweitert.

## [1.2.1] - 2026-12-29

### Removed
- Doppeltes Feld `Prüfintervall (Sekunden)` wieder aus den UniFi Gateway Einstellungen entfernt (wird weiterhin über das separate Intervall-Popup angepasst).

## [1.2.0] - 2026-12-29

### Added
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
