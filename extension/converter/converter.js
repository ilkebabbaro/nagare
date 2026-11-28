/**
 * Converter page: local files are listed, each with its target format, then converted one at
 * a time with one quality for all. A row follows its own job, from the upload to the result.
 */

import {
  cancelJob, convertFile, getSettings, saveSettings, watchJobs, watchPoundSad,
} from '../shared/client.js';
import { CONVERT_TARGETS, DEFAULT_SETTINGS, LIMITS, isFinished } from '../shared/protocol.js';
import { announce, byId, fillTexts, h } from '../shared/dom.js';
import { formatBytes } from '../shared/format.js';
import { showHostStatus } from '../shared/host-status.js';
import { iconButton } from '../shared/icons.js';
import { createJobRow } from '../shared/job-list.js';
import { STR, messageFor } from '../shared/strings.js';
import { setupTheme } from '../shared/theme.js';

// Browsers often report no MIME type for less common containers: the extension decides then.
const EXTENSIONS = {
  audio: new Set(['aac', 'aif', 'aiff', 'amr', 'ape', 'flac', 'm4a', 'mka', 'mp3', 'oga', 'ogg',
    'opus', 'wav', 'wma']),
  video: new Set(['3gp', 'avi', 'flv', 'm2ts', 'm4v', 'mkv', 'mov', 'mp4', 'mpeg', 'mpg', 'mts',
    'ogv', 'ts', 'vob', 'webm', 'wmv']),
};
const DEFAULT_TARGET = { audio: 'mp3', video: 'mp4' };
// Written as the documentation states it: in binary units, "8 GiB".
const UPLOAD_LIMIT = `${LIMITS.MAX_UPLOAD_BYTES / 1024 ** 3} GiB`;

const ui = {
  themeButton: byId('theme-button'),
  hostStatus: byId('host-status'),
  dropZone: byId('drop-zone'),
  pickButton: byId('pick-button'),
  fileInput: byId('file-input'),
  refused: byId('refused'),
  filesSection: byId('files-section'),
  files: byId('files'),
  clearButton: byId('clear-button'),
  quality: byId('quality'),
  convertButton: byId('convert-button'),
  poundsad: byId('poundsad'),
  poundsadInput: byId('poundsad-input'),
  poundsadClosed: byId('poundsad-closed'),
  folder: byId('folder'),
};

/**
 * One entry per chosen file, in the order they were added. Its `state` is
 * "ready" (waits for Converti), "sending" (upload asked, job not seen yet),
 * "job" (the row follows `job`) or "failed" (`error` says why).
 */
const entries = [];
let nextEntryId = 1;
let latestJobs = new Map();
let quality = DEFAULT_SETTINGS.convertQuality;
let poundsadAuto = DEFAULT_SETTINGS.poundsadAuto;
let poundsad = { installed: false, running: false };
let converting = false;

document.title = STR.converter.pageTitle;
fillTexts(document, STR);
setupTheme(ui.themeButton);
showQuality();
bindEvents();
watchJobs(followJobs);
watchPoundSad(showPoundSad);
start();

async function start() {
  const [, settings] = await Promise.all([
    showHostStatus({ notice: ui.hostStatus, folder: ui.folder, tools: ['ffmpeg', 'ffprobe'] }),
    getSettings(),
  ]);
  quality = settings.convertQuality;
  poundsadAuto = settings.poundsadAuto;
  showQuality();
  showPoundSadOption();
}

function bindEvents() {
  ui.pickButton.addEventListener('click', () => ui.fileInput.click());
  ui.fileInput.addEventListener('change', () => {
    addFiles(ui.fileInput.files);
    ui.fileInput.value = ''; // so that choosing the same file again is still a change
  });
  // The whole page takes dropped files: a drop beside the zone must not open the file.
  document.addEventListener('dragover', (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    ui.dropZone.dataset.dragging = '';
  });
  document.addEventListener('dragleave', (event) => {
    if (!event.relatedTarget) delete ui.dropZone.dataset.dragging; // the pointer left the page
  });
  document.addEventListener('drop', (event) => {
    if (!carriesFiles(event)) return;
    event.preventDefault();
    delete ui.dropZone.dataset.dragging;
    addFiles(event.dataTransfer.files);
  });
  ui.quality.addEventListener('change', (event) => {
    quality = event.target.value;
    saveSettings({ convertQuality: quality });
  });
  ui.poundsadInput.addEventListener('change', () => {
    poundsadAuto = ui.poundsadInput.checked;
    saveSettings({ poundsadAuto });
    showPoundSadOption();
  });
  ui.convertButton.addEventListener('click', convertAll);
  ui.clearButton.addEventListener('click', clearFinished);
}

function carriesFiles(event) {
  return event.dataTransfer?.types.includes('Files');
}

function showQuality() {
  for (const input of ui.quality.querySelectorAll('input')) input.checked = input.value === quality;
}

// PoundSad

/** Called at start and whenever the page comes back: PoundSad may have changed meanwhile. */
async function showPoundSad(status) {
  poundsad = status;
  for (const entry of entries) entry.jobRow?.setPoundSad(status.installed);
  // The popup may have changed the shared option while this tab was in the background.
  ({ poundsadAuto } = await getSettings());
  showPoundSadOption();
}

function showPoundSadOption() {
  ui.poundsad.hidden = !poundsad.installed;
  ui.poundsadInput.checked = poundsadAuto;
  // A closed PoundSad is worth a word only to whoever wants the results sent to it.
  ui.poundsadClosed.hidden = !(poundsad.installed && poundsadAuto && !poundsad.running);
}

/** The option counts only where it can be seen: without PoundSad nothing is sent. */
function sendsToPoundSad() {
  return poundsad.installed && poundsadAuto;
}

// Choosing files

function addFiles(files) {
  const refused = [];
  for (const file of files) {
    const kind = guessKind(file);
    if (!kind) {
      refused.push(STR.converter.notMedia(file.name));
    } else if (file.size === 0) {
      refused.push(STR.converter.empty(file.name));
    } else if (file.size > LIMITS.MAX_UPLOAD_BYTES) {
      refused.push(STR.converter.tooLarge(file.name, UPLOAD_LIMIT));
    } else {
      const entry = { id: nextEntryId++, file, kind, target: DEFAULT_TARGET[kind], state: 'ready' };
      entries.push(entry);
      render(entry);
    }
  }
  ui.refused.replaceChildren(...refused.map((text) => h('li', null, text)));
  ui.refused.hidden = refused.length === 0;
}

/** "audio", "video", or null for anything else: by MIME type first, then by extension. */
function guessKind(file) {
  const [type] = file.type.split('/');
  if (type === 'audio' || type === 'video') return type;
  const extension = /\.([^.]+)$/.exec(file.name)?.[1].toLowerCase();
  return Object.keys(EXTENSIONS).find((kind) => EXTENSIONS[kind].has(extension)) ?? null;
}

function removeEntry(entry) {
  const index = entries.indexOf(entry);
  dropEntry(entry);
  // Keyboard users stay in the list instead of jumping back to the top of the page.
  const neighbour = entries[index] ?? entries[index - 1];
  (neighbour?.element.querySelector('button, select') ?? ui.pickButton).focus();
}

function dropEntry(entry) {
  entries.splice(entries.indexOf(entry), 1);
  entry.element.remove();
  updateControls();
}

function clearFinished() {
  entries.filter(hasEnded).forEach(dropEntry);
  ui.pickButton.focus();
}

// Converting

async function convertAll() {
  converting = true;
  entries.filter(isReady).forEach(render); // they now read "In attesa"
  for (let entry = entries.find(isReady); entry; entry = entries.find(isReady)) {
    await convertOne(entry);
  }
  converting = false;
  updateControls();
}

async function convertOne(entry) {
  entry.state = 'sending';
  render(entry);
  try {
    await convertFile(entry.file, {
      target: entry.target,
      quality,
      poundsad: sendsToPoundSad(),
      onStart: (jobId) => {
        entry.jobId = jobId;
        follow(entry, latestJobs.get(jobId));
      },
    });
  } catch (error) {
    // Cancelling from the row rejects the upload too; the job then simply reads "Annullato".
    if (entry.canceled) return;
    entry.state = 'failed';
    entry.error = messageFor(error);
    render(entry);
    announce(STR.job.ended.error(entry.file.name));
  }
}

function cancel(entry) {
  entry.canceled = true;
  return cancelJob(entry.jobId);
}

function followJobs(jobs) {
  latestJobs = new Map(jobs.map((job) => [job.id, job]));
  for (const entry of entries) {
    if (entry.jobId) follow(entry, latestJobs.get(entry.jobId));
  }
}

function follow(entry, job) {
  // A job cleared elsewhere keeps its last state here; a local failure has the final word.
  if (!job || entry.state === 'failed') return;
  entry.job = job;
  entry.state = 'job';
  render(entry);
}

// Rows

/** Puts the entry's current row in the list, in place of its previous one. */
function render(entry) {
  const element = entry.state === 'job' ? jobRow(entry) : fileRow(entry);
  if (!entry.element) ui.files.append(element);
  else if (entry.element !== element) entry.element.replaceWith(element);
  entry.element = element;
  updateControls();
}

function jobRow(entry) {
  if (entry.jobRow) {
    entry.jobRow.update(entry.job);
  } else {
    entry.jobRow = createJobRow(entry.job, {
      onCancel: () => cancel(entry),
      poundsad: poundsad.installed,
    });
  }
  return entry.jobRow.element;
}

function fileRow(entry) {
  const titleId = `file-${entry.id}`;
  const failed = entry.state === 'failed';
  const meta = failed
    ? entry.error
    : [formatBytes(entry.file.size), STR.converter.kind[entry.kind], stateNote(entry)]
      .filter(Boolean).join(' · ');
  return h('li', { class: 'job', 'data-status': failed ? 'error' : null },
    h('p', { class: 'job-title', id: titleId, title: entry.file.name }, entry.file.name),
    h('p', { class: 'job-meta' }, meta),
    h('div', { class: 'job-actions' },
      isReady(entry) && targetSelect(entry),
      entry.state !== 'sending' && iconButton('close', STR.converter.remove, {
        'aria-describedby': titleId,
        onclick: () => removeEntry(entry),
      })));
}

function stateNote(entry) {
  if (entry.state === 'sending') return STR.converter.starting;
  return converting ? STR.converter.waiting : null;
}

function targetSelect(entry) {
  // An audio file has no picture: only audio targets make sense for it.
  const kinds = entry.kind === 'video' ? ['video', 'audio'] : ['audio'];
  return h('select', {
    class: 'field',
    'aria-label': STR.converter.target(entry.file.name),
    onchange: (event) => { entry.target = event.target.value; },
  }, kinds.map((kind) => h('optgroup', { label: STR.converter.kind[kind] },
    CONVERT_TARGETS[kind].map((target) => h('option', {
      value: target,
      selected: target === entry.target,
    }, target.toUpperCase())))));
}

function isReady(entry) {
  return entry.state === 'ready';
}

function hasEnded(entry) {
  return entry.state === 'failed' || (entry.state === 'job' && isFinished(entry.job));
}

function updateControls() {
  ui.filesSection.hidden = entries.length === 0;
  ui.convertButton.disabled = converting || !entries.some(isReady);
  ui.clearButton.hidden = !entries.some(hasEnded);
}
