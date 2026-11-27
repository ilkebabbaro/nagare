/**
 * Nagare's service worker: the only part of the extension that talks to the native host.
 * Listeners are added synchronously at startup, as MV3 requires to deliver the waking event.
 */
import { ERROR } from '../shared/protocol.js';
import { ProtocolError } from './errors.js';
import { failActiveJobs, saveJob } from './job-store.js';
import { NativeHost } from './native-host.js';
import { createRouter } from './router.js';

// A worker that just started has no native port, so jobs still marked active lost their host.
failActiveJobs(new ProtocolError(ERROR.HOST_DISCONNECTED));

const host = new NativeHost({ onJob: saveJob, onDisconnect: failActiveJobs });

chrome.runtime.onMessage.addListener(createRouter(host));
