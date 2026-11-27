// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { jobMeta } from '../../extension/shared/job-list.js';

// Depending on the ICU version, Intl separates number and unit with a plain or no-break space.
const plain = (text) => text.replace(/[\u00a0\u202f]/g, ' ');
const running = { status: 'running', stage: null, detail: null, progress: null, speed: null, eta: null };

test('jobMeta joins stage, detail, percentage, speed and time left', () => {
  const job = { ...running, stage: 'download', detail: 'video', progress: 0.42, speed: 3_145_728, eta: 37 };
  assert.equal(plain(jobMeta(job)), 'Download · video · 42% · 3,1 MB/s · ancora 37 s');
});

test('jobMeta translates the known details and keeps the others', () => {
  assert.equal(jobMeta({ ...running, stage: 'postprocess', detail: 'merge' }), 'Elaborazione · unione');
  assert.equal(jobMeta({ ...running, stage: 'download', detail: '2/3' }), 'Download · 2/3');
});

test('jobMeta has a label for a job that has no stage yet', () => {
  assert.equal(jobMeta(running), 'In corso');
});

test('jobMeta shows how a job ended', () => {
  assert.equal(jobMeta({ status: 'queued' }), 'In coda');
  assert.equal(jobMeta({ status: 'done', file: 'Clip.mp4' }), 'Completato · Clip.mp4');
  assert.equal(jobMeta({ status: 'canceled' }), 'Annullato');
  assert.equal(jobMeta({ status: 'error', error: { code: 'NO_SPACE', message: 'Disco pieno.' } }), 'Disco pieno.');
});
