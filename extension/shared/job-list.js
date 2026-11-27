/**
 * Job rows, shared by the popup and the converter. Each row is updated in place, so a
 * focused button keeps its focus through the frequent progress updates.
 */

import { JOB_STATUS, TERMINAL_STATUSES } from './protocol.js';
import { cancelJob, openFolder, watchJobs } from './client.js';
import { announce, h } from './dom.js';
import { formatEta, formatPercent, formatSpeed } from './format.js';
import { iconButton } from './icons.js';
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
      return [STR.job.done, job.file].filter(Boolean).join(' · ');
    case JOB_STATUS.ERROR:
      return messageFor(job.error);
    case JOB_STATUS.CANCELED:
      return STR.job.canceled;
    default:
      return progressMeta(job);
  }
}

function progressMeta({ stage, detail, progress, speed, eta }) {
  const parts = [STR.stage[stage] ?? STR.job.running];
  if (detail) parts.push(STR.detail[detail] ?? detail);
  if (progress != null) parts.push(formatPercent(progress));
  if (speed) parts.push(formatSpeed(speed));
  if (eta) parts.push(STR.job.timeLeft(formatEta(eta)));
  return parts.join(' · ');
}

// The one button a status offers. Rows rebuild it only when this changes, so focus
// survives the step from queued to running.
function actionOf(status) {
  if (status === JOB_STATUS.QUEUED || status === JOB_STATUS.RUNNING) return 'cancel';
  if (status === JOB_STATUS.DONE) return 'folder';
  return null;
}

/**
 * A row that follows one job: call update() with every new snapshot of it.
 * @param {object} job
 * @param {{ onCancel?: (job: object) => Promise<unknown> }} [options] what "Annulla" does
 * @returns {{ element: HTMLLIElement, update: (job: object) => void }}
 */
export function createJobRow(job, { onCancel = (current) => cancelJob(current.id) } = {}) {
  const titleId = `job-${job.id}`;
  const title = h('p', { class: 'job-title', id: titleId });
  const meta = h('p', { class: 'job-meta' });
  const actions = h('div', { class: 'job-actions' });
  const fill = h('span');
  const bar = h('div', { class: 'progress', role: 'progressbar', 'aria-labelledby': titleId }, fill);
  const failure = h('p', { class: 'error', hidden: true });
  const element = h('li', { class: 'job' }, title, meta, actions, bar, failure);
  let current = null;

  // An action that fails (the folder cannot open, say) explains why under the row.
  async function run(action) {
    try {
      await action();
    } catch (error) {
      failure.textContent = messageFor(error);
      failure.hidden = false;
    }
  }

  function actionButton(action) {
    return action === 'cancel'
      ? iconButton('close', STR.job.cancel, {
        'aria-describedby': titleId,
        onclick: () => run(() => onCancel(current)),
      })
      : iconButton('folder', STR.job.showInFolder, {
        'aria-describedby': titleId,
        onclick: () => run(() => openFolder(current.id)),
      });
  }

  function showProgress({ status, progress }) {
    bar.hidden = status !== JOB_STATUS.RUNNING;
    if (progress == null) {
      bar.removeAttribute('aria-valuenow');
      fill.style.transform = '';
    } else {
      bar.setAttribute('aria-valuenow', String(Math.round(progress * 100)));
      fill.style.transform = `scaleX(${progress})`;
    }
  }

  function update(next) {
    element.dataset.status = next.status;
    title.textContent = next.title || STR.job.untitled;
    title.title = title.textContent;
    meta.textContent = jobMeta(next);
    showProgress(next);
    const action = actionOf(next.status);
    if (action !== actionOf(current?.status)) {
      actions.replaceChildren(...(action ? [actionButton(action)] : []));
      failure.hidden = true;
    }
    if (current && current.status !== next.status && TERMINAL_STATUSES.includes(next.status)) {
      announce(STR.job.ended[next.status](title.textContent));
    }
    current = next;
  }

  update(job);
  return { element, update };
}

/**
 * Keeps `list` showing every job, newest first.
 * @param {HTMLElement} list a <ul class="jobs">
 * @param {(jobs: object[]) => void} [onJobs] runs after each change, e.g. to show "Pulisci"
 * @returns {() => void} stops following the jobs
 */
export function mountJobList(list, onJobs) {
  const rows = new Map();
  return watchJobs((jobs) => {
    const ids = new Set(jobs.map((job) => job.id));
    for (const [id, row] of rows) {
      if (!ids.has(id)) {
        row.element.remove();
        rows.delete(id);
      }
    }
    // Rows already in place are never moved: moving a node would take its focus away.
    let cursor = list.firstElementChild;
    for (const job of jobs) {
      let row = rows.get(job.id);
      if (row) {
        row.update(job);
      } else {
        row = createJobRow(job);
        rows.set(job.id, row);
      }
      if (row.element === cursor) cursor = cursor.nextElementSibling;
      else list.insertBefore(row.element, cursor);
    }
    onJobs?.(jobs);
  });
}
