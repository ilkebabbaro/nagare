/**
 * Popup: analyses the active tab or a pasted address, offers the formats the video really
 * has, starts the download and follows every job.
 */

import {
  clearJobs, download, getHostStatus, getSettings, hasInstagramAccess, openFolder, probe,
  requestInstagramAccess, saveSettings, updateTools,
} from '../shared/client.js';
import {
  AUDIO_FORMATS, DEFAULT_SETTINGS, LIMITS, MODE, SITE, TERMINAL_STATUSES, VIDEO_CONTAINERS,
  detectSite, isMediaPage,
} from '../shared/protocol.js';
import { byId, fillTexts, h, showMessage } from '../shared/dom.js';
import { formatBytes, formatDuration, shortPath } from '../shared/format.js';
import { hostNotice, toolHints } from '../shared/host-status.js';
import { mountJobList } from '../shared/job-list.js';
import { STR, messageFor } from '../shared/strings.js';
import { setupTheme } from '../shared/theme.js';

const ui = {
  themeButton: byId('theme-button'),
  hostStatus: byId('host-status'),
  downloader: byId('downloader'),
  urlForm: byId('url-form'),
  url: byId('url'),
  probeProgress: byId('probe-progress'),
  probeMessage: byId('probe-message'),
  instagramNote: byId('instagram-note'),
  allowButton: byId('allow-button'),
  choices: byId('choices'),
  media: byId('media'),
  mode: byId('mode'),
  videoPanel: byId('video-panel'),
  audioPanel: byId('audio-panel'),
  heights: byId('heights'),
  containers: byId('containers'),
  containerHint: byId('container-hint'),
  audioFormats: byId('audio-formats'),
  downloadButton: byId('download-button'),
  downloadMessage: byId('download-message'),
  jobs: byId('jobs'),
  jobsEmpty: byId('jobs-empty'),
  clearButton: byId('clear-button'),
  converterButton: byId('converter-button'),
  facts: byId('facts'),
  outputDir: byId('output-dir'),
  folderButton: byId('folder-button'),
  ytdlpFact: byId('ytdlp-fact'),
  ytdlpVersion: byId('ytdlp-version'),
  updateButton: byId('update-button'),
  footerMessage: byId('footer-message'),
};

// The form is usable before the saved settings arrive, so it starts from the defaults.
let settings = { ...DEFAULT_SETTINGS };
let media = null;       // MediaInfo of the analysed address
let analysedUrl = '';   // the address as typed, to notice when it changes
let height = null;      // chosen resolution: not saved, it depends on each video
let probeCount = 0;     // only the newest analysis may change the view

fillTexts(document, STR);
ui.url.placeholder = STR.download.urlPlaceholder;
setupTheme(ui.themeButton);
mountJobList(ui.jobs, showActivity);
bindEvents();
start();

async function start() {
  const [status, saved] = await Promise.all([
    getHostStatus().catch((error) => ({ connected: false, error })),
    getSettings(),
  ]);
  settings = saved;
  renderFormatOptions();
  showHostStatus(status);
  if (status.connected) await prefillFromActiveTab();
}

function bindEvents() {
  ui.urlForm.addEventListener('submit', (event) => {
    event.preventDefault();
    analyse();
  });
  ui.url.addEventListener('input', () => {
    showInstagramNote(ui.url.value);
    if (media && ui.url.value.trim() !== analysedUrl) hideMedia();
  });
  ui.allowButton.addEventListener('click', allowInstagram);
  ui.mode.addEventListener('change', (event) => {
    remember({ mode: event.target.value });
    showMode();
  });
  ui.downloadButton.addEventListener('click', startDownload);
  ui.clearButton.addEventListener('click', () => clearJobs());
  ui.converterButton.addEventListener('click', () => {
    chrome.tabs.create({ url: chrome.runtime.getURL('converter/converter.html') });
  });
  ui.folderButton.addEventListener('click', () => {
    openFolder().catch((error) => showMessage(ui.footerMessage, messageFor(error), true));
  });
  ui.updateButton.addEventListener('click', updateYtdlp);
}

// Host

function showHostStatus(status) {
  const notice = status.connected
    ? toolHints(status.hello.tools, ['ytdlp', 'ffmpeg', 'jsRuntime'])
    : hostNotice(status.error);
  if (notice) ui.hostStatus.replaceChildren(notice);
  ui.hostStatus.hidden = !notice;
  ui.downloader.hidden = !status.connected;
  if (status.connected) showFacts(status.hello);
}

function showFacts({ outputDir, tools }) {
  ui.outputDir.textContent = shortPath(outputDir);
  ui.outputDir.title = outputDir;
  ui.ytdlpFact.hidden = !tools.ytdlp.available;
  ui.ytdlpVersion.textContent = tools.ytdlp.version ?? '';
  ui.updateButton.hidden = !tools.ytdlp.updatable;
  ui.facts.hidden = false;
}

async function updateYtdlp() {
  ui.updateButton.disabled = true;
  ui.updateButton.textContent = STR.footer.updating;
  try {
    const { version } = await updateTools();
    ui.ytdlpVersion.textContent = version;
    showMessage(ui.footerMessage, STR.footer.updated(version));
  } catch (error) {
    showMessage(ui.footerMessage, messageFor(error), true);
  } finally {
    ui.updateButton.disabled = false;
    ui.updateButton.textContent = STR.footer.update;
  }
}

// Address and analysis

async function prefillFromActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const url = tab?.url ?? '';
  if (!detectSite(url)) {
    ui.url.focus();
    return;
  }
  ui.url.value = url;
  if (await showInstagramNote(url)) return; // "Consenti accesso" comes first
  if (isMediaPage(url)) analyse();
  else ui.url.select(); // a paste replaces the address of a page that is not a video
}

/** Shows the access note for Instagram addresses until access is granted; true when shown. */
async function showInstagramNote(url) {
  const needed = detectSite(url) === SITE.INSTAGRAM && !(await hasInstagramAccess());
  ui.instagramNote.hidden = !needed;
  return needed;
}

function allowInstagram() {
  // Called first in the click handler: the browser shows its prompt only during the click.
  // The popup may close while the prompt is open; on reopening the state is read again.
  requestInstagramAccess().then((granted) => {
    if (!granted) return;
    ui.instagramNote.hidden = true;
    if (isMediaPage(ui.url.value)) analyse();
  });
}

async function analyse() {
  const url = ui.url.value.trim();
  hideMedia();
  if (!detectSite(url)) {
    showMessage(ui.probeMessage, STR.errors.UNSUPPORTED_URL, true);
    return;
  }
  const count = ++probeCount;
  showMessage(ui.probeMessage, STR.download.analysing);
  ui.probeProgress.hidden = false;
  try {
    const info = await probe(url);
    if (count === probeCount) showMedia(info, url);
  } catch (error) {
    if (count === probeCount) showMessage(ui.probeMessage, messageFor(error), true);
  } finally {
    if (count === probeCount) ui.probeProgress.hidden = true;
  }
}

// Media and choices

function showMedia(info, url) {
  media = info;
  analysedUrl = url;
  height = info.video[0]?.height ?? null;
  showMessage(ui.probeMessage, '');
  showMessage(ui.downloadMessage, '');
  ui.media.replaceChildren(...mediaCard(info));
  renderOptions(ui.heights, 'height', info.video.map((format) => ({
    value: format.height,
    label: format.label,
    note: format.size ? STR.download.estimate(formatBytes(format.size)) : null,
  })), height, (value) => { height = value; });
  showMode();
  ui.choices.hidden = false;
}

function hideMedia() {
  media = null;
  ui.choices.hidden = true;
}

function mediaCard(info) {
  const meta = [
    info.uploader,
    info.duration != null && formatDuration(info.duration),
    info.items > 1 && STR.download.items(info.items),
  ].filter(Boolean).join(' · ');
  return [
    info.thumbnail && h('img', {
      class: 'media-thumb',
      src: info.thumbnail,
      alt: '',
      loading: 'lazy',
      referrerpolicy: 'no-referrer',
      onerror: (event) => event.target.remove(),
    }),
    h('div', { class: 'media-text' },
      h('h3', { class: 'media-title', title: info.title }, info.title),
      meta && h('p', { class: 'media-meta' }, meta)),
  ];
}

function renderFormatOptions() {
  const chips = (values) => values.map((value) => ({ value, label: value.toUpperCase() }));
  renderOptions(ui.containers, 'container', chips(VIDEO_CONTAINERS), settings.container, (value) => {
    remember({ container: value });
    ui.containerHint.textContent = STR.containerHint[value];
  });
  ui.containerHint.textContent = STR.containerHint[settings.container];
  renderOptions(ui.audioFormats, 'audio-format', chips(AUDIO_FORMATS), settings.audioFormat, (value) => {
    remember({ audioFormat: value });
  });
}

/** Fills `container` with radio chips; `onPick(value)` runs when the user picks one. */
function renderOptions(container, name, options, selected, onPick) {
  container.replaceChildren(...options.map(({ value, label, note }) => h('label', { class: 'option' },
    h('input', { type: 'radio', name, value, checked: value === selected, onchange: () => onPick(value) }),
    h('span', null, label, note && h('small', null, note)))));
}

/** The remembered mode, unless this media only offers the other one. */
function currentMode() {
  if (media.video.length === 0) return MODE.AUDIO;
  if (!media.audio) return MODE.VIDEO;
  return settings.mode;
}

function showMode() {
  const mode = currentMode();
  const available = { [MODE.VIDEO]: media.video.length > 0, [MODE.AUDIO]: media.audio };
  for (const input of ui.mode.querySelectorAll('input')) {
    input.checked = input.value === mode;
    input.disabled = !available[input.value];
  }
  ui.videoPanel.hidden = mode !== MODE.VIDEO;
  ui.audioPanel.hidden = mode !== MODE.AUDIO;
}

function remember(partial) {
  Object.assign(settings, partial);
  saveSettings(partial);
}

// Download and activity

async function startDownload() {
  const mode = currentMode();
  const request = { url: media.url, mode, title: media.title?.slice(0, LIMITS.MAX_TITLE_LENGTH) };
  if (mode === MODE.VIDEO) Object.assign(request, { height, container: settings.container });
  else request.audioFormat = settings.audioFormat;
  ui.downloadButton.disabled = true;
  try {
    await download(request);
    showMessage(ui.downloadMessage, STR.download.started);
  } catch (error) {
    showMessage(ui.downloadMessage, messageFor(error), true);
  } finally {
    ui.downloadButton.disabled = false;
  }
}

function showActivity(jobs) {
  ui.jobsEmpty.hidden = jobs.length > 0;
  ui.clearButton.hidden = !jobs.some((job) => TERMINAL_STATUSES.includes(job.status));
}
