/**
 * Which way to a newer extension the pages offer, and the sentences of its notice
 * (docs/PROTOCOL.md, "Aggiornamento dell'estensione"). No DOM here.
 */

import { STR } from './strings.js';

export const OFFER = Object.freeze({
  /** The «Ricarica» button: the browser loads the extension from the installer's folder. */
  RELOAD: 'reload',
  /** A reload already ran for this version and changed nothing: load it from the right folder. */
  MOVED: 'moved',
  /** Not an unpacked extension (e.g. a Firefox .xpi): only a new package updates it. */
  PACKAGE: 'package',
});

/**
 * @param {{ version: string, reloadable: boolean }} update HostStatus.update
 * @param {string | null} reloadedFor the version extension.reload was last used for
 * @returns {string} one of OFFER
 */
export function updateOffer(update, reloadedFor) {
  if (update.reloadable !== true) return OFFER.PACKAGE;
  return reloadedFor === update.version ? OFFER.MOVED : OFFER.RELOAD;
}

const OFFER_TEXT = {
  [OFFER.RELOAD]: STR.update.reloadText,
  [OFFER.MOVED]: STR.update.movedText,
  [OFFER.PACKAGE]: STR.update.packageText,
};

/**
 * The notice for a status that comes with `update`. A connected status only announces the new
 * version; without the connection (EXTENSION_OUTDATED) the notice says why nothing works.
 * @param {{ connected: boolean, update: { version: string, reloadable: boolean } }} status
 * @param {string | null} reloadedFor
 * @returns {{ offer: string, title: string, text: string }}
 */
export function updateNotice(status, reloadedFor) {
  const { version } = status.update;
  const offer = updateOffer(status.update, reloadedFor);
  if (status.connected) return { offer, title: STR.update.title(version), text: OFFER_TEXT[offer] };
  return {
    offer,
    title: STR.update.outdatedTitle,
    text: `${STR.update.outdatedText(version)} ${OFFER_TEXT[offer]}`,
  };
}
