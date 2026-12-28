import React, { useEffect, useState } from 'react';
import { api } from '../api.js';
import { EyeIcon, EyeOffIcon, LogOutIcon } from './Icons.jsx';
import Modal from './Modal.jsx';

/**
 * Account modal showing the signed-in user, password update form, and logout button.
 */
export default function AccountModal({ open, user, onClose, onUserUpdated, onLogout }) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showCurrent, setShowCurrent] = useState(false);
  const [showNew, setShowNew] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  useEffect(() => {
    if (open) {
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setShowCurrent(false);
      setShowNew(false);
      setError('');
      setSuccess('');
    }
  }, [open]);

  const handlePasswordSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setSuccess('');

    if (!currentPassword) {
      setError('Bitte das aktuelle Passwort eingeben.');
      return;
    }
    if (newPassword.length < 8) {
      setError('Das neue Passwort muss mindestens 8 Zeichen lang sein.');
      return;
    }
    if (newPassword !== confirmPassword) {
      setError('Die neuen Passwörter stimmen nicht überein.');
      return;
    }

    setBusy(true);
    try {
      const data = await api('/auth/password', {
        method: 'POST',
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setSuccess('Passwort wurde erfolgreich geändert.');
      if (data?.user && onUserUpdated) {
        onUserUpdated(data.user);
      }
    } catch (err) {
      setError(err.message || 'Passwort konnte nicht geändert werden.');
    } finally {
      setBusy(false);
    }
  };

  const handleLogout = async () => {
    setBusy(true);
    setError('');
    try {
      await api('/auth/logout', { method: 'POST', body: '{}' });
    } catch {
      // Clear local session state even if the server session already expired.
    } finally {
      setBusy(false);
      onClose();
      onLogout();
    }
  };

  return (
    <Modal open={open} title="Konto & Sicherheit" accent="#3b82f6" onClose={onClose}>
      <div className="modal-form">
        <div className="info-row">
          <span className="meta">Angemeldet als</span>
          <strong>{user?.email || '—'}</strong>
        </div>

        {user?.must_change_password && (
          <div className="banner" style={{ marginBottom: 0 }}>
            <strong>Standard-Passwort aktiv:</strong> Bitte ändere jetzt dein Passwort, um den Zugang abzusichern.
          </div>
        )}

        <form className="modal-form" onSubmit={handlePasswordSubmit}>
          <div className="devices-header" style={{ marginBottom: 0 }}>
            Passwort ändern
          </div>

          {error && (
            <div className="banner error" style={{ marginBottom: 0 }}>
              {error}
            </div>
          )}
          {success && (
            <div className="banner ok" style={{ marginBottom: 0 }}>
              {success}
            </div>
          )}

          <div className="field">
            <label htmlFor="acc-current-pw">Aktuelles Passwort</label>
            <div className="input-with-btn">
              <input
                id="acc-current-pw"
                type={showCurrent ? 'text' : 'password'}
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                disabled={busy}
                required
              />
              <button
                type="button"
                className="icon-btn"
                onClick={() => setShowCurrent((v) => !v)}
                aria-label={showCurrent ? 'Aktuelles Passwort verbergen' : 'Aktuelles Passwort anzeigen'}
              >
                {showCurrent ? <EyeOffIcon /> : <EyeIcon />}
              </button>
            </div>
          </div>

          <div className="field">
            <label htmlFor="acc-new-pw">Neues Passwort (mind. 8 Zeichen)</label>
            <div className="input-with-btn">
              <input
                id="acc-new-pw"
                type={showNew ? 'text' : 'password'}
                autoComplete="new-password"
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                disabled={busy}
                required
              />
              <button
                type="button"
                className="icon-btn"
                onClick={() => setShowNew((v) => !v)}
                aria-label={showNew ? 'Neues Passwort verbergen' : 'Neues Passwort anzeigen'}
              >
                {showNew ? <EyeOffIcon /> : <EyeIcon />}
              </button>
            </div>
          </div>

          <div className="field">
            <label htmlFor="acc-confirm-pw">Neues Passwort bestätigen</label>
            <input
              id="acc-confirm-pw"
              type={showNew ? 'text' : 'password'}
              autoComplete="new-password"
              minLength={8}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              disabled={busy}
              required
            />
          </div>

          <div className="modal-actions">
            <button type="submit" className="btn primary" disabled={busy}>
              {busy ? 'Speichere…' : 'Passwort ändern'}
            </button>
          </div>
        </form>

        <div className="account-footer">
          <button
            type="button"
            className="btn danger account-logout-btn"
            onClick={handleLogout}
            disabled={busy}
          >
            <LogOutIcon />
            <span>Abmelden</span>
          </button>
        </div>
      </div>
    </Modal>
  );
}
