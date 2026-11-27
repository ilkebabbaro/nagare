// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { ERROR, JOB_STAGE } from '../../extension/shared/protocol.js';
import { STR, messageFor } from '../../extension/shared/strings.js';

test('every error code of the protocol has an Italian fallback', () => {
  for (const code of Object.values(ERROR)) assert.ok(STR.errors[code], code);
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
