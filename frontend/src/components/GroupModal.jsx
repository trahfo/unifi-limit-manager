import React, { useEffect, useState } from 'react';
import { normalizeMac } from '../utils/format.js';
import DeviceAutocomplete from './DeviceAutocomplete.jsx';
import { TrashIcon } from './Icons.jsx';
import Modal from './Modal.jsx';

/**
 * Reusable modal for creating or editing a quota group, including a Danger Zone delete flow.
 */
export default function GroupModal({
  open,
  mode,
  rule,
  clients,
  busy,
  onClose,
  onCreate,
  onUpdate,
  onDelete,
}) {
  const isEdit = mode === 'edit' && Boolean(rule);
  const [name, setName] = useState('');
  const [slug, setSlug] = useState('');
  const [dailyLimitMb, setDailyLimitMb] = useState(500);
  const [resetTime, setResetTime] = useState('05:00');
  const [enabled, setEnabled] = useState(true);
  const [draftDevices, setDraftDevices] = useState([]);
  const [devInput, setDevInput] = useState('');
  const [devMac, setDevMac] = useState('');
  const [localError, setLocalError] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);

  useEffect(() => {
    if (!open) return;
    setLocalError('');
    setConfirmDelete(false);
    setDevInput('');
    setDevMac('');
    if (isEdit && rule) {
      setName(rule.name || '');
      setSlug(rule.slug || '');
      setDailyLimitMb(rule.daily_limit_mb ?? 500);
      setResetTime(rule.reset_time || '05:00');
      setEnabled(Boolean(rule.enabled));
      setDraftDevices([]);
    } else {
      setName('');
      setSlug('');
      setDailyLimitMb(500);
      setResetTime('05:00');
      setEnabled(true);
      setDraftDevices([]);
    }
  }, [open, isEdit, rule]);

  const addDraftDevice = () => {
    const val = devInput.trim();
    if (!val) return;
    if (draftDevices.some((d) => d.device_name.toLowerCase() === val.toLowerCase())) {
      setDevInput('');
      setDevMac('');
      return;
    }
    setDraftDevices((prev) => [...prev, { device_name: val, mac: devMac.trim() }]);
    setDevInput('');
    setDevMac('');
    setLocalError('');
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLocalError('');

    if (isEdit) {
      if (!name.trim()) {
        setLocalError('Gruppenname darf nicht leer sein.');
        return;
      }
      const ok = await onUpdate(rule.id, {
        name: name.trim(),
        slug: slug.trim(),
        daily_limit_mb: Number(dailyLimitMb),
        reset_time: resetTime,
        enabled: Boolean(enabled),
      });
      if (ok) onClose();
      return;
    }

    const devicesToSave = [...draftDevices];
    if (devInput.trim()) {
      devicesToSave.push({ device_name: devInput.trim(), mac: devMac.trim() });
    }
    if (devicesToSave.length === 0) {
      setLocalError('Bitte mindestens ein Gerät zur Gruppe hinzufügen.');
      return;
    }
    const groupName = name.trim() || devicesToSave[0].device_name;
    const ok = await onCreate({
      name: groupName,
      slug: slug.trim(),
      devices: devicesToSave,
      daily_limit_mb: Number(dailyLimitMb),
      reset_time: resetTime,
      enabled: true,
    });
    if (ok) onClose();
  };

  const handleConfirmDelete = async () => {
    const ok = await onDelete(rule.id);
    if (ok) onClose();
  };

  return (
    <Modal
      open={open}
      title={isEdit ? `Gruppe bearbeiten: ${rule.name}` : 'Neue Gruppe erstellen'}
      accent="#a855f7"
      onClose={onClose}
    >
      <form className="modal-form" onSubmit={handleSubmit}>
        {localError && <div className="banner error" style={{ marginBottom: 0 }}>{localError}</div>}

        <div className="form-grid">
          <div className="field">
            <label>Gruppenname</label>
            <input
              type="text"
              placeholder="z. B. Rosi (MBP + Handy)"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required={isEdit}
            />
          </div>
          <div className="field">
            <label>Gemeinsames Tageslimit (MB)</label>
            <input
              type="number"
              min="1"
              value={dailyLimitMb}
              onChange={(e) => setDailyLimitMb(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label>Reset-Zeitpunkt</label>
            <input
              type="time"
              value={resetTime}
              onChange={(e) => setResetTime(e.target.value)}
              required
            />
          </div>
          <div className="field">
            <label>Status-URL Slug (optional)</label>
            <input
              type="text"
              placeholder="automatisch, z. B. vitus"
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
            />
          </div>
        </div>

        {!isEdit ? (
          <div className="field">
            <label>Geräte zur Gruppe hinzufügen</label>
            <div className="add-device-inline" style={{ marginTop: 2 }}>
              <DeviceAutocomplete
                clients={clients}
                value={devInput}
                placeholder="Name, IP oder MAC suchen (z. B. B6:66:EF:60:FD:31)"
                onChange={(val) => {
                  setDevInput(val);
                  const qMac = normalizeMac(val);
                  const exact = clients.find(
                    (c) =>
                      c.display_name.toLowerCase() === val.trim().toLowerCase() ||
                      (qMac.length === 12 && normalizeMac(c.mac) === qMac)
                  );
                  setDevMac(exact ? exact.mac : '');
                }}
                onSelect={(client) => {
                  setDevInput(client.display_name);
                  setDevMac(client.mac);
                }}
                onEnterWithoutSelection={addDraftDevice}
              />
              <button className="btn" type="button" onClick={addDraftDevice} disabled={!devInput.trim()}>
                + Gerät
              </button>
            </div>
            {draftDevices.length > 0 && (
              <div className="chips">
                {draftDevices.map((d) => (
                  <span className="chip" key={d.device_name}>
                    {d.device_name}
                    <button
                      type="button"
                      onClick={() =>
                        setDraftDevices((prev) => prev.filter((x) => x.device_name !== d.device_name))
                      }
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>
        ) : (
          <label className="toggle">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
            />
            Überwachung aktiv
          </label>
        )}

        <div className="modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>
            Abbrechen
          </button>
          <button type="submit" className="btn primary" disabled={busy}>
            {busy ? 'Speichere…' : isEdit ? 'Änderungen speichern' : 'Gruppe erstellen'}
          </button>
        </div>

        {isEdit && (
          <div className="danger-zone">
            <div className="danger-zone-title">
              <TrashIcon />
              <span>Danger Zone</span>
            </div>
            {!confirmDelete ? (
              <div className="danger-zone-row">
                <span className="meta">
                  Löscht diese Gruppe dauerhaft inkl. Verlaufsstatistik. Gesperrte Geräte werden entsperrt.
                </span>
                <button
                  type="button"
                  className="btn sm danger"
                  onClick={() => setConfirmDelete(true)}
                  disabled={busy}
                >
                  Gruppe löschen
                </button>
              </div>
            ) : (
              <div className="danger-zone-row">
                <span className="meta" style={{ color: '#fca5a5' }}>
                  Gruppe „{rule.name}“ wirklich unwiderruflich löschen?
                </span>
                <div className="btn-group">
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => setConfirmDelete(false)}
                    disabled={busy}
                  >
                    Abbrechen
                  </button>
                  <button
                    type="button"
                    className="btn sm danger-solid"
                    onClick={handleConfirmDelete}
                    disabled={busy}
                  >
                    Endgültig löschen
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
