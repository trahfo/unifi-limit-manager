#!/bin/sh
set -eu

OPTIONS_FILE="/data/options.json"
if [ -f "$OPTIONS_FILE" ]; then
  export UNIFI_HOST="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("unifi_host","192.168.1.1"))')"
  export UNIFI_PORT="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("unifi_port",443))')"
  export UNIFI_SITE="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("unifi_site","default"))')"
  export UNIFI_API_KEY="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("unifi_api_key",""))')"
  export UNIFI_VERIFY_SSL="$(python3 -c 'import json; print(str(json.load(open("/data/options.json")).get("unifi_verify_ssl",False)).lower())')"
  export POLL_INTERVAL_SECONDS="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("poll_interval_seconds",300))')"
  export DRY_RUN="$(python3 -c 'import json; print(str(json.load(open("/data/options.json")).get("dry_run",True)).lower())')"
  export STATUS_RATE_LIMIT_MAX="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("status_rate_limit_max",30))')"
  export STATUS_RATE_LIMIT_WINDOW_SECONDS="$(python3 -c 'import json; print(json.load(open("/data/options.json")).get("status_rate_limit_window_seconds",60))')"
fi

export DATA_DIR="/data"
export STATIC_DIR="/app/frontend/dist"
export PORT="8099"
export STATUS_PORT="8098"

exec python3 /app/backend/app.py
