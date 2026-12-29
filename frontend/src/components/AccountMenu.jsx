import React, { useEffect, useRef, useState } from 'react';
import { ChevronDownIcon, LockIcon, LogOutIcon, MailIcon, UserIcon } from './Icons.jsx';

/**
 * Top-right account dropdown menu with Email Change, Password Change, spacer, and Logout.
 */
export default function AccountMenu({ user, onOpenEmail, onOpenPassword, onLogout }) {
  const [open, setOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const menuRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onMouseDown = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onMouseDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onMouseDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const handleLogoutClick = async () => {
    setLoggingOut(true);
    setOpen(false);
    try {
      await onLogout();
    } finally {
      setLoggingOut(false);
    }
  };

  return (
    <div className="account-menu" ref={menuRef}>
      <button
        type="button"
        className={`account-btn${open ? ' open' : ''}`}
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Konto-Menü"
      >
        <UserIcon />
        <span>{user.email}</span>
        {user.must_change_password && (
          <span className="account-dot" title="Standard-Passwort ändern" />
        )}
        <span className={`account-chevron${open ? ' rotated' : ''}`}>
          <ChevronDownIcon />
        </span>
      </button>

      {open && (
        <div className="account-dropdown" role="menu">
          <button
            type="button"
            className="account-dropdown-item"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              onOpenEmail();
            }}
          >
            <MailIcon />
            <span>E-Mail ändern</span>
          </button>

          <button
            type="button"
            className="account-dropdown-item"
            role="menuitem"
            onClick={() => {
              setOpen(false);
              onOpenPassword();
            }}
          >
            <LockIcon />
            <span>Passwort ändern</span>
            {user.must_change_password && (
              <span className="account-dot" title="Standard-Passwort ändern" />
            )}
          </button>

          <div className="account-dropdown-divider" role="separator" />

          <button
            type="button"
            className="account-dropdown-item danger"
            role="menuitem"
            disabled={loggingOut}
            onClick={handleLogoutClick}
          >
            <LogOutIcon />
            <span>{loggingOut ? 'Melde ab…' : 'Abmelden'}</span>
          </button>
        </div>
      )}
    </div>
  );
}
