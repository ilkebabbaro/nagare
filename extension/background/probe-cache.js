/**
 * Short-lived cache of media.probe results in chrome.storage.session, so that reopening the
 * popup on the same page answers at once instead of running yt-dlp again. Errors are not cached.
 */
import { STORAGE } from '../shared/protocol.js';

const MAX_AGE_MS = 10 * 60_000;
const MAX_ENTRIES = 20;

function probeKey(url) {
  return STORAGE.PROBE_PREFIX + url;
}

function isFresh(entry, now) {
  return now - entry.at < MAX_AGE_MS;
}

/**
 * @param {string} url as the page sent it
 * @returns {Promise<object | null>} the cached MediaInfo, or null
 */
export async function getCachedProbe(url) {
  const key = probeKey(url);
  const { [key]: entry } = await chrome.storage.session.get(key);
  return entry && isFresh(entry, Date.now()) ? entry.info : null;
}

/**
 * Caches a MediaInfo, then drops expired entries and the oldest beyond MAX_ENTRIES.
 * @param {string} url as the page sent it
 * @param {object} info MediaInfo
 * @returns {Promise<void>}
 */
export async function cacheProbe(url, info) {
  const now = Date.now();
  await chrome.storage.session.set({ [probeKey(url)]: { at: now, info } });
  const items = await chrome.storage.session.get(null);
  const stale = Object.entries(items)
    .filter(([key]) => key.startsWith(STORAGE.PROBE_PREFIX))
    .sort(([, a], [, b]) => b.at - a.at) // newest first
    .filter(([, entry], rank) => rank >= MAX_ENTRIES || !isFresh(entry, now))
    .map(([key]) => key);
  await chrome.storage.session.remove(stale);
}
