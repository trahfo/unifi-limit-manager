import assert from 'node:assert/strict';
import test from 'node:test';
import {
  filterClients,
  fmtCountdown,
  fmtInterval,
  fmtMB,
  fmtShortDay,
  normalizeMac,
} from './format.js';

test('fmtMB formats megabytes and gigabytes cleanly', () => {
  assert.equal(fmtMB(0), '0 MB');
  assert.equal(fmtMB(5.4), '5.4 MB');
  assert.equal(fmtMB(120), '120 MB');
  assert.equal(fmtMB(1024), '1.00 GB');
  assert.equal(fmtMB(2560), '2.50 GB');
});

test('fmtInterval formats seconds, whole minutes, and mixed minutes/seconds', () => {
  assert.equal(fmtInterval(30), '30 Sek.');
  assert.equal(fmtInterval(60), '1 Min.');
  assert.equal(fmtInterval(300), '5 Min.');
  assert.equal(fmtInterval(95), '1 Min. 35 Sek.');
});

test('fmtCountdown formats remaining milliseconds as m:ss and clamps negative values', () => {
  assert.equal(fmtCountdown(0), '0:00');
  assert.equal(fmtCountdown(-5000), '0:00');
  assert.equal(fmtCountdown(9500), '0:10');
  assert.equal(fmtCountdown(125000), '2:05');
});

test('normalizeMac strips separators and lowercases hex characters', () => {
  assert.equal(normalizeMac('B6:66:EF:60:FD:31'), 'b666ef60fd31');
  assert.equal(normalizeMac('b6-66-ef-60-fd-31'), 'b666ef60fd31');
  assert.equal(normalizeMac(''), '');
});

test('fmtShortDay returns Heute when isToday is true and formatted date otherwise', () => {
  assert.equal(fmtShortDay('2026-12-26', true), 'Heute');
  const formatted = fmtShortDay('2026-12-25', false);
  assert.match(formatted, /25/);
  assert.match(formatted, /12/);
  assert.equal(fmtShortDay('invalid-date', false), 'invalid-date');
});

test('filterClients prioritizes online clients, matches names/MACs, and caps at 40', () => {
  const sample = [
    { display_name: 'Zebra', online: false, mac: 'aa:bb:cc:dd:ee:01', ip: '192.168.1.20' },
    { display_name: 'Alpha', online: true, mac: 'aa:bb:cc:dd:ee:02', ip: '192.168.1.10', essid: 'Home' },
    { display_name: 'Beta', online: false, mac: '11:22:33:44:55:66', ip: '192.168.1.30' },
  ];

  const all = filterClients(sample, '');
  assert.equal(all[0].display_name, 'Alpha');
  assert.equal(all[1].display_name, 'Beta');
  assert.equal(all[2].display_name, 'Zebra');

  const byMac = filterClients(sample, '112233');
  assert.equal(byMac.length, 1);
  assert.equal(byMac[0].display_name, 'Beta');

  const byEssid = filterClients(sample, 'home');
  assert.equal(byEssid.length, 1);
  assert.equal(byEssid[0].display_name, 'Alpha');

  const many = Array.from({ length: 60 }, (_, idx) => ({
    display_name: `Device ${idx}`,
    online: true,
    mac: `00:00:00:00:00:${String(idx).padStart(2, '0')}`,
  }));
  assert.equal(filterClients(many, '').length, 40);
});
