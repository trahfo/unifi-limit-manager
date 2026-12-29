import React, { useEffect, useMemo, useState } from 'react';
import { api } from '../api.js';
import { CheckIcon, EyeIcon, EyeOffIcon } from './Icons.jsx';
import Modal from './Modal.jsx';

function getPasswordChecks(pw) {
  return [
    { key: 'length', label: 'Mindestens 8 Zeichen', met: pw.length >= 8 },
    { key: 'digit', label: 'Mindestens eine Zahl (0–9)', met: /\d/.test(pw) },
    { key: 'special', label: 'Mindestens ein Sonderzeichen (z. B. !@#$%)', met: /[^A-Za-z0-9\s]/.test(pw) },
  ];
}

/**
 * Modal for changing the signed-in user's email address or password.
 * mode: 'email' | 'password'
 */
export default function AccountModal({ open, mode = 'password', user, onClose, onUserUpdated }) {
  const [newEmail, setNewEmail] = useState('');
  const [emailPassword, setEmailPassword] = useState('');
  const [showEmailPw, setShowEmailPw] = useState(false);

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
      setNewEmail('');
      setEmailPassword('');
      setShowEmailPw(false);

      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setShowCurrent(false);
      setShowNew(false);

      setBusy(false);
      setError('');
      setSuccess('');
    }
  }, [open, mode]);

  const passwordChecks = useMemo(() => getPasswordChecks(newPassword), [newPassword]);
  const allPasswordRulesMet = passwordChecks.every((c) => c.met);
  const passwordsMatch = newPassword.length > 0 && confirmPassword === newPassword;

  const handleEmailSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setSuccess('');

    const trimmedEmail = newEmail.trim().toLowerCase();
    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setError('Bitte eine gültige E-Mail-Adresse eingeben.');
      return;
    }
    if (trimmedEmail === (user?.email || '').toLowerCase()) {
      setError('Die neue E-Mail-Adresse entspricht der aktuellen.');
      return;
    }
    if (!emailPassword) {
      setError('Bitte das aktuelle Passwort zur Bestätigung eingeben.');
      return;
    }

    setBusy(true);
    try {
      const data = await api('/auth/email', {
        method: 'POST',
        body: JSON.stringify({
          new_email: trimmedEmail,
          current_password: emailPassword,
        }),
      });
      setNewEmail('');
      setEmailPassword('');
      setSuccess('E-Mail-Adresse wurde erfolgreich geändert.');
      if (data?.user && onUserUpdated) {
        onUserUpdated(data.user);
      }
    } catch (err) {
      setError(err.message || 'E-Mail-Adresse konnte nicht geändert werden.');
    } finally {
      setBusy(false);
    }
  };

  const handlePasswordSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setSuccess('');

    if (!currentPassword) {
      setError('Bitte das aktuelle Passwort eingeben.');
      return;
    }
    if (!allPasswordRulesMet) {
      setError('Das neue Passwort erfüllt noch nicht alle Anforderungen.');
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

  const title = mode === 'email' ? 'E-Mail-Adresse ändern' : 'Passwort ändern';

  return (
    <Modal open={open} title={title} accent="#3b82f6" onClose={onClose}>
      {mode === 'email' ? (
        <form className="modal-form" onSubmit={handleEmailSubmit}>
          <div className="info-row">
            <span className="meta">Aktuelle E-Mail</span>
            <strong>{user?.email || '—'}</strong>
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
            <label htmlFor="acc-new-email">Neue E-Mail-Adresse</label>
            <input
              id="acc-new-email"
              type="email"
              autoComplete="email"
              placeholder={user?.email || 'name@example.com'}
              value={newEmail}
              onChange={(e) => setNewEmail(e.target.value)}
              disabled={busy}
              required
              autoFocus
            />
          </div>

          <div className="field">
            <label htmlFor="acc-email-pw">Aktuelles Passwort (Bestätigung)</label>
            <div className="input-with-btn">
              <input
                id="acc-email-pw"
                type={showEmailPw ? 'text' : 'password'}
                autoComplete="current-password"
                value={emailPassword}
                onChange={(e) => setEmailPassword(e.target.value)}
                disabled={busy}
                required
              />
              <button
                type="button"
                className="icon-btn"
                onClick={() => setShowEmailPw((v) => !v)}
                aria-label={showEmailPw ? 'Passwort verbergen' : 'Passwort anzeigen'}
              >
                {showEmailPw ? <EyeOffIcon /> : <EyeIcon />}
              </button>
            </div>
          </div>

          <div className="modal-actions">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Abbrechen
            </button>
            <button type="submit" className="btn primary" disabled={busy}>
              {busy ? 'Speichere…' : 'E-Mail ändern'}
            </button>
          </div>
        </form>
      ) : (
        <form className="modal-form" onSubmit={handlePasswordSubmit}>
          {user?.must_change_password && (
            <div className="banner" style={{ marginBottom: 0 }}>
              <strong>Standard-Passwort aktiv:</strong> Bitte ändere jetzt dein Passwort, um den Zugang abzusichern.
            </div>
          )}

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
                autoFocus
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
            <label htmlFor="acc-new-pw">Neues Passwort</label>
            <div className="input-with-btn">
              <input
                id="acc-new-pw"
                type={showNew ? 'text' : 'password'}
                autoComplete="new-password"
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

            <ul className="pw-rules" aria-live="polite">
              {passwordChecks.map((rule) => (
                <li key={rule.key} className={`pw-rule${rule.met ? ' met' : ''}`}>
                  <span className="pw-rule-icon">
                    {rule.met ? <CheckIcon /> : <span className="pw-rule-dot" />}
                  </span>
                  <span>{rule.label}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="field">
            <label htmlFor="acc-confirm-pw">Neues Passwort bestätigen</label>
            <input
              id="acc-confirm-pw"
              type={showNew ? 'text' : 'password'}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              disabled={busy}
              required
            />
            {confirmPassword.length > 0 && (
              <span className={`pw-match-hint${passwordsMatch ? ' met' : ' mismatch'}`}>
                {passwordsMatch ? 'Passwörter stimmen überein.' : 'Passwörter stimmen nicht überein.'}
              </span>
            )}
          </div>

          <div className="modal-actions">
            <button type="button" className="btn" onClick={onClose} disabled={busy}>
              Abbrechen
            </button>
            <button
              type="submit"
              className="btn primary"
              disabled={busy || !currentPassword || !allPasswordRulesMet || !passwordsMatch}
            >
              {busy ? 'Speichere…' : 'Passwort ändern'}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
