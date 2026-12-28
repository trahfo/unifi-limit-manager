import React, { useEffect, useState } from 'react';
import { filterClients } from '../utils/format.js';

/**
 * Full-screen UniFi client picker with search and manual entry support.
 */
export default function DeviceAutocomplete({
  clients,
  value,
  onChange,
  onSelect,
  placeholder,
  onEnterWithoutSelection,
}) {
  const [open, setOpen] = useState(false);
  const matches = filterClients(clients, value);

  useEffect(() => {
    if (!open) return undefined;
    const prev = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        setOpen(false);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.style.overflow = prev;
      window.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const choose = (client) => {
    onSelect(client);
    setOpen(false);
  };

  return (
    <div className="autocomplete">
      <input
        type="text"
        value={value}
        placeholder={placeholder}
        readOnly
        onClick={() => setOpen(true)}
        onFocus={() => setOpen(true)}
        className="picker-trigger"
      />
      {open && (
        <div className="picker-overlay" role="dialog" aria-modal="true" aria-label="Gerät auswählen">
          <div className="picker-panel">
            <div className="picker-header">
              <h3>Gerät auswählen</h3>
              <button
                type="button"
                className="btn sm"
                onClick={() => setOpen(false)}
                aria-label="Schließen"
              >
                Schließen
              </button>
            </div>
            <div className="picker-search-wrap">
              <input
                type="text"
                className="picker-search"
                autoFocus
                autoComplete="off"
                value={value}
                placeholder="Name, WLAN, IP oder MAC suchen…"
                onChange={(e) => onChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    if (matches.length === 1) {
                      choose(matches[0]);
                    } else if (value.trim() && onEnterWithoutSelection) {
                      onEnterWithoutSelection();
                      setOpen(false);
                    }
                  }
                }}
              />
            </div>
            <div className="picker-list">
              {value.trim() && (
                <button
                  type="button"
                  className="picker-item picker-manual"
                  onClick={() => {
                    if (onEnterWithoutSelection) onEnterWithoutSelection();
                    setOpen(false);
                  }}
                >
                  <div className="picker-item-top">
                    <span className="picker-item-name">„{value.trim()}“ manuell übernehmen</span>
                    <span className="badge muted">Manuell</span>
                  </div>
                </button>
              )}
              {matches.length === 0 ? (
                <div className="picker-empty">
                  Kein passender UniFi-Client gefunden.
                </div>
              ) : (
                matches.map((c) => (
                  <button
                    type="button"
                    key={c.mac}
                    className="picker-item"
                    onClick={() => choose(c)}
                  >
                    <div className="picker-item-top">
                      <span className="picker-item-title">
                        <span className={`dot ${c.online ? 'ok' : 'muted'}`} />
                        <span className="picker-item-name">{c.display_name}</span>
                      </span>
                      {c.essid ? (
                        <span className="badge muted">{c.essid}</span>
                      ) : !c.online ? (
                        <span className="badge muted">Offline</span>
                      ) : null}
                    </div>
                    <div className="picker-item-sub">
                      {c.ap_name && (
                        <>
                          <span>AP: {c.ap_name}</span>
                          <span>·</span>
                        </>
                      )}
                      {c.ip ? <span>{c.ip}</span> : <span>Keine IP</span>}
                      <span>·</span>
                      <code>{c.mac}</code>
                    </div>
                  </button>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
