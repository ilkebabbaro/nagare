/**
 * The manual send of a finished job to PoundSad (docs/PROTOCOL.md, "poundsad.sendJob"). It runs
 * in the worker rather than in the page, so it goes on when the popup closes, and it keeps its
 * progress in the job's PoundSadOutcome, where every page reads it.
 */
import { ERROR, JOB_STATUS, LIMITS, MSG } from '../shared/protocol.js';
import { ProtocolError, toErrorShape } from './errors.js';
import { readJob, savePoundSadOutcome } from './job-store.js';

/** Jobs whose files are being sent right now, so a second request cannot send them twice. */
const sending = new Set();

/**
 * The files of a job, in order.
 * @param {{ file?: string | null, files?: string[] }} job
 * @returns {string[]}
 */
export function filesOf(job) {
  return job.files?.length ? job.files : [job.file].filter(Boolean);
}

/**
 * Where a new send starts: after a stopped one, at the first file that did not arrive, so
 * PoundSad gets no duplicates; otherwise (never sent, all sent, or a stale "sending") from the
 * first file.
 * @param {object | null | undefined} outcome PoundSadOutcome
 * @param {number} total files of the job
 * @returns {number}
 */
export function resumeIndex(outcome, total) {
  const count = outcome?.count;
  if (outcome?.ok !== false || !Number.isInteger(count) || count < 0 || count >= total) return 0;
  return count;
}

/**
 * The title PoundSad names the sounds after. A conversion is titled after the file it came
 * from, whose extension would end up in the name ("song.wav" for an mp3).
 * @param {{ kind?: string, title?: string }} job
 * @returns {string | null}
 */
export function soundTitle(job) {
  if (typeof job.title !== 'string') return null;
  const title = job.kind === 'convert' ? job.title.replace(/(?<=.)\.[a-z0-9]{1,10}$/i, '') : job.title;
  return title.slice(0, LIMITS.MAX_TITLE_LENGTH) || null;
}

/**
 * Sends the files of a done job to PoundSad, one per poundsad.send and in order, recording the
 * outcome in storage.session at every step.
 * @param {{ request: (type: string, payload: object) => Promise<any> }} host
 * @param {{ jobId?: unknown }} payload
 * @returns {Promise<{ sent: number }>} files sent by this request
 * @throws {ProtocolError} BAD_REQUEST or NOT_FOUND before sending; else the error of the first
 *   file that did not go, already recorded in the outcome
 */
export async function sendJob(host, { jobId }) {
  if (typeof jobId !== 'string' || !jobId || sending.has(jobId)) {
    throw new ProtocolError(ERROR.BAD_REQUEST);
  }
  // Taken before the first await: two requests in the same instant cannot both start.
  sending.add(jobId);
  try {
    const job = await readJob(jobId);
    if (!job) throw new ProtocolError(ERROR.NOT_FOUND);
    const files = filesOf(job);
    if (job.status !== JOB_STATUS.DONE || files.length === 0) {
      throw new ProtocolError(ERROR.BAD_REQUEST);
    }
    return await sendFiles(host, job, files);
  } finally {
    sending.delete(jobId);
  }
}

async function sendFiles(host, job, files) {
  const title = soundTitle(job);
  const start = resumeIndex(job.poundsad, files.length);
  let count = start;
  await savePoundSadOutcome(job.id, { ok: null, count });
  for (const file of files.slice(start)) {
    try {
      await host.request(MSG.POUNDSAD_SEND, title ? { file, title } : { file });
    } catch (error) {
      const shape = toErrorShape(error);
      await savePoundSadOutcome(job.id, { ok: false, count, error: shape });
      throw new ProtocolError(shape.code, shape.message);
    }
    count += 1;
    await savePoundSadOutcome(job.id, { ok: count === files.length ? true : null, count });
  }
  return { sent: count - start };
}
