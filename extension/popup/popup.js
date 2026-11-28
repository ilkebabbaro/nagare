/**
 * Popup: analyses the active tab or a pasted address, offers the formats the video really
 * has, starts the download and follows every job.
 */

import {
  clearJobs, download, getSettings, hasInstagramAccess, probe, requestInstagramAccess,
  saveSettings, updateTools, watchPoundSad,
} from '../shared/client.js';
import {
  AUDIO_FORMATS, DEFAULT_SETTINGS, LIMITS, MODE, SITE, VIDEO_CONTAINERS, detectSite, isFinished,
  isMediaPage,
} from '../shared/protocol.js';
import { byId, fillTexts, h, showMessage } from '../shared/dom.js';
import { formatBytes, formatDuration } from '../shared/format.js';
import { showHostStatus } from '../shared/host-status.js';
import { icon } from '../shared/icons.js';
import { mountJobList } from '../shared/job-list.js';
import { STR, messageFor } from '../shared/strings.js';
import { setupTheme } from '../shared/theme.js';
import { clearDraft, loadDraft, saveDraft } from './clip-draft.js';
import { createClipEditor } from './clip-editor.js';
import { connectPlayback } from './playback.js';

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
  poundsad: byId('poundsad'),
  poundsadAuto: byId('poundsad-auto'),
  poundsadHint: byId('poundsad-hint'),
  downloadButton: byId('download-button'),
  downloadMessage: byId('download-message'),
  jobs: byId('jobs'),
  jobsEmpty: byId('jobs-empty'),
  clearButton: byId('clear-button'),
  converter: byId('converter'),
  converterButton: byId('converter-button'),
  footer: byId('footer'),
  folder: byId('folder'),
  ytdlp: byId('ytdlp'),
  ytdlpVersion: byId('ytdlp-version'),
  updateButton: byId('update-button'),
  updateMessage: byId('update-message'),
};

// The form is usable before the saved settings arrive, so it starts from the defaults.
let settings = { ...DEFAULT_SETTINGS };
let media = null;       // MediaInfo of the address in the field
let probedUrl = null;   // the address it was probed with: the key of its cache and clip draft
let downloading = false;
let poundsadRunning = true; // only a status that says otherwise shows the hint
let height = null;      // chosen resolution: not saved, it depends on each video
let probeCount = 0;     // only the newest analysis may change the view

fillTexts(document, STR);
ui.url.placeholder = STR.download.urlPlaceholder;
ui.converterButton.append(icon('external'));
setupTheme(ui.themeButton);
mountJobList(ui.jobs, showActivity);
const clips = createClipEditor({
  group: byId('clips'),
  mode: byId('clip-mode'),
  panel: byId('clip-editor'),
  timeline: byId('clip-timeline'),
  scaleEnd: byId('clip-scale-end'),
  rows: byId('clip-rows'),
  addButton: byId('clip-add'),
  summary: byId('clip-summary'),
}, {
  onChange({ draft }) {
    if (probedUrl) saveDraft(probedUrl, draft);
    showDownloadButton();
  },
});
bindEvents();
start();

async function start() {
  const [status, saved] = await Promise.all([
    showHostStatus({
      notice: ui.hostStatus,
      folder: ui.folder,
      tools: ['ytdlp', 'ffmpeg', 'jsRuntime'],
    }),
    getSettings(),
  ]);
  settings = saved;
  renderFormatOptions();
  // Without the local component neither downloads nor conversions can work.
  for (const part of [ui.downloader, ui.converter, ui.footer]) part.hidden = !status.connected;
  if (!status.connected) return;
  showYtdlp(status.hello.tools.ytdlp);
  watchPoundSad(showPoundSad); // again whenever the popup becomes visible
  ui.url.focus(); // the first focus belongs to the address, never to a button further down
  await prefillFromActiveTab();
}

function bindEvents() {
  ui.urlForm.addEventListener('submit', (event) => {
    event.preventDefault();
    analyse();
  });
  ui.url.addEventListener('input', () => {
    resetAnalysis();
    showInstagramNote(ui.url.value);
  });
  ui.allowButton.addEventListener('click', allowInstagram);
  ui.mode.addEventListener('change', (event) => {
    remember({ mode: event.target.value });
    showMode();
  });
  ui.poundsadAuto.addEventListener('change', () => {
    remember({ poundsadAuto: ui.poundsadAuto.checked });
    showPoundSadHint();
  });
  ui.downloadButton.addEventListener('click', startDownload);
  ui.clearButton.addEventListener('click', () => clearJobs());
  ui.converterButton.addEventListener('click', () => {
    chrome.tabs.create({ url: chrome.runtime.getURL('converter/converter.html') });
  });
  ui.updateButton.addEventListener('click', updateYtdlp);
}

// yt-dlp

function showYtdlp(ytdlp) {
  ui.ytdlp.hidden = !ytdlp.available;
  ui.ytdlpVersion.textContent = ytdlp.version ?? '';
  ui.updateButton.hidden = !ytdlp.updatable;
}

async function updateYtdlp() {
  ui.updateButton.disabled = true;
  ui.updateButton.textContent = STR.footer.updating;
  try {
    const { version } = await updateTools();
    ui.ytdlpVersion.textContent = version;
    showMessage(ui.updateMessage, STR.footer.updated(version));
  } catch (error) {
    showMessage(ui.updateMessage, messageFor(error), true);
  } finally {
    ui.updateButton.disabled = false;
    ui.updateButton.textContent = STR.footer.update;
  }
}

// Address and analysis

async function prefillFromActiveTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const url = tab?.url ?? '';
  if (!detectSite(url)) return;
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
  resetAnalysis();
  const count = probeCount;
  const url = ui.url.value.trim();
  if (!detectSite(url)) {
    showMessage(ui.probeMessage, STR.errors.UNSUPPORTED_URL, true);
    return;
  }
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

/** Forgets the media shown and any analysis still running: their result would be stale. */
function resetAnalysis() {
  probeCount += 1;
  ui.probeProgress.hidden = true;
  showMessage(ui.probeMessage, '');
  media = null;
  probedUrl = null;
  ui.choices.hidden = true;
}

// Media and choices

function showMedia(info, url) {
  media = info;
  probedUrl = url;
  height = info.video[0]?.height ?? null;
  showMessage(ui.probeMessage, '');
  showMessage(ui.downloadMessage, '');
  ui.media.replaceChildren(...mediaCard(info).filter(Boolean)); // thumbnail may be null
  renderOptions(ui.heights, 'height', info.video.map((format) => ({
    value: format.height,
    label: format.label,
    note: format.size ? STR.download.estimate(formatBytes(format.size)) : null,
  })), height, (value) => { height = value; });
  showMode();
  clips.hide();
  showDownloadButton();
  ui.choices.hidden = false;
  if (info.items <= 1) showClips(info, url);
}

/** Offers clips for a single video, with the draft of its page and the "Ora" buttons. */
async function showClips(info, url) {
  const count = probeCount;
  const draft = await loadDraft(url).catch(() => null);
  if (count !== probeCount) return;
  clips.show({ duration: info.duration, draft });
  showDownloadButton();
  const reader = await connectPlayback(url, info).catch(() => null);
  if (count === probeCount) clips.setReader(reader);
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

/** The option appears only for those who have PoundSad. */
function showPoundSad({ installed, running }) {
  ui.poundsad.hidden = !installed;
  ui.poundsadAuto.checked = settings.poundsadAuto;
  poundsadRunning = running;
  showPoundSadHint();
}

/** A closed PoundSad matters only to those who send to it. */
function showPoundSadHint() {
  ui.poundsadHint.hidden = poundsadRunning || !ui.poundsadAuto.checked;
}

function remember(partial) {
  Object.assign(settings, partial);
  saveSettings(partial);
}

// Download and activity

/** "Scarica", or how many clips it downloads; off while a clip is not right. */
function showDownloadButton() {
  const { enabled, valid, count } = clips.status();
  ui.downloadButton.textContent = enabled ? STR.clips.download(count) : STR.download.start;
  ui.downloadButton.disabled = downloading || !valid;
}

async function startDownload() {
  const { enabled, valid } = clips.status();
  if (!valid) return;
  const mode = currentMode();
  const url = probedUrl;
  const request = { url: media.url, mode, title: media.title?.slice(0, LIMITS.MAX_TITLE_LENGTH) };
  if (mode === MODE.VIDEO) Object.assign(request, { height, container: settings.container });
  else request.audioFormat = settings.audioFormat;
  if (enabled) request.sections = clips.sections();
  if (!ui.poundsad.hidden && ui.poundsadAuto.checked) request.poundsad = true;
  downloading = true;
  showDownloadButton();
  try {
    await download(request);
    if (enabled && url) clearDraft(url).catch(() => {});
    showMessage(ui.downloadMessage, STR.download.started);
  } catch (error) {
    showMessage(ui.downloadMessage, messageFor(error), true);
  } finally {
    downloading = false;
    showDownloadButton();
  }
}

function showActivity(jobs) {
  ui.jobsEmpty.hidden = jobs.length > 0;
  ui.clearButton.hidden = !jobs.some(isFinished);
}
