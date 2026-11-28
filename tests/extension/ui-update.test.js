// Run with: deno test --no-check --allow-read tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { ERROR } from '../../extension/shared/protocol.js';
import { STR } from '../../extension/shared/strings.js';
import { OFFER, updateNotice, updateOffer } from '../../extension/shared/update-text.js';

const reloadable = { version: '1.3.0', reloadable: true };
const packaged = { version: '1.3.0', reloadable: false };
const outdatedError = { code: ERROR.EXTENSION_OUTDATED, message: STR.errors[ERROR.EXTENSION_OUTDATED] };

test('updateOffer: an unpacked extension gets «Ricarica»', () => {
  assert.equal(updateOffer(reloadable, null), OFFER.RELOAD);
  assert.equal(updateOffer(reloadable, '1.2.9'), OFFER.RELOAD);
});

test('updateOffer: a reload already used for this version points at the right folder', () => {
  assert.equal(updateOffer(reloadable, '1.3.0'), OFFER.MOVED);
});

test('updateOffer: a packed extension needs the new package, whatever was reloaded', () => {
  assert.equal(updateOffer(packaged, null), OFFER.PACKAGE);
  assert.equal(updateOffer(packaged, '1.3.0'), OFFER.PACKAGE);
});

test('updateNotice: connected, it announces the new version', () => {
  const status = { connected: true, hello: {}, update: reloadable };
  assert.deepEqual(updateNotice(status, null), {
    offer: OFFER.RELOAD,
    title: 'Nagare è stato aggiornato alla 1.3.0.',
    text: STR.update.reloadText,
  });
  assert.equal(updateNotice(status, '1.3.0').text, STR.update.movedText);
  assert.equal(updateNotice({ ...status, update: packaged }, null).text, STR.update.packageText);
});

test('updateNotice: EXTENSION_OUTDATED says why nothing works, then the way out', () => {
  const status = { connected: false, error: outdatedError, update: reloadable };
  const notice = updateNotice(status, null);
  assert.equal(notice.offer, OFFER.RELOAD);
  assert.equal(notice.title, STR.update.outdatedTitle);
  assert.ok(notice.text.startsWith(STR.update.outdatedText('1.3.0')), notice.text);
  assert.ok(notice.text.endsWith(STR.update.reloadText), notice.text);
  assert.ok(updateNotice(status, '1.3.0').text.endsWith(STR.update.movedText));
  assert.ok(updateNotice({ ...status, update: packaged }, null).text.endsWith(STR.update.packageText));
});

test('the update texts name the folder, the .xpi and the local component', () => {
  assert.equal(STR.update.folder, '~/.local/share/nagare/extension');
  assert.ok(STR.update.movedText.endsWith(':'));
  assert.ok(STR.update.packageText.includes('.xpi'));
  assert.ok(STR.update.outdatedText('1.3.0').includes('componente locale'));
  assert.ok(STR.update.reloadLabel('1.3.0').startsWith(STR.update.reload), 'label in name');
  for (const text of [STR.update.reloadText, STR.update.movedText, STR.update.packageText,
    STR.update.busy, STR.update.outdatedText('1.3.0')]) {
    assert.ok(!/host/i.test(text), text);
  }
});
