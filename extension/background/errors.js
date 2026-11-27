/**
 * Errors with a protocol code (docs/PROTOCOL.md, "Codici di errore"), as the pages receive them.
 * Their sentences come from STR.errors, the one place that holds the Italian error texts.
 */
import { ERROR } from '../shared/protocol.js';
import { STR } from '../shared/strings.js';

/** An error the pages may show: a code from ERROR and a short Italian sentence. */
export class ProtocolError extends Error {
  /**
   * @param {string} code
   * @param {string} [message] defaults to the sentence STR.errors has for the code
   */
  constructor(code, message = STR.errors[code] ?? STR.errors[ERROR.INTERNAL]) {
    super(message);
    this.name = 'ProtocolError';
    this.code = code;
  }
}

/**
 * Turns anything thrown into the { code, message } shape of an error answer.
 * Unexpected errors become INTERNAL; their details stay in the worker's console.
 * @param {unknown} error
 * @returns {{ code: string, message: string }}
 */
export function toErrorShape(error) {
  if (error instanceof ProtocolError) return { code: error.code, message: error.message };
  console.error(error);
  return { code: ERROR.INTERNAL, message: STR.errors[ERROR.INTERNAL] };
}
