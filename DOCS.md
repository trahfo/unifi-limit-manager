# UniFi Limit Manager — Home Assistant Add-on

Enforce daily **Upload + Download** data quotas across groups of UniFi Network clients, with automatic daily resets, Bonus MB top-ups, 30-day usage history, and zero external runtime dependencies.

## Configuration

| Option | Default | Description |
| --- | --- | --- |
| `unifi_host` | `192.168.1.1` | Local IP or hostname of your UniFi Gateway / Console |
| `unifi_port` | `443` | UniFi HTTPS port (`443` for UCG/UDM/Cloud Key, `8443` self-hosted) |
| `unifi_site` | `default` | UniFi site internal reference |
| `unifi_api_key` | *(required)* | Local UniFi Integration API key (`X-API-KEY`) |
| `unifi_verify_ssl` | `false` | Verify TLS certificate (`false` for self-signed local certs) |
| `poll_interval_seconds` | `300` | Poll interval in seconds (`30`–`3600`) |
| `dry_run` | `true` | Test mode (`true` logs actions without actually blocking clients) |

## First Start

1. Start the add-on and open the **Log** tab.
2. Copy the generated one-time password for `admin@example.com`.
3. Open **Data Limit** (*Datenlimit*) in the Home Assistant sidebar (Ingress).
4. Sign in and set your own password under **Account & Security**.
5. Create your device groups and verify usage in `dry_run` mode before switching to live blocking (`dry_run: false`).

## Healthcheck

- `GET /up` returns HTTP `200` with `{"status": "ok"}` (unauthenticated).

## Data Persistence & Backups

All configuration, device groups, usage history, events, and accounts are stored in `/data/quota.db` (SQLite with WAL and versioned `schema_migrations`). Home Assistant add-on backups include `/data/` automatically.
