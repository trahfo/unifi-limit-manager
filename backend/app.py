#!/usr/bin/env python3
"""Entrypoint for UniFi Limit Manager."""

from __future__ import annotations

import signal
import threading
from typing import Any

from quota_manager import (
    AppConfig,
    AuthService,
    Database,
    QuotaManager,
    UniFiClient,
    create_server,
    create_status_server,
)


def main() -> None:
    config = AppConfig.from_env()
    db = Database(config.db_file)
    auth = AuthService(db)
    user, generated_password = auth.ensure_default_user(
        email=config.default_admin_email,
        initial_password=config.default_admin_password,
    )

    unifi = UniFiClient(
        host=config.unifi_host,
        port=config.unifi_port,
        site=config.unifi_site,
        api_key=config.unifi_api_key,
        verify_ssl=config.unifi_verify_ssl,
    )
    manager = QuotaManager(db=db, unifi=unifi, config=config)
    manager.start()

    server = create_server(
        host="0.0.0.0",
        port=config.listen_port,
        manager=manager,
        auth=auth,
        static_dir=config.static_dir,
        trusted_proxies=config.trusted_proxies,
    )

    status_server = None
    status_thread = None
    if config.status_port > 0 and config.status_port != config.listen_port:
        status_server = create_status_server(
            host="0.0.0.0",
            port=config.status_port,
            manager=manager,
            static_dir=config.static_dir,
            rate_limit_max=config.status_rate_limit_max,
            rate_limit_window_seconds=config.status_rate_limit_window_seconds,
            trusted_proxies=config.trusted_proxies,
        )
        status_thread = threading.Thread(target=status_server.serve_forever, daemon=True)
        status_thread.start()

    shutdown_started = threading.Event()

    def _handle_shutdown(signum: int, _frame: Any) -> None:
        if shutdown_started.is_set():
            return
        shutdown_started.set()
        print(f"Signal {signum} empfangen — beende sauber...")
        threading.Thread(target=server.shutdown, daemon=True).start()
        if status_server is not None:
            threading.Thread(target=status_server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_shutdown)
    signal.signal(signal.SIGINT, _handle_shutdown)

    print(f"UniFi Limit Manager läuft auf http://127.0.0.1:{config.listen_port}")
    if status_server is not None:
        print(
            f"Status-Mini-UI (ohne Login, {config.status_rate_limit_max} Req/{config.status_rate_limit_window_seconds}s) "
            f"läuft auf http://0.0.0.0:{config.status_port}/<gruppen-slug>"
        )
    print(f"Datenbank: {db.db_path}")
    if generated_password and user:
        print(f"Initial-Account erstellt: {user['email']} | Einmalpasswort: {generated_password}")
        print("Bitte nach dem Login oben rechts unter Konto ein eigenes Passwort setzen.")
    elif user:
        print(f"Account aktiv: {user['email']}")
    print(f"UniFi Gateway: https://{unifi.host}:{unifi.port} (Site: {unifi.site}) | API-Key gesetzt: {bool(unifi.api_key)}")
    print(f"Prüfintervall: {manager.state['settings']['poll_interval_seconds']}s | Test-Modus (dry_run): {manager.state['settings']['dry_run']}")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        manager.stop()
        db.close()
        server.server_close()
        if status_server is not None:
            status_server.server_close()


if __name__ == "__main__":
    main()
