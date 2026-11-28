/**
 * Native host status, shared by the popup and the converter: at start-up each page asks once,
 * then shows what to do when the host cannot be reached, a newer extension waiting to be
 * loaded, hints for missing tools, and the output folder with its "Apri" button.
 */

import { ERROR, isBusy } from './protocol.js';
import {
  getHostStatus, getReloadedFor, openFolder, reloadExtension, watchJobs,
} from './client.js';
import { announce, h, showMessage } from './dom.js';
import { shortPath } from './format.js';
import { icon, iconButton } from './icons.js';
import { STR, messageFor } from './strings.js';
import { OFFER, updateNotice } from './update-text.js';

const COPIED_FEEDBACK_MS = 1500;

/**
 * Asks for the host status and shows it.
 * @param {{ notice: HTMLElement, folder: HTMLElement, tools: string[] }} areas
 *   notice: where the install notice or the tool hints go (hidden when there is nothing to say);
 *   folder: where the output folder goes once the host answers;
 *   tools: the tools this page needs, as keys of Hello.tools.
 * @returns {Promise<object>} HostStatus (docs/PROTOCOL.md)
 */
export async function showHostStatus({ notice, folder, tools }) {
  const [status, reloadedFor] = await Promise.all([
    getHostStatus(),
    getReloadedFor().catch(() => null),
  ]);
  const update = status.update && updateSection(status, reloadedFor);
  const content = status.connected
    ? [update, toolHints(status.hello.tools, tools)].filter(Boolean)
    : [update || hostNotice(status.error)];
  notice.replaceChildren(...content);
  notice.hidden = content.length === 0;
  if (status.connected) {
    folder.replaceChildren(...folderFacts(status.hello.outputDir));
    folder.hidden = false;
  }
  return status;
}

// Running the installer again fixes every case in which the host cannot be reached.
function hostNotice(error) {
  const [title, text] = noticeText(error);
  return h('section', { class: 'notice' },
    h('h2', { class: 'notice-title' }, title),
    h('p', { class: 'hint' }, text),
    commandLine(STR.host.installCommand));
}

function noticeText(error) {
  switch (error?.code) {
    case ERROR.HOST_MISSING:
      return [STR.host.missingTitle, STR.host.missingText];
    case ERROR.HOST_FORBIDDEN:
      return [STR.host.forbiddenTitle, STR.host.forbiddenText];
    case ERROR.HOST_OUTDATED:
      return [STR.host.outdatedTitle, STR.host.outdatedText];
    default:
      return [STR.host.unreachableTitle, `${messageFor(error)} ${STR.host.unreachableText}`];
  }
}

/**
 * A newer extension is installed: the way to load it, which is the only way out when the
 * protocol changed (EXTENSION_OUTDATED), so the installer command is not offered then.
 */
function updateSection(status, reloadedFor) {
  const { offer, title, text } = updateNotice(status, reloadedFor);
  return h('section', { class: 'notice' },
    h('h2', { class: 'notice-title' }, title),
    h('p', { class: 'hint' }, text),
    offer === OFFER.RELOAD && reloadAction(status.update.version, !status.connected),
    offer === OFFER.MOVED && commandLine(STR.update.folder, {
      copy: STR.update.copyFolder,
      copied: STR.update.folderCopied,
    }));
}

/**
 * «Ricarica», off while a job is active because the reload would stop it. It stays focusable
 * (aria-disabled) and points at the reason; the job watch turns it back on.
 * @param {string} version
 * @param {boolean} primary the only action of the page, when nothing else works
 */
function reloadAction(version, primary) {
  const reason = h('p', { class: 'hint', id: 'reload-reason', hidden: true }, STR.update.busy);
  const message = h('p', { class: 'hint', hidden: true });
  const button = h('button', {
    class: primary ? 'button button-primary notice-action' : 'button notice-action',
    type: 'button',
    'aria-label': STR.update.reloadLabel(version),
  }, STR.update.reload);
  let jobsActive = false;
  let reloading = false;
  const show = () => {
    button.setAttribute('aria-disabled', String(jobsActive || reloading));
    button.setAttribute('aria-busy', String(reloading));
    reason.hidden = !jobsActive;
    if (jobsActive) button.setAttribute('aria-describedby', reason.id);
    else button.removeAttribute('aria-describedby');
  };
  watchJobs((jobs) => {
    const active = jobs.some(isBusy);
    // The reason under the button replaces a BUSY error; a job that ends clears it as well.
    if (active !== jobsActive && !reloading) showMessage(message, '');
    jobsActive = active;
    show();
  });
  button.addEventListener('click', async () => {
    if (jobsActive || reloading) return;
    reloading = true;
    show();
    showMessage(message, STR.update.reloading);
    try {
      await reloadExtension(); // the page closes with the reload
    } catch (error) {
      // BUSY: a job started just now, and the watch is about to turn the button off.
      reloading = false;
      show();
      showMessage(message, messageFor(error), true);
    }
  });
  show();
  return [button, reason, message];
}

/**
 * Text to copy, such as a command or a path, with its copy button.
 * @param {string} command
 * @param {{ copy: string, copied: string }} [labels] the button and what it announces
 */
function commandLine(command, labels = { copy: STR.host.copy, copied: STR.host.copied }) {
  const copy = iconButton('copy', labels.copy);
  copy.addEventListener('click', async () => {
    await navigator.clipboard.writeText(command);
    copy.replaceChildren(icon('check'));
    announce(labels.copied);
    setTimeout(() => copy.replaceChildren(icon('copy')), COPIED_FEEDBACK_MS);
  });
  return h('p', { class: 'command' }, h('code', null, command), copy);
}

function toolHints(available, needed) {
  const missing = needed.filter((name) => !available[name]?.available);
  if (missing.length === 0) return null;
  return h('ul', { class: 'hints' }, missing.map((name) => h('li', null, STR.missingTool[name])));
}

function folderFacts(outputDir) {
  const message = h('p', { class: 'hint', hidden: true });
  const open = h('button', {
    class: 'button button-ghost',
    type: 'button',
    onclick: () => openFolder().catch((error) => showMessage(message, messageFor(error), true)),
  }, STR.footer.openFolder);
  return [
    h('dl', { class: 'facts' }, h('div', null,
      h('dt', null, STR.footer.folder),
      h('dd', { title: outputDir }, shortPath(outputDir)),
      h('dd', null, open))),
    message,
  ];
}
