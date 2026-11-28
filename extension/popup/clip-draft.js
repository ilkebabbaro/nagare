/**
 * Draft of the clips of each page in chrome.storage.session (`clips:<url>`, docs/PROTOCOL.md).
 * The popup closes as soon as the user goes back to the video to look for the next point, so
 * every change is saved at once and read back when the popup opens again on the same page.
 */

import { readDraft } from '../shared/clips.js';
import { STORAGE } from '../shared/protocol.js';

const MAX_ENTRIES = 20;
const MAX_AGE_MS = 24 * 60 * 60_000;

let lastWrite = Promise.resolve();
let pruned = false;

function draftKey(url) {
  return STORAGE.CLIPS_PREFIX + url;
}

/** Writes run one after the other: a quick burst of edits must land in order. */
function queue(write) {
  const next = lastWrite.then(write);
  lastWrite = next.catch(() => {});
  return next;
}

/**
 * @param {string} url the address the page was probed with, as for the `probe:` key
 * @returns {Promise<{ enabled: boolean, sections: Array<{ start: number | null, end: number | null }> } | null>}
 */
export async function loadDraft(url) {
  await lastWrite;
  const key = draftKey(url);
  const { [key]: entry } = await chrome.storage.session.get(key);
  if (!entry || Date.now() - entry.at > MAX_AGE_MS) return null;
  return readDraft(entry);
}

/**
 * Saves the draft of a page; the first save of each popup also drops old drafts.
 * @param {string} url
 * @param {{ enabled: boolean, sections: Array<{ start: number | null, end: number | null }> }} draft
 * @returns {Promise<void>}
 */
export function saveDraft(url, { enabled, sections }) {
  return queue(async () => {
    await chrome.storage.session.set({ [draftKey(url)]: { at: Date.now(), enabled, sections } });
    if (pruned) return;
    pruned = true;
    await prune();
  });
}

/**
 * Forgets the draft of a page, once its clips are on their way.
 * @param {string} url
 * @returns {Promise<void>}
 */
export function clearDraft(url) {
  return queue(() => chrome.storage.session.remove(draftKey(url)));
}

/** Drops drafts older than MAX_AGE_MS and the oldest beyond MAX_ENTRIES. */
async function prune() {
  const now = Date.now();
  const items = await chrome.storage.session.get(null);
  const stale = Object.entries(items)
    .filter(([key]) => key.startsWith(STORAGE.CLIPS_PREFIX))
    .sort(([, a], [, b]) => (b?.at ?? 0) - (a?.at ?? 0)) // newest first
    .filter(([, entry], rank) => rank >= MAX_ENTRIES || !(now - (entry?.at ?? 0) <= MAX_AGE_MS))
    .map(([key]) => key);
  if (stale.length) await chrome.storage.session.remove(stale);
}
