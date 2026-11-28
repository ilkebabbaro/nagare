/**
 * Answers the requests of the extension's own pages (docs/PROTOCOL.md, "Messaggi"): a few are
 * handled here, the others are forwarded to the native host.
 */
import { ERROR, MSG, PROTOCOL_VERSION } from '../shared/protocol.js';
import { ProtocolError, toErrorShape } from './errors.js';
import { withInstagramCookies } from './instagram-session.js';
import { clearFinishedJobs } from './job-store.js';
import { sendJob } from './poundsad-send.js';
import { cacheProbe, getCachedProbe } from './probe-cache.js';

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
 * that speaks another protocol version (the installer has to be run again).
 */
async function hostStatus(host) {
  try {
    const hello = await host.hello();
    if (hello.protocol !== PROTOCOL_VERSION) throw new ProtocolError(ERROR.HOST_OUTDATED);
    return { connected: true, hello };
  } catch (error) {
    return { connected: false, error: toErrorShape(error) };
  }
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
