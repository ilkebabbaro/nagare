/**
 * Clips ("spezzoni") of a download: the rules of docs/PROTOCOL.md (Spezzoni), checked in the
 * UI before the host checks them again, and the shape of the draft kept between two openings
 * of the popup. Pure functions, no DOM, no chrome.*.
 */

import { LIMITS } from './protocol.js';

/** Why a clip cannot be sent; the strings live in STR.clips.errors. */
export const CLIP_ERROR = Object.freeze({
  UNREADABLE: 'unreadable', // the text is not a time
  MISSING: 'missing',       // the field is empty
  ORDER: 'order',           // end not after start
  SHORT: 'short',           // shorter than LIMITS.MIN_SECTION_SECONDS
  DURATION: 'duration',     // beyond the end of the video
  MAX: 'max',               // beyond LIMITS.MAX_SECTION_END_SECONDS
  OVERLAP: 'overlap',       // overlaps another clip
});

/** The host rounds to the millisecond; rounding here too makes both sides agree on overlaps. */
function roundMs(seconds) {
  return Math.round(seconds * 1000) / 1000;
}

function isTime(value) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0;
}

/**
 * The first problem of one clip, without looking at the others.
 * @param {{ start: number | null | undefined, end: number | null | undefined }} row a value is
 *   a number of seconds, null for an empty field, NaN for text that is not a time
 * @param {number | null} duration MediaInfo.duration, null when unknown
 * @returns {{ code: string, field: 'start' | 'end' } | null}
 */
function rowProblem(row, duration) {
  for (const field of ['start', 'end']) {
    const value = row[field];
    if (value == null) continue;
    if (!isTime(value)) return { code: CLIP_ERROR.UNREADABLE, field };
  }
  for (const field of ['start', 'end']) {
    if (row[field] == null) return { code: CLIP_ERROR.MISSING, field };
  }
  const start = roundMs(row.start);
  const end = roundMs(row.end);
  if (end <= start) return { code: CLIP_ERROR.ORDER, field: 'end' };
  // Rounded again, as the host does: 1.7 - 1.2 is 0.49999999999999994.
  if (roundMs(end - start) < LIMITS.MIN_SECTION_SECONDS) return { code: CLIP_ERROR.SHORT, field: 'end' };
  if (duration != null && start >= duration) return { code: CLIP_ERROR.DURATION, field: 'start' };
  if (duration != null && end > duration) return { code: CLIP_ERROR.DURATION, field: 'end' };
  if (end > LIMITS.MAX_SECTION_END_SECONDS) return { code: CLIP_ERROR.MAX, field: 'end' };
  return null;
}

/**
 * Checks every clip as the host would, plus the length of the video the host does not know.
 * Clips may touch (one ends where the next starts) but not overlap; the later one, by start,
 * carries the overlap and names the earlier one in `other`.
 * @param {Array<{ start: number | null, end: number | null }>} rows in the order shown
 * @param {{ duration?: number | null }} [media]
 * @returns {{
 *   valid: boolean,
 *   problems: Array<{ code: string, field: 'start' | 'end', other?: number } | null>,
 *   sections: Array<{ start: number, end: number }>
 * }} problems has one entry per row; sections are the clips to send, sorted by start, empty
 *   unless valid
 */
export function checkSections(rows, { duration = null } = {}) {
  const known = isTime(duration) && duration > 0 ? duration : null;
  const problems = rows.map((row) => rowProblem(row, known));
  const sound = rows
    .map((row, index) => ({ index, start: roundMs(row.start), end: roundMs(row.end) }))
    .filter(({ index }) => problems[index] === null)
    .sort((a, b) => a.start - b.start || a.end - b.end);
  // Each clip is compared with the one reaching furthest so far, so a long clip that swallows
  // several short ones is caught for each of them.
  let reach = null;
  for (const clip of sound) {
    if (reach && clip.start < reach.end) {
      problems[clip.index] = { code: CLIP_ERROR.OVERLAP, field: 'start', other: reach.index };
    }
    if (!reach || clip.end > reach.end) reach = clip;
  }
  const valid = rows.length > 0
    && rows.length <= LIMITS.MAX_SECTIONS
    && problems.every((problem) => problem === null);
  return {
    valid,
    problems,
    sections: valid ? sound.map(({ start, end }) => ({ start, end })) : [],
  };
}

/**
 * Total length of some clips, in seconds.
 * @param {Array<{ start: number, end: number }>} sections
 * @returns {number}
 */
export function totalLength(sections) {
  return roundMs(sections.reduce((total, { start, end }) => total + (end - start), 0));
}

/**
 * Reads a draft back from storage, keeping only what has the expected shape: storage is shared
 * with older versions and with whatever went wrong last time.
 * @param {unknown} entry `{ at, enabled, sections }` as saved
 * @returns {{ enabled: boolean, sections: Array<{ start: number | null, end: number | null }> } | null}
 */
export function readDraft(entry) {
  if (!entry || typeof entry !== 'object' || !Array.isArray(entry.sections)) return null;
  const value = (raw) => (isTime(raw) ? roundMs(raw) : null);
  const sections = entry.sections
    .slice(0, LIMITS.MAX_SECTIONS)
    .filter((section) => section && typeof section === 'object')
    .map((section) => ({ start: value(section.start), end: value(section.end) }));
  return { enabled: entry.enabled === true && sections.length > 0, sections };
}
