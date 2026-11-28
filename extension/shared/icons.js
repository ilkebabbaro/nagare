/** Interface icons (docs/DESIGN.md): 16 px, 1.5 px stroke in currentColor, built through the DOM. */

import { h, svg } from './dom.js';

// Path data on a 16 × 16 grid. A { d, fill: true } part is filled instead of stroked.
const ICONS = {
  close: ['M4.5 4.5l7 7M11.5 4.5l-7 7'],
  folder: ['M2 4.5a1 1 0 0 1 1-1h3l1.5 1.5H13a1 1 0 0 1 1 1V12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z'],
  copy: ['M6 6h7v7H6z', 'M10 6V3H3v7h3'],
  check: ['M3.5 8.5l3 3 6-7'],
  // A speaker with two waves: send to the PoundSad soundboard.
  sound: [
    'M2.5 6.25v3.5h2.25L8 12.5v-9L4.75 6.25z',
    'M10.5 6a2.75 2.75 0 0 1 0 4',
    'M12.25 4.25a5.25 5.25 0 0 1 0 7.5',
  ],
  external: ['M12.5 9v3.5a1 1 0 0 1-1 1h-8a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1H7', 'M9.5 2.5h4v4M13.5 2.5l-6 6'],
  auto: [
    'M8 2.5a5.5 5.5 0 1 0 0 11a5.5 5.5 0 1 0 0-11z',
    { d: 'M8 2.5a5.5 5.5 0 0 1 0 11z', fill: true },
  ],
  sun: [
    'M8 5.25a2.75 2.75 0 1 0 0 5.5a2.75 2.75 0 1 0 0-5.5z',
    'M8 1.5v1.25M8 13.25v1.25M1.5 8h1.25M13.25 8h1.25',
    'M3.4 3.4l.9.9M11.7 11.7l.9.9M3.4 12.6l.9-.9M11.7 4.3l.9-.9',
  ],
  moon: ['M13.5 9.6A5.75 5.75 0 1 1 6.4 2.5a4.5 4.5 0 0 0 7.1 7.1z'],
};

/**
 * Builds a decorative icon: the button or text around it carries the accessible name.
 * @param {keyof typeof ICONS} name
 * @returns {SVGElement}
 */
export function icon(name) {
  const paths = ICONS[name].map((part) => (typeof part === 'string'
    ? svg('path', { d: part })
    : svg('path', { d: part.d, fill: 'currentColor', stroke: 'none' })));
  return svg('svg', {
    viewBox: '0 0 16 16',
    width: 16,
    height: 16,
    fill: 'none',
    stroke: 'currentColor',
    'stroke-width': 1.5,
    'stroke-linecap': 'round',
    'stroke-linejoin': 'round',
    'aria-hidden': 'true',
    focusable: 'false',
  }, paths);
}

/**
 * A button that shows only an icon; `label` is its accessible name and its tooltip.
 * @param {keyof typeof ICONS} name
 * @param {string} label
 * @param {Record<string, unknown>} [props] more attributes and listeners, as in h()
 * @returns {HTMLButtonElement}
 */
export function iconButton(name, label, props) {
  return h('button', {
    class: 'icon-button',
    type: 'button',
    title: label,
    'aria-label': label,
    ...props,
  }, icon(name));
}
