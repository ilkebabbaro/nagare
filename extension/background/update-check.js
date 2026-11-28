/**
 * Compares the host's hello with the extension that is running (docs/PROTOCOL.md, "HostStatus"):
 * the installer replaces host and extension files together, so a newer host means that the
 * browser still runs the old extension.
 */
import { ERROR } from '../shared/protocol.js';

/** What host.status makes of a hello. */
export const VERDICT = Object.freeze({
  /** Same protocol, same or older version: nothing to do. */
  CURRENT: 'current',
  /** Same protocol, newer host version: everything works, a newer extension is waiting. */
  UPDATE: 'update',
  /** Older protocol: the host has to be updated. */
  HOST_OUTDATED: ERROR.HOST_OUTDATED,
  /** Newer protocol: the extension has to be reloaded before it can talk to the host. */
  EXTENSION_OUTDATED: ERROR.EXTENSION_OUTDATED,
});

/**
 * Compares two dotted versions number by number, so "1.10.0" is newer than "1.9.0" and a
 * missing component counts as 0 ("1.2" equals "1.2.0").
 * @param {string} a
 * @param {string} b
 * @returns {number | null} negative, 0 or positive like a sort comparator; null when either is
 *   not a dotted run of numbers
 */
export function compareVersions(a, b) {
  const left = parseVersion(a);
  const right = parseVersion(b);
  if (!left || !right) return null;
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const difference = (left[index] ?? 0) - (right[index] ?? 0);
    if (difference !== 0) return Math.sign(difference);
  }
  return 0;
}

function parseVersion(version) {
  if (typeof version !== 'string' || !/^\d+(\.\d+)*$/.test(version)) return null;
  return version.split('.').map(Number);
}

/**
 * Decides what a hello means for the running extension.
 * @param {{ protocol: unknown, version: unknown }} hello
 * @param {{ protocol: number, version: string }} running PROTOCOL_VERSION and manifest version
 * @returns {string} one of VERDICT
 */
export function helloVerdict(hello, running) {
  const { protocol } = hello ?? {};
  if (Number.isInteger(protocol) && protocol > running.protocol) return VERDICT.EXTENSION_OUTDATED;
  // Anything else that is not the same protocol, a malformed one included, cannot be used.
  if (protocol !== running.protocol) return VERDICT.HOST_OUTDATED;
  return compareVersions(hello.version, running.version) > 0 ? VERDICT.UPDATE : VERDICT.CURRENT;
}
