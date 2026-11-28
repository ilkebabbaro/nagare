/**
 * Job rows, shared by the popup and the converter. Each row is updated in place, so a
 * focused button keeps its focus through the frequent progress updates.
 */

import { JOB_STATUS, isFinished } from './protocol.js';
import { cancelJob, openFolder, sendToPoundSad, watchJobs, watchPoundSad } from './client.js';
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
  if (poundsad?.ok && poundsad.count !== 0) {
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
 * @param {{ code?: string, message?: string, sent?: number }} error
 * @returns {string}
 */
export function poundSadFailure(error) {
  const message = messageFor(error);
  if (error?.sent > 0) return STR.job.partlySentToPoundSad(error.sent, message);
  return message.includes('PoundSad') ? message : STR.job.notSentToPoundSad(message);
}

// What the automatic send of a finished job says under its row: only a failure needs words
// there, a success is already in the meta line.
function autoSendNote(job) {
  if (job.status !== JOB_STATUS.DONE || job.poundsad?.ok !== false) return null;
  return { text: poundSadFailure(job.poundsad.error), tone: 'error' };
}

function hasFiles(job) {
  return Boolean(job.file || job.files?.length);
}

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
  return canSend && hasFiles(job) ? ['send', 'folder'] : ['folder'];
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
  let sending = false;
  // What the user's last action had to say: { text, tone } with tone "error", "ok" or null.
  let note = null;

  function setNote(next) {
    note = next;
    showNote();
  }

  function showNote() {
    const shown = note ?? autoSendNote(current);
    noteLine.hidden = !shown;
    noteLine.textContent = shown?.text ?? '';
    noteLine.classList.toggle('error', shown?.tone === 'error');
    noteLine.classList.toggle('ok', shown?.tone === 'ok');
  }

  // An action that fails (the folder cannot open, say) explains why under the row.
  async function run(action) {
    try {
      await action();
    } catch (error) {
      setNote({ text: messageFor(error), tone: 'error' });
    }
  }

  async function send() {
    if (sending) return;
    sending = true;
    showSending();
    setNote({ text: STR.job.sendingToPoundSad, tone: null });
    try {
      const { sent } = await sendToPoundSad(current);
      setNote({ text: STR.job.sentToPoundSad(sent), tone: 'ok' });
    } catch (error) {
      setNote({ text: poundSadFailure(error), tone: 'error' });
    } finally {
      sending = false;
      showSending();
    }
    announce(note.text);
  }

  // aria-disabled rather than disabled: a disabled button would lose the keyboard focus.
  function showSending() {
    const button = buttons.get('send');
    if (!button) return;
    const label = sending ? STR.job.sendingToPoundSad : STR.job.sendToPoundSad;
    button.title = label;
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-disabled', String(sending));
    button.setAttribute('aria-busy', String(sending));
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
    if (actionOf(next.status) !== actionOf(previous?.status)) note = null;
    showNote();
    if (previous && previous.status !== next.status && isFinished(next)) {
      announce(endedText(next, title.textContent));
    }
  }

  function setPoundSad(installed) {
    canSend = installed;
    showActions(actionsOf(current, canSend));
  }

  update(job);
  return { element, update, setPoundSad };
}

// "Completato: Me at the zoo", plus how the automatic send to PoundSad went.
function endedText(job, title) {
  const ended = STR.job.ended[job.status](title);
  if (job.status !== JOB_STATUS.DONE || !job.poundsad || job.poundsad.count === 0) return ended;
  const outcome = job.poundsad.ok
    ? STR.job.sentToPoundSad(job.poundsad.count ?? 1)
    : poundSadFailure(job.poundsad.error);
  return `${ended}. ${outcome}`;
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
