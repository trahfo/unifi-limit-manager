# UniFi Limit Manager (`unifi-limit-manager`)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.12+ stdlib](https://img.shields.io/badge/Python-3.12%2B%20stdlib-informational.svg)](backend/)
[![Home Assistant Add-on](https://img.shields.io/badge/Home%20Assistant-Add--on%20Repository-41BDF5.svg)](repository.yaml)

A lightweight, **100% self-hosted** daily data-quota manager for UniFi Network, built to run as a **Home Assistant Local Add-on** (or standalone on any machine with Python 3).

It enforces combined **Upload + Download** daily limits across **groups of devices**, resets quotas automatically at a configurable daily time (e.g. `05:00`), supports on-the-fly **Bonus MB** top-ups, and ships **without any runtime external dependencies** (no CDNs, no Google Fonts, no third-party Python packages).

---

## Features

- **Device groups with shared daily quota:** Track one or multiple UniFi clients in a single group (`Upload + Download` combined). When the group reaches its limit, all devices in the group are blocked via UniFi `block-sta`; when reset or topped up with Bonus MB, all devices are unblocked (`unblock-sta`).
- **Per-device usage breakdown:** Each group card shows each device's individual status (`Online` / `Offline` / `Gesperrt`), MAC, IP, Wi-Fi SSID, and today's consumed MB.
- **Reconnect-safe delta tracking:** Accumulates deltas from UniFi's `rx_bytes` and `tx_bytes` counters every 5 minutes (configurable). If a device reconnects and UniFi resets its session counter to `0`, the new session is added cleanly without losing earlier usage.
- **Daily reset & Bonus MB:** Automatically resets usage and bonus MB at each group's configured `reset_time` (`HH:MM`, local time). Add `+100`, `+250`, `+500` MB or any custom Bonus MB value at any time — if a group was blocked, it unblocks immediately.
- **Mobile-friendly full-screen device picker:** Tap to open a full-screen search modal covering **all online & known offline UniFi clients**. Searches by:
  - UniFi v2 fingerprint display/model name (e.g. `Apple iPhone`)
  - Custom name & hostname
  - Wi-Fi SSID & Access Point name (e.g. `AP Living Room`, `AP Office`)
  - IP address
  - MAC address (with or without colons/dashes)
  - Connected (online) devices always appear first.
- **Test Mode (`DRY_RUN`):** Measures live UniFi traffic and logs what *would* be blocked/unblocked without actually disconnecting devices.
- **Zero external runtime dependencies:**
  - Backend: pure Python 3 standard library (`http.server`, `urllib.request`, `ssl`, `threading`, `json`).
  - Frontend: React + Vite, bundled locally into `frontend/dist` with relative paths (`base: './'`) for **Home Assistant Ingress**.
- **Event log:** Recent polls, reconnect detections, resets, bonus additions, and block/unblock actions persisted in `data/quota.db`.

---

## Project Structure

```text
unifi-limit-manager/
├── backend/
│   ├── app.py              # Entrypoint with SIGTERM/SIGINT graceful shutdown
│   └── quota_manager/      # Zero-dependency Python HTTP server, UniFi poller, auth & SQLite migrations
├── frontend/
│   ├── index.html
│   ├── package.json
│   ├── vite.config.js      # base: './' for Home Assistant Ingress compatibility
│   ├── src/
│   └── dist/               # Pre-built static bundle served by backend/app.py
├── repository.yaml         # Home Assistant Add-on repository manifest
├── config.yaml             # Home Assistant Add-on manifest (Ingress enabled)
├── DOCS.md                 # Home Assistant Add-on Store documentation tab
├── CONTRIBUTING.md         # Contributor guide
├── LICENSE                 # MIT License
├── Dockerfile              # python:3.12-alpine container image
├── run.sh                  # Reads /data/options.json inside Home Assistant
└── data/                   # Runtime data (quota.db, gitignored)
```

---

## Local Development & Testing (macOS / Linux)

### 1. Run the backend (serving the built frontend)

```bash
export UNIFI_HOST="192.168.1.1"
export UNIFI_PORT="443"
export UNIFI_SITE="default"
export UNIFI_API_KEY="your-local-unifi-api-key"
export UNIFI_VERIFY_SSL="false"
export POLL_INTERVAL_SECONDS="300"
export DRY_RUN="true"
export PORT="8099"

python3 -u backend/app.py
```

Open:
- Local: `http://127.0.0.1:8099`
- From another device on the same LAN: `http://<your-mac-ip>:8099`

### 2. Rebuild the React frontend (after editing `frontend/src/*`)

```bash
cd frontend
npm install   # only needed once for local dev/build
npm run build
```

No backend restart is required after rebuilding `frontend/dist`; Python serves the updated files directly from disk.

---

## Configuration (Environment Variables)

| Variable | Default | Description |
| --- | --- | --- |
| `UNIFI_HOST` | `192.168.1.1` | Local IP or hostname of the UniFi Gateway / Console |
| `UNIFI_PORT` | `443` | UniFi HTTPS port (`443` for UCG/UDM/Cloud Key, `8443` self-hosted) |
| `UNIFI_SITE` | `default` | UniFi site internal reference |
| `UNIFI_API_KEY` | *(required)* | Local UniFi Integration API key (`X-API-KEY` header) |
| `UNIFI_VERIFY_SSL` | `false` | Verify TLS certificate (`false` for self-signed local certs) |
| `POLL_INTERVAL_SECONDS` | `300` | Polling interval in seconds (`300` = 5 minutes) |
| `DRY_RUN` | `true` | Initial Test Mode state (`true` skips real `block-sta`/`unblock-sta` calls) |
| `PORT` | `8099` | HTTP listen port |
| `TRUSTED_PROXIES` | `127.0.0.1,::1,172.30.32.2` | Comma-separated proxy IPs/CIDRs allowed to supply `X-Forwarded-For` and `X-Forwarded-Proto` |
| `DATA_DIR` | `./data` | Directory where `quota.db` is stored |
| `STATIC_DIR` | `./frontend/dist` | Directory containing the built React app |

---

## REST API

All endpoints are served under relative `./api/...` paths so they work both standalone and behind Home Assistant Ingress:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/up` | Unauthenticated healthcheck (`{"status": "ok"}`) |
| `GET` | `/api/auth/me` | Check current session status |
| `POST` | `/api/auth/login` | Sign in and set `HttpOnly`, `SameSite=Lax` session cookie |
| `POST` | `/api/auth/logout` | Sign out and delete current session |
| `GET` | `/api/auth/sessions` | List active sessions for the signed-in user (IP, User-Agent, current flag) |
| `DELETE` | `/api/auth/sessions/<id>` | Revoke a specific active session |
| `POST` | `/api/auth/email` | Change email address (requires current password) |
| `POST` | `/api/auth/password` | Change password and revoke all other sessions |
| `GET` | `/api/state` | Current settings, UniFi status, enriched groups/devices, and event log |
| `GET` | `/api/clients` | Online (`stat/sta` + v2 fingerprint names + AP names) and known offline (`rest/user`) UniFi clients |
| `POST` | `/api/poll` | Trigger an immediate UniFi poll |
| `POST` | `/api/settings` | Update `dry_run` or `poll_interval_seconds` |
| `POST` | `/api/rules` | Create a new device group (`name`, `devices[]`, `daily_limit_mb`, `reset_time`) |
| `PUT` | `/api/rules/<id>` | Update group name, limit, reset time, or `enabled` flag |
| `DELETE` | `/api/rules/<id>` | Delete a group (unblocks any blocked devices in it) |
| `POST` | `/api/rules/<id>/devices` | Add a device (`device_name`, optional `mac`) to a group |
| `POST` | `/api/rules/<id>/remove-device` | Remove a device from a group (unblocks it if blocked) |
| `POST` | `/api/rules/<id>/bonus` | Add (`add_mb`) or set (`set_mb`) Bonus MB for today |
| `POST` | `/api/rules/<id>/reset` | Reset today's usage and Bonus MB to `0` and unblock all devices |

---

## Home Assistant Deployment (Git Repository)

Dieses Repo ist als **Home Assistant Add-on Repository** vorbereitet (`repository.yaml` + `config.yaml` + `Dockerfile` + `run.sh`).

### Erstinstallation (Empfohlen: direkt per Git-Repo im Add-on Store)

1. In Home Assistant öffnen: **Einstellungen → Add-ons → Add-on Store**.
2. Oben rechts auf **`⋮` → Repositories** klicken.
3. URL hinzufügen:
   ```text
   https://github.com/trahfo/unifi-limit-manager.git
   ```
   und **Hinzufügen** klicken.
4. Store neu laden (**`⋮` → Auf Updates prüfen**), falls das Add-on nicht sofort erscheint.
5. **UniFi Limit Manager** auswählen und **Installieren** klicken (baut das `python:3.12-alpine`-Image lokal auf dem Pi).
6. Im Tab **Konfiguration** mindestens `unifi_api_key` eintragen (und `unifi_host`, falls nicht `192.168.1.1`). `dry_run` zunächst auf `true` lassen.
7. **Starten** klicken und im **Protokoll** das automatisch generierte Initial-Passwort für `admin@example.com` ablesen.
8. In der Seitenleiste **Datenlimit** (Ingress) öffnen, anmelden und unter **Konto & Sicherheit** ein eigenes Passwort setzen.
9. Nach erfolgreicher Prüfung `dry_run` auf `false` stellen, um Live-Sperrungen zu aktivieren.

### Updates ausrollen

1. Lokal testen, bei Bedarf Frontend neu bauen (`cd frontend && npm run build`), und Version in `config.yaml` erhöhen (z. B. `1.1.1`).
2. Committen und nach `main` pushen:
   ```bash
   git add -A
   git commit -m "Release v1.1.1"
   git push origin main
   ```
3. In Home Assistant: **Einstellungen → Add-ons → Add-on Store → `⋮` → Auf Updates prüfen**.
4. Im Add-on **UniFi Limit Manager** auf **Aktualisieren** (bzw. **Neu erstellen / Rebuild**) klicken. Die SQLite-Datenbank `/data/quota.db` bleibt erhalten und wird über `schema_migrations` automatisch migriert.

### Alternative: Manuelles Git-Clone auf dem Pi (SSH Add-on)

```bash
cd /addons
git clone https://github.com/trahfo/unifi-limit-manager.git unifi_limit_manager
ha store reload
```
Für spätere Updates:
```bash
cd /addons/unifi_limit_manager
git pull origin main
ha store reload
```
Danach im Add-on auf **Neu erstellen (Rebuild)** klicken.

*(Optional: Bestehende lokale Daten können vor dem ersten Start nach `/data/quota.db` im Add-on kopiert werden. Healthcheck: `GET /up` liefert ohne Auth `{"status": "ok"}`.)*

---

## UniFi Caveats & Operational Notes

- **Private / Randomized Wi-Fi MACs:** Disable *Private Wi-Fi Address* on managed phones/laptops for your home SSIDs; otherwise a rotated MAC can bypass both daily quotas and SSID MAC filters.
- **Virtual Network Override on Guest/Hotspot networks:** UniFi does not allow overriding a client into a `guest`/`Hotspot` VLAN (`api.err.NetworkAssignedAsVlanOverrideIsNotCorporate`). To force a device onto a Kids/Guest SSID, use a **MAC Deny** filter on the trusted SSID instead.
- **UniFi API endpoints used:**
  - `GET /proxy/network/api/s/{site}/stat/sta` (live traffic counters & online status)
  - `GET /proxy/network/api/s/{site}/stat/device` (Access Point names)
  - `GET /proxy/network/api/s/{site}/rest/user` (known/offline clients)
  - `GET /proxy/network/v2/api/site/{site}/clients/active` (resolved fingerprint display/model names like `Apple iPhone 11`)
  - `POST /proxy/network/api/s/{site}/cmd/stamgr` (`block-sta` / `unblock-sta`)

---

## Changelog

- **v1.1.1:** Konto-Dropdown mit separaten Modals für E-Mail- und Passwortänderung sowie Live-Validierung (mind. 8 Zeichen, Zahl, Sonderzeichen).

---

## Contributing & License

- Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
- Home Assistant add-on documentation: [DOCS.md](DOCS.md).
- Released under the [MIT License](LICENSE).
