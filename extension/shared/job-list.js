/**
 * Job rows, shared by the popup and the converter. Each row is updated in place, so a
 * focused button keeps its focus through the frequent progress updates. Their texts are in
 * job-text.js.
 */

import { JOB_STAGE, JOB_STATUS, isFinished } from './protocol.js';
import {
  cancelJob, getJob, openFolder, sendToPoundSad, watchJobs, watchPoundSad,
} from './client.js';
import { announce, h } from './dom.js';
import { iconButton } from './icons.js';
import {
  endedText, fileCount, isSendingToPoundSad, jobMeta, outcomeKey, poundSadFailure,
  poundSadNote, poundSadOutcomeText,
} from './job-text.js';
import { STR, messageFor } from './strings.js';

// The main button a status offers. A note left by an action stays until this changes.
function actionOf(status) {
  if (status === JOB_STATUS.QUEUED || status === JOB_STATUS.RUNNING) return 'cancel';
  if (status === JOB_STATUS.DONE) return 'folder';
  return null;
}

// Every button of a row, left to right: the folder stays at the far edge, where it always was.
function actionsOf(job, canSend) {
  const main = actionOf(job.status);
  if (main !== 'folder') return main ? [main] : [];
  return canSend && fileCount(job) > 0 ? ['send', 'folder'] : ['folder'];
}

/**
 * A row that follows one job: call update() with every new snapshot of it.
 * @param {object} job
 * @param {{ onCancel?: (job: object) => Promise<unknown>, poundsad?: boolean }} [options]
 *   onCancel: what "Annulla" does; poundsad: PoundSad is installed, so a finished row offers
 *   "Invia a PoundSad" (change it later with setPoundSad)
 * @returns {{ element: HTMLLIElement, update: (job: object) => void,
 *   setPoundSad: (installed: boolean) => void }}
 */
export function createJobRow(job, {
  onCancel = (current) => cancelJob(current.id),
  poundsad = false,
} = {}) {
  const titleId = `job-${job.id}`;
  const title = h('p', { class: 'job-title', id: titleId });
  const meta = h('p', { class: 'job-meta' });
  const actions = h('div', { class: 'job-actions' });
  const fill = h('span');
  const bar = h('div', { class: 'progress', role: 'progressbar', 'aria-labelledby': titleId }, fill);
  const noteLine = h('p', { class: 'job-note', hidden: true });
  const element = h('li', { class: 'job' }, title, meta, actions, bar, noteLine);
  // Buttons are built once and kept: a button that stays in the row keeps its focus.
  const buttons = new Map();
  let current = null;
  let canSend = poundsad;
  // What the user's last action had to say: { text, tone } with tone "error" or null. The
  // PoundSad outcome needs no such note: it lives in the job, and poundSadNote reads it there.
  let note = null;

  function setNote(next) {
    note = next;
    showNote();
  }

  function showNote() {
    const shown = note ?? poundSadNote(current);
    noteLine.hidden = !shown;
    noteLine.textContent = shown?.text ?? '';
    noteLine.classList.toggle('error', shown?.tone === 'error');
  }

  // An action that fails (the folder cannot open, say) explains why under the row.
  async function run(action) {
    try {
      await action();
    } catch (error) {
      setNote({ text: messageFor(error), tone: 'error' });
    }
  }

  // The worker sends and records the outcome in the job, which comes back through update().
  // Only a failure it could not record (the worker out of reach, say) needs a note here: it is
  // one when the stored outcome is still the one the click saw.
  async function send() {
    if (isSendingToPoundSad(current)) return;
    const { id } = current;
    const before = outcomeKey(current);
    try {
      await sendToPoundSad(id);
    } catch (error) {
      const stored = await getJob(id).catch(() => null);
      if (!stored || outcomeKey(stored) !== before) return;
      setNote({ text: poundSadFailure(error), tone: 'error' });
      announce(note.text);
    }
  }

  // aria-disabled rather than disabled: a disabled button would lose the keyboard focus.
  function showSending() {
    const button = buttons.get('send');
    if (!button) return;
    const busy = isSendingToPoundSad(current);
    setLabel(button, busy ? STR.job.sendingToPoundSad : STR.job.sendToPoundSad);
    button.setAttribute('aria-disabled', String(busy));
    button.setAttribute('aria-busy', String(busy));
  }

  // Once the files are published only the send to PoundSad is left to stop, and "Annulla"
  // says so: the download itself can no longer be undone.
  function showCancel() {
    const button = buttons.get('cancel');
    if (!button) return;
    setLabel(button, current.stage === JOB_STAGE.SEND ? STR.job.cancelSend : STR.job.cancel);
  }

  function makeButton(name) {
    const describedBy = { 'aria-describedby': titleId };
    switch (name) {
      case 'cancel':
        return iconButton('close', STR.job.cancel, {
          ...describedBy,
          onclick: () => run(() => onCancel(current)),
        });
      case 'send':
        return iconButton('sound', STR.job.sendToPoundSad, { ...describedBy, onclick: send });
      default:
        return iconButton('folder', STR.job.showInFolder, {
          ...describedBy,
          onclick: () => run(() => openFolder(current.file)),
        });
    }
  }

  function button(name) {
    if (!buttons.has(name)) buttons.set(name, makeButton(name));
    return buttons.get(name);
  }

  // Adds and removes buttons without moving the ones that stay, as mountJobList does with rows.
  function showActions(names) {
    const wanted = names.map(button);
    for (const child of [...actions.children]) {
      if (!wanted.includes(child)) child.remove();
    }
    let cursor = actions.firstElementChild;
    for (const child of wanted) {
      if (child === cursor) cursor = cursor.nextElementSibling;
      else actions.insertBefore(child, cursor);
    }
    showSending();
    showCancel();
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
    const previous = current;
    current = next;
    element.dataset.status = next.status;
    title.textContent = next.title || STR.job.untitled;
    title.title = title.textContent;
    meta.textContent = jobMeta(next);
    showProgress(next);
    showActions(actionsOf(next, canSend));
    const outcomeChanged = Boolean(previous) && outcomeKey(previous) !== outcomeKey(next);
    if (outcomeChanged || actionOf(next.status) !== actionOf(previous?.status)) note = null;
    showNote();
    if (previous && previous.status !== next.status && isFinished(next)) {
      announce(endedText(next, title.textContent));
    } else if (outcomeChanged) {
      const outcome = poundSadOutcomeText(next);
      if (outcome) announce(outcome);
    }
  }

  function setPoundSad(installed) {
    canSend = installed;
    showActions(actionsOf(current, canSend));
  }

  update(job);
  return { element, update, setPoundSad };
}

function setLabel(button, label) {
  if (button.getAttribute('aria-label') === label) return;
  button.title = label;
  button.setAttribute('aria-label', label);
}

/**
 * Keeps `list` showing every job, newest first. When PoundSad is installed, finished rows
 * offer to send their files to it; the status is asked again whenever the page comes back.
 * @param {HTMLElement} list a <ul class="jobs">
 * @param {(jobs: object[]) => void} [onJobs] runs after each change, e.g. to show "Pulisci"
 * @returns {() => void} stops following the jobs
 */
export function mountJobList(list, onJobs) {
  const rows = new Map();
  let poundsad = false;
  const stopPoundSad = watchPoundSad((status) => {
    poundsad = status.installed;
    for (const row of rows.values()) row.setPoundSad(poundsad);
  });
  const stopJobs = watchJobs((jobs) => {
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
        row = createJobRow(job, { poundsad });
        rows.set(job.id, row);
      }
      if (row.element === cursor) cursor = cursor.nextElementSibling;
      else list.insertBefore(row.element, cursor);
    }
    onJobs?.(jobs);
  });
  return () => {
    stopJobs();
    stopPoundSad();
  };
}
