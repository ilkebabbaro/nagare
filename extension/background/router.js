/**
 * Answers the requests of the extension's own pages (docs/PROTOCOL.md, "Messaggi"): a few are
 * handled here, the others are forwarded to the native host.
 */
import { ERROR, MSG, PROTOCOL_VERSION, STORAGE } from '../shared/protocol.js';
import { ProtocolError, toErrorShape } from './errors.js';
import { withInstagramCookies } from './instagram-session.js';
import { clearFinishedJobs, hasActiveJobs } from './job-store.js';
import { sendJob } from './poundsad-send.js';
import { cacheProbe, getCachedProbe } from './probe-cache.js';
import { VERDICT, helloVerdict } from './update-check.js';

/**
 * Builds the chrome.runtime.onMessage listener. Answers are { ok: true, result } or
 * { ok: false, error: { code, message } }.
 * @param {import('./native-host.js').NativeHost} host
 * @returns {Function}
 */
export function createRouter(host) {
  return (message, sender, sendResponse) => {
    if (!isOwnPage(sender)) return false;
    handle(host, message).then(
      (result) => sendResponse({ ok: true, result }),
      (error) => sendResponse({ ok: false, error: toErrorShape(error) }),
    );
    return true; // keeps the channel open for the asynchronous answer
  };
}

/** Only pages of this extension may reach the host: never web pages or other extensions. */
function isOwnPage(sender) {
  return sender.id === chrome.runtime.id
    && typeof sender.url === 'string'
    && sender.url.startsWith(chrome.runtime.getURL(''));
}

async function handle(host, message) {
  const payload = message?.payload ?? {};
  if (typeof payload !== 'object' || Array.isArray(payload)) {
    throw new ProtocolError(ERROR.BAD_REQUEST);
  }
  switch (message?.type) {
    case MSG.HOST_STATUS:
      return hostStatus(host);
    case MSG.JOBS_CLEAR:
      await clearFinishedJobs();
      return {};
    case MSG.EXTENSION_RELOAD:
      return reloadExtension(host);
    case MSG.MEDIA_PROBE:
      return probe(host, payload);
    case MSG.MEDIA_DOWNLOAD:
      return host.request(MSG.MEDIA_DOWNLOAD, await withInstagramCookies(payload));
    case MSG.TOOLS_UPDATE:
      return updateTools(host, payload);
    case MSG.POUNDSAD_SEND_JOB:
      return sendJob(host, payload);
    case MSG.CONVERT_BEGIN:
    case MSG.CONVERT_CHUNK:
    case MSG.CONVERT_COMMIT:
    case MSG.JOB_CANCEL:
    case MSG.FOLDER_OPEN:
    case MSG.POUNDSAD_STATUS:
    case MSG.POUNDSAD_SEND:
      return host.request(message.type, payload);
    default:
      // Unknown types, and host.hello: only the service worker greets the host.
      throw new ProtocolError(ERROR.BAD_REQUEST);
  }
}

/**
 * host.status never fails: a missing or broken host is part of the status, and so is a host
 * that speaks another protocol version or that the installer has updated together with the
 * extension files the browser has not loaded yet (docs/PROTOCOL.md, "HostStatus").
 */
async function hostStatus(host) {
  let hello;
  try {
    hello = await host.hello();
  } catch (error) {
    return { connected: false, error: toErrorShape(error) };
  }
  const running = { protocol: PROTOCOL_VERSION, version: chrome.runtime.getManifest().version };
  switch (helloVerdict(hello, running)) {
    case VERDICT.CURRENT:
      return { connected: true, hello };
    case VERDICT.UPDATE:
      return { connected: true, hello, update: await updateFor(hello) };
    case VERDICT.EXTENSION_OUTDATED:
      return {
        connected: false,
        error: toErrorShape(new ProtocolError(ERROR.EXTENSION_OUTDATED)),
        update: await updateFor(hello),
      };
    default:
      return { connected: false, error: toErrorShape(new ProtocolError(ERROR.HOST_OUTDATED)) };
  }
}

async function updateFor(hello) {
  return { version: String(hello.version), reloadable: await isUnpacked() };
}

/**
 * Only an extension loaded as unpacked ("development") reloads from files the installer can
 * replace. management.getSelf needs no permission in Chromium and Firefox; should a browser
 * lack it, the UI explains how to install the new package instead.
 */
async function isUnpacked() {
  try {
    const self = await chrome.management?.getSelf?.();
    return self?.installType === 'development';
  } catch {
    return false;
  }
}

/**
 * extension.reload: reloading closes the native port, so it waits until no job is active.
 * The version is remembered first, so that the pages can tell when a reload did not bring it
 * (the browser reads the extension from another folder).
 */
async function reloadExtension(host) {
  const { update } = await hostStatus(host);
  if (update?.reloadable !== true) throw new ProtocolError(ERROR.BAD_REQUEST);
  if (await hasActiveJobs()) throw new ProtocolError(ERROR.BUSY);
  await chrome.storage.local.set({ [STORAGE.RELOADED_FOR]: update.version });
  // The answer is posted as soon as this promise settles, before any timer runs.
  setTimeout(() => chrome.runtime.reload(), 0);
  return {};
}

async function probe(host, payload) {
  const cached = await getCachedProbe(payload.url);
  if (cached) return cached;
  const info = await host.request(MSG.MEDIA_PROBE, await withInstagramCookies(payload));
  await cacheProbe(payload.url, info);
  return info;
}

/** The host reads tool versions only at startup, so the cached hello learns the new one here. */
async function updateTools(host, payload) {
  const result = await host.request(MSG.TOOLS_UPDATE, payload);
  host.reviseHello((hello) => withYtdlpVersion(hello, result.version));
  return result;
}

function withYtdlpVersion(hello, version) {
  const ytdlp = { ...hello.tools.ytdlp, version };
  return { ...hello, tools: { ...hello.tools, ytdlp } };
}
