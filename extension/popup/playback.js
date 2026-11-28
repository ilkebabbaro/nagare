/**
 * Reads where the video playing in the active tab has got to, for the "Ora" buttons of the
 * clips. It relies on activeTab, granted when the user opens the popup on that tab, and on
 * chrome.scripting; it reads one number and changes nothing on the page.
 */

const YOUTUBE_PATH_ID = /^\/(?:shorts|live|embed)\/([\w-]{6,})/;
const INSTAGRAM_PATH_ID = /^(?:\/[\w.]+)?\/(?:p|reels?|tv)\/([\w-]+)/;

/**
 * Names the video an address points to, so two addresses of the same video compare equal:
 * "youtube:jNQXAC9IVRw", "instagram:C1a2b3c4".
 * @param {string} rawUrl
 * @returns {string | null}
 */
export function mediaKey(rawUrl) {
  let url;
  try {
    url = new URL(rawUrl);
  } catch {
    return null;
  }
  const host = url.hostname.replace(/^(?:www|m|music)\./, '');
  if (host === 'youtu.be') return url.pathname.length > 1 ? `youtube:${url.pathname.slice(1).split('/')[0]}` : null;
  if (host === 'youtube.com' || host === 'youtube-nocookie.com') {
    const id = url.pathname === '/watch' ? url.searchParams.get('v') : YOUTUBE_PATH_ID.exec(url.pathname)?.[1];
    return id ? `youtube:${id}` : null;
  }
  if (host === 'instagram.com') {
    const id = INSTAGRAM_PATH_ID.exec(url.pathname)?.[1];
    return id ? `instagram:${id}` : null;
  }
  return null;
}

/**
 * True when the tab shows the video that was probed: the same address, or another address of
 * the same video (a timestamp, a playlist, a share link…).
 * @param {string | undefined} tabUrl
 * @param {string} probedUrl the address sent to media.probe
 * @param {{ site?: string, id?: string } | null} info its MediaInfo
 * @returns {boolean}
 */
export function isSameMedia(tabUrl, probedUrl, info) {
  if (!tabUrl) return false;
  if (tabUrl === probedUrl) return true;
  const key = mediaKey(tabUrl);
  if (!key) return false;
  return key === mediaKey(probedUrl) || (Boolean(info?.id) && key === `${info.site}:${info.id}`);
}

/**
 * Runs inside the page, so it must stand alone. On YouTube the main player wins over previews
 * and ads, which also play in <video> elements; elsewhere the video playing, else the largest
 * one in view.
 */
function readPagePlayback() {
  const player = document.querySelector('#movie_player');
  const main = player?.querySelector('video.html5-main-video') ?? player?.querySelector('video')
    ?? document.querySelector('video.html5-main-video');
  const visibleArea = (video) => {
    const box = video.getBoundingClientRect();
    const width = Math.min(box.right, innerWidth) - Math.max(box.left, 0);
    const height = Math.min(box.bottom, innerHeight) - Math.max(box.top, 0);
    return Math.max(0, width) * Math.max(0, height);
  };
  const videos = main ? [main] : [...document.querySelectorAll('video')];
  const video = videos.find((candidate) => !candidate.paused && !candidate.ended)
    ?? videos.sort((a, b) => visibleArea(b) - visibleArea(a))[0];
  if (!video) return { found: false, time: null };
  // While YouTube shows an ad, the main <video> plays the ad and its time is the ad's.
  const ad = Boolean(player?.classList.contains('ad-showing'));
  const time = video.currentTime;
  return { found: true, time: !ad && Number.isFinite(time) ? time : null };
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab ?? null;
}

async function readTab(tabId) {
  if (!chrome.scripting?.executeScript) return null;
  try {
    const [frame] = await chrome.scripting.executeScript({ target: { tabId }, func: readPagePlayback });
    return frame?.result ?? null;
  } catch {
    // No access to the tab (another page, a browser page, activeTab expired): no "Ora".
    return null;
  }
}

/**
 * Prepares the reader of the playback time, when the active tab plays the probed video.
 * @param {string} probedUrl
 * @param {object} info MediaInfo
 * @returns {Promise<(() => Promise<number | null>) | null>} null when the time cannot be read
 *   at all; the reader gives null when it cannot read it right now (an ad, another page)
 */
export async function connectPlayback(probedUrl, info) {
  const tab = await activeTab();
  if (!tab || !isSameMedia(tab.url, probedUrl, info)) return null;
  const first = await readTab(tab.id);
  if (!first?.found) return null;
  return async () => {
    // The page may have moved on to another video since the popup opened.
    const current = await activeTab();
    if (!current || !isSameMedia(current.url, probedUrl, info)) return null;
    return (await readTab(current.id))?.time ?? null;
  };
}
