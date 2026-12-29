import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, setUnauthorizedHandler } from './api.js';
import AccountMenu from './components/AccountMenu.jsx';
import AccountModal from './components/AccountModal.jsx';
import GatewaySettingsModal from './components/GatewaySettingsModal.jsx';
import GroupCard from './components/GroupCard.jsx';
import GroupModal from './components/GroupModal.jsx';
import IntervalModal from './components/IntervalModal.jsx';
import LoginScreen from './components/LoginScreen.jsx';
import StatCards from './components/StatCards.jsx';
import { fmtTime } from './utils/format.js';
import pkg from '../package.json';

const APP_VERSION = pkg.version;

export default function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [user, setUser] = useState(null);

  const [state, setState] = useState(null);
  const [clients, setClients] = useState([]);
  const [busy, setBusy] = useState(false);
  const [polling, setPolling] = useState(false);
  const [error, setError] = useState('');
  const [nowMs, setNowMs] = useState(() => Date.now());

  const [gatewayModalOpen, setGatewayModalOpen] = useState(false);
  const [intervalModalOpen, setIntervalModalOpen] = useState(false);
  const [accountModal, setAccountModal] = useState({ open: false, mode: 'password' });
  const [groupModal, setGroupModal] = useState({ open: false, mode: 'create', ruleId: null });

  const autoRefreshKeyRef = useRef(null);

  const clearSession = useCallback(() => {
    setUser(null);
    setState(null);
    setClients([]);
    setError('');
    setGatewayModalOpen(false);
    setIntervalModalOpen(false);
    setAccountModal({ open: false, mode: 'password' });
    setGroupModal({ open: false, mode: 'create', ruleId: null });
    autoRefreshKeyRef.current = null;
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(clearSession);
    return () => setUnauthorizedHandler(null);
  }, [clearSession]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const me = await api('/auth/me');
        if (!active) return;
        if (me?.authenticated && me?.user) {
          setUser(me.user);
        } else {
          setUser(null);
        }
      } catch {
        if (active) setUser(null);
      } finally {
        if (active) setAuthChecked(true);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const [st, cl] = await Promise.all([api('/state'), api('/clients')]);
      setState(st);
      setClients(cl.clients || []);
      setError('');
      return st;
    } catch (err) {
      setError(err.message);
      return null;
    }
  }, []);

  useEffect(() => {
    if (!user) return undefined;
    loadAll();
    const t = setInterval(loadAll, 30000);
    return () => clearInterval(t);
  }, [user, loadAll]);

  useEffect(() => {
    if (!user) return undefined;
    const t = setInterval(() => setNowMs(Date.now()), 250);
    return () => clearInterval(t);
  }, [user]);

  const runAction = useCallback(
    async (fn) => {
      setBusy(true);
      setError('');
      try {
        const next = await fn();
        if (next && next.rules) setState(next);
        else await loadAll();
        return true;
      } catch (err) {
        setError(err.message);
        return false;
      } finally {
        setBusy(false);
      }
    },
    [loadAll]
  );

  const handleManualPoll = useCallback(async () => {
    setPolling(true);
    try {
      const ok = await runAction(() => api('/poll', { method: 'POST', body: '{}' }));
      if (ok) {
        const cl = await api('/clients').catch(() => null);
        if (cl?.clients) setClients(cl.clients);
      }
    } finally {
      setPolling(false);
    }
  }, [runAction]);

  const nextPollIso = state?.status?.next_poll_at || null;
  const intervalSeconds = Math.max(30, Number(state?.settings?.poll_interval_seconds || 300));
  const nextPollMs = nextPollIso ? new Date(nextPollIso).getTime() : NaN;
  const remainingMs = Number.isFinite(nextPollMs) ? Math.max(0, nextPollMs - nowMs) : intervalSeconds * 1000;
  const progressPct = Number.isFinite(nextPollMs)
    ? Math.max(0, Math.min(100, (remainingMs / (intervalSeconds * 1000)) * 100))
    : 100;

  // Auto-refresh when the countdown bar hits zero (once per next_poll_at cycle).
  useEffect(() => {
    if (!user || !nextPollIso || !Number.isFinite(nextPollMs)) return undefined;
    if (remainingMs > 0) return undefined;
    if (autoRefreshKeyRef.current === nextPollIso) return undefined;
    autoRefreshKeyRef.current = nextPollIso;

    const timer = setTimeout(async () => {
      const refreshed = await loadAll();
      if (refreshed && refreshed.status?.next_poll_at === nextPollIso) {
        await handleManualPoll();
      }
    }, 450);
    return () => clearTimeout(timer);
  }, [user, nextPollIso, nextPollMs, remainingMs, loadAll, handleManualPoll]);

  const handleLogout = useCallback(async () => {
    try {
      await api('/auth/logout', { method: 'POST', body: '{}' });
    } catch {
      // Clear local session state even if the server session already expired.
    } finally {
      clearSession();
    }
  }, [clearSession]);

  const editingRule = useMemo(() => {
    if (!groupModal.open || groupModal.mode !== 'edit' || !state) return null;
    return state.rules.find((r) => r.id === groupModal.ruleId) || null;
  }, [groupModal, state]);

  if (!authChecked) {
    return (
      <div className="app">
        <div className="header-brand">
          <img src="./favicon.svg" alt="" className="app-logo" width="32" height="32" />
          <div className="header-title-row">
            <h1>UniFi Limit Manager</h1>
            <span className="version-pill">v{APP_VERSION}</span>
          </div>
        </div>
        <p className="subtitle">Prüfe Sitzung…</p>
      </div>
    );
  }

  if (!user) {
    return (
      <LoginScreen
        onLogin={(loggedInUser) => {
          setError('');
          setUser(loggedInUser);
        }}
      />
    );
  }

  if (!state) {
    return (
      <div className="app">
        <header className="header">
          <div className="header-brand">
            <img src="./favicon.svg" alt="" className="app-logo" width="34" height="34" />
            <div>
              <div className="header-title-row">
                <h1>UniFi Limit Manager</h1>
                <span className="version-pill">v{APP_VERSION}</span>
              </div>
              <p className="subtitle">{error ? `Fehler: ${error}` : 'Lade Daten…'}</p>
            </div>
          </div>
          <div className="header-actions">
            <AccountMenu
              user={user}
              onOpenEmail={() => setAccountModal({ open: true, mode: 'email' })}
              onOpenPassword={() => setAccountModal({ open: true, mode: 'password' })}
              onLogout={handleLogout}
            />
          </div>
        </header>
        <AccountModal
          open={accountModal.open}
          mode={accountModal.mode}
          user={user}
          onClose={() => setAccountModal((prev) => ({ ...prev, open: false }))}
          onUserUpdated={setUser}
        />
      </div>
    );
  }

  const { settings, status, rules, events } = state;
  const totalDevices = rules.reduce((sum, r) => sum + (r.device_count || 0), 0);

  return (
    <div className="app">
      <header className="header">
        <div className="header-brand">
          <img src="./favicon.svg" alt="" className="app-logo" width="34" height="34" />
          <div className="header-title-row">
            <h1>UniFi Limit Manager</h1>
            <span className="version-pill">v{APP_VERSION}</span>
          </div>
        </div>
        <div className="header-actions">
          <AccountMenu
            user={user}
            onOpenEmail={() => setAccountModal({ open: true, mode: 'email' })}
            onOpenPassword={() => setAccountModal({ open: true, mode: 'password' })}
            onLogout={handleLogout}
          />
        </div>
      </header>

      {settings.dry_run && (
        <div className="banner">
          <strong>Test-Modus aktiv:</strong> Verbrauch wird live aus UniFi gemessen, aber Geräte werden noch <em>nicht</em> wirklich gesperrt. Du kannst den Test-Modus über das Zahnrad-Symbol bei „UniFi Gateway“ deaktivieren.
        </div>
      )}

      {(error || status.unifi_error) && (
        <div className="banner error">
          <strong>Verbindungshinweis:</strong> {error || status.unifi_error}
        </div>
      )}

      <StatCards
        state={state}
        status={status}
        rules={rules}
        totalDevices={totalDevices}
        polling={polling}
        busy={busy}
        remainingMs={remainingMs}
        progressPct={progressPct}
        intervalSeconds={intervalSeconds}
        onOpenGateway={() => setGatewayModalOpen(true)}
        onPoll={handleManualPoll}
        onOpenInterval={() => setIntervalModalOpen(true)}
        onOpenCreateGroup={() => setGroupModal({ open: true, mode: 'create', ruleId: null })}
      />

      <div className="section-header">
        <h2>Überwachte Gruppen</h2>
      </div>

      {rules.length === 0 ? (
        <div className="card">
          <p className="subtitle">
            Noch keine Gruppen angelegt. Klicke oben rechts auf das <strong>+</strong> in der Karte „Gruppen / Geräte“, um deine erste Gruppe zu erstellen.
          </p>
        </div>
      ) : (
        rules.map((rule) => (
          <GroupCard
            key={rule.id}
            rule={rule}
            clients={clients}
            busy={busy}
            onBonus={(id, payload) =>
              runAction(() => api(`/rules/${id}/bonus`, { method: 'POST', body: JSON.stringify(payload) }))
            }
            onEdit={(r) => setGroupModal({ open: true, mode: 'edit', ruleId: r.id })}
            onAddDevice={(id, payload) =>
              runAction(() => api(`/rules/${id}/devices`, { method: 'POST', body: JSON.stringify(payload) }))
            }
            onRemoveDevice={(id, payload) =>
              runAction(() => api(`/rules/${id}/remove-device`, { method: 'POST', body: JSON.stringify(payload) }))
            }
          />
        ))
      )}

      <div className="section-header">
        <h2>Ereignisprotokoll</h2>
      </div>

      <div className="card">
        <div className="events-list">
          {events.map((ev, idx) => (
            <div className={`event-item ${ev.level || 'info'}`} key={`${ev.ts}-${idx}`}>
              <span className="event-ts">{fmtTime(ev.ts)}</span>
              <span className="event-msg">{ev.message}</span>
            </div>
          ))}
        </div>
      </div>

      <GatewaySettingsModal
        open={gatewayModalOpen}
        state={state}
        busy={busy}
        onClose={() => setGatewayModalOpen(false)}
        onSave={async (payload) => {
          const ok = await runAction(() =>
            api('/settings', { method: 'POST', body: JSON.stringify(payload) })
          );
          if (ok) {
            const cl = await api('/clients').catch(() => null);
            if (cl?.clients) setClients(cl.clients);
          }
          return ok;
        }}
      />

      <IntervalModal
        open={intervalModalOpen}
        currentSeconds={intervalSeconds}
        busy={busy}
        onClose={() => setIntervalModalOpen(false)}
        onSave={(payload) =>
          runAction(() => api('/settings', { method: 'POST', body: JSON.stringify(payload) }))
        }
      />

      <GroupModal
        open={groupModal.open}
        mode={groupModal.mode}
        rule={editingRule}
        clients={clients}
        busy={busy}
        onClose={() => setGroupModal({ open: false, mode: 'create', ruleId: null })}
        onCreate={(payload) =>
          runAction(() => api('/rules', { method: 'POST', body: JSON.stringify(payload) }))
        }
        onUpdate={(id, payload) =>
          runAction(() => api(`/rules/${id}`, { method: 'PUT', body: JSON.stringify(payload) }))
        }
        onDelete={(id) =>
          runAction(() => api(`/rules/${id}`, { method: 'DELETE' }))
        }
      />

      <AccountModal
        open={accountModal.open}
        mode={accountModal.mode}
        user={user}
        onClose={() => setAccountModal((prev) => ({ ...prev, open: false }))}
        onUserUpdated={setUser}
      />
    </div>
  );
}
