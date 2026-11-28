// Run with: deno test --no-check --allow-read tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { failActiveJobs } from '../../extension/background/job-store.js';
import {
  resumeIndex, sendJob, soundTitle,
} from '../../extension/background/poundsad-send.js';
import { ProtocolError } from '../../extension/background/errors.js';

/** A fake chrome.storage.session holding `jobs`; `writes` records every PoundSad outcome. */
function stubStorage(jobs) {
  const items = Object.fromEntries(jobs.map((job) => [`job:${job.id}`, structuredClone(job)]));
  const outcomes = [];
  globalThis.chrome = {
    storage: {
      session: {
        async get(keys) {
          if (keys == null) return structuredClone(items);
          return Object.fromEntries([keys].flat().filter((key) => key in items)
            .map((key) => [key, structuredClone(items[key])]));
        },
        async set(values) {
          for (const [key, job] of Object.entries(values)) {
            if (items[key] && JSON.stringify(items[key].poundsad) !== JSON.stringify(job.poundsad)) {
              outcomes.push(structuredClone(job.poundsad));
            }
            items[key] = structuredClone(job);
          }
        },
        async remove(keys) {
          for (const key of [keys].flat()) delete items[key];
        },
      },
    },
  };
  return { items, outcomes };
}

/** A fake NativeHost: `answer(payload)` returns a result or throws. */
function stubHost(answer = () => ({ sound: { name: 'x' } })) {
  const sent = [];
  return {
    sent,
    async request(type, payload) {
      sent.push({ type, payload });
      await new Promise((resolve) => setTimeout(resolve, 1));
      return answer(payload);
    },
  };
}

const files = ['a.mp3', 'b.mp3', 'c.mp3'];
const doneJob = (changes = {}) => ({
  id: 'j1', kind: 'download', title: 'Me at the zoo', status: 'done', stage: null, detail: null,
  file: files[0], files, poundsad: null, error: null, createdAt: 1, updatedAt: 1, ...changes,
});

test('sendJob sends every file in order and records each step', async () => {
  const { items, outcomes } = stubStorage([doneJob()]);
  const host = stubHost();
  assert.deepEqual(await sendJob(host, { jobId: 'j1' }), { sent: 3 });
  assert.deepEqual(host.sent, files.map((file) => ({
    type: 'poundsad.send', payload: { file, title: 'Me at the zoo' },
  })));
  assert.deepEqual(outcomes, [
    { ok: null, count: 0 }, { ok: null, count: 1 }, { ok: null, count: 2 }, { ok: true, count: 3 },
  ]);
  assert.equal(items['job:j1'].status, 'done');
  assert.equal(items['job:j1'].title, 'Me at the zoo');
});

test('sendJob resumes after a stopped send, from the first file that did not go', async () => {
  const error = { code: 'POUNDSAD_CLOSED', message: 'PoundSad è chiuso.' };
  stubStorage([doneJob({ poundsad: { ok: false, count: 1, error } })]);
  const host = stubHost();
  assert.deepEqual(await sendJob(host, { jobId: 'j1' }), { sent: 2 });
  assert.deepEqual(host.sent.map(({ payload }) => payload.file), ['b.mp3', 'c.mp3']);
});

test('sendJob resumes after a canceled send too, and starts over after a complete one', async () => {
  stubStorage([doneJob({ poundsad: { ok: false, count: 2, canceled: true } })]);
  let host = stubHost();
  await sendJob(host, { jobId: 'j1' });
  assert.deepEqual(host.sent.map(({ payload }) => payload.file), ['c.mp3']);
  stubStorage([doneJob({ poundsad: { ok: true, count: 3 } })]);
  host = stubHost();
  await sendJob(host, { jobId: 'j1' });
  assert.deepEqual(host.sent.map(({ payload }) => payload.file), files);
});

test('resumeIndex starts over unless a stopped send left files behind', () => {
  assert.equal(resumeIndex(null, 3), 0);
  assert.equal(resumeIndex({ ok: true, count: 3 }, 3), 0);
  assert.equal(resumeIndex({ ok: null, count: 2 }, 3), 0);
  assert.equal(resumeIndex({ ok: false, count: 2, error: {} }, 3), 2);
  assert.equal(resumeIndex({ ok: false, count: 3, canceled: true }, 3), 0);
  assert.equal(resumeIndex({ ok: false, count: -1, error: {} }, 3), 0);
  assert.equal(resumeIndex({ ok: false, count: 1.5, error: {} }, 3), 0);
});

test('sendJob records the first error, with the files that went, and throws it', async () => {
  const { items } = stubStorage([doneJob()]);
  const host = stubHost(({ file }) => {
    if (file === 'b.mp3') throw new ProtocolError('POUNDSAD_REFUSED', 'Formato non supportato.');
    return { sound: { name: 'x' } };
  });
  await assert.rejects(sendJob(host, { jobId: 'j1' }), (error) => {
    assert.ok(error instanceof ProtocolError);
    assert.equal(error.code, 'POUNDSAD_REFUSED');
    assert.equal(error.message, 'Formato non supportato.');
    return true;
  });
  assert.deepEqual(host.sent.map(({ payload }) => payload.file), ['a.mp3', 'b.mp3']);
  assert.deepEqual(items['job:j1'].poundsad, {
    ok: false, count: 1, error: { code: 'POUNDSAD_REFUSED', message: 'Formato non supportato.' },
  });
});

test('sendJob refuses a second send of a job while the first runs', async () => {
  stubStorage([doneJob()]);
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const host = stubHost(async () => {
    await gate;
    return { sound: { name: 'x' } };
  });
  const first = sendJob(host, { jobId: 'j1' });
  await assert.rejects(sendJob(host, { jobId: 'j1' }), { code: 'BAD_REQUEST' });
  release();
  assert.deepEqual(await first, { sent: 3 });
  // Once the first is over, the job can be sent again.
  assert.deepEqual(await sendJob(stubHost(), { jobId: 'j1' }), { sent: 3 });
});

test('sendJob refuses jobs that are not done, have no files or do not exist', async () => {
  const { items } = stubStorage([
    doneJob({ id: 'run', status: 'running', stage: 'download' }),
    doneJob({ id: 'none', file: null, files: [] }),
    doneJob({ id: 'err', status: 'error', error: { code: 'NO_SPACE', message: 'x' } }),
  ]);
  const host = stubHost();
  await assert.rejects(sendJob(host, { jobId: 'run' }), { code: 'BAD_REQUEST' });
  await assert.rejects(sendJob(host, { jobId: 'none' }), { code: 'BAD_REQUEST' });
  await assert.rejects(sendJob(host, { jobId: 'err' }), { code: 'BAD_REQUEST' });
  await assert.rejects(sendJob(host, { jobId: 'gone' }), { code: 'NOT_FOUND' });
  await assert.rejects(sendJob(host, {}), { code: 'BAD_REQUEST' });
  assert.deepEqual(host.sent, []);
  assert.equal(items['job:run'].poundsad, null);
});

test('sendJob falls back to Job.file and leaves out an empty title', async () => {
  stubStorage([doneJob({ title: '', file: 'Clip.mp4', files: [] })]);
  const host = stubHost();
  assert.deepEqual(await sendJob(host, { jobId: 'j1' }), { sent: 1 });
  assert.deepEqual(host.sent, [{ type: 'poundsad.send', payload: { file: 'Clip.mp4' } }]);
});

test('a conversion names its sounds without the extension of the file it came from', async () => {
  stubStorage([doneJob({ kind: 'convert', title: 'song.wav', file: 'song.mp3', files: ['song.mp3'] })]);
  const host = stubHost();
  await sendJob(host, { jobId: 'j1' });
  assert.deepEqual(host.sent[0].payload, { file: 'song.mp3', title: 'song' });
});

test('soundTitle strips the extension of conversions only', () => {
  assert.equal(soundTitle({ kind: 'convert', title: 'Intervista v2.final.MOV' }), 'Intervista v2.final');
  assert.equal(soundTitle({ kind: 'convert', title: 'senza estensione' }), 'senza estensione');
  assert.equal(soundTitle({ kind: 'convert', title: '.wav' }), '.wav');
  assert.equal(soundTitle({ kind: 'download', title: 'Live at Wembley 1986.mp4' }), 'Live at Wembley 1986.mp4');
  assert.equal(soundTitle({ kind: 'download', title: 'x'.repeat(400) }).length, 300);
  assert.equal(soundTitle({ kind: 'download', title: '' }), null);
  assert.equal(soundTitle({ kind: 'download' }), null);
});

test('a job not stored any more is not brought back by its send', async () => {
  const { items } = stubStorage([doneJob()]);
  const host = stubHost(({ file }) => {
    if (file === 'a.mp3') delete items['job:j1'];
    return { sound: { name: 'x' } };
  });
  await sendJob(host, { jobId: 'j1' });
  assert.equal(items['job:j1'], undefined);
});

test('failActiveJobs keeps the files already sent when the host goes away mid-send', async () => {
  const sending = doneJob({ id: 'send', status: 'running', stage: 'send', detail: 'poundsad',
    poundsad: { ok: null, count: 1 } });
  const early = doneJob({ id: 'early', status: 'running', stage: 'send', detail: 'poundsad', poundsad: null });
  const manual = doneJob({ id: 'manual', poundsad: { ok: null, count: 2 } });
  const downloading = doneJob({ id: 'dl', status: 'running', stage: 'download', file: null, files: [] });
  const finished = doneJob({ id: 'ok', poundsad: { ok: true, count: 3 } });
  const { items } = stubStorage([sending, early, manual, downloading, finished]);
  const error = { code: 'HOST_DISCONNECTED', message: 'Chiuso.' };
  await failActiveJobs(error);
  assert.deepEqual(items['job:send'].poundsad, { ok: false, count: 1, error });
  assert.equal(items['job:send'].status, 'done');
  assert.equal(items['job:send'].stage, null);
  assert.deepEqual(items['job:early'].poundsad, { ok: false, count: 0, error });
  // A manual send left behind by an earlier worker no longer looks busy.
  assert.deepEqual(items['job:manual'].poundsad, { ok: false, count: 2, error });
  assert.equal(items['job:dl'].status, 'error');
  assert.deepEqual(items['job:dl'].error, error);
  assert.deepEqual(items['job:ok'], finished);
});
