// Run with: deno test --no-check --allow-read tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { ProtocolError } from '../../extension/background/errors.js';
import { createRouter } from '../../extension/background/router.js';
import { VERDICT, compareVersions, helloVerdict } from '../../extension/background/update-check.js';
import { ERROR, MSG, PROTOCOL_VERSION, STORAGE } from '../../extension/shared/protocol.js';
import { STR } from '../../extension/shared/strings.js';

const EXTENSION_ID = 'nagare-test-id';
const OWN_PAGE = { id: EXTENSION_ID, url: `chrome-extension://${EXTENSION_ID}/popup/popup.html` };

/**
 * A fake chrome.* for the router: the running manifest version, how the extension is
 * installed (null: no chrome.management at all), the stored jobs and storage.local.
 */
function stubChrome({ version = '1.2.0', installType = 'development', jobs = [], local = {} } = {}) {
  const calls = { reloads: 0, localWrites: [] };
  const session = Object.fromEntries(jobs.map((job) => [`job:${job.id}`, job]));
  globalThis.chrome = {
    runtime: {
      id: EXTENSION_ID,
      getURL: (path) => `chrome-extension://${EXTENSION_ID}/${path}`,
      getManifest: () => ({ version }),
      reload: () => { calls.reloads += 1; },
    },
    ...(installType === null ? {} : {
      management: { getSelf: async () => ({ id: EXTENSION_ID, installType }) },
    }),
    storage: {
      session: {
        async get(keys) {
          if (keys == null) return structuredClone(session);
          return Object.fromEntries([keys].flat().filter((key) => key in session)
            .map((key) => [key, structuredClone(session[key])]));
        },
        async set() {},
        async remove() {},
      },
      local: {
        async get(key) { return key in local ? { [key]: local[key] } : {}; },
        async set(values) {
          calls.localWrites.push(values);
          Object.assign(local, values);
        },
      },
    },
  };
  return { calls, local };
}

/** A fake NativeHost that greets with `hello`, or fails with `error`. */
function stubHost({ hello, error } = {}) {
  return {
    async hello() {
      if (error) throw error;
      return hello;
    },
    async request() { throw new Error('the host should not be asked'); },
  };
}

const hello = (changes = {}) => ({
  version: '1.2.0', protocol: PROTOCOL_VERSION, outputDir: '/home/u/Scaricati/Nagare', tools: {}, ...changes,
});

function ask(host, type, sender = OWN_PAGE) {
  return new Promise((resolve) => {
    const keptOpen = createRouter(host)({ type, payload: {} }, sender, resolve);
    if (!keptOpen) resolve(null);
  });
}

const nextTask = () => new Promise((resolve) => setTimeout(resolve, 0));

// Versions

test('compareVersions compares each component as a number', () => {
  assert.equal(compareVersions('1.10.0', '1.9.0'), 1);
  assert.equal(compareVersions('1.9.0', '1.10.0'), -1);
  assert.equal(compareVersions('2.0.0', '1.99.99'), 1);
  assert.equal(compareVersions('1.2.0', '1.2.0'), 0);
});

test('compareVersions treats missing components as zeros', () => {
  assert.equal(compareVersions('1.2', '1.2.0'), 0);
  assert.equal(compareVersions('1.2.0.1', '1.2'), 1);
  assert.equal(compareVersions('1', '1.0.1'), -1);
});

test('compareVersions refuses what is not a dotted run of numbers', () => {
  for (const bad of ['', '1.2.0rc1', '1..2', 'v1.2', null, undefined, 3]) {
    assert.equal(compareVersions(bad, '1.0.0'), null, String(bad));
    assert.equal(compareVersions('1.0.0', bad), null, String(bad));
  }
});

test('helloVerdict follows the three cases of the protocol', () => {
  const running = { protocol: 2, version: '1.9.0' };
  assert.equal(helloVerdict({ protocol: 1, version: '9.0.0' }, running), VERDICT.HOST_OUTDATED);
  assert.equal(helloVerdict({ protocol: 3, version: '1.0.0' }, running), VERDICT.EXTENSION_OUTDATED);
  assert.equal(helloVerdict({ protocol: 2, version: '1.10.0' }, running), VERDICT.UPDATE);
  assert.equal(helloVerdict({ protocol: 2, version: '1.9.0' }, running), VERDICT.CURRENT);
  assert.equal(helloVerdict({ protocol: 2, version: '1.8.5' }, running), VERDICT.CURRENT);
});

test('helloVerdict reads a malformed protocol as an outdated host, a malformed version as current', () => {
  const running = { protocol: 2, version: '1.2.0' };
  assert.equal(helloVerdict({ protocol: '3', version: '1.3.0' }, running), VERDICT.HOST_OUTDATED);
  assert.equal(helloVerdict({ version: '1.3.0' }, running), VERDICT.HOST_OUTDATED);
  assert.equal(helloVerdict(null, running), VERDICT.HOST_OUTDATED);
  assert.equal(helloVerdict({ protocol: 2, version: 'dev' }, running), VERDICT.CURRENT);
});

// host.status

test('host.status: the same version is connected, without update', async () => {
  stubChrome();
  const answer = await ask(stubHost({ hello: hello() }), MSG.HOST_STATUS);
  assert.deepEqual(answer, { ok: true, result: { connected: true, hello: hello() } });
});

test('host.status: an older protocol is HOST_OUTDATED, with no update', async () => {
  stubChrome();
  const { result } = await ask(stubHost({ hello: hello({ protocol: PROTOCOL_VERSION - 1 }) }), MSG.HOST_STATUS);
  assert.deepEqual(result, {
    connected: false,
    error: { code: ERROR.HOST_OUTDATED, message: STR.errors[ERROR.HOST_OUTDATED] },
  });
});

test('host.status: a newer protocol is EXTENSION_OUTDATED, with the update', async () => {
  stubChrome();
  const host = stubHost({ hello: hello({ protocol: PROTOCOL_VERSION + 1, version: '1.3.0' }) });
  const { result } = await ask(host, MSG.HOST_STATUS);
  assert.deepEqual(result, {
    connected: false,
    error: { code: ERROR.EXTENSION_OUTDATED, message: STR.errors[ERROR.EXTENSION_OUTDATED] },
    update: { version: '1.3.0', reloadable: true },
  });
});

test('host.status: same protocol and a newer version is connected, with the update', async () => {
  stubChrome({ version: '1.9.0' });
  const newer = hello({ version: '1.10.0' });
  const { result } = await ask(stubHost({ hello: newer }), MSG.HOST_STATUS);
  assert.deepEqual(result, { connected: true, hello: newer, update: { version: '1.10.0', reloadable: true } });
});

test('host.status: an older host version of the same protocol needs nothing', async () => {
  stubChrome({ version: '1.10.0' });
  const { result } = await ask(stubHost({ hello: hello({ version: '1.9.0' }) }), MSG.HOST_STATUS);
  assert.equal(result.connected, true);
  assert.equal('update' in result, false);
});

test('host.status: only an unpacked extension is reloadable', async () => {
  const host = stubHost({ hello: hello({ version: '1.3.0' }) });
  for (const [installType, reloadable] of [['development', true], ['normal', false], ['sideload', false], [null, false]]) {
    stubChrome({ installType });
    const { result } = await ask(host, MSG.HOST_STATUS);
    assert.deepEqual(result.update, { version: '1.3.0', reloadable }, String(installType));
  }
});

test('host.status: a failing management.getSelf means not reloadable', async () => {
  stubChrome();
  chrome.management.getSelf = async () => { throw new Error('not allowed'); };
  const { result } = await ask(stubHost({ hello: hello({ version: '1.3.0' }) }), MSG.HOST_STATUS);
  assert.deepEqual(result.update, { version: '1.3.0', reloadable: false });
});

test('host.status: a host that cannot start is part of the status', async () => {
  stubChrome();
  const error = new ProtocolError(ERROR.HOST_MISSING);
  const { ok, result } = await ask(stubHost({ error }), MSG.HOST_STATUS);
  assert.equal(ok, true);
  assert.deepEqual(result, { connected: false, error: { code: ERROR.HOST_MISSING, message: error.message } });
});

// extension.reload

test('extension.reload records the version, answers, then reloads', async () => {
  const { calls, local } = stubChrome();
  const answer = await ask(stubHost({ hello: hello({ version: '1.3.0' }) }), MSG.EXTENSION_RELOAD);
  assert.deepEqual(answer, { ok: true, result: {} });
  assert.equal(local[STORAGE.RELOADED_FOR], '1.3.0');
  assert.equal(calls.reloads, 0, 'not before the answer is out');
  await nextTask();
  assert.equal(calls.reloads, 1);
});

test('extension.reload also reloads for EXTENSION_OUTDATED', async () => {
  const { calls, local } = stubChrome();
  const host = stubHost({ hello: hello({ protocol: PROTOCOL_VERSION + 1, version: '2.0.0' }) });
  assert.deepEqual(await ask(host, MSG.EXTENSION_RELOAD), { ok: true, result: {} });
  assert.equal(local[STORAGE.RELOADED_FOR], '2.0.0');
  await nextTask();
  assert.equal(calls.reloads, 1);
});

async function assertRefused(options, host, code) {
  const { calls } = stubChrome(options);
  const answer = await ask(host, MSG.EXTENSION_RELOAD);
  assert.equal(answer.ok, false);
  assert.equal(answer.error.code, code);
  await nextTask();
  assert.equal(calls.reloads, 0);
  assert.deepEqual(calls.localWrites, []);
}

test('extension.reload is BAD_REQUEST without an update', async () => {
  await assertRefused({}, stubHost({ hello: hello() }), ERROR.BAD_REQUEST);
  await assertRefused({}, stubHost({ error: new ProtocolError(ERROR.HOST_MISSING) }), ERROR.BAD_REQUEST);
});

test('extension.reload is BAD_REQUEST when the extension is not unpacked', async () => {
  const host = stubHost({ hello: hello({ version: '1.3.0' }) });
  await assertRefused({ installType: 'normal' }, host, ERROR.BAD_REQUEST);
  await assertRefused({ installType: null }, host, ERROR.BAD_REQUEST);
});

test('extension.reload is BUSY while a job is queued or running', async () => {
  const host = stubHost({ hello: hello({ version: '1.3.0' }) });
  for (const status of ['queued', 'running']) {
    const jobs = [{ id: 'a', status: 'done' }, { id: 'b', status }];
    await assertRefused({ jobs }, host, ERROR.BUSY);
  }
});

test('extension.reload ignores finished jobs', async () => {
  const jobs = ['done', 'error', 'canceled'].map((status, index) => ({ id: String(index), status }));
  const { calls } = stubChrome({ jobs });
  const answer = await ask(stubHost({ hello: hello({ version: '1.3.0' }) }), MSG.EXTENSION_RELOAD);
  assert.equal(answer.ok, true);
  await nextTask();
  assert.equal(calls.reloads, 1);
});

test('extension.reload answers only the extension pages', async () => {
  const { calls } = stubChrome();
  const host = stubHost({ hello: hello({ version: '1.3.0' }) });
  const web = { id: EXTENSION_ID, url: 'https://www.youtube.com/watch?v=x' };
  const other = { id: 'someone-else', url: `chrome-extension://someone-else/popup.html` };
  assert.equal(await ask(host, MSG.EXTENSION_RELOAD, web), null);
  assert.equal(await ask(host, MSG.EXTENSION_RELOAD, other), null);
  await nextTask();
  assert.equal(calls.reloads, 0);
});

test('a manual PoundSad send in progress keeps a finished job busy', async () => {
  const { isBusy } = await import('../../extension/shared/protocol.js');
  assert.equal(isBusy({ status: 'running' }), true);
  assert.equal(isBusy({ status: 'done', poundsad: null }), false);
  assert.equal(isBusy({ status: 'done', poundsad: { ok: null, count: 1 } }), true);
  assert.equal(isBusy({ status: 'done', poundsad: { ok: false, count: 1, canceled: true } }), false);
});
