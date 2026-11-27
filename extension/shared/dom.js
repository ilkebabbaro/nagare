/**
 * Minimal DOM helpers. Elements are built from attributes, text nodes and listeners only,
 * never from HTML strings, as the extension's Content Security Policy expects.
 */

const SVG_NS = 'http://www.w3.org/2000/svg';

/**
 * Creates an HTML element.
 * @param {string} tag
 * @param {Record<string, unknown> | null} [props] attributes; an `on<event>` function becomes a
 *   listener; true sets an empty attribute; false, null and undefined are skipped.
 * @param {...(Node | string | number | null | undefined | false | Array)} children
 *   strings become text nodes; empty values are skipped; arrays are flattened.
 * @returns {HTMLElement}
 */
export function h(tag, props, ...children) {
  return assemble(document.createElement(tag), props, children);
}

/**
 * Creates an SVG element, with the same arguments as h().
 * @returns {SVGElement}
 */
export function svg(tag, props, ...children) {
  return assemble(document.createElementNS(SVG_NS, tag), props, children);
}

function assemble(element, props, children) {
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value == null || value === false) continue;
    if (key.startsWith('on') && typeof value === 'function') {
      element.addEventListener(key.slice(2), value);
    } else {
      element.setAttribute(key, value === true ? '' : String(value));
    }
  }
  element.append(...children.flat().filter((child) => child != null && child !== false));
  return element;
}

/**
 * getElementById that fails loudly: a missing id is a bug in the page markup.
 * @param {string} id
 * @returns {HTMLElement}
 */
export function byId(id) {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing element #${id}`);
  return element;
}

/**
 * Fills each [data-text="a.b"] element under `root` with that string of `strings`,
 * so the static markup carries no text of its own.
 * @param {ParentNode} root
 * @param {object} strings
 */
export function fillTexts(root, strings) {
  for (const element of root.querySelectorAll('[data-text]')) {
    const path = element.dataset.text;
    const text = path.split('.').reduce((node, key) => node?.[key], strings);
    if (typeof text !== 'string') throw new Error(`Missing string "${path}"`);
    element.textContent = text;
  }
}

/**
 * Reads `message` to screen-reader users through the page's #announcer live region.
 * @param {string} message
 */
export function announce(message) {
  byId('announcer').textContent = message;
}

/**
 * Shows a short message under an action, hidden while empty, and reads it aloud.
 * @param {HTMLElement} element a p.hint
 * @param {string} text
 * @param {boolean} [isError] styles it as an error
 */
export function showMessage(element, text, isError = false) {
  element.textContent = text;
  element.hidden = !text;
  element.classList.toggle('error', isError);
  if (text) announce(text);
}
