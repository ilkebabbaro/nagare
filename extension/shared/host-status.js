/**
 * Native host status, shared by the popup and the converter: at start-up each page asks once,
 * then shows what to do when the host cannot be reached, hints for missing tools, and the
 * output folder with its "Apri" button.
 */

import { ERROR } from './protocol.js';
import { getHostStatus, openFolder } from './client.js';
import { announce, h, showMessage } from './dom.js';
import { shortPath } from './format.js';
import { icon, iconButton } from './icons.js';
import { STR, messageFor } from './strings.js';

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
  const status = await getHostStatus();
  const content = status.connected
    ? toolHints(status.hello.tools, tools)
    : hostNotice(status.error);
  if (content) notice.replaceChildren(content);
  notice.hidden = !content;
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

function commandLine(command) {
  const copy = iconButton('copy', STR.host.copy);
  copy.addEventListener('click', async () => {
    await navigator.clipboard.writeText(command);
    copy.replaceChildren(icon('check'));
    announce(STR.host.copied);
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
    'aria-label': STR.footer.openFolder,
    onclick: () => openFolder().catch((error) => showMessage(message, messageFor(error), true)),
  }, STR.footer.open);
  return [
    h('dl', { class: 'facts' }, h('div', null,
      h('dt', null, STR.footer.folder),
      h('dd', { title: outputDir }, shortPath(outputDir)),
      h('dd', null, open))),
    message,
  ];
}
