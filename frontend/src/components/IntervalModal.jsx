import React, { useEffect, useState } from 'react';
import { INTERVAL_PRESETS, fmtInterval } from '../utils/format.js';
import Modal from './Modal.jsx';

/**
 * Modal for selecting the UniFi polling interval via presets or custom seconds (30..3600).
 */
export default function IntervalModal({ open, currentSeconds, busy, onClose, onSave }) {
  const [seconds, setSeconds] = useState(currentSeconds || 300);

  useEffect(() => {
    if (open) {
      setSeconds(currentSeconds || 300);
    }
  }, [open, currentSeconds]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const clamped = Math.max(30, Math.min(3600, Math.round(Number(seconds) || 300)));
    const ok = await onSave({ poll_interval_seconds: clamped });
    if (ok) onClose();
  };

  return (
    <Modal open={open} title="Prüfintervall anpassen" accent="#f59e0b" onClose={onClose}>
      <form className="modal-form" onSubmit={handleSubmit}>
        <div className="field">
          <label>Schnellauswahl</label>
          <div className="preset-grid">
            {INTERVAL_PRESETS.map((p) => (
              <button
                key={p.seconds}
                type="button"
                className={`btn sm ${Number(seconds) === p.seconds ? 'primary' : ''}`}
                onClick={() => setSeconds(p.seconds)}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>

        <div className="field">
          <label>Benutzerdefiniert (Sekunden, 30–3600)</label>
          <input
            type="number"
            min="30"
            max="3600"
            step="10"
            value={seconds}
            onChange={(e) => setSeconds(e.target.value)}
            required
          />
          <span className="field-hint">
            Aktuell gewählt: <strong>{fmtInterval(seconds)}</strong> ({seconds} Sek.). Nach dem Speichern startet der Countdown neu.
          </span>
        </div>

        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Abbrechen
          </button>
          <button type="submit" className="btn primary" disabled={busy}>
            {busy ? 'Speichere…' : 'Übernehmen'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
