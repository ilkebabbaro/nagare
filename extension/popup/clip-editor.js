/**
 * Clip editor of the popup: whole video or some clips, a row of start and end per clip, a
 * timeline over the length of the video and the checks of docs/PROTOCOL.md (Spezzoni).
 * It owns the markup inside #clips; the popup decides when it shows and what happens on change.
 */

import { CLIP_ERROR, checkSections, totalLength } from '../shared/clips.js';
import { announce, h } from '../shared/dom.js';
import { formatClock, formatDuration, parseClock } from '../shared/format.js';
import { iconButton } from '../shared/icons.js';
import { LIMITS } from '../shared/protocol.js';
import { STR } from '../shared/strings.js';

const FIELDS = ['start', 'end'];
const MIN_SECONDS = LIMITS.MIN_SECTION_SECONDS.toLocaleString('it-IT');

/** Empty text is a missing value (null); text that is not a time is NaN. */
function valueOf(text) {
  if (!text.trim()) return null;
  return parseClock(text) ?? NaN;
}

function emptyRow(id, values = {}) {
  const text = (value) => (value == null ? '' : formatClock(value));
  return {
    id,
    text: { start: text(values.start), end: text(values.end) },
    // A field shows its problems only once the user has left it, or it came back filled.
    touched: { start: values.start != null, end: values.end != null },
  };
}

/** Whether a problem is shown yet: never while the user is still typing the first time. */
function isShown(problem, row) {
  if (!problem) return false;
  if (problem.code === CLIP_ERROR.OVERLAP) return row.touched.start && row.touched.end;
  return row.touched[problem.field];
}

function problemText(problem, duration) {
  const errors = STR.clips.errors;
  switch (problem.code) {
    case CLIP_ERROR.MISSING: return errors.missing[problem.field];
    case CLIP_ERROR.SHORT: return errors.short(MIN_SECONDS);
    case CLIP_ERROR.DURATION: return errors.duration(formatDuration(duration));
    case CLIP_ERROR.OVERLAP: return errors.overlap(problem.other + 1);
    default: return errors[problem.code];
  }
}

/**
 * @param {{ group: HTMLElement, mode: HTMLElement, panel: HTMLElement, timeline: HTMLElement,
 *   scaleEnd: HTMLElement, rows: HTMLElement, addButton: HTMLButtonElement,
 *   summary: HTMLElement }} ui
 * @param {{ onChange: (change: { draft: object, status: object }) => void }} options
 *   onChange runs after every edit by the user, with the draft to save
 */
export function createClipEditor(ui, { onChange }) {
  let enabled = false;
  let rows = [];
  let nextId = 1;
  let duration = null;
  let reader = null;      // reads the playback time of the tab, or null
  let flash = '';         // one-off message, until the next edit
  let check = checkSections([]);
  const views = new Map(); // row id → its elements

  // Arrow keys move through a radio group by changing the choice: taking the focus away then
  // would leave the group. Only a choice made with the pointer goes on to the first field.
  let pointerChoice = false;
  ui.mode.addEventListener('pointerdown', () => { pointerChoice = true; });
  ui.mode.addEventListener('keydown', () => { pointerChoice = false; });
  ui.mode.addEventListener('change', (event) => {
    const fromPointer = pointerChoice;
    pointerChoice = false;
    enabled = event.target.value === 'clips';
    if (enabled && rows.length === 0) rows.push(emptyRow(nextId++));
    render();
    edited();
    if (!enabled) return;
    if (fromPointer) focusField(rows[0], 'start');
    else announce(STR.clips.shown(rows.length));
  });
  ui.addButton.addEventListener('click', () => {
    if (rows.length >= LIMITS.MAX_SECTIONS) return;
    rows.push(emptyRow(nextId++));
    render();
    edited();
    focusField(rows.at(-1), 'start');
    announce(STR.clips.added(rows.length));
  });

  function focusField(row, field) {
    views.get(row.id)?.inputs[field].focus();
  }

  function edited() {
    flash = '';
    refresh();
    onChange({ draft: draft(), status: status() });
  }

  function draft() {
    const value = (text) => {
      const parsed = valueOf(text);
      return Number.isNaN(parsed) ? null : parsed;
    };
    return {
      enabled,
      sections: rows.map((row) => ({ start: value(row.text.start), end: value(row.text.end) })),
    };
  }

  function status() {
    return { enabled, valid: !enabled || check.valid, count: rows.length };
  }

  // Structure: rebuilt when rows come or go, so numbers and labels follow the order shown.

  function render() {
    for (const input of ui.mode.querySelectorAll('input')) {
      input.checked = input.value === (enabled ? 'clips' : 'whole');
    }
    ui.panel.hidden = !enabled;
    ui.timeline.parentElement.hidden = duration == null;
    ui.scaleEnd.textContent = duration == null ? '' : formatDuration(duration);
    views.clear();
    ui.rows.replaceChildren(...rows.map((row, index) => rowView(row, index + 1)));
    ui.addButton.disabled = rows.length >= LIMITS.MAX_SECTIONS;
    refresh();
  }

  function rowView(row, n) {
    const errorId = `clip-${row.id}-error`;
    const inputs = {};
    const nowButtons = {};
    const cells = FIELDS.map((field) => {
      const name = field === 'start' ? STR.clips.startOf(n) : STR.clips.endOf(n);
      inputs[field] = h('input', {
        class: 'field clip-time',
        type: 'text',
        value: row.text[field],
        placeholder: STR.clips.placeholder,
        autocomplete: 'off',
        spellcheck: 'false',
        'aria-label': name,
        'aria-describedby': errorId,
        oninput: (event) => {
          row.text[field] = event.target.value;
          edited();
        },
        onblur: () => leave(row, field),
      });
      const label = field === 'start' ? STR.clips.nowStart(n) : STR.clips.nowEnd(n);
      nowButtons[field] = h('button', {
        class: 'button button-ghost clip-now',
        type: 'button',
        title: label,
        'aria-label': label,
        hidden: !reader,
        onclick: () => fillNow(row, field, name),
      }, STR.clips.now);
      return [inputs[field], nowButtons[field]];
    });
    const remove = iconButton('close', STR.clips.remove(n), {
      class: 'icon-button clip-remove',
      // A single clip is removed by going back to "Intero".
      hidden: rows.length === 1,
      onclick: () => removeRow(row, n),
    });
    const error = h('p', { class: 'error clip-error', id: errorId, hidden: true });
    views.set(row.id, { inputs, nowButtons, error });
    return h('li', { class: 'clip-row' },
      h('span', { class: 'clip-index', 'aria-hidden': 'true' }, String(n)),
      cells[0],
      h('span', { class: 'clip-dash', 'aria-hidden': 'true' }, '–'),
      cells[1],
      remove,
      error);
  }

  function removeRow(row, n) {
    const index = rows.indexOf(row);
    rows.splice(index, 1);
    render();
    edited();
    // Focus stays where the row was: the next row, else the previous one.
    focusField(rows[Math.min(index, rows.length - 1)], 'start');
    announce(STR.clips.removed(n));
  }

  function leave(row, field) {
    const view = views.get(row.id);
    if (!view) return;
    const value = valueOf(row.text[field]);
    if (Number.isFinite(value)) {
      row.text[field] = formatClock(value);
      view.inputs[field].value = row.text[field];
    }
    const wasShown = view.error.textContent;
    if (!row.touched[field]) {
      row.touched[field] = true;
      refresh();
    }
    if (view.error.textContent && view.error.textContent !== wasShown) announce(view.error.textContent);
  }

  async function fillNow(row, field, name) {
    const time = reader ? await reader() : null;
    if (time == null) {
      flash = STR.clips.nowUnavailable;
      refresh();
      announce(flash);
      return;
    }
    // Tenths are as precise as a hand on a player gets; the end of the video caps it, since
    // MediaInfo.duration is often rounded down.
    const value = Math.round(Math.min(time, duration ?? Infinity) * 10) / 10;
    row.text[field] = formatClock(value);
    row.touched[field] = true;
    const view = views.get(row.id);
    if (view) view.inputs[field].value = row.text[field];
    edited();
    announce(STR.clips.filled(name, row.text[field]));
  }

  // State: errors, timeline and summary follow every keystroke.

  function refresh() {
    const values = rows.map((row) => ({ start: valueOf(row.text.start), end: valueOf(row.text.end) }));
    check = checkSections(values, { duration });
    let incomplete = false;
    rows.forEach((row, index) => {
      const view = views.get(row.id);
      const problem = check.problems[index];
      const shown = isShown(problem, row);
      if (problem && !shown) incomplete = true;
      view.error.textContent = shown ? problemText(problem, duration) : '';
      view.error.hidden = !shown;
      for (const field of FIELDS) {
        const invalid = shown && (problem.field === field || problem.code === CLIP_ERROR.OVERLAP);
        if (invalid) view.inputs[field].setAttribute('aria-invalid', 'true');
        else view.inputs[field].removeAttribute('aria-invalid');
      }
    });
    drawTimeline(values);
    showSummary(incomplete);
  }

  function showSummary(incomplete) {
    const parts = [];
    if (rows.length >= LIMITS.MAX_SECTIONS) parts.push(STR.clips.limit(LIMITS.MAX_SECTIONS));
    if (check.valid) {
      parts.push(STR.clips.summary(check.sections.length, formatClock(totalLength(check.sections))));
    } else if (incomplete) {
      parts.push(STR.clips.incomplete);
    }
    const text = flash || parts.join(' ');
    ui.summary.textContent = text;
    ui.summary.hidden = !text;
    ui.summary.classList.toggle('error', Boolean(flash));
  }

  function drawTimeline(values) {
    if (duration == null) return;
    const ranges = [];
    const marks = [];
    values.forEach(({ start, end }, index) => {
      if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start || start >= duration) return;
      const from = Math.max(0, start) / duration;
      const to = Math.min(end, duration) / duration;
      const mark = h('span', { class: 'clip-range' });
      mark.classList.toggle('invalid', check.problems[index] !== null);
      mark.style.left = `${from * 100}%`;
      mark.style.width = `${Math.max(to - from, 0.004) * 100}%`;
      marks.push(mark);
      ranges.push(`${formatClock(start)}–${formatClock(end)}`);
    });
    // Clips that cannot be sent go below, so the sound ones stay in full view.
    marks.sort((a, b) => b.classList.contains('invalid') - a.classList.contains('invalid'));
    ui.timeline.replaceChildren(...marks);
    ui.timeline.setAttribute('aria-label', STR.clips.timeline(formatDuration(duration), ranges));
  }

  return {
    /**
     * Shows the choice for a new media, with the draft saved for its page, if any.
     * @param {{ duration: number | null, draft: { enabled: boolean, sections: object[] } | null }} state
     */
    show(state) {
      duration = Number.isFinite(state.duration) && state.duration > 0 ? state.duration : null;
      enabled = Boolean(state.draft?.enabled);
      rows = (state.draft?.sections ?? []).map((values) => emptyRow(nextId++, values));
      if (enabled && rows.length === 0) rows.push(emptyRow(nextId++));
      reader = null;
      flash = '';
      ui.group.hidden = false;
      render();
    },

    /** Hides the choice: a post with several items has no clips. */
    hide() {
      ui.group.hidden = true;
      enabled = false;
      rows = [];
      reader = null;
      render();
    },

    /**
     * Turns the "Ora" buttons on, with the reader of the tab's playback time, or off (null).
     * @param {(() => Promise<number | null>) | null} read
     */
    setReader(read) {
      reader = read;
      for (const view of views.values()) {
        for (const button of Object.values(view.nowButtons)) button.hidden = !reader;
      }
    },

    /** @returns {{ enabled: boolean, valid: boolean, count: number }} */
    status,

    /** @returns {Array<{ start: number, end: number }> | null} the clips to send, or null for all */
    sections() {
      return enabled && check.valid ? check.sections : null;
    },
  };
}
