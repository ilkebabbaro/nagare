/**
 * Lends the browser's Instagram session to the host: only for Instagram URLs and only after the
 * user granted the optional permissions (docs/PROTOCOL.md, "Cookie").
 */
import { INSTAGRAM_PERMISSIONS, SITE, detectSite } from '../shared/protocol.js';

const MAX_COOKIES = 200;
const MAX_NAME_LENGTH = 256;
const MAX_VALUE_LENGTH = 4096;
const INSTAGRAM_DOMAIN = /^\.?(?:[a-z0-9-]+\.)*instagram\.com$/;
// The host writes cookies to a tab-separated file, so control characters are never valid.
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f]/;

/**
 * Prepares a media.probe or media.download payload for the host. Cookies never come from a
 * page: any are dropped, and the Instagram ones are added when the URL and the permission allow.
 * @param {object} payload
 * @returns {Promise<object>}
 */
export async function withInstagramCookies(payload) {
  const forwarded = { ...payload };
  delete forwarded.cookies;
  if (detectSite(forwarded.url) !== SITE.INSTAGRAM) return forwarded;
  if (!(await chrome.permissions.contains(INSTAGRAM_PERMISSIONS))) return forwarded;
  const cookies = (await readInstagramCookies())
    .map(toProtocolCookie)
    .filter(isAcceptable)
    .slice(0, MAX_COOKIES);
  return cookies.length > 0 ? { ...forwarded, cookies } : forwarded;
}

/**
 * The cookies Instagram keeps for itself: unpartitioned, as a site's own cookies are.
 * Firefox with first-party isolation refuses the query until it names the first party.
 */
async function readInstagramCookies() {
  const details = { domain: 'instagram.com' };
  try {
    return await chrome.cookies.getAll(details);
  } catch (error) {
    if (!String(error?.message).includes('firstPartyDomain')) throw error;
    return chrome.cookies.getAll({ ...details, firstPartyDomain: 'instagram.com' });
  }
}

/** A chrome.cookies.Cookie in the shape of the protocol. */
function toProtocolCookie(cookie) {
  return {
    name: cookie.name,
    value: cookie.value,
    domain: cookie.domain,
    path: cookie.path,
    secure: cookie.secure,
    httpOnly: cookie.httpOnly,
    expires: cookie.session ? null : Math.floor(cookie.expirationDate),
  };
}

/** The host's own checks: one odd cookie must not get the whole request refused. */
function isAcceptable({ name, value, domain, path }) {
  return name.length > 0
    && name.length <= MAX_NAME_LENGTH
    && value.length <= MAX_VALUE_LENGTH
    && path.startsWith('/')
    && !CONTROL_CHARACTERS.test(name + value + path)
    && INSTAGRAM_DOMAIN.test(domain);
}
