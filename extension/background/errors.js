/**
 * Errors with a protocol code (docs/PROTOCOL.md, "Codici di errore"), as the pages receive them.
 */
import { ERROR } from '../shared/protocol.js';

/** Messages for the errors that the service worker raises itself. */
const MESSAGES = Object.freeze({
  [ERROR.HOST_MISSING]: "L'host nativo di Nagare non è installato.",
  [ERROR.HOST_FORBIDDEN]: "L'host nativo non autorizza questa estensione.",
  [ERROR.HOST_DISCONNECTED]: "Il collegamento con l'host nativo si è interrotto.",
  [ERROR.TIMEOUT]: "L'host nativo non ha risposto in tempo.",
  [ERROR.BAD_REQUEST]: 'Richiesta non valida.',
  [ERROR.INTERNAL]: "Errore imprevisto nell'estensione.",
});

/** An error the pages may show: a code from ERROR and a short Italian sentence. */
export class ProtocolError extends Error {
  /**
   * @param {string} code
   * @param {string} [message] defaults to the service worker's own message for the code
   */
  constructor(code, message = MESSAGES[code] ?? MESSAGES[ERROR.INTERNAL]) {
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
  return { code: ERROR.INTERNAL, message: MESSAGES[ERROR.INTERNAL] };
}
