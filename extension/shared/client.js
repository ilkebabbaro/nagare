/**
 * Client API for the extension pages (popup, converter).
 * Pages never talk to the native host: they send requests to the service worker and read the
 * jobs it keeps in chrome.storage.session. Shapes are described in docs/PROTOCOL.md.
 */
import {
  DEFAULT_SETTINGS, ERROR, INSTAGRAM_PERMISSIONS, MSG, STORAGE,
} from './protocol.js';
import { STR } from './strings.js';

const KNOWN_CODES = new Set(Object.values(ERROR));

/** A failed request: `code` is always one of ERROR, `message` a short Italian sentence. */
export class NagareError extends Error {
  /**
   * @param {string} code
   * @param {string} [message] passed on as it is; without one, the sentence of STR.errors
   */
  constructor(code, message) {
    const known = KNOWN_CODES.has(code) ? code : ERROR.INTERNAL;
    super(message || STR.errors[known]);
    this.name = 'NagareError';
    this.code = known;
  }
}

/**
 * Sends a request to the service worker.
 * @param {string} type one of MSG
 * @param {object} [payload]
 * @returns {Promise<any>} the `result` of the answer
 * @throws {NagareError}
 */
export async function request(type, payload = {}) {
  let response;
  try {
    response = await chrome.runtime.sendMessage({ type, payload });
  } catch {
    // The service worker could not be reached or stopped before answering.
    throw new NagareError(ERROR.INTERNAL);
  }
  if (response?.ok) return response.result;
  throw new NagareError(response?.error?.code, response?.error?.message);
}

/**
 * Tells whether the local component answers. Never throws: a missing component, or a service
 * worker that cannot be reached, is part of the status. `update` comes with a newer local
 * component, whose extension the browser has not loaded yet.
 * @returns {Promise<{ connected: true, hello: object, update?: Update }
 *   | { connected: false, error: { code: string, message: string }, update?: Update }>}
 * @typedef {{ version: string, reloadable: boolean }} Update
 */
export async function getHostStatus() {
  try {
    return await request(MSG.HOST_STATUS);
  } catch (error) {
    return { connected: false, error: { code: error.code, message: error.message } };
  }
}

/**
 * Reloads the extension, so that the browser runs the files the installer replaced. The pages
 * close with the reload; a failure means that nothing happened.
 * @returns {Promise<{}>}
 * @throws {NagareError} BUSY while a download or a conversion is active, BAD_REQUEST when the
 *   extension is not one that a reload updates
 */
export function reloadExtension() {
  return request(MSG.EXTENSION_RELOAD);
}

/**
 * The version for which extension.reload was last used.
 * @returns {Promise<string | null>}
 */
export async function getReloadedFor() {
  const { [STORAGE.RELOADED_FOR]: version } = await chrome.storage.local.get(STORAGE.RELOADED_FOR);
  return typeof version === 'string' ? version : null;
}

/**
 * Analyses a YouTube or Instagram page.
 * @param {string} url
 * @returns {Promise<object>} MediaInfo
 */
export function probe(url) {
  return request(MSG.MEDIA_PROBE, { url });
}

/**
 * Starts a download; its progress then shows up in watchJobs.
 * @param {object} downloadRequest DownloadRequest
 * @returns {Promise<{ jobId: string }>}
 */
export function download(downloadRequest) {
  return request(MSG.MEDIA_DOWNLOAD, downloadRequest);
}

/**
 * Cancels a queued or running job.
 * @param {string} jobId
 * @returns {Promise<{}>}
 */
export function cancelJob(jobId) {
  return request(MSG.JOB_CANCEL, { jobId });
}

/**
 * Removes the finished, failed and canceled jobs from the list.
 * @returns {Promise<{}>}
 */
export function clearJobs() {
  return request(MSG.JOBS_CLEAR);
}

/**
 * Opens the output folder in the file manager, with `file` selected when it is given.
 * @param {string} [file] a file name, as in Job.file
 * @returns {Promise<{}>}
 */
export function openFolder(file) {
  return request(MSG.FOLDER_OPEN, file ? { file } : {});
}

/**
 * Updates the private copy of yt-dlp installed by the installer.
 * @returns {Promise<{ version: string }>}
 */
export function updateTools() {
  return request(MSG.TOOLS_UPDATE);
}

const NO_POUNDSAD = Object.freeze({ installed: false, running: false, version: null });

/**
 * Tells whether PoundSad is installed and open. Never throws: an older local component, one
 * that cannot be reached, or any other failure reads as "not installed", so the pages simply
 * offer no PoundSad commands.
 * @returns {Promise<{ installed: boolean, running: boolean, version: string | null }>}
 */
export async function getPoundSadStatus() {
  try {
    const status = await request(MSG.POUNDSAD_STATUS);
    return {
      installed: status?.installed === true,
      running: status?.running === true,
      version: typeof status?.version === 'string' ? status.version : null,
    };
  } catch {
    return { ...NO_POUNDSAD };
  }
}

/**
 * Calls back with the PoundSad status right away and again whenever the page becomes visible,
 * since PoundSad may have been installed, opened or closed meanwhile.
 * @param {(status: { installed: boolean, running: boolean, version: string | null }) => void} callback
 * @returns {() => void} stops watching
 */
export function watchPoundSad(callback) {
  let latestRead = 0;
  let watching = true;
  const refresh = async () => {
    const read = ++latestRead;
    const status = await getPoundSadStatus();
    if (watching && read === latestRead) callback(status);
  };
  const onVisibilityChange = () => {
    if (document.visibilityState === 'visible') refresh();
  };
  document.addEventListener('visibilitychange', onVisibilityChange);
  refresh();
  return () => {
    watching = false;
    document.removeEventListener('visibilitychange', onVisibilityChange);
  };
}

/**
 * Sends the files of a finished job to PoundSad. The service worker does the sending, so it goes
 * on if the page closes, and it records the progress and the outcome in the job's `poundsad`,
 * which watchJobs delivers; after a stopped send it resumes from the first file that did not go.
 * The answer comes only once every file is with PoundSad: each one may take minutes.
 * @param {string} jobId a done Job
 * @returns {Promise<{ sent: number }>} files sent by this request
 * @throws {NagareError} the error of the first file that did not go (also in the outcome), or
 *   BAD_REQUEST when the job is not done, has no files or is being sent already
 */
export function sendToPoundSad(jobId) {
  return request(MSG.POUNDSAD_SEND_JOB, { jobId });
}

/**
 * Uploads a local file to the host, one acknowledged chunk at a time, then starts its conversion.
 * On failure it cancels the job, so the host drops the partial upload, and rethrows.
 * @param {File} file
 * @param {{ target: string, quality: string, poundsad?: boolean,
 *   onStart?: (jobId: string) => void }} options
 *   poundsad: send the result to PoundSad once converted;
 *   onStart runs as soon as the job exists, before the upload.
 * @returns {Promise<{ jobId: string }>} once the whole file is with the host
 * @throws {NagareError}
 */
export async function convertFile(file, { target, quality, poundsad = false, onStart }) {
  const { jobId, chunkSize } = await request(MSG.CONVERT_BEGIN, {
    name: file.name,
    size: file.size,
    target,
    quality,
    ...(poundsad ? { poundsad: true } : {}),
  });
  try {
    onStart?.(jobId);
    for (let offset = 0; offset < file.size; offset += chunkSize) {
      const data = await readBase64(file.slice(offset, offset + chunkSize));
      await request(MSG.CONVERT_CHUNK, { jobId, offset, data });
    }
    await request(MSG.CONVERT_COMMIT, { jobId });
  } catch (error) {
    // The original error is the one worth showing, whatever happens to the cancel.
    await cancelJob(jobId).catch(() => {});
    throw error;
  }
  return { jobId };
}

/** Reads a blob as base64, without the "data:…;base64," prefix of a data URL. */
function readBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener('load', () => {
      const dataUrl = reader.result;
      resolve(dataUrl.slice(dataUrl.indexOf(',') + 1));
    });
    reader.addEventListener('error', () => {
      reject(new NagareError(ERROR.UPLOAD_INVALID, STR.converter.unreadable));
    });
    reader.readAsDataURL(blob);
  });
}

/**
 * Calls back with all jobs, newest first: right away and after every change.
 * @param {(jobs: object[]) => void} callback receives Job objects
 * @returns {() => void} stops watching
 */
export function watchJobs(callback) {
  let latestRead = 0;
  let watching = true;
  const refresh = async () => {
    const read = ++latestRead;
    const jobs = await readJobs();
    // Only the newest read is delivered: a burst of changes renders once, never out of order.
    if (watching && read === latestRead) callback(jobs);
  };
  const onChanged = (changes, areaName) => {
    if (areaName === 'session' && Object.keys(changes).some(isJobKey)) refresh();
  };
  chrome.storage.onChanged.addListener(onChanged);
  refresh();
  return () => {
    watching = false;
    chrome.storage.onChanged.removeListener(onChanged);
  };
}

/**
 * Reads one job as the service worker last stored it.
 * @param {string} jobId
 * @returns {Promise<object | null>} the Job, or null when it is gone
 */
export async function getJob(jobId) {
  const key = STORAGE.JOB_PREFIX + jobId;
  const { [key]: job } = await chrome.storage.session.get(key);
  return job ?? null;
}

function isJobKey(key) {
  return key.startsWith(STORAGE.JOB_PREFIX);
}

async function readJobs() {
  const items = await chrome.storage.session.get(null);
  return Object.entries(items)
    .filter(([key]) => isJobKey(key))
    .map(([, job]) => job)
    .sort((a, b) => b.createdAt - a.createdAt);
}

/**
 * Tells whether the user lets Nagare use the browser's Instagram session.
 * @returns {Promise<boolean>}
 */
export function hasInstagramAccess() {
  return chrome.permissions.contains(INSTAGRAM_PERMISSIONS);
}

/**
 * Asks for the optional Instagram permissions. Call it straight from a click handler, before
 * any await: the browser shows the prompt only during a user gesture.
 * @returns {Promise<boolean>} true when granted
 */
export function requestInstagramAccess() {
  return chrome.permissions.request(INSTAGRAM_PERMISSIONS);
}

/**
 * Reads the settings, with defaults for whatever the user never changed.
 * @returns {Promise<typeof DEFAULT_SETTINGS>}
 */
export async function getSettings() {
  return { ...DEFAULT_SETTINGS, ...(await readSavedSettings()) };
}

let lastSave = Promise.resolve();

/**
 * Saves some settings, keeping the others.
 * @param {Partial<typeof DEFAULT_SETTINGS>} partial
 * @returns {Promise<typeof DEFAULT_SETTINGS>} all settings after the change
 */
export function saveSettings(partial) {
  // One save at a time: two quick changes must not both start from the same old object.
  const save = lastSave.then(async () => {
    const saved = { ...(await readSavedSettings()), ...partial };
    await chrome.storage.local.set({ [STORAGE.SETTINGS]: saved });
    return { ...DEFAULT_SETTINGS, ...saved };
  });
  lastSave = save.catch(() => {});
  return save;
}

async function readSavedSettings() {
  const { [STORAGE.SETTINGS]: saved } = await chrome.storage.local.get(STORAGE.SETTINGS);
  return saved;
}
