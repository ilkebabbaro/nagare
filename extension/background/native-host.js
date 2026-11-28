/**
 * The one native messaging port to the host (docs/PROTOCOL.md): requests matched to answers by
 * id, per-type timeouts, job events, and a disconnect after a quiet minute. An open native port
 * keeps an MV3 worker alive, so closing it lets both the host and the worker go to sleep.
 */
import { ERROR, HOST_NAME, MSG, TIMEOUTS_MS, isFinished } from '../shared/protocol.js';
import { ProtocolError } from './errors.js';

const IDLE_DISCONNECT_MS = 60_000;

/** Browsers explain a failed connectNative only through these texts. */
const CODES_BY_DISCONNECT_REASON = new Map([
  ['Specified native messaging host not found.', ERROR.HOST_MISSING],
  ['Access to the specified native messaging host is forbidden.', ERROR.HOST_FORBIDDEN],
  // Firefox gives this one text both for a missing manifest and for one that does not allow us.
  [`No such native application ${HOST_NAME}`, ERROR.HOST_MISSING],
]);

/**
 * Maps the error text of a closed native port to a protocol error.
 * @param {string | undefined} reason
 * @returns {ProtocolError}
 */
export function disconnectError(reason) {
  return new ProtocolError(CODES_BY_DISCONNECT_REASON.get(reason) ?? ERROR.HOST_DISCONNECTED);
}

/**
 * How long the host may take to answer a request of the given type.
 * @param {string} type
 * @returns {number} milliseconds
 */
export function timeoutFor(type) {
  if (type === MSG.HOST_HELLO) return TIMEOUTS_MS.HELLO;
  if (type === MSG.MEDIA_PROBE) return TIMEOUTS_MS.PROBE;
  if (type === MSG.TOOLS_UPDATE) return TIMEOUTS_MS.TOOLS_UPDATE;
  if (type === MSG.POUNDSAD_STATUS) return TIMEOUTS_MS.POUNDSAD_STATUS;
  if (type === MSG.POUNDSAD_SEND) return TIMEOUTS_MS.POUNDSAD_SEND;
  return TIMEOUTS_MS.DEFAULT;
}

/** The connection to the native host, opened on the first request. */
export class NativeHost {
  #onJob;
  #onDisconnect;
  #port = null;
  #nextId = 1;
  /** Requests waiting for their answer: id → { resolve, reject, timer }. */
  #pending = new Map();
  /** Jobs that the host is still running or keeping in its queue. */
  #activeJobIds = new Set();
  /** Promise of the host.hello answer, asked once per connection. */
  #hello = null;
  #idleTimer = null;

  /**
   * @param {object} handlers
   * @param {(job: object) => void} handlers.onJob receives every job snapshot sent by the host
   * @param {(error: ProtocolError) => void} handlers.onDisconnect runs when the host goes away
   */
  constructor({ onJob, onDisconnect }) {
    this.#onJob = onJob;
    this.#onDisconnect = onDisconnect;
  }

  /**
   * Sends a request to the host, connecting first when needed.
   * @param {string} type
   * @param {object} [payload]
   * @returns {Promise<any>} the result; rejects with a ProtocolError
   */
  request(type, payload = {}) {
    return new Promise((resolve, reject) => {
      const id = String(this.#nextId++);
      const timer = setTimeout(
        () => this.#settle(id, new ProtocolError(ERROR.TIMEOUT)),
        timeoutFor(type),
      );
      this.#pending.set(id, { resolve, reject, timer });
      try {
        this.#connect().postMessage({ id, type, payload });
      } catch {
        // The port closed under us; its disconnect event fails the other requests.
        this.#settle(id, new ProtocolError(ERROR.HOST_DISCONNECTED));
      }
      this.#updateIdleTimer();
    });
  }

  /**
   * The host's hello, asked once per connection.
   * @returns {Promise<object>} Hello
   */
  hello() {
    this.#hello ??= this.#keepUntilFailed(this.request(MSG.HOST_HELLO));
    return this.#hello;
  }

  /**
   * Replaces the cached hello with a revised copy, for changes the host itself reports only
   * when it starts, such as the yt-dlp version after tools.update.
   * @param {(hello: object) => object} revise
   */
  reviseHello(revise) {
    this.#hello = this.#keepUntilFailed(this.hello().then(revise));
  }

  /** A failed hello is not kept: the next status check asks again. */
  #keepUntilFailed(hello) {
    hello.catch(() => {
      if (this.#hello === hello) this.#hello = null;
    });
    return hello;
  }

  #connect() {
    if (this.#port) return this.#port;
    const port = chrome.runtime.connectNative(HOST_NAME);
    port.onMessage.addListener((message) => this.#receive(message));
    // Chromium puts the reason in runtime.lastError, readable only inside this listener;
    // Firefox puts it in port.error.
    port.onDisconnect.addListener(() => {
      this.#lost(port, chrome.runtime.lastError?.message ?? port.error?.message);
    });
    this.#port = port;
    return port;
  }

  #receive(message) {
    if (message?.event === 'job') {
      this.#trackJob(message.job);
    } else if (message?.ok) {
      this.#settle(message.id, null, message.result);
    } else {
      const { code = ERROR.INTERNAL, message: text } = message?.error ?? {};
      this.#settle(message?.id, new ProtocolError(code, text));
    }
  }

  #trackJob(job) {
    if (typeof job?.id !== 'string') return;
    if (isFinished(job)) this.#activeJobIds.delete(job.id);
    else this.#activeJobIds.add(job.id);
    this.#updateIdleTimer();
    this.#onJob(job);
  }

  /** Answers a pending request once; late answers, e.g. after a timeout, are ignored. */
  #settle(id, error, result) {
    const request = this.#pending.get(id);
    if (!request) return;
    this.#pending.delete(id);
    clearTimeout(request.timer);
    if (error) request.reject(error);
    else request.resolve(result);
    this.#updateIdleTimer();
  }

  /** The host exited or never started: whatever waited on it fails. */
  #lost(port, reason) {
    if (port !== this.#port) return;
    const error = disconnectError(reason);
    this.#forgetConnection();
    for (const id of [...this.#pending.keys()]) this.#settle(id, error);
    this.#onDisconnect(error);
  }

  /**
   * Counts down to a disconnect while nothing is pending or running; any activity resets it.
   * A poundsad.send is pending until PoundSad answers, so a slow copy is never cut; the next
   * file of a job follows within milliseconds, long before the countdown ends.
   */
  #updateIdleTimer() {
    clearTimeout(this.#idleTimer);
    this.#idleTimer = null;
    if (this.#port && this.#pending.size === 0 && this.#activeJobIds.size === 0) {
      this.#idleTimer = setTimeout(() => this.#disconnectIdle(), IDLE_DISCONNECT_MS);
    }
  }

  #disconnectIdle() {
    const port = this.#port;
    this.#forgetConnection();
    port.disconnect();
  }

  #forgetConnection() {
    this.#port = null;
    this.#hello = null;
    this.#activeJobIds.clear();
    clearTimeout(this.#idleTimer);
    this.#idleTimer = null;
  }
}
