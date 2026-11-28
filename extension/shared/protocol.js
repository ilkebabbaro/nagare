/**
 * Shared vocabulary between the UI pages and the service worker.
 * Source of truth: docs/PROTOCOL.md. The native host mirrors these values in Python.
 */

export const HOST_NAME = 'com.nagare.host';

/** Must equal Hello.protocol: a mismatch means the local component needs reinstalling. */
export const PROTOCOL_VERSION = 2;

/** Message types for chrome.runtime.sendMessage({ type, payload }). */
export const MSG = Object.freeze({
  HOST_STATUS: 'host.status',
  HOST_HELLO: 'host.hello',
  MEDIA_PROBE: 'media.probe',
  MEDIA_DOWNLOAD: 'media.download',
  CONVERT_BEGIN: 'convert.begin',
  CONVERT_CHUNK: 'convert.chunk',
  CONVERT_COMMIT: 'convert.commit',
  JOB_CANCEL: 'job.cancel',
  JOBS_CLEAR: 'jobs.clear',
  FOLDER_OPEN: 'folder.open',
  TOOLS_UPDATE: 'tools.update',
  POUNDSAD_STATUS: 'poundsad.status',
  POUNDSAD_SEND: 'poundsad.send',
  POUNDSAD_SEND_JOB: 'poundsad.sendJob',
  EXTENSION_RELOAD: 'extension.reload',
});

export const SITE = Object.freeze({ YOUTUBE: 'youtube', INSTAGRAM: 'instagram' });

export const MODE = Object.freeze({ VIDEO: 'video', AUDIO: 'audio' });

export const VIDEO_CONTAINERS = Object.freeze(['mp4', 'mkv']);

export const AUDIO_FORMATS = Object.freeze(['mp3', 'm4a', 'opus', 'flac', 'wav']);

export const CONVERT_TARGETS = Object.freeze({
  video: Object.freeze(['mp4', 'mkv', 'webm', 'mov', 'avi']),
  audio: Object.freeze(['mp3', 'm4a', 'ogg', 'opus', 'flac', 'wav']),
});

export const JOB_STATUS = Object.freeze({
  QUEUED: 'queued',
  RUNNING: 'running',
  DONE: 'done',
  ERROR: 'error',
  CANCELED: 'canceled',
});

export const TERMINAL_STATUSES = Object.freeze([
  JOB_STATUS.DONE,
  JOB_STATUS.ERROR,
  JOB_STATUS.CANCELED,
]);

/**
 * True when a job has reached its final state (done, error or canceled).
 * @param {{ status: string }} job
 * @returns {boolean}
 */
export function isFinished(job) {
  return TERMINAL_STATUSES.includes(job.status);
}

/**
 * True while a job still needs the connection to the local component: it is queued or running,
 * or a manual PoundSad send of it is in progress (PoundSadOutcome with ok: null).
 * @param {{ status: string, poundsad?: { ok: boolean | null } | null }} job
 * @returns {boolean}
 */
export function isBusy(job) {
  return !isFinished(job) || job.poundsad?.ok === null;
}

export const JOB_STAGE = Object.freeze({
  UPLOAD: 'upload',
  DOWNLOAD: 'download',
  POSTPROCESS: 'postprocess',
  CONVERT: 'convert',
  SEND: 'send',
});

export const ERROR = Object.freeze({
  HOST_MISSING: 'HOST_MISSING',
  HOST_FORBIDDEN: 'HOST_FORBIDDEN',
  HOST_DISCONNECTED: 'HOST_DISCONNECTED',
  HOST_OUTDATED: 'HOST_OUTDATED',
  EXTENSION_OUTDATED: 'EXTENSION_OUTDATED',
  BUSY: 'BUSY',
  TIMEOUT: 'TIMEOUT',
  BAD_REQUEST: 'BAD_REQUEST',
  UNSUPPORTED_URL: 'UNSUPPORTED_URL',
  TOOL_MISSING: 'TOOL_MISSING',
  LOGIN_REQUIRED: 'LOGIN_REQUIRED',
  UNAVAILABLE: 'UNAVAILABLE',
  PROBE_FAILED: 'PROBE_FAILED',
  DOWNLOAD_FAILED: 'DOWNLOAD_FAILED',
  CONVERT_FAILED: 'CONVERT_FAILED',
  UPLOAD_INVALID: 'UPLOAD_INVALID',
  TOO_LARGE: 'TOO_LARGE',
  NO_SPACE: 'NO_SPACE',
  NOT_FOUND: 'NOT_FOUND',
  UNSUPPORTED: 'UNSUPPORTED',
  POUNDSAD_CLOSED: 'POUNDSAD_CLOSED',
  POUNDSAD_REFUSED: 'POUNDSAD_REFUSED',
  INTERNAL: 'INTERNAL',
});

export const STORAGE = Object.freeze({
  JOB_PREFIX: 'job:',
  PROBE_PREFIX: 'probe:',
  CLIPS_PREFIX: 'clips:',
  SETTINGS: 'settings',
  RELOADED_FOR: 'reloadedFor',
});

export const DEFAULT_SETTINGS = Object.freeze({
  theme: 'auto',
  mode: MODE.VIDEO,
  container: 'mp4',
  audioFormat: 'mp3',
  convertQuality: 'high',
  poundsadAuto: false,
});

export const LIMITS = Object.freeze({
  MAX_UPLOAD_BYTES: 8 * 1024 ** 3,
  MAX_URL_LENGTH: 2048,
  MAX_TITLE_LENGTH: 300,
  MAX_SECTIONS: 10,
  MIN_SECTION_SECONDS: 0.5,
  MAX_SECTION_END_SECONDS: 86_400,
});

export const TIMEOUTS_MS = Object.freeze({
  HELLO: 10_000,
  PROBE: 120_000,
  TOOLS_UPDATE: 150_000,
  POUNDSAD_STATUS: 10_000,
  POUNDSAD_SEND: 320_000,
  DEFAULT: 30_000,
});

/** Optional permissions that let the host reuse the browser's Instagram session. */
export const INSTAGRAM_PERMISSIONS = Object.freeze({
  permissions: Object.freeze(['cookies']),
  origins: Object.freeze(['https://*.instagram.com/*']),
});

const SITE_BY_HOST = new Map([
  ['youtube.com', SITE.YOUTUBE],
  ['www.youtube.com', SITE.YOUTUBE],
  ['m.youtube.com', SITE.YOUTUBE],
  ['music.youtube.com', SITE.YOUTUBE],
  ['youtu.be', SITE.YOUTUBE],
  ['youtube-nocookie.com', SITE.YOUTUBE],
  ['www.youtube-nocookie.com', SITE.YOUTUBE],
  ['instagram.com', SITE.INSTAGRAM],
  ['www.instagram.com', SITE.INSTAGRAM],
]);

const YOUTUBE_VIDEO_PATH = /^\/(?:shorts|live|embed)\/[\w-]{6,}/;
// Instagram share links may carry the author's name before the post kind.
const INSTAGRAM_POST_PATH = /^(?:\/[\w.]+)?\/(?:p|reels?|tv)\/[\w-]+|^\/stories\/[\w.]+\/\d+/;

/** Parses an https URL on an allowed host, or returns null. */
function parseAllowed(rawUrl) {
  if (typeof rawUrl !== 'string' || rawUrl.length > LIMITS.MAX_URL_LENGTH) return null;
  let url;
  try {
    url = new URL(rawUrl.trim());
  } catch {
    return null;
  }
  if (url.protocol !== 'https:' || url.username || url.password || url.port) return null;
  const site = SITE_BY_HOST.get(url.hostname);
  return site ? { url, site } : null;
}

/**
 * Tells which supported site a URL belongs to. UX only: the host validates again.
 * @param {string} rawUrl
 * @returns {'youtube' | 'instagram' | null}
 */
export function detectSite(rawUrl) {
  return parseAllowed(rawUrl)?.site ?? null;
}

/**
 * True when the URL points to a single video or post, so the popup can analyse it right away.
 * @param {string} rawUrl
 * @returns {boolean}
 */
export function isMediaPage(rawUrl) {
  const parsed = parseAllowed(rawUrl);
  if (!parsed) return false;
  const { url, site } = parsed;
  if (site === SITE.INSTAGRAM) return INSTAGRAM_POST_PATH.test(url.pathname);
  if (url.hostname === 'youtu.be') return url.pathname.length > 1;
  return (url.pathname === '/watch' && url.searchParams.has('v'))
    || YOUTUBE_VIDEO_PATH.test(url.pathname);
}
