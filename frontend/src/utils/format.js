export const DEVICE_COLORS = [
  '#3b82f6',
  '#a855f7',
  '#10b981',
  '#f59e0b',
  '#ec4899',
  '#06b6d4',
  '#f97316',
  '#84cc16',
];

export const INTERVAL_PRESETS = [
  { label: '30 Sek.', seconds: 30 },
  { label: '1 Min.', seconds: 60 },
  { label: '2 Min.', seconds: 120 },
  { label: '5 Min.', seconds: 300 },
  { label: '10 Min.', seconds: 600 },
  { label: '15 Min.', seconds: 900 },
  { label: '30 Min.', seconds: 1800 },
];

export function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('de-AT', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function fmtShortDay(isoDate, isToday) {
  if (isToday) return 'Heute';
  const d = new Date(`${isoDate}T12:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  return d.toLocaleDateString('de-AT', {
    day: '2-digit',
    month: '2-digit',
  });
}

export function fmtLongDay(isoDate, isToday) {
  const d = new Date(`${isoDate}T12:00:00`);
  if (Number.isNaN(d.getTime())) return isoDate;
  const label = d.toLocaleDateString('de-AT', {
    weekday: 'short',
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
  });
  return isToday ? `Heute (${label})` : label;
}

export function fmtMB(val) {
  const n = Number(val || 0);
  if (n >= 1024) return `${(n / 1024).toFixed(2)} GB`;
  return `${n.toFixed(n < 10 && n > 0 ? 1 : 0)} MB`;
}

export function fmtInterval(seconds) {
  const s = Math.max(1, Math.round(Number(seconds || 300)));
  if (s < 60) return `${s} Sek.`;
  if (s % 60 === 0) return `${s / 60} Min.`;
  return `${Math.floor(s / 60)} Min. ${s % 60} Sek.`;
}

export function fmtCountdown(ms) {
  const totalSec = Math.max(0, Math.ceil(ms / 1000));
  const m = Math.floor(totalSec / 60);
  const s = totalSec % 60;
  return `${m}:${String(s).padStart(2, '0')}`;
}

export function normalizeMac(str) {
  return String(str || '').toLowerCase().replace(/[^a-f0-9]/g, '');
}

export function filterClients(clients, query) {
  const sorted = [...clients].sort((a, b) => {
    if (Boolean(a.online) !== Boolean(b.online)) return a.online ? -1 : 1;
    return String(a.display_name || '').localeCompare(String(b.display_name || ''), 'de');
  });
  const q = String(query || '').trim().toLowerCase();
  if (!q) return sorted.slice(0, 40);
  const qMac = normalizeMac(q);
  return sorted
    .filter((c) => {
      const fields = [c.display_name, c.model_name, c.name, c.hostname, c.ip, c.essid, c.ap_name, c.mac]
        .filter(Boolean)
        .map((s) => s.toLowerCase());
      if (fields.some((f) => f.includes(q))) return true;
      if (qMac.length >= 2 && normalizeMac(c.mac).includes(qMac)) return true;
      return false;
    })
    .slice(0, 40);
}
