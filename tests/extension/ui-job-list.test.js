// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  endedText, jobMeta, poundSadFailure, poundSadNote, poundSadOutcomeText,
} from '../../extension/shared/job-text.js';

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
  const job = { status: 'done', file: 'Clip.mp3', files: ['Clip.mp3'], poundsad: { ok: false, count: 0, error } };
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
  assert.equal(poundSadFailure(error, 1), '1 file inviato a PoundSad, gli altri no. Formato non supportato.');
  assert.equal(poundSadFailure(error, 2), '2 file inviati a PoundSad, gli altri no. Formato non supportato.');
});

const three = ['a.mp3', 'b.mp3', 'c.mp3'];
const doneWith = (poundsad, files = three) => ({ status: 'done', file: files[0], files, poundsad, updatedAt: 1 });
const refused = { code: 'POUNDSAD_REFUSED', message: 'Formato non supportato.' };

test('jobMeta of a finished job names PoundSad only once every file is there', () => {
  assert.equal(jobMeta(doneWith({ ok: null, count: 1 })), 'Completato · 3 file');
  assert.equal(jobMeta(doneWith({ ok: false, count: 1, error: refused })), 'Completato · 3 file');
  assert.equal(jobMeta(doneWith({ ok: false, count: 1, canceled: true })), 'Completato · 3 file');
  assert.equal(jobMeta(doneWith({ ok: true, count: 3 })), 'Completato · 3 file inviati a PoundSad');
});

test('poundSadNote shows the file on its way, out of how many', () => {
  assert.deepEqual(poundSadNote(doneWith({ ok: null, count: 0 })), { text: 'Invio a PoundSad… (1/3)', tone: null });
  assert.deepEqual(poundSadNote(doneWith({ ok: null, count: 2 })), { text: 'Invio a PoundSad… (3/3)', tone: null });
  assert.deepEqual(poundSadNote(doneWith({ ok: null, count: 0 }, ['a.mp3'])), { text: 'Invio a PoundSad…', tone: null });
});

test('poundSadNote tells how a stopped send ended, with the files that went', () => {
  assert.deepEqual(poundSadNote(doneWith({ ok: false, count: 0, error: refused })),
    { text: 'Non inviato a PoundSad. Formato non supportato.', tone: 'error' });
  assert.deepEqual(poundSadNote(doneWith({ ok: false, count: 1, error: refused })),
    { text: '1 file inviato a PoundSad, gli altri no. Formato non supportato.', tone: 'error' });
  assert.deepEqual(poundSadNote(doneWith({ ok: false, count: 0, canceled: true })),
    { text: 'Invio a PoundSad annullato.', tone: null });
  assert.deepEqual(poundSadNote(doneWith({ ok: false, count: 2, canceled: true })),
    { text: 'Invio a PoundSad annullato: 2 file inviati.', tone: null });
});

test('poundSadNote is silent on success, without a send and while the job runs', () => {
  assert.equal(poundSadNote(doneWith({ ok: true, count: 3 })), null);
  assert.equal(poundSadNote(doneWith(null)), null);
  assert.equal(poundSadNote({ ...running, stage: 'send', poundsad: { ok: null, count: 1 } }), null);
});

test('poundSadOutcomeText reads final outcomes only, and the job end includes it', () => {
  assert.equal(poundSadOutcomeText(doneWith({ ok: null, count: 1 })), null);
  assert.equal(poundSadOutcomeText(doneWith({ ok: true, count: 3 })), '3 file inviati a PoundSad');
  assert.equal(poundSadOutcomeText(doneWith({ ok: false, count: 1, canceled: true })), 'Invio a PoundSad annullato: 1 file inviato.');
  assert.equal(endedText(doneWith({ ok: false, count: 0, error: refused }), 'Clip'),
    'Completato: Clip. Non inviato a PoundSad. Formato non supportato.');
  assert.equal(endedText(doneWith(null), 'Clip'), 'Completato: Clip');
});
