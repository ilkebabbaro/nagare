/** Theme toggle: auto → light → dark, saved in the settings, applied as data-theme on <html>. */

import { getSettings, saveSettings } from './client.js';
import { icon } from './icons.js';
import { STR } from './strings.js';

const THEMES = ['auto', 'light', 'dark'];
const ICON_BY_THEME = { auto: 'auto', light: 'sun', dark: 'moon' };
// The settings live in chrome.storage, which answers asynchronously. This synchronous copy
// lets the very first frame use a forced theme instead of flashing the system one.
const CACHE_KEY = 'nagare.theme';

function nextTheme(theme) {
  return THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
}

/**
 * Applies the theme at once, then the saved one, and makes `button` cycle through them.
 * Call it before the page script's first await, so the first frame is already right.
 * @param {HTMLButtonElement} button
 */
export async function setupTheme(button) {
  let theme = readCache();
  show(theme, button);
  const { theme: saved } = await getSettings();
  if (THEMES.includes(saved)) theme = saved;
  show(theme, button);
  button.addEventListener('click', () => {
    theme = nextTheme(theme);
    show(theme, button);
    saveSettings({ theme });
  });
}

function show(theme, button) {
  const root = document.documentElement;
  if (theme === 'auto') delete root.dataset.theme;
  else root.dataset.theme = theme;
  button.replaceChildren(icon(ICON_BY_THEME[theme]));
  button.setAttribute('aria-label', STR.theme[theme]);
  button.title = STR.theme[theme];
  writeCache(theme);
}

// localStorage throws when the browser blocks site data; the cache is then simply skipped.
function readCache() {
  try {
    const theme = localStorage.getItem(CACHE_KEY);
    return THEMES.includes(theme) ? theme : 'auto';
  } catch {
    return 'auto';
  }
}

function writeCache(theme) {
  try {
    localStorage.setItem(CACHE_KEY, theme);
  } catch {
    // See readCache.
  }
}
