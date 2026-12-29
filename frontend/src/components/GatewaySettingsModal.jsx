import React, { useEffect, useState } from 'react';
import { fmtInterval } from '../utils/format.js';
import { EyeIcon, EyeOffIcon } from './Icons.jsx';
import Modal from './Modal.jsx';

/**
 * Modal for configuring UniFi Gateway connection details, API key, polling interval, and Dry-Run test mode.
 */
export default function GatewaySettingsModal({ open, state, busy, onClose, onSave }) {
  const [apiKey, setApiKey] = useState('');
  const [showKey, setShowKey] = useState(false);
  const [host, setHost] = useState('');
  const [port, setPort] = useState(443);
  const [site, setSite] = useState('default');
  const [pollIntervalSeconds, setPollIntervalSeconds] = useState(300);
  const [dryRun, setDryRun] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);

  useEffect(() => {
    if (open && state) {
      setApiKey('');
      setShowKey(false);
      setHost(state.unifi_host_raw || '192.168.1.1');
      setPort(state.unifi_port || 443);
      setSite(state.unifi_site || 'default');
      setPollIntervalSeconds(state.settings?.poll_interval_seconds ?? 300);
      setDryRun(Boolean(state.settings?.dry_run));
      setConfirmClear(false);
    }
  }, [open, state]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const clampedInterval = Math.max(30, Math.min(3600, Math.round(Number(pollIntervalSeconds) || 300)));
    const payload = {
      dry_run: Boolean(dryRun),
      unifi_host: host.trim(),
      unifi_port: Number(port),
      unifi_site: site.trim(),
      poll_interval_seconds: clampedInterval,
    };
    if (apiKey.trim()) {
      payload.unifi_api_key = apiKey.trim();
    }
    const ok = await onSave(payload);
    if (ok) onClose();
  };

  const handleClearKey = async () => {
    const ok = await onSave({ unifi_api_key: '' });
    if (ok) {
      setConfirmClear(false);
      onClose();
    }
  };

  const sourceLabel =
    state?.api_key_source === 'saved'
      ? `Gespeichert (${state.api_key_hint || '••••'})`
      : state?.api_key_source === 'env'
      ? `Aus Umgebung (${state.api_key_hint || '••••'})`
      : 'Nicht gesetzt';

  return (
    <Modal open={open} title="UniFi Gateway Einstellungen" accent="#10b981" onClose={onClose}>
      <form className="modal-form" onSubmit={handleSubmit}>
        <div className="info-row">
          <span className="meta">Aktueller API-Key-Status:</span>
          <span className={`badge ${state?.api_key_set ? 'ok' : 'danger'}`}>{sourceLabel}</span>
        </div>

        <div className="field">
          <label>UNIFI_API_KEY {state?.api_key_set ? '(leer lassen, um bestehenden zu behalten)' : ''}</label>
          <div className="input-with-btn">
            <input
              type={showKey ? 'text' : 'password'}
              placeholder={state?.api_key_set ? 'Neuen API-Key eingeben…' : 'UniFi Integration API-Key einfügen'}
              value={apiKey}
              autoComplete="off"
              onChange={(e) => setApiKey(e.target.value)}
            />
            <button
              type="button"
              className="icon-btn"
              onClick={() => setShowKey((v) => !v)}
              aria-label={showKey ? 'API-Key verbergen' : 'API-Key anzeigen'}
            >
              {showKey ? <EyeOffIcon /> : <EyeIcon />}
            </button>
          </div>
          <span className="field-hint">
            Wird lokal in der SQLite-Datenbank gespeichert und überlebt Neustarts. Der gespeicherte Key wird nie im Klartext an den Browser zurückgegeben.
          </span>
        </div>

        <div className="form-grid">
          <div className="field">
            <label>Host / IP</label>
            <input
              type="text"
              value={host}
              onChange={(e) => setHost(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label>Port</label>
            <input
              type="number"
              min="1"
              max="65535"
              value={port}
              onChange={(e) => setPort(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label>Site</label>
            <input
              type="text"
              value={site}
              onChange={(e) => setSite(e.target.value)}
              required
            />
          </div>
        </div>

        <div className="field">
          <label htmlFor="gateway-poll-interval">Prüfintervall (Sekunden)</label>
          <input
            id="gateway-poll-interval"
            type="number"
            min="30"
            max="3600"
            step="10"
            value={pollIntervalSeconds}
            onChange={(e) => setPollIntervalSeconds(e.target.value)}
            required
          />
          <span className="field-hint">
            Standard: 300 Sek. (5 Min.). Aktuell gewählt: <strong>{fmtInterval(pollIntervalSeconds)}</strong> ({pollIntervalSeconds} Sek., Bereich 30–3600 Sek.).
          </span>
        </div>

        <div className="gateway-toggle-box">
          <label className="toggle">
            <input
              type="checkbox"
              checked={dryRun}
              onChange={(e) => setDryRun(e.target.checked)}
              disabled={busy}
            />
            <span>Test-Modus (Dry-Run)</span>
          </label>
          <span className="field-hint">
            Im Test-Modus wird der Verbrauch live gemessen, aber es werden keine echten Sperr- oder Entsperrbefehle an das UniFi Gateway gesendet.
          </span>
        </div>

        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Abbrechen
          </button>
          <button type="submit" className="btn primary" disabled={busy}>
            {busy ? 'Speichere…' : 'Speichern & prüfen'}
          </button>
        </div>

        {state?.api_key_source === 'saved' && (
          <div className="danger-zone">
            <div className="danger-zone-title">Gespeicherten API-Key entfernen</div>
            {!confirmClear ? (
              <div className="danger-zone-row">
                <span className="meta">Löscht den im Dateisystem gespeicherten Key (fällt ggf. auf ENV zurück).</span>
                <button
                  type="button"
                  className="btn sm danger"
                  onClick={() => setConfirmClear(true)}
                  disabled={busy}
                >
                  Key zurücksetzen
                </button>
              </div>
            ) : (
              <div className="danger-zone-row">
                <span className="meta" style={{ color: '#fca5a5' }}>Wirklich entfernen?</span>
                <div className="btn-group">
                  <button type="button" className="btn sm" onClick={() => setConfirmClear(false)} disabled={busy}>
                    Abbrechen
                  </button>
                  <button type="button" className="btn sm danger" onClick={handleClearKey} disabled={busy}>
                    Entfernen
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </form>
    </Modal>
  );
}
