/** Small helpers that every other file uses. */

export const $ = id => document.getElementById(id);

/** True in the small pop-out window (/?float=1): only the chart and a few buttons. */
export const FLOAT = new URLSearchParams(location.search).has('float');

/** False on a phone that shows the page of a computer in the same Wi-Fi. */
export const HERE = ['127.0.0.1', 'localhost'].includes(location.hostname);

export function readLocal(key, fallback) {
  try { return localStorage.getItem('goldRadar:' + key) ?? fallback; } catch { return fallback; }
}

export function writeLocal(key, value) {
  try { localStorage.setItem('goldRadar:' + key, value); } catch { /* private window: the choice lasts until it closes */ }
}

/** GET without a payload, POST with one. Rejects with a message that can be shown as it is. */
export async function request(url, payload, seconds = 20) {
  const post = {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)};
  let response;
  try {
    response = await fetch(url, {cache: 'no-store', signal: AbortSignal.timeout(seconds * 1000), ...(payload && post)});
  } catch (error) {
    throw new Error(error.name === 'TimeoutError' ? 'That took too long. Please try again.' : 'Gold Radar is not running.');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok || data.ok === false || data.error) throw new Error(data.error || 'That did not work. Please try again.');
  return data;
}

export const act = payload => request('/api/act', payload);

export const escapeHtml = text => String(text ?? '').replace(/[&<>"']/g, ch => `&#${ch.charCodeAt(0)};`);

/** Same content = leave it alone, so a button never changes under a finger. */
export function setHtml(id, html) {
  const element = $(id);
  if (element.shown === html) return;
  element.shown = html;
  element.innerHTML = html;
}

export function setSwitch(id, on) {
  $(id).setAttribute('aria-checked', Boolean(on));
}

/** Times are shown in the visitor's own time zone. A formatter is made once: making one is slow. */
function formatter(options) {
  const format = new Intl.DateTimeFormat('en-GB', options);
  return at => { const date = new Date(at); return isNaN(date) ? '' : format.format(date); };
}
export const clockTime = formatter({hour: '2-digit', minute: '2-digit'});
export const dayAndTime = formatter({day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'});

let messageTimer = null;
/** One line under the chart. It goes away by itself. */
export function say(text, tone = '') {
  const line = $($('setPanel').hidden ? 'message' : 'setmessage');
  line.textContent = text;
  line.className = `message ${tone}`;
  clearTimeout(messageTimer);
  messageTimer = setTimeout(() => { line.textContent = ''; }, FLOAT ? 5000 : 8000);
}

/** Runs an action and says what went wrong, if anything did. */
export async function attempt(work) {
  try { return await work(); } catch (error) { say(error.message, 'error'); return undefined; }
}
