import React, { useState } from 'react';
import { fmtMB, fmtTime, normalizeMac } from '../utils/format.js';
import DailyUsageChart from './DailyUsageChart.jsx';
import DeviceAutocomplete from './DeviceAutocomplete.jsx';

/**
 * Dashboard card for a single quota group with device management, daily usage chart, and bonus controls.
 */
export default function GroupCard({
  rule,
  clients,
  onBonus,
  onEdit,
  onAddDevice,
  onRemoveDevice,
  busy,
}) {
  const [customBonus, setCustomBonus] = useState('');
  const [addDevInput, setAddDevInput] = useState('');
  const [addDevMac, setAddDevMac] = useState('');

  const pct = Math.min(100, Number(rule.percent_used || 0));
  const tone = rule.is_blocked || pct >= 100 ? 'danger' : pct >= 75 ? 'warn' : 'ok';

  const handleCustomBonus = async (e) => {
    e.preventDefault();
    const val = Number(customBonus);
    if (!Number.isFinite(val) || val === 0) return;
    await onBonus(rule.id, { add_mb: val });
    setCustomBonus('');
  };

  const handleAddDevice = async (e) => {
    e.preventDefault();
    if (!addDevInput.trim()) return;
    await onAddDevice(rule.id, {
      device_name: addDevInput.trim(),
      mac: addDevMac.trim(),
    });
    setAddDevInput('');
    setAddDevMac('');
  };

  return (
    <div className={`card ${rule.is_blocked ? 'blocked' : ''}`}>
      <div className="card-top">
        <div>
          <div className="device-title">
            <h3>{rule.name}</h3>
            {rule.is_blocked ? (
              <span className="badge danger">
                Gesperrt ({rule.blocked_count}/{rule.device_count})
              </span>
            ) : rule.enabled ? (
              <span className="badge ok">Aktiv</span>
            ) : (
              <span className="badge muted">Pausiert</span>
            )}
            <span className={`badge ${rule.online ? 'ok' : 'muted'}`}>
              {rule.online_count}/{rule.device_count} Online
            </span>
          </div>
          <div className="meta">
            Gemeinsames Tageslimit für {rule.device_count}{' '}
            {rule.device_count === 1 ? 'Gerät' : 'Geräte'}
            {rule.slug ? (
              <>
                {' · Status-URL: '}
                <code className="slug-badge">/{rule.slug}</code>
              </>
            ) : null}
          </div>
        </div>
        <div className="btn-group">
          <button className="btn sm" onClick={() => onEdit(rule)} disabled={busy}>
            Bearbeiten
          </button>
        </div>
      </div>

      <div className="progress-wrap">
        <div className={`progress-bar ${tone}`} style={{ width: `${pct}%` }} />
      </div>

      <div className="quota-metrics">
        <div className="metric">
          <div className="metric-label">Gesamt verbraucht (Up+Down)</div>
          <div className="metric-value">
            {fmtMB(rule.used_mb)} ({rule.percent_used}%)
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">Tageslimit + Bonus</div>
          <div className="metric-value">
            {fmtMB(rule.daily_limit_mb)}
            {rule.bonus_mb > 0 ? ` + ${fmtMB(rule.bonus_mb)}` : ''}
          </div>
        </div>
        <div className="metric">
          <div className="metric-label">Verbleibend</div>
          <div className="metric-value">{fmtMB(rule.remaining_mb)}</div>
        </div>
        <div className="metric">
          <div className="metric-label">Reset um {rule.reset_time}</div>
          <div className="metric-value">{fmtTime(rule.next_reset_at)}</div>
        </div>
      </div>

      <div className="devices-box">
        <div className="devices-header">Geräte in dieser Gruppe</div>
        {rule.devices.length === 0 ? (
          <div className="meta">Keine Geräte zugewiesen.</div>
        ) : (
          <div className="devices-list">
            {rule.devices.map((dev) => (
              <div className="device-row" key={`${dev.mac || dev.device_name}`}>
                <div className="device-row-main">
                  <span className={`dot ${dev.is_blocked ? 'danger' : dev.online ? 'ok' : 'muted'}`} />
                  <strong>{dev.device_name}</strong>
                  <span className="device-row-meta">
                    <code>{dev.mac || 'wird gesucht'}</code>
                    {dev.last_seen_ip ? ` · ${dev.last_seen_ip}` : ''}
                    {dev.last_seen_essid ? ` · ${dev.last_seen_essid}` : ''}
                  </span>
                </div>
                <div className="device-row-right">
                  <span className="device-row-usage">{fmtMB(dev.used_mb)}</span>
                  {dev.is_blocked && <span className="badge danger">Gesperrt</span>}
                  <button
                    className="btn sm danger"
                    title="Gerät aus Gruppe entfernen"
                    onClick={() =>
                      onRemoveDevice(rule.id, {
                        mac: dev.mac,
                        device_name: dev.device_name,
                      })
                    }
                    disabled={busy}
                  >
                    ×
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}

        <form className="add-device-inline" onSubmit={handleAddDevice}>
          <DeviceAutocomplete
            clients={clients}
            value={addDevInput}
            placeholder="+ Name, IP oder MAC suchen (z. B. B6:66:EF:60:FD:31)"
            onChange={(val) => {
              setAddDevInput(val);
              const qMac = normalizeMac(val);
              const exact = clients.find(
                (c) =>
                  c.display_name.toLowerCase() === val.trim().toLowerCase() ||
                  (qMac.length === 12 && normalizeMac(c.mac) === qMac)
              );
              setAddDevMac(exact ? exact.mac : '');
            }}
            onSelect={(client) => {
              setAddDevInput(client.display_name);
              setAddDevMac(client.mac);
            }}
          />
          <button className="btn sm primary" type="submit" disabled={busy || !addDevInput.trim()}>
            Hinzufügen
          </button>
        </form>
      </div>

      <DailyUsageChart rule={rule} />

      <div className="bonus-row">
        <span className="bonus-label">Bonus MB für Gruppe nachtragen:</span>
        {[100, 250, 500].map((mb) => (
          <button
            key={mb}
            className="btn sm"
            onClick={() => onBonus(rule.id, { add_mb: mb })}
            disabled={busy}
          >
            +{mb} MB
          </button>
        ))}
        <form className="custom-bonus" onSubmit={handleCustomBonus}>
          <input
            className="small-input"
            type="number"
            min="1"
            step="10"
            placeholder="MB"
            value={customBonus}
            onChange={(e) => setCustomBonus(e.target.value)}
          />
          <button className="btn sm primary" type="submit" disabled={busy || !customBonus}>
            Hinzufügen
          </button>
        </form>
      </div>
    </div>
  );
}
