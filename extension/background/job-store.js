/**
 * Jobs in chrome.storage.session, one key per job, where the pages watch them.
 * Operations run one at a time, so their read-then-write steps never interleave.
 */
import { JOB_STATUS, STORAGE, TERMINAL_STATUSES } from '../shared/protocol.js';

const MAX_JOBS = 50;

let lastOperation = Promise.resolve();

/** Queues an operation after the previous ones; a failure is logged and blocks nothing. */
function serialize(operation) {
  const result = lastOperation.then(operation);
  lastOperation = result.catch((error) => console.error('Job store:', error));
  return result;
}

function jobKey(jobId) {
  return STORAGE.JOB_PREFIX + jobId;
}

function isTerminal(job) {
  return TERMINAL_STATUSES.includes(job.status);
}

async function readJobs() {
  const items = await chrome.storage.session.get(null);
  return Object.entries(items)
    .filter(([key]) => key.startsWith(STORAGE.JOB_PREFIX))
    .map(([, job]) => job);
}

/**
 * Stores the latest snapshot of a job sent by the host.
 * @param {object} job Job (docs/PROTOCOL.md)
 * @returns {Promise<void>}
 */
export function saveJob(job) {
  return serialize(async () => {
    const key = jobKey(job.id);
    const { [key]: known } = await chrome.storage.session.get(key);
    await chrome.storage.session.set({ [key]: job });
    if (!known) await dropOldestFinished();
  });
}

/** Keeps at most MAX_JOBS jobs by forgetting the oldest finished ones; active jobs always stay. */
async function dropOldestFinished() {
  const jobs = await readJobs();
  const excess = jobs.length - MAX_JOBS;
  if (excess <= 0) return;
  const oldest = jobs
    .filter(isTerminal)
    .sort((a, b) => a.createdAt - b.createdAt)
    .slice(0, excess);
  await chrome.storage.session.remove(oldest.map((job) => jobKey(job.id)));
}

/**
 * Marks every queued or running job as failed, because the host that ran it is gone.
 * @param {{ code: string, message: string }} error
 * @returns {Promise<void>}
 */
export function failActiveJobs({ code, message }) {
  return serialize(async () => {
    const updatedAt = Date.now();
    const failed = {};
    for (const job of await readJobs()) {
      if (isTerminal(job)) continue;
      failed[jobKey(job.id)] = {
        ...job,
        status: JOB_STATUS.ERROR,
        speed: null,
        eta: null,
        error: { code, message },
        updatedAt,
      };
    }
    await chrome.storage.session.set(failed);
  });
}

/**
 * Forgets the finished, failed and canceled jobs (jobs.clear).
 * @returns {Promise<void>}
 */
export function clearFinishedJobs() {
  return serialize(async () => {
    const finished = (await readJobs()).filter(isTerminal);
    await chrome.storage.session.remove(finished.map((job) => jobKey(job.id)));
  });
}
