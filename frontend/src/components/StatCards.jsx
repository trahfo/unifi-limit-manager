import React from 'react';
import { fmtCountdown, fmtInterval, fmtTime } from '../utils/format.js';
import { CogIcon, PlusIcon, RefreshIcon, TimerIcon } from './Icons.jsx';

/**
 * Top 4 signature-color KPI stat cards with quick-action CTAs and live countdown bar.
 */
export default function StatCards({
  state,
  status,
  rules,
  totalDevices,
  polling,
  busy,
  remainingMs,
  progressPct,
  intervalSeconds,
  onOpenGateway,
  onPoll,
  onOpenInterval,
  onOpenCreateGroup,
}) {
  return (
    <div className="status-bar">
      <div className="stat-card stat-card--gateway">
        <div className="stat-card-body">
          <div className="stat-label">UniFi Gateway</div>
          <div className="stat-value">
            <span className={`dot ${status.unifi_connected ? 'ok' : 'danger'}`} />
            <span className="stat-value-text">
              {status.unifi_connected ? `Verbunden (${state.unifi_host})` : 'Nicht erreichbar'}
            </span>
          </div>
          <div className="stat-sub">
            API-Key: {state.api_key_set ? `Gesetzt (${state.api_key_hint})` : 'Fehlt'}
          </div>
        </div>
        <button
          type="button"
          className="stat-cta"
          onClick={onOpenGateway}
          title="UniFi Gateway & API-Key konfigurieren"
          aria-label="UniFi Gateway & API-Key konfigurieren"
        >
          <CogIcon />
        </button>
      </div>

      <div className="stat-card stat-card--last-poll">
        <div className="stat-card-body">
          <div className="stat-label">Letzte Prüfung</div>
          <div className="stat-value">{fmtTime(status.last_poll_at)}</div>
          <div className="stat-sub">{polling ? 'Prüfe UniFi…' : 'Jetzt manuell prüfen'}</div>
        </div>
        <button
          type="button"
          className="stat-cta"
          onClick={onPoll}
          disabled={busy || polling}
          title="Jetzt prüfen"
          aria-label="Jetzt prüfen"
        >
          <RefreshIcon spinning={polling} />
        </button>
      </div>

      <div className="stat-card stat-card--next-poll">
        <div className="stat-card-body">
          <div className="stat-label">Nächste Prüfung</div>
          <div className="stat-value">
            <span>{fmtTime(status.next_poll_at)}</span>
          </div>
          <div className="stat-sub">
            in {fmtCountdown(remainingMs)} · Intervall {fmtInterval(intervalSeconds)}
          </div>
        </div>
        <button
          type="button"
          className="stat-cta"
          onClick={onOpenInterval}
          title="Prüfintervall ändern"
          aria-label="Prüfintervall ändern"
        >
          <TimerIcon />
        </button>
        <div className="stat-countdown-track" aria-hidden="true">
          <div
            className="stat-countdown-bar"
            style={{ width: `${progressPct}%` }}
          />
        </div>
      </div>

      <div className="stat-card stat-card--groups">
        <div className="stat-card-body">
          <div className="stat-label">Gruppen / Geräte</div>
          <div className="stat-value">
            {rules.length} {rules.length === 1 ? 'Gruppe' : 'Gruppen'} · {totalDevices}{' '}
            {totalDevices === 1 ? 'Gerät' : 'Geräte'}
          </div>
          <div className="stat-sub">Neue Gruppe anlegen</div>
        </div>
        <button
          type="button"
          className="stat-cta"
          onClick={onOpenCreateGroup}
          title="Gruppe hinzufügen"
          aria-label="Gruppe hinzufügen"
        >
          <PlusIcon />
        </button>
      </div>
    </div>
  );
}
