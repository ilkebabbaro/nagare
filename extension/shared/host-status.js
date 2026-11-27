/**
 * Native host status, shared by the popup and the converter: what to do when the host
 * cannot be reached, and one-line hints for the tools it could not find.
 */

import { ERROR } from './protocol.js';
import { announce, h } from './dom.js';
import { icon, iconButton } from './icons.js';
import { STR, messageFor } from './strings.js';

const COPIED_FEEDBACK_MS = 1500;

/**
 * Notice for an unreachable host. Running the installer again fixes every case.
 * @param {{ code: string, message: string }} error HostStatus.error
 * @returns {HTMLElement}
 */
export function hostNotice(error) {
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

/**
 * Hints for the tools a page needs that the host did not find, or null when all are there.
 * @param {object} tools Hello.tools
 * @param {Array<'ytdlp' | 'ffmpeg' | 'ffprobe' | 'jsRuntime'>} names
 * @returns {HTMLElement | null}
 */
export function toolHints(tools, names) {
  const missing = names.filter((name) => !tools[name]?.available);
  if (missing.length === 0) return null;
  return h('ul', { class: 'hints' }, missing.map((name) => h('li', null, STR.missingTool[name])));
}
