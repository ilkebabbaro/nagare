// Run with: node --test tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { CLIP_ERROR, checkSections, readDraft, totalLength } from '../../extension/shared/clips.js';
import { LIMITS, STORAGE } from '../../extension/shared/protocol.js';
import { STR } from '../../extension/shared/strings.js';
import { isSameMedia, mediaKey } from '../../extension/popup/playback.js';

const codes = (result) => result.problems.map((problem) => problem?.code ?? null);

test('checkSections sends valid clips sorted by start, rounded to the millisecond', () => {
  const result = checkSections([
    { start: 300, end: 312.25 },
    { start: 83.4, end: 130.9004 },
  ]);
  assert.equal(result.valid, true);
  assert.deepEqual(result.problems, [null, null]);
  assert.deepEqual(result.sections, [{ start: 83.4, end: 130.9 }, { start: 300, end: 312.25 }]);
});

test('checkSections lets clips touch but not overlap', () => {
  assert.equal(checkSections([{ start: 0, end: 5 }, { start: 5, end: 9 }]).valid, true);
  const result = checkSections([{ start: 4, end: 9 }, { start: 0, end: 5 }]);
  assert.equal(result.valid, false);
  assert.deepEqual(result.problems[0], { code: CLIP_ERROR.OVERLAP, field: 'start', other: 1 });
  assert.equal(result.problems[1], null);
  assert.deepEqual(result.sections, []);
});

test('checkSections catches every clip inside a longer one', () => {
  const result = checkSections([{ start: 0, end: 60 }, { start: 10, end: 20 }, { start: 30, end: 40 }]);
  assert.deepEqual(codes(result), [null, CLIP_ERROR.OVERLAP, CLIP_ERROR.OVERLAP]);
  assert.equal(result.problems[2].other, 0);
});

test('checkSections compares the rounded values, as the host does', () => {
  // 5.0004 rounds to 5.000: the two clips touch.
  assert.equal(checkSections([{ start: 0, end: 5.0004 }, { start: 5, end: 9 }]).valid, true);
  // Exactly half a second is enough; 0.4995 rounds to 0.5 too.
  assert.equal(checkSections([{ start: 1, end: 1.5 }]).valid, true);
  assert.equal(checkSections([{ start: 1, end: 1.4995 }]).valid, true);
  assert.equal(checkSections([{ start: 1.2, end: 1.7 }]).valid, true);
  assert.deepEqual(codes(checkSections([{ start: 1, end: 1.499 }])), [CLIP_ERROR.SHORT]);
});

test('checkSections names the first problem of a clip and its field', () => {
  const cases = [
    [{ start: NaN, end: 4 }, CLIP_ERROR.UNREADABLE, 'start'],
    [{ start: 1, end: NaN }, CLIP_ERROR.UNREADABLE, 'end'],
    [{ start: null, end: NaN }, CLIP_ERROR.UNREADABLE, 'end'],
    [{ start: -1, end: 4 }, CLIP_ERROR.UNREADABLE, 'start'],
    [{ start: null, end: 4 }, CLIP_ERROR.MISSING, 'start'],
    [{ start: 1, end: null }, CLIP_ERROR.MISSING, 'end'],
    [{ start: 4, end: 4 }, CLIP_ERROR.ORDER, 'end'],
    [{ start: 9, end: 4 }, CLIP_ERROR.ORDER, 'end'],
    [{ start: 4, end: 4.2 }, CLIP_ERROR.SHORT, 'end'],
    [{ start: 0, end: LIMITS.MAX_SECTION_END_SECONDS + 1 }, CLIP_ERROR.MAX, 'end'],
  ];
  for (const [row, code, field] of cases) {
    assert.deepEqual(checkSections([row]).problems[0], { code, field }, JSON.stringify(row));
  }
  assert.equal(checkSections([{ start: 0, end: LIMITS.MAX_SECTION_END_SECONDS }]).valid, true);
});

test('checkSections keeps clips within a known duration', () => {
  const media = { duration: 19 };
  assert.equal(checkSections([{ start: 10, end: 19 }], media).valid, true);
  assert.deepEqual(checkSections([{ start: 10, end: 19.5 }], media).problems[0],
    { code: CLIP_ERROR.DURATION, field: 'end' });
  assert.deepEqual(checkSections([{ start: 19, end: 25 }], media).problems[0],
    { code: CLIP_ERROR.DURATION, field: 'start' });
  // Unknown or nonsense durations do not limit anything.
  for (const duration of [null, undefined, 0, NaN]) {
    assert.equal(checkSections([{ start: 10, end: 600 }], { duration }).valid, true, String(duration));
  }
});

test('checkSections wants from 1 to MAX_SECTIONS clips', () => {
  assert.equal(checkSections([]).valid, false);
  const many = (count) => Array.from({ length: count }, (_, i) => ({ start: i * 10, end: i * 10 + 5 }));
  assert.equal(checkSections(many(LIMITS.MAX_SECTIONS)).valid, true);
  assert.equal(checkSections(many(LIMITS.MAX_SECTIONS + 1)).valid, false);
});

test('every clip problem has an Italian sentence', () => {
  for (const code of Object.values(CLIP_ERROR)) assert.ok(STR.clips.errors[code], code);
  assert.equal(STR.clips.errors.missing.start, "Manca l'inizio.");
  assert.equal(STR.clips.download(1), 'Scarica lo spezzone');
  assert.equal(STR.clips.download(3), 'Scarica 3 spezzoni');
});

test('totalLength adds up the clips', () => {
  assert.equal(totalLength([{ start: 1, end: 5 }, { start: 10, end: 12.5 }]), 6.5);
  assert.equal(totalLength([]), 0);
});

test('readDraft keeps only what has the right shape', () => {
  assert.equal(readDraft(null), null);
  assert.equal(readDraft({ at: 1 }), null);
  assert.equal(readDraft({ sections: 'x' }), null);
  assert.deepEqual(readDraft({
    at: 1,
    enabled: true,
    sections: [{ start: 1.23456, end: null }, null, { start: '3', end: -1 }, { start: 4, end: 9 }],
  }), {
    enabled: true,
    sections: [{ start: 1.235, end: null }, { start: null, end: null }, { start: 4, end: 9 }],
  });
  assert.deepEqual(readDraft({ enabled: true, sections: [] }), { enabled: false, sections: [] });
  assert.equal(readDraft({ enabled: 'yes', sections: [{ start: 1, end: 2 }] }).enabled, false);
  const long = Array.from({ length: 30 }, () => ({ start: 1, end: 2 }));
  assert.equal(readDraft({ enabled: true, sections: long }).sections.length, LIMITS.MAX_SECTIONS);
});

test('mediaKey names the same video behind different addresses', () => {
  const id = 'youtube:jNQXAC9IVRw';
  for (const url of [
    'https://www.youtube.com/watch?v=jNQXAC9IVRw',
    'https://www.youtube.com/watch?v=jNQXAC9IVRw&t=42s&list=PL1',
    'https://m.youtube.com/watch?v=jNQXAC9IVRw',
    'https://youtu.be/jNQXAC9IVRw?t=3',
    'https://www.youtube.com/shorts/jNQXAC9IVRw',
    'https://www.youtube.com/embed/jNQXAC9IVRw',
  ]) assert.equal(mediaKey(url), id, url);
  assert.equal(mediaKey('https://www.instagram.com/p/C1a2b3/'), 'instagram:C1a2b3');
  assert.equal(mediaKey('https://www.instagram.com/someone/reel/C1a2b3/?igsh=x'), 'instagram:C1a2b3');
  for (const url of ['https://www.youtube.com/', 'https://www.youtube.com/@jawed', 'https://youtu.be/',
    'https://example.com/watch?v=jNQXAC9IVRw', 'not a url', '']) {
    assert.equal(mediaKey(url), null, url);
  }
});

test('isSameMedia matches the probed video, not another one', () => {
  const probed = 'https://www.youtube.com/watch?v=jNQXAC9IVRw';
  const info = { site: 'youtube', id: 'jNQXAC9IVRw' };
  assert.equal(isSameMedia(probed, probed, info), true);
  assert.equal(isSameMedia('https://www.youtube.com/watch?v=jNQXAC9IVRw&t=9', probed, info), true);
  assert.equal(isSameMedia('https://youtu.be/jNQXAC9IVRw', 'https://example.com/x', info), true);
  assert.equal(isSameMedia('https://www.youtube.com/watch?v=dQw4w9WgXcQ', probed, info), false);
  assert.equal(isSameMedia('https://www.youtube.com/', probed, info), false);
  assert.equal(isSameMedia(undefined, probed, info), false);
});

// Drafts in chrome.storage.session, with a fake storage area.

function fakeSession(initial = {}) {
  const items = { ...initial };
  return {
    items,
    async get(keys) {
      if (keys === null) return { ...items };
      return Object.fromEntries([keys].flat().filter((key) => key in items).map((key) => [key, items[key]]));
    },
    async set(values) { Object.assign(items, values); },
    async remove(keys) { for (const key of [keys].flat()) delete items[key]; },
  };
}

test('drafts are saved per page, read back, pruned and cleared', async () => {
  const now = Date.now();
  const old = Object.fromEntries(Array.from({ length: 25 }, (_, i) => [
    `${STORAGE.CLIPS_PREFIX}https://youtu.be/old${i}`, { at: now - 1000 - i, enabled: true, sections: [] },
  ]));
  const session = fakeSession({
    ...old,
    [`${STORAGE.CLIPS_PREFIX}https://youtu.be/stale`]: { at: now - 2 * 24 * 3600_000, enabled: true, sections: [] },
    'job:j1': { id: 'j1' },
  });
  globalThis.chrome = { storage: { session } };
  const { clearDraft, loadDraft, saveDraft } = await import('../../extension/popup/clip-draft.js');

  const url = 'https://www.youtube.com/watch?v=jNQXAC9IVRw';
  await saveDraft(url, { enabled: true, sections: [{ start: 1, end: null }] });
  await saveDraft(url, { enabled: true, sections: [{ start: 1, end: 5 }] });
  assert.deepEqual(await loadDraft(url), { enabled: true, sections: [{ start: 1, end: 5 }] });
  assert.equal(session.items[STORAGE.CLIPS_PREFIX + url].sections.length, 1);

  const drafts = Object.keys(session.items).filter((key) => key.startsWith(STORAGE.CLIPS_PREFIX));
  assert.equal(drafts.length, 20);
  assert.ok(!(`${STORAGE.CLIPS_PREFIX}https://youtu.be/stale` in session.items));
  assert.ok('job:j1' in session.items, 'other keys stay');

  await clearDraft(url);
  assert.equal(await loadDraft(url), null);
  assert.equal(await loadDraft('https://youtu.be/stale'), null);
  delete globalThis.chrome;
});
