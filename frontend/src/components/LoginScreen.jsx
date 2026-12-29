import React, { useState } from 'react';
import { api } from '../api.js';
import { EyeIcon, EyeOffIcon, LockIcon } from './Icons.jsx';

/**
 * Centered dark-mode login screen authenticating against `/api/auth/login`.
 */
export default function LoginScreen({ onLogin }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!email.trim() || !password) {
      setError('Bitte E-Mail-Adresse und Passwort eingeben.');
      return;
    }
    setBusy(true);
    setError('');
    try {
      const data = await api('/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          email: email.trim(),
          password,
        }),
      });
      if (data?.user) {
        onLogin(data.user);
      } else {
        setError('Anmeldung fehlgeschlagen.');
      }
    } catch (err) {
      setError(err.message || 'Anmeldung fehlgeschlagen.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card">
        <div className="login-header">
          <div className="login-icon" aria-hidden="true">
            <LockIcon />
          </div>
          <div>
            <h1>UniFi Limit Manager</h1>
            <p className="subtitle">Bitte anmelden, um Kontingente und Geräte zu verwalten.</p>
          </div>
        </div>

        <form className="modal-form" onSubmit={handleSubmit}>
          {error && (
            <div className="banner error" style={{ marginBottom: 0 }}>
              {error}
            </div>
          )}

          <div className="field">
            <label htmlFor="login-email">E-Mail</label>
            <input
              id="login-email"
              type="email"
              autoComplete="username"
              placeholder="admin@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              disabled={busy}
              required
            />
          </div>

          <div className="field">
            <label htmlFor="login-password">Passwort</label>
            <div className="input-with-btn">
              <input
                id="login-password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                placeholder="Passwort eingeben…"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={busy}
                autoFocus
                required
              />
              <button
                type="button"
                className="icon-btn"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? 'Passwort verbergen' : 'Passwort anzeigen'}
              >
                {showPassword ? <EyeOffIcon /> : <EyeIcon />}
              </button>
            </div>
          </div>

          <button type="submit" className="btn primary login-submit" disabled={busy}>
            {busy ? 'Melde an…' : 'Anmelden'}
          </button>
        </form>
      </div>
    </div>
  );
}
