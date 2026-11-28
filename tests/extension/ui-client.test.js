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

test('sendToPoundSad leaves the sending to the service worker, in one request', async () => {
  const sent = stubSendMessage(() => ({ ok: true, result: { sent: 3 } }));
  assert.deepEqual(await sendToPoundSad('j1'), { sent: 3 });
  assert.deepEqual(sent, [{ type: 'poundsad.sendJob', payload: { jobId: 'j1' } }]);
});

test('sendToPoundSad passes on the error of the first file that did not go', async () => {
  stubSendMessage(() => ({ ok: false, error: { code: 'POUNDSAD_CLOSED', message: 'PoundSad è chiuso.' } }));
  await assert.rejects(sendToPoundSad('j1'), (error) => {
    assert.ok(error instanceof NagareError);
    assert.equal(error.code, 'POUNDSAD_CLOSED');
    assert.equal(error.message, 'PoundSad è chiuso.');
    return true;
  });
});
