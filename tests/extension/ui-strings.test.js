// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { ERROR, JOB_STAGE } from '../../extension/shared/protocol.js';
import { STR, messageFor } from '../../extension/shared/strings.js';

test('every error code of the protocol has an Italian fallback', () => {
  for (const code of Object.values(ERROR)) assert.ok(STR.errors[code], code);
});

test('error sentences speak of the "componente locale", never of the host', () => {
  for (const text of Object.values(STR.errors)) assert.ok(!/host/i.test(text), text);
});

test('the sentences imported by the service worker and client.js exist', () => {
  assert.equal(typeof STR.converter.unreadable, 'string');
  assert.ok(STR.errors[ERROR.HOST_OUTDATED].includes('bash install/install.sh'));
});

test('every job stage of the protocol has a label', () => {
  for (const stage of Object.values(JOB_STAGE)) assert.ok(STR.stage[stage], stage);
});

test('messageFor prefers the message that came with the error', () => {
  const error = { code: ERROR.UNAVAILABLE, message: 'Questo video è privato.' };
  assert.equal(messageFor(error), 'Questo video è privato.');
});

test('messageFor falls back to the code, then to INTERNAL', () => {
  assert.equal(messageFor({ code: ERROR.NO_SPACE, message: '' }), STR.errors[ERROR.NO_SPACE]);
  assert.equal(messageFor({ code: 'SOMETHING_NEW' }), STR.errors[ERROR.INTERNAL]);
  assert.equal(messageFor(null), STR.errors[ERROR.INTERNAL]);
});

test('messageFor never shows the text of a programming error', () => {
  assert.equal(messageFor(new TypeError('job is undefined')), STR.errors[ERROR.INTERNAL]);
});

test('PoundSad has a label for its job detail and texts for the row', () => {
  assert.equal(STR.detail.poundsad, 'PoundSad');
  assert.equal(STR.job.sendToPoundSad, 'Invia a PoundSad');
  assert.equal(STR.job.sentToPoundSad(1), 'Inviato a PoundSad');
  assert.equal(STR.job.sentToPoundSad(2), '2 file inviati a PoundSad');
  assert.equal(typeof STR.converter.poundsad, 'string');
});
