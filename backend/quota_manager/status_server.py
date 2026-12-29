"""Minimal read-only, rate-limited status HTTP server for kids/family VLAN access."""

from __future__ import annotations

import html
import ipaddress
import json
import math
import re
import threading
import time
import urllib.parse
from collections import deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .config import DEFAULT_TRUSTED_PROXIES
from .http_server import _compile_trusted_proxies
from .manager import QuotaManager

_SLUG_PATH_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$")

_SERVICE_WORKER_JS = """const CACHE_NAME = 'limit-status-v1';
const STATIC_ASSETS = ['/favicon.svg', '/icon-192.png', '/icon-512.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(STATIC_ASSETS).catch(() => {}))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  if (STATIC_ASSETS.includes(url.pathname)) {
    event.respondWith(
      caches.match(req).then((cached) => cached || fetch(req).then((res) => {
        if (res.ok) {
          const clone = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
        }
        return res;
      }))
    );
    return;
  }

  // Network-first for status API and HTML pages so limits stay fresh.
  event.respondWith(fetch(req));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const targetUrl = (event.notification.data && event.notification.data.url) || '/';
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((clientList) => {
      for (const client of clientList) {
        if ('focus' in client && client.url.includes(targetUrl)) {
          return client.focus();
        }
      }
      if (self.clients.openWindow) {
        return self.clients.openWindow(targetUrl);
      }
      return undefined;
    })
  );
});
"""


def _build_manifest(data: dict[str, Any]) -> dict[str, Any]:
    name = str(data.get("name") or "Gruppe")
    slug = str(data.get("slug") or "")
    start_url = f"/{slug}"
    short_name = name if len(name) <= 12 else name[:11].rstrip() + "…"
    return {
        "id": start_url,
        "name": f"{name} – Datenlimit",
        "short_name": short_name,
        "description": f"Aktuelles Tagesdatenlimit für {name}",
        "lang": "de",
        "start_url": start_url,
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0f172a",
        "theme_color": "#0f172a",
        "icons": [
            {
                "src": "/icon-192.png",
                "sizes": "192x192",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": "/icon-512.png",
                "sizes": "512x512",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": "/favicon.svg",
                "sizes": "any",
                "type": "image/svg+xml",
            },
        ],
    }


class RateLimiter:
    """Thread-safe sliding-window in-memory rate limiter keyed by client IP."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60, max_keys: int = 2048) -> None:
        self.max_requests = max(1, int(max_requests))
        self.window_seconds = max(1, int(window_seconds))
        self.max_keys = max(64, int(max_keys))
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}
        self._last_prune = 0.0

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            if ts - self._last_prune >= self.window_seconds or len(self._hits) > self.max_keys:
                self._prune_unlocked(cutoff)
                self._last_prune = ts

            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, math.ceil(self.window_seconds - (ts - bucket[0])))
                return False, retry_after

            bucket.append(ts)
            return True, 0

    def _prune_unlocked(self, cutoff: float) -> None:
        empty_keys: list[str] = []
        for k, bucket in self._hits.items():
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                empty_keys.append(k)
        for k in empty_keys:
            del self._hits[k]


def _fmt_mb_de(value: float | int | None) -> str:
    mb = max(0.0, float(value or 0))
    if mb >= 1024:
        return f"{mb / 1024:.2f}".replace(".", ",") + " GB"
    return f"{mb:.0f} MB"


def _fmt_time_de(iso_str: str | None) -> str:
    if not iso_str:
        return "–"
    try:
        # Avoid datetime.fromisoformat timezone surprises on older strings
        time_part = iso_str.split("T", 1)[1]
        return time_part[:5]
    except Exception:
        return iso_str


def _render_message_page(title: str, heading: str, message: str) -> str:
    return f"""<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <link rel="icon" type="image/svg+xml" href="/favicon.svg">
  <style>
    :root {{
      --bg: #0f172a;
      --surface: #1e293b;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
    }}
    .card {{
      width: 100%;
      max-width: 420px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 28px 24px;
      text-align: center;
    }}
    h1 {{ margin: 0 0 10px; font-size: 1.35rem; }}
    p {{ margin: 0; color: var(--muted); font-size: 0.95rem; line-height: 1.5; }}
    code {{
      background: rgba(148, 163, 184, 0.14);
      padding: 2px 6px;
      border-radius: 6px;
      color: var(--text);
      font-size: 0.9em;
    }}
  </style>
</head>
<body>
  <main class="card">
    <h1>{html.escape(heading)}</h1>
    <p>{message}</p>
  </main>
</body>
</html>"""


def _render_status_page(data: dict[str, Any]) -> str:
    name = str(data.get("name") or "Gruppe")
    slug = str(data.get("slug") or "")
    pct_raw = float(data.get("percent_used") or 0.0)
    pct_bar = max(0.0, min(100.0, pct_raw))
    is_blocked = bool(data.get("is_blocked"))
    enabled = bool(data.get("enabled", True))
    if is_blocked:
        badge_cls, badge_txt = "danger", "Gesperrt"
        tone = "danger"
    elif not enabled:
        badge_cls, badge_txt = "muted", "Pausiert"
        tone = "muted"
    else:
        badge_cls, badge_txt = "ok", "Aktiv"
        tone = "danger" if pct_raw >= 100 else ("warn" if pct_raw >= 75 else "ok")

    remaining_str = _fmt_mb_de(data.get("remaining_mb"))
    used_str = _fmt_mb_de(data.get("used_mb"))
    limit_str = _fmt_mb_de(data.get("daily_limit_mb"))
    bonus_mb = float(data.get("bonus_mb") or 0)
    limit_detail = f"{limit_str} + {_fmt_mb_de(bonus_mb)}" if bonus_mb > 0 else limit_str
    reset_time = str(data.get("reset_time") or "05:00")
    last_poll = _fmt_time_de(data.get("last_poll_at"))
    api_url = f"/api/status/{urllib.parse.quote(slug, safe='')}"
    safe_name = html.escape(name)
    safe_slug = html.escape(slug)
    safe_api_url = html.escape(api_url, quote=True)
    safe_next_reset = html.escape(str(data.get("next_reset_at") or ""), quote=True)
    dry_run_note = (
        '<div class="hint">Test-Modus aktiv – Geräte werden aktuell nicht gesperrt.</div>'
        if data.get("dry_run")
        else ""
    )

    return f"""<!doctype html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#0f172a">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="{safe_name}">
  <title>{safe_name} – Datenlimit</title>
  <link rel="icon" type="image/svg+xml" href="/favicon.svg">
  <link rel="apple-touch-icon" href="/icon-192.png">
  <link rel="manifest" href="/manifest/{safe_slug}.webmanifest">
  <style>
    :root {{
      --bg: #0f172a;
      --surface: #1e293b;
      --surface-2: #263348;
      --border: #334155;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --primary: #3b82f6;
      --ok: #22c55e;
      --warn: #f59e0b;
      --danger: #ef4444;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px 16px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.45;
    }}
    .card {{
      width: 100%;
      max-width: 440px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 18px;
      padding: 24px;
      box-shadow: 0 18px 40px rgba(2, 6, 23, 0.35);
    }}
    .top {{
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 20px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
    }}
    .brand img {{
      width: 30px;
      height: 30px;
      border-radius: 8px;
      flex-shrink: 0;
    }}
    h1 {{
      margin: 0;
      font-size: 1.4rem;
      font-weight: 700;
      letter-spacing: -0.02em;
      word-break: break-word;
    }}
    .slug-label {{
      color: var(--muted);
      font-size: 0.78rem;
      margin-top: 2px;
    }}
    .badge {{
      flex-shrink: 0;
      display: inline-flex;
      align-items: center;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
      border: 1px solid transparent;
    }}
    .badge.ok {{ background: rgba(34, 197, 94, 0.14); color: #86efac; border-color: rgba(34, 197, 94, 0.35); }}
    .badge.warn {{ background: rgba(245, 158, 11, 0.14); color: #fcd34d; border-color: rgba(245, 158, 11, 0.35); }}
    .badge.danger {{ background: rgba(239, 68, 68, 0.14); color: #fca5a5; border-color: rgba(239, 68, 68, 0.35); }}
    .badge.muted {{ background: rgba(148, 163, 184, 0.14); color: #cbd5e1; border-color: rgba(148, 163, 184, 0.3); }}
    .hero {{
      text-align: center;
      padding: 18px 12px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 14px;
      margin-bottom: 16px;
    }}
    .hero-label {{
      font-size: 0.8rem;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}
    .hero-value {{
      font-size: 2.35rem;
      font-weight: 800;
      letter-spacing: -0.03em;
      margin: 4px 0 2px;
    }}
    .hero-sub {{
      font-size: 0.86rem;
      color: var(--muted);
    }}
    .progress-wrap {{
      width: 100%;
      height: 12px;
      border-radius: 999px;
      background: #0b1220;
      border: 1px solid var(--border);
      overflow: hidden;
      margin-bottom: 18px;
    }}
    .progress-bar {{
      height: 100%;
      border-radius: 999px;
      transition: width 0.35s ease;
      background: var(--ok);
    }}
    .progress-bar.warn {{ background: var(--warn); }}
    .progress-bar.danger {{ background: var(--danger); }}
    .progress-bar.muted {{ background: var(--muted); }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      margin-bottom: 18px;
    }}
    .tile {{
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 8px;
      text-align: center;
    }}
    .tile-label {{
      font-size: 0.72rem;
      color: var(--muted);
      margin-bottom: 3px;
    }}
    .tile-value {{
      font-size: 0.92rem;
      font-weight: 700;
    }}
    .footer {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .btn {{
      appearance: none;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      padding: 7px 12px;
      border-radius: 10px;
      font-size: 0.82rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .btn:hover {{ border-color: var(--primary); }}
    .btn:disabled {{ opacity: 0.6; cursor: wait; }}
    .btn.primary {{
      background: rgba(59, 130, 246, 0.16);
      border-color: rgba(59, 130, 246, 0.45);
      color: #bfdbfe;
    }}
    .btn.ok {{
      background: rgba(34, 197, 94, 0.14);
      border-color: rgba(34, 197, 94, 0.4);
      color: #bbf7d0;
    }}
    .pwa-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin-top: 14px;
      padding-top: 14px;
      border-top: 1px solid var(--border);
    }}
    .pwa-actions .btn {{
      flex: 1 1 auto;
      text-align: center;
    }}
    .pwa-note {{
      margin-top: 8px;
      color: var(--muted);
      font-size: 0.74rem;
      line-height: 1.4;
      text-align: center;
    }}
    .hint {{
      margin-top: 12px;
      padding: 8px 10px;
      border-radius: 10px;
      background: rgba(245, 158, 11, 0.12);
      border: 1px solid rgba(245, 158, 11, 0.3);
      color: #fde68a;
      font-size: 0.78rem;
      text-align: center;
    }}
    .error-msg {{
      margin-top: 10px;
      color: #fca5a5;
      font-size: 0.8rem;
      text-align: center;
      min-height: 1.1em;
    }}
  </style>
</head>
<body>
  <main class="card">
    <div class="top">
      <div class="brand">
        <img src="/favicon.svg" alt="" onerror="this.style.display='none'">
        <div>
          <h1 id="g-name">{safe_name}</h1>
          <div class="slug-label">/{safe_slug}</div>
        </div>
      </div>
      <span id="g-badge" class="badge {badge_cls}">{badge_txt}</span>
    </div>

    <div class="hero">
      <div class="hero-label">Noch verfügbar</div>
      <div id="g-remaining" class="hero-value">{remaining_str}</div>
      <div id="g-pct" class="hero-sub">{pct_raw:.1f}% verbraucht</div>
    </div>

    <div class="progress-wrap">
      <div id="g-bar" class="progress-bar {tone}" style="width: {pct_bar:.1f}%"></div>
    </div>

    <div class="grid">
      <div class="tile">
        <div class="tile-label">Verbraucht</div>
        <div id="g-used" class="tile-value">{used_str}</div>
      </div>
      <div class="tile">
        <div class="tile-label">Tageslimit</div>
        <div id="g-limit" class="tile-value">{limit_detail}</div>
      </div>
      <div class="tile">
        <div class="tile-label">Reset</div>
        <div id="g-reset" class="tile-value">{html.escape(reset_time)}</div>
      </div>
    </div>

    <div class="footer">
      <span id="g-updated">Stand: {html.escape(last_poll)}</span>
      <button id="refresh-btn" class="btn" type="button">Aktualisieren</button>
    </div>

    <div class="pwa-actions">
      <button id="notify-btn" class="btn" type="button">Hinweise (50% / 90%)</button>
      <button id="install-btn" class="btn primary" type="button" hidden>App installieren</button>
    </div>
    <div id="pwa-note" class="pwa-note">
      Lokale Warnungen bei 50% &amp; 90% funktionieren, solange diese App/Seite geöffnet ist.
    </div>
    {dry_run_note}
    <div id="g-error" class="error-msg"></div>
  </main>

  <script>
    (function () {{
      var apiUrl = "{safe_api_url}";
      var slug = "{safe_slug}";
      var pageUrl = "/" + slug;
      var currentPct = {pct_raw:.2f};
      var currentCycle = "{safe_next_reset}";
      var currentName = "{safe_name}";
      var currentRemaining = "{html.escape(remaining_str)}";
      var btn = document.getElementById("refresh-btn");
      var notifyBtn = document.getElementById("notify-btn");
      var installBtn = document.getElementById("install-btn");
      var pwaNote = document.getElementById("pwa-note");
      var errEl = document.getElementById("g-error");
      var swReg = null;
      var deferredPrompt = null;

      function fmtMB(val) {{
        var mb = Math.max(0, Number(val || 0));
        if (mb >= 1024) return (mb / 1024).toFixed(2).replace(".", ",") + " GB";
        return Math.round(mb) + " MB";
      }}

      function fmtTime(iso) {{
        if (!iso) return "–";
        var parts = String(iso).split("T");
        return parts.length > 1 ? parts[1].slice(0, 5) : String(iso);
      }}

      function storageKey(cycle) {{
        return "lm_notified_" + slug + "_" + (cycle || "default");
      }}

      function loadNotified(cycle) {{
        try {{
          return JSON.parse(localStorage.getItem(storageKey(cycle)) || "{{}}");
        }} catch (_) {{
          return {{}};
        }}
      }}

      function saveNotified(cycle, obj) {{
        try {{
          localStorage.setItem(storageKey(cycle), JSON.stringify(obj));
        }} catch (_) {{}}
      }}

      function showLocalNotification(title, body, tag) {{
        var options = {{
          body: body,
          tag: tag,
          icon: "/icon-192.png",
          badge: "/icon-192.png",
          data: {{ url: pageUrl }}
        }};
        if (swReg && typeof swReg.showNotification === "function") {{
          return swReg.showNotification(title, options).catch(function () {{
            try {{ new Notification(title, options); }} catch (_) {{}}
          }});
        }}
        try {{
          new Notification(title, options);
        }} catch (_) {{}}
        return Promise.resolve();
      }}

      function checkThresholds(pct, cycle, name, remainingStr) {{
        if (!("Notification" in window) || Notification.permission !== "granted") return;
        var state = loadNotified(cycle);
        var changed = false;

        if (pct >= 90 && !state["90"]) {{
          showLocalNotification(
            name + ": 90% verbraucht",
            "Noch " + remainingStr + " übrig für heute.",
            "lm-" + slug + "-90-" + cycle
          );
          state["90"] = true;
          state["50"] = true;
          changed = true;
        }} else if (pct >= 50 && !state["50"]) {{
          showLocalNotification(
            name + ": 50% verbraucht",
            "Hälfte erreicht – noch " + remainingStr + " übrig.",
            "lm-" + slug + "-50-" + cycle
          );
          state["50"] = true;
          changed = true;
        }}

        if (changed) saveNotified(cycle, state);
      }}

      function updateNotifyButton() {{
        if (!("Notification" in window)) {{
          notifyBtn.textContent = "Hinweise nicht unterstützt";
          notifyBtn.disabled = true;
          return;
        }}
        if (!window.isSecureContext) {{
          notifyBtn.textContent = "Hinweise (HTTPS nötig)";
          notifyBtn.disabled = true;
          pwaNote.textContent = "Für PWA-Installation & lokale Hinweise ist HTTPS oder localhost nötig.";
          return;
        }}
        if (Notification.permission === "granted") {{
          notifyBtn.textContent = "Hinweise aktiv (50% / 90%)";
          notifyBtn.className = "btn ok";
        }} else if (Notification.permission === "denied") {{
          notifyBtn.textContent = "Hinweise blockiert";
          notifyBtn.className = "btn";
        }} else {{
          notifyBtn.textContent = "Hinweise aktivieren (50% / 90%)";
          notifyBtn.className = "btn";
        }}
      }}

      notifyBtn.addEventListener("click", function () {{
        if (!("Notification" in window)) return;
        if (Notification.permission === "granted") {{
          checkThresholds(currentPct, currentCycle, currentName, currentRemaining);
          return;
        }}
        Notification.requestPermission().then(function () {{
          updateNotifyButton();
          if (Notification.permission === "granted") {{
            checkThresholds(currentPct, currentCycle, currentName, currentRemaining);
          }}
        }});
      }});

      window.addEventListener("beforeinstallprompt", function (e) {{
        e.preventDefault();
        deferredPrompt = e;
        installBtn.hidden = false;
      }});

      window.addEventListener("appinstalled", function () {{
        deferredPrompt = null;
        installBtn.hidden = true;
      }});

      installBtn.addEventListener("click", function () {{
        if (!deferredPrompt) return;
        deferredPrompt.prompt();
        deferredPrompt.userChoice.finally(function () {{
          deferredPrompt = null;
          installBtn.hidden = true;
        }});
      }});

      if ("serviceWorker" in navigator && window.isSecureContext) {{
        navigator.serviceWorker.register("/sw.js", {{ scope: "/" }})
          .then(function (reg) {{ swReg = reg; }})
          .catch(function () {{}});
      }}

      function apply(d) {{
        var pct = Number(d.percent_used || 0);
        var pctBar = Math.max(0, Math.min(100, pct));
        currentPct = pct;
        currentCycle = d.next_reset_at || currentCycle;
        currentName = d.name || currentName;
        currentRemaining = fmtMB(d.remaining_mb);

        document.getElementById("g-name").textContent = currentName;
        document.getElementById("g-remaining").textContent = currentRemaining;
        document.getElementById("g-pct").textContent = pct.toFixed(1) + "% verbraucht";
        document.getElementById("g-used").textContent = fmtMB(d.used_mb);
        var bonus = Number(d.bonus_mb || 0);
        document.getElementById("g-limit").textContent = bonus > 0
          ? fmtMB(d.daily_limit_mb) + " + " + fmtMB(bonus)
          : fmtMB(d.daily_limit_mb);
        document.getElementById("g-reset").textContent = d.reset_time || "05:00";
        document.getElementById("g-updated").textContent = "Stand: " + fmtTime(d.last_poll_at);

        var badge = document.getElementById("g-badge");
        var bar = document.getElementById("g-bar");
        var cls = "ok", label = "Aktiv", tone = "ok";
        if (d.is_blocked) {{
          cls = "danger"; label = "Gesperrt"; tone = "danger";
        }} else if (!d.enabled) {{
          cls = "muted"; label = "Pausiert"; tone = "muted";
        }} else if (pct >= 100) {{
          tone = "danger";
        }} else if (pct >= 75) {{
          tone = "warn";
        }}
        badge.className = "badge " + cls;
        badge.textContent = label;
        bar.className = "progress-bar " + tone;
        bar.style.width = pctBar.toFixed(1) + "%";

        checkThresholds(currentPct, currentCycle, currentName, currentRemaining);
      }}

      function refresh() {{
        btn.disabled = true;
        errEl.textContent = "";
        fetch(apiUrl, {{ cache: "no-store" }})
          .then(function (res) {{
            if (res.status === 429) {{
              throw new Error("Zu viele Anfragen. Bitte kurz warten.");
            }}
            if (!res.ok) {{
              throw new Error("Status konnte nicht geladen werden (" + res.status + ").");
            }}
            return res.json();
          }})
          .then(function (data) {{ apply(data); }})
          .catch(function (err) {{ errEl.textContent = err.message; }})
          .finally(function () {{ btn.disabled = false; }});
      }}

      updateNotifyButton();
      checkThresholds(currentPct, currentCycle, currentName, currentRemaining);
      btn.addEventListener("click", refresh);
      setInterval(refresh, 60000);
    }})();
  </script>
</body>
</html>"""


class StatusRequestHandler(BaseHTTPRequestHandler):
    manager: QuotaManager
    static_dir: Path
    rate_limiter: RateLimiter
    trusted_proxy_networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = _compile_trusted_proxies(
        DEFAULT_TRUSTED_PROXIES
    )

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'",
        )

    def _send_json(self, status: int, data: Any, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        for k, v in extra_headers or []:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _send_html(self, status: int, body: str, extra_headers: list[tuple[str, str]] | None = None) -> None:
        raw = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
        for k, v in extra_headers or []:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def _is_trusted_proxy(self) -> bool:
        if not self.client_address:
            return False
        raw_ip = str(self.client_address[0]).strip()
        try:
            addr = ipaddress.ip_address(raw_ip)
        except ValueError:
            return False
        return any(addr in net for net in self.trusted_proxy_networks)

    def _client_ip(self) -> str:
        peer_ip = self.client_address[0] if self.client_address else "local"
        if self._is_trusted_proxy():
            forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
            if forwarded:
                return forwarded
        return peer_ip

    def _check_rate_limit(self, is_api: bool) -> bool:
        allowed, retry_after = self.rate_limiter.allow(self._client_ip())
        if allowed:
            return True
        headers = [("Retry-After", str(retry_after))]
        if is_api:
            self._send_json(
                HTTPStatus.TOO_MANY_REQUESTS,
                {"error": "Zu viele Anfragen. Bitte kurz warten.", "retry_after": retry_after},
                extra_headers=headers,
            )
        else:
            self._send_html(
                HTTPStatus.TOO_MANY_REQUESTS,
                _render_message_page(
                    "Zu viele Anfragen",
                    "Zu viele Anfragen",
                    f"Bitte warte {retry_after} Sekunden und lade die Seite dann erneut.",
                ),
                extra_headers=headers,
            )
        return False

    def _reject_method(self) -> None:
        self._send_json(
            HTTPStatus.METHOD_NOT_ALLOWED,
            {"error": "Nur lesender Zugriff (GET) erlaubt."},
            extra_headers=[("Allow", "GET")],
        )

    def do_POST(self) -> None:
        self._reject_method()

    def do_PUT(self) -> None:
        self._reject_method()

    def do_DELETE(self) -> None:
        self._reject_method()

    def do_PATCH(self) -> None:
        self._reject_method()

    def do_GET(self) -> None:
        path = urllib.parse.urlparse(self.path).path

        if path == "/up":
            self._send_json(HTTPStatus.OK, {"status": "ok"})
            return

        if path in ("/favicon.svg", "/icon-192.png", "/icon-512.png"):
            asset_name = path.lstrip("/")
            asset_path = self.static_dir / asset_name
            if asset_path.is_file():
                content = asset_path.read_bytes()
                ctype = "image/svg+xml" if asset_name.endswith(".svg") else "image/png"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "public, max-age=86400")
                self._send_security_headers()
                self.end_headers()
                self.wfile.write(content)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Nicht gefunden."})
            return

        if path == "/sw.js":
            raw = _SERVICE_WORKER_JS.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Service-Worker-Allowed", "/")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(raw)
            return

        if path.startswith("/manifest/") and path.endswith(".webmanifest"):
            if not self._check_rate_limit(is_api=True):
                return
            raw_slug = path[len("/manifest/"):-len(".webmanifest")]
            slug = urllib.parse.unquote(raw_slug).strip("/").lower()
            if not slug or not _SLUG_PATH_RE.match(slug):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gruppe nicht gefunden."})
                return
            data = self.manager.get_public_rule_status(slug)
            if data is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gruppe nicht gefunden."})
                return
            manifest_raw = json.dumps(_build_manifest(data), ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
            self.send_header("Content-Length", str(len(manifest_raw)))
            self.send_header("Cache-Control", "no-cache")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(manifest_raw)
            return

        if path.startswith("/api/status/"):
            if not self._check_rate_limit(is_api=True):
                return
            slug = urllib.parse.unquote(path[len("/api/status/"):]).strip("/").lower()
            if not slug or not _SLUG_PATH_RE.match(slug):
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gruppe nicht gefunden."})
                return
            data = self.manager.get_public_rule_status(slug)
            if data is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Gruppe nicht gefunden."})
                return
            self._send_json(HTTPStatus.OK, data)
            return

        if path.startswith("/api/"):
            if not self._check_rate_limit(is_api=True):
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Endpoint nicht gefunden."})
            return

        if not self._check_rate_limit(is_api=False):
            return

        clean = path.strip("/")
        if clean == "":
            self._send_html(
                HTTPStatus.OK,
                _render_message_page(
                    "Datenlimit Status",
                    "Datenlimit Status",
                    "Bitte öffne deinen persönlichen Link, z.&nbsp;B. <code>/vitus</code>.",
                ),
            )
            return

        slug = urllib.parse.unquote(clean).lower()
        if not _SLUG_PATH_RE.match(slug):
            self._send_html(
                HTTPStatus.NOT_FOUND,
                _render_message_page(
                    "Nicht gefunden",
                    "Gruppe nicht gefunden",
                    "Diese Adresse existiert nicht. Bitte prüfe deinen Link.",
                ),
            )
            return

        data = self.manager.get_public_rule_status(slug)
        if data is None:
            self._send_html(
                HTTPStatus.NOT_FOUND,
                _render_message_page(
                    "Nicht gefunden",
                    "Gruppe nicht gefunden",
                    "Für diese Adresse wurde keine Gruppe gefunden.",
                ),
            )
            return

        self._send_html(HTTPStatus.OK, _render_status_page(data))


def create_status_server(
    host: str,
    port: int,
    manager: QuotaManager,
    static_dir: Path,
    rate_limit_max: int = 30,
    rate_limit_window_seconds: int = 60,
    trusted_proxies: tuple[str, ...] | list[str] = DEFAULT_TRUSTED_PROXIES,
) -> ThreadingHTTPServer:
    handler_cls = type(
        "BoundStatusRequestHandler",
        (StatusRequestHandler,),
        {
            "manager": manager,
            "static_dir": Path(static_dir),
            "rate_limiter": RateLimiter(
                max_requests=rate_limit_max,
                window_seconds=rate_limit_window_seconds,
            ),
            "trusted_proxy_networks": _compile_trusted_proxies(trusted_proxies),
        },
    )
    return ThreadingHTTPServer((host, port), handler_cls)
