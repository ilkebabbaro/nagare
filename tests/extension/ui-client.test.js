// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { NagareError, getPoundSadStatus, sendToPoundSad } from '../../extension/shared/client.js';

/** Replaces chrome.runtime.sendMessage; `answer` gets each message and returns the response. */
function stubSendMessage(answer) {
  const sent = [];
  globalThis.chrome = {
    runtime: {
      sendMessage: async (message) => {
        sent.push(message);
        return answer(message);
      },
    },
  };
  return sent;
}

test('getPoundSadStatus passes on what the local component says', async () => {
  stubSendMessage(() => ({ ok: true, result: { installed: true, running: false, version: null } }));
  assert.deepEqual(await getPoundSadStatus(), { installed: true, running: false, version: null });
  stubSendMessage(() => ({ ok: true, result: { installed: true, running: true, version: '0.1.0' } }));
  assert.deepEqual(await getPoundSadStatus(), { installed: true, running: true, version: '0.1.0' });
});

test('getPoundSadStatus never throws: any failure reads as not installed', async () => {
  const none = { installed: false, running: false, version: null };
  stubSendMessage(() => ({ ok: false, error: { code: 'HOST_MISSING', message: 'Non installato.' } }));
  assert.deepEqual(await getPoundSadStatus(), none);
  // An older local component does not know the message.
  stubSendMessage(() => ({ ok: false, error: { code: 'BAD_REQUEST', message: 'Tipo sconosciuto.' } }));
  assert.deepEqual(await getPoundSadStatus(), none);
  stubSendMessage(() => { throw new Error('Could not establish connection.'); });
  assert.deepEqual(await getPoundSadStatus(), none);
  stubSendMessage(() => undefined);
  assert.deepEqual(await getPoundSadStatus(), none);
  stubSendMessage(() => ({ ok: true, result: { installed: 'yes', running: 1, version: 3 } }));
  assert.deepEqual(await getPoundSadStatus(), none);
});

test('sendToPoundSad sends every file of a job, one at a time and in order', async () => {
  let inFlight = 0;
  const sent = stubSendMessage(async () => {
    inFlight += 1;
    assert.equal(inFlight, 1, 'one request at a time');
    await new Promise((resolve) => setTimeout(resolve, 5));
    inFlight -= 1;
    return { ok: true, result: { sound: { name: 'x' } } };
  });
  const job = { title: 'Me at the zoo', file: 'a.mp3', files: ['a.mp3', 'b.mp3', 'c.mp3'] };
  assert.deepEqual(await sendToPoundSad(job), { sent: 3 });
  assert.deepEqual(sent, ['a.mp3', 'b.mp3', 'c.mp3'].map((file) => ({
    type: 'poundsad.send',
    payload: { file, title: 'Me at the zoo' },
  })));
});

test('sendToPoundSad falls back to Job.file and leaves out an empty title', async () => {
  const sent = stubSendMessage(() => ({ ok: true, result: { sound: { name: 'x' } } }));
  assert.deepEqual(await sendToPoundSad({ title: '', file: 'Clip.mp4' }), { sent: 1 });
  assert.deepEqual(sent, [{ type: 'poundsad.send', payload: { file: 'Clip.mp4' } }]);
});

test('sendToPoundSad stops at the first error and tells how many files went', async () => {
  const sent = stubSendMessage(({ payload }) => (payload.file === 'b.mp3'
    ? { ok: false, error: { code: 'POUNDSAD_CLOSED', message: 'PoundSad è chiuso.' } }
    : { ok: true, result: { sound: { name: 'x' } } }));
  const job = { title: 'T', file: 'a.mp3', files: ['a.mp3', 'b.mp3', 'c.mp3'] };
  await assert.rejects(sendToPoundSad(job), (error) => {
    assert.ok(error instanceof NagareError);
    assert.equal(error.code, 'POUNDSAD_CLOSED');
    assert.equal(error.message, 'PoundSad è chiuso.');
    assert.equal(error.sent, 1);
    return true;
  });
  assert.deepEqual(sent.map((message) => message.payload.file), ['a.mp3', 'b.mp3']);
});
