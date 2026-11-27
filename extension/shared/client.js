/**
 * Client API for the extension pages (popup, converter).
 * Pages never talk to the native host: they send requests to the service worker and read the
 * jobs it keeps in chrome.storage.session. Shapes are described in docs/PROTOCOL.md.
 */
import { DEFAULT_SETTINGS, ERROR, INSTAGRAM_PERMISSIONS, MSG, STORAGE } from './protocol.js';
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
 * worker that cannot be reached, is part of the status.
 * @returns {Promise<{ connected: true, hello: object }
 *   | { connected: false, error: { code: string, message: string } }>}
 */
export async function getHostStatus() {
  try {
    return await request(MSG.HOST_STATUS);
  } catch (error) {
    return { connected: false, error: { code: error.code, message: error.message } };
  }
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

/**
 * Uploads a local file to the host, one acknowledged chunk at a time, then starts its conversion.
 * On failure it cancels the job, so the host drops the partial upload, and rethrows.
 * @param {File} file
 * @param {{ target: string, quality: string, onStart?: (jobId: string) => void }} options
 *   onStart runs as soon as the job exists, before the upload.
 * @returns {Promise<{ jobId: string }>} once the whole file is with the host
 * @throws {NagareError}
 */
export async function convertFile(file, { target, quality, onStart }) {
  const { jobId, chunkSize } = await request(MSG.CONVERT_BEGIN, {
    name: file.name,
    size: file.size,
    target,
    quality,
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
