// Run with: deno test --no-check --allow-read tests/extension/
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { isSameMedia, playerFor } from '../../extension/popup/playback.js';

test('playerFor reads a Short from its own player, not the hidden watch player', () => {
  assert.deepEqual(playerFor('https://www.youtube.com/shorts/jNQXAC9IVRw'),
    { player: '#shorts-player', video: 'video' });
  assert.deepEqual(playerFor('https://m.youtube.com/shorts/jNQXAC9IVRw?feature=share'),
    { player: '#shorts-player', video: 'video' });
});

test('playerFor reads other YouTube pages from the main player', () => {
  const watch = { player: '#movie_player', video: 'video.html5-main-video' };
  assert.deepEqual(playerFor('https://www.youtube.com/watch?v=jNQXAC9IVRw&t=4'), watch);
  assert.deepEqual(playerFor('https://www.youtube.com/live/jNQXAC9IVRw'), watch);
  assert.deepEqual(playerFor('https://www.youtube-nocookie.com/embed/jNQXAC9IVRw'), watch);
});

test('playerFor leaves Instagram and other pages to the videos in view', () => {
  assert.equal(playerFor('https://www.instagram.com/reel/C1a2b3c4/'), null);
  assert.equal(playerFor('https://www.youtube.com/feed/subscriptions'), null);
  assert.equal(playerFor('not a url'), null);
  assert.equal(playerFor(undefined), null);
});

test('isSameMedia tells a Short and its watch page apart from another video', () => {
  const info = { site: 'youtube', id: 'jNQXAC9IVRw' };
  const probed = 'https://www.youtube.com/shorts/jNQXAC9IVRw';
  assert.ok(isSameMedia('https://www.youtube.com/watch?v=jNQXAC9IVRw', probed, info));
  assert.ok(!isSameMedia('https://www.youtube.com/shorts/aaaaaaaaaaa', probed, info));
});
