// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  formatBytes, formatClock, formatDuration, formatEta, formatPercent, formatSpeed, parseClock,
  shortPath,
} from '../../extension/shared/format.js';

// Depending on the ICU version, Intl separates number and unit with a plain or no-break space.
const plain = (text) => text.replace(/[\u00a0\u202f]/g, ' ');

test('formatBytes uses decimal units and Italian decimals', () => {
  assert.equal(plain(formatBytes(950)), '950 byte');
  assert.equal(plain(formatBytes(18_400_000)), '18 MB');
  assert.equal(plain(formatBytes(612_000_000)), '612 MB');
  assert.equal(plain(formatBytes(1_240_000_000)), '1,2 GB');
  assert.equal(plain(formatBytes(8 * 1024 ** 3)), '8,6 GB');
});

test('formatSpeed is a size per second', () => {
  assert.equal(plain(formatSpeed(3_145_728)), '3,1 MB/s');
});

test('formatDuration reads like a clock', () => {
  assert.equal(formatDuration(19), '0:19');
  assert.equal(formatDuration(187), '3:07');
  assert.equal(formatDuration(3723), '1:02:03');
});

test('formatEta keeps only the useful precision', () => {
  assert.equal(plain(formatEta(37)), '37 s');
  assert.equal(plain(formatEta(0.2)), '1 s');
  assert.equal(plain(formatEta(95)), '2 min');
  assert.equal(plain(formatEta(3600)), '1 h');
  assert.equal(plain(formatEta(3900)), '1 h 5 min');
});

test('formatPercent rounds down, so 100% only appears at the end', () => {
  assert.equal(formatPercent(0), '0%');
  assert.equal(formatPercent(0.29), '29%');
  assert.equal(formatPercent(0.999), '99%');
  assert.equal(formatPercent(1), '100%');
});

test('shortPath shows the home folder as ~', () => {
  assert.equal(shortPath('/var/home/ada/Scaricati/Nagare'), '~/Scaricati/Nagare');
  assert.equal(shortPath('/home/ada/Video'), '~/Video');
  assert.equal(shortPath('/home/ada'), '~');
  assert.equal(shortPath('/mnt/dati/Nagare'), '/mnt/dati/Nagare');
});

test('parseClock reads seconds, m:ss and h:mm:ss, with a point or a comma', () => {
  assert.equal(parseClock('83'), 83);
  assert.equal(parseClock(' 83,5 '), 83.5);
  assert.equal(parseClock('1:23'), 83);
  assert.equal(parseClock('1:23.4'), 83.4);
  assert.equal(parseClock('1:5'), 65);
  assert.equal(parseClock('90:00'), 5400);
  assert.equal(parseClock('1:02:03'), 3723);
  assert.equal(parseClock('1:02:03,25'), 3723.25);
  assert.equal(parseClock('0'), 0);
  assert.equal(parseClock('0.0004'), 0);
  assert.equal(parseClock('1.23456'), 1.235);
});

test('parseClock refuses what is not a time', () => {
  for (const text of ['', ' ', 'abc', '1:60', '1:00:60', '1:60:00', '1:2:3:4', '-5', '1:', ':30',
    '1.5:00', '1,2,3', '1e3', '0x10', '1:23.', '.5', '1 23']) {
    assert.equal(parseClock(text), null, JSON.stringify(text));
  }
});

test('formatClock writes only the decimals a time has, with a comma', () => {
  assert.equal(formatClock(0), '0:00');
  assert.equal(formatClock(5), '0:05');
  assert.equal(formatClock(83.4), '1:23,4');
  assert.equal(formatClock(3723.25), '1:02:03,25');
  assert.equal(formatClock(59.9996), '1:00');
  assert.equal(formatClock(12.0004), '0:12');
  assert.equal(formatClock(1.005), '0:01,005');
});

test('formatClock and parseClock agree', () => {
  for (const seconds of [0, 0.5, 19, 59.999, 83.4, 600, 3599.5, 3723.25, 86_400]) {
    assert.equal(parseClock(formatClock(seconds)), seconds);
  }
});
