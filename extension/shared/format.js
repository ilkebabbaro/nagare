/** Numbers, sizes and times for the interface, written the Italian way (Intl, it-IT). */

const LOCALE = 'it-IT';
const BYTE_UNITS = ['byte', 'kilobyte', 'megabyte', 'gigabyte', 'terabyte'];

function withUnit(value, unit, maximumFractionDigits = 0) {
  return value.toLocaleString(LOCALE, { style: 'unit', unit, maximumFractionDigits });
}

/**
 * Size in decimal units, as Intl names them: "950 byte", "1,2 MB", "812 MB".
 * @param {number} bytes
 * @returns {string}
 */
export function formatBytes(bytes) {
  let value = bytes;
  let index = 0;
  while (value >= 1000 && index < BYTE_UNITS.length - 1) {
    value /= 1000;
    index += 1;
  }
  // A decimal only below 10, where it still says something.
  return withUnit(value, BYTE_UNITS[index], index > 0 && value < 10 ? 1 : 0);
}

/**
 * Transfer speed: "3,1 MB/s".
 * @param {number} bytesPerSecond
 * @returns {string}
 */
export function formatSpeed(bytesPerSecond) {
  return `${formatBytes(bytesPerSecond)}/s`;
}

/**
 * Length of a video, clock style: "0:19", "3:07", "1:02:03".
 * @param {number} totalSeconds
 * @returns {string}
 */
export function formatDuration(totalSeconds) {
  const seconds = Math.round(totalSeconds);
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const pad = (value) => String(value).padStart(2, '0');
  return hours > 0
    ? `${hours}:${pad(minutes)}:${pad(seconds % 60)}`
    : `${minutes}:${pad(seconds % 60)}`;
}

/**
 * Time left, only as precise as it is useful: "37 s", "4 min", "1 h 5 min".
 * @param {number} totalSeconds
 * @returns {string}
 */
export function formatEta(totalSeconds) {
  const seconds = Math.max(1, Math.round(totalSeconds));
  if (seconds < 60) return withUnit(seconds, 'second');
  const minutes = Math.ceil(seconds / 60);
  if (minutes < 60) return withUnit(minutes, 'minute');
  const hours = withUnit(Math.floor(minutes / 60), 'hour');
  return minutes % 60 ? `${hours} ${withUnit(minutes % 60, 'minute')}` : hours;
}

/**
 * Progress as a whole percentage, rounded down so 100% only appears when it is true.
 * @param {number} fraction from 0 to 1
 * @returns {string} "42%"
 */
export function formatPercent(fraction) {
  // The epsilon absorbs binary rounding: 0.29 * 100 is 28.999…
  const percent = Math.floor(fraction * 100 + 1e-9);
  return (percent / 100).toLocaleString(LOCALE, { style: 'percent' });
}

/**
 * Shows the home folder as "~": "/var/home/ada/Scaricati/Nagare" → "~/Scaricati/Nagare".
 * @param {string} path
 * @returns {string}
 */
export function shortPath(path) {
  return path.replace(/^\/(?:var\/)?home\/[^/]+(?=\/|$)/, '~');
}

const CLOCK = /^(\d+)(?::(\d{1,2}))?(?::(\d{1,2}))?(?:[.,](\d+))?$/;

/**
 * Reads a point in a video as the user writes it: "83", "83,5", "1:23", "1:23.4", "1:02:03".
 * After the first part, minutes and seconds stay below 60; decimals only at the end.
 * @param {string} text
 * @returns {number | null} seconds, rounded to the millisecond; null when it is not a time
 */
export function parseClock(text) {
  const match = CLOCK.exec(String(text).trim());
  if (!match) return null;
  const [, first, second, third, decimals] = match;
  const parts = [first, second, third].filter((part) => part !== undefined).map(Number);
  if (parts.slice(1).some((part) => part >= 60)) return null;
  const whole = parts.reduce((total, part) => total * 60 + part, 0);
  const seconds = whole + (decimals ? Number(`0.${decimals}`) : 0);
  return Math.round(seconds * 1000) / 1000;
}

/**
 * Writes a point in a video the way parseClock reads it, with the Italian decimal comma and
 * only the decimals it has: "0:00", "1:23,4", "1:02:03,25".
 * @param {number} totalSeconds
 * @returns {string}
 */
export function formatClock(totalSeconds) {
  // Whole milliseconds first, so 59.9996 becomes 1:00 instead of 0:60.
  const ms = Math.max(0, Math.round(totalSeconds * 1000));
  const seconds = Math.floor(ms / 1000);
  const fraction = String(ms % 1000).padStart(3, '0').replace(/0+$/, '');
  const clock = formatDuration(seconds);
  return fraction ? `${clock},${fraction}` : clock;
}
