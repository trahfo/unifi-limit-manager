# Contributing

Contributions, bug reports, and feature ideas are welcome!

## Principles

- **Zero runtime backend dependencies:** Keep `backend/` strictly on the Python 3 standard library.
- **No external runtime assets:** The frontend bundle in `frontend/dist` must work completely offline and behind Home Assistant Ingress (`base: './'`).
- **Privacy first:** Never commit API keys, database files (`data/`), MAC addresses, personal emails, or local network configs.

## Local Development

### Run backend tests

```bash
python3 -m unittest discover -s backend/tests -v
```

### Rebuild frontend

```bash
cd frontend
npm install
npm run build
```

### Run locally

```bash
export UNIFI_HOST="192.168.1.1"
export UNIFI_API_KEY="your-local-unifi-api-key"
export DRY_RUN="true"
python3 -u backend/app.py
```

Open `http://127.0.0.1:8099` (healthcheck: `http://127.0.0.1:8099/up`).

## Submitting Changes

1. Create a feature branch from `main`.
2. Add or update unit tests for backend/frontend behavior.
3. Run the test suite and rebuild `frontend/dist` if you changed `frontend/src/*`.
4. Open a pull request describing the change clearly.
