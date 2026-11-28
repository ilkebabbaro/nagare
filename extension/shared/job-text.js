/**
 * The texts of a job row, without the DOM: the meta line, the PoundSad note under the row and
 * what is read aloud when a job or its send ends. Shapes are in docs/PROTOCOL.md (Job,
 * PoundSadOutcome).
 */

import { JOB_STATUS } from './protocol.js';
import { formatEta, formatPercent, formatSpeed } from './format.js';
import { STR, messageFor } from './strings.js';

/**
 * Second line of a row: "Download · video · 42% · 3,1 MB/s · ancora 37 s", or the outcome.
 * @param {object} job Job (docs/PROTOCOL.md)
 * @returns {string}
 */
export function jobMeta(job) {
  switch (job.status) {
    case JOB_STATUS.QUEUED:
      return STR.job.queued;
    case JOB_STATUS.DONE:
      return doneMeta(job);
    case JOB_STATUS.ERROR:
      return messageFor(job.error);
    case JOB_STATUS.CANCELED:
      return STR.job.canceled;
    default:
      return progressMeta(job);
  }
}

// "Completato · Clip.mp4", or "Completato · 3 file" when there are several (clips, Instagram
// posts). A successful automatic send comes before the name, which the ellipsis may cut:
// "Completato · inviato a PoundSad · Clip.mp4", "Completato · 3 file inviati a PoundSad".
function doneMeta({ file, files, poundsad }) {
  const count = files?.length ?? 0;
  const name = file ?? files?.[0];
  if (poundsad?.ok === true && poundsad.count !== 0) {
    const sent = poundsad.count ?? Math.max(count, 1);
    return [STR.job.done, STR.job.inPoundSad(sent), sent === 1 && name].filter(Boolean).join(' · ');
  }
  return [STR.job.done, count > 1 ? STR.job.files(count) : name].filter(Boolean).join(' · ');
}

function progressMeta({ stage, detail, progress, speed, eta }) {
  const parts = [STR.stage[stage] ?? STR.job.running];
  if (detail) parts.push(STR.detail[detail] ?? detail);
  if (progress != null) parts.push(formatPercent(progress));
  if (speed) parts.push(formatSpeed(speed));
  if (eta) parts.push(STR.job.timeLeft(formatEta(eta)));
  return parts.join(' · ');
}

/**
 * The sentence for a failed send to PoundSad, saying how many files went before it stopped.
 * A message that already names PoundSad ("PoundSad è chiuso: …") stands on its own; others,
 * such as PoundSad's own refusals, are told where they come from.
 * @param {{ code?: string, message?: string } | null | undefined} error
 * @param {number} [sent] files that had already arrived
 * @returns {string}
 */
export function poundSadFailure(error, sent = 0) {
  const message = messageFor(error);
  if (sent > 0) return STR.job.partlySentToPoundSad(sent, message);
  return message.includes('PoundSad') ? message : STR.job.notSentToPoundSad(message);
}

// Files already with PoundSad, from a PoundSadOutcome (docs/PROTOCOL.md).
function sentCount(outcome) {
  const count = outcome?.count;
  return Number.isInteger(count) && count > 0 ? count : 0;
}

/**
 * How many files a job made.
 * @param {{ file?: string | null, files?: string[] }} job
 * @returns {number}
 */
export function fileCount(job) {
  return job.files?.length || (job.file ? 1 : 0);
}

/**
 * True while the files of a finished job are on their way to PoundSad.
 * @param {object} job
 * @returns {boolean}
 */
export function isSendingToPoundSad(job) {
  return job.status === JOB_STATUS.DONE && job.poundsad?.ok === null;
}

/**
 * What a finished row says under it about PoundSad, read from job.poundsad alone, whichever
 * page or worker started the send: the file on its way, or how a stopped send ended. A success
 * needs no words there, it is already in the meta line.
 * @param {object} job Job
 * @returns {{ text: string, tone: 'error' | null } | null}
 */
export function poundSadNote(job) {
  const outcome = job.status === JOB_STATUS.DONE ? job.poundsad : null;
  if (!outcome || outcome.ok === true) return null;
  const sent = sentCount(outcome);
  if (outcome.ok === null) {
    const total = fileCount(job);
    return { text: STR.job.sendingFile(Math.min(sent + 1, total), total), tone: null };
  }
  if (outcome.canceled) return { text: STR.job.sendCanceled(sent), tone: null };
  return { text: poundSadFailure(outcome.error, sent), tone: 'error' };
}

/**
 * How the send of a finished job ended, to read aloud; null while it is on its way or when
 * there is nothing to tell.
 * @param {object} job Job
 * @returns {string | null}
 */
export function poundSadOutcomeText(job) {
  const outcome = job.status === JOB_STATUS.DONE ? job.poundsad : null;
  if (!outcome || outcome.ok === null) return null;
  if (outcome.ok === true) {
    return outcome.count === 0 ? null : STR.job.sentToPoundSad(outcome.count ?? Math.max(fileCount(job), 1));
  }
  return poundSadNote(job).text;
}

/**
 * Tells PoundSad outcomes apart by value, since every change of any job hands each row a new
 * snapshot. A finished job changes only when its outcome is written, so its updatedAt tells two
 * writes of the same outcome apart: a new attempt that failed just like the last one.
 * @param {object | null | undefined} job
 * @returns {string}
 */
export function outcomeKey(job) {
  const written = job?.status === JOB_STATUS.DONE ? job.updatedAt : null;
  return JSON.stringify([job?.poundsad ?? null, written]);
}

/**
 * Read aloud when a job ends: "Completato: Me at the zoo", plus how the automatic send to
 * PoundSad went.
 * @param {object} job a finished Job
 * @param {string} title the title the row shows
 * @returns {string}
 */
export function endedText(job, title) {
  const ended = STR.job.ended[job.status](title);
  const outcome = poundSadOutcomeText(job);
  return outcome ? `${ended}. ${outcome}` : ended;
}
