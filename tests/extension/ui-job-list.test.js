// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { jobMeta, poundSadFailure } from '../../extension/shared/job-list.js';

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

test('jobMeta counts the files of a job that made several, and names a single one', () => {
  const files = ['A [clip 00m01s-00m05s].mp3', 'A [clip 00m10s-00m12s].mp3', 'A [clip 01m00s-01m03s].mp3'];
  assert.equal(jobMeta({ status: 'done', file: files[0], files }), 'Completato · 3 file');
  assert.equal(jobMeta({ status: 'done', file: 'Clip.mp4', files: ['Clip.mp4'] }), 'Completato · Clip.mp4');
  assert.equal(jobMeta({ status: 'done', file: null, files: ['Clip.mp4'] }), 'Completato · Clip.mp4');
});

test('jobMeta mentions a successful automatic send to PoundSad', () => {
  const one = { status: 'done', file: 'Clip.mp3', files: ['Clip.mp3'], poundsad: { ok: true, count: 1 } };
  assert.equal(jobMeta(one), 'Completato · inviato a PoundSad · Clip.mp3');
  const two = { status: 'done', file: 'a.mp3', files: ['a.mp3', 'b.mp3'], poundsad: { ok: true, count: 2 } };
  assert.equal(jobMeta(two), 'Completato · 2 file inviati a PoundSad');
});

test('jobMeta leaves a failed send to PoundSad to the line under the row', () => {
  const error = { code: 'POUNDSAD_CLOSED', message: 'PoundSad è chiuso: il file è rimasto nella cartella di Nagare.' };
  const job = { status: 'done', file: 'Clip.mp3', files: ['Clip.mp3'], poundsad: { ok: false, error } };
  assert.equal(jobMeta(job), 'Completato · Clip.mp3');
});

test('jobMeta names the PoundSad stage of a running job', () => {
  assert.equal(jobMeta({ ...running, stage: 'send', detail: 'poundsad', progress: 0.5 }), 'Invio · PoundSad · 50%');
});

test('poundSadFailure says where an error comes from, unless the message already does', () => {
  assert.equal(
    poundSadFailure({ code: 'POUNDSAD_CLOSED', message: 'PoundSad è chiuso: il file è rimasto nella cartella di Nagare.' }),
    'PoundSad è chiuso: il file è rimasto nella cartella di Nagare.',
  );
  assert.equal(
    poundSadFailure({ code: 'POUNDSAD_REFUSED', message: 'Formato non supportato.' }),
    'Non inviato a PoundSad. Formato non supportato.',
  );
  assert.equal(poundSadFailure({ code: 'POUNDSAD_CLOSED' }), 'PoundSad non è aperto: aprilo e riprova.');
});

test('poundSadFailure tells how many files went before the send stopped', () => {
  const error = { code: 'POUNDSAD_REFUSED', message: 'Formato non supportato.' };
  assert.equal(poundSadFailure({ ...error, sent: 1 }), '1 file inviato a PoundSad, gli altri no. Formato non supportato.');
  assert.equal(poundSadFailure({ ...error, sent: 2 }), '2 file inviati a PoundSad, gli altri no. Formato non supportato.');
});
