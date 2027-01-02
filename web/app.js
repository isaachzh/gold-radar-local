/** Starts the page: keeps it in step with the local server, shows alerts, and runs the switches and settings. */
import {applyColors, colorActions, renderColors} from './colors.js';
import {EDGE, farFromNow, goToNow, loadCandles, queueDraw, setTimeframe, showTimeframe, view} from './chart.js';
import {drawingActions, keepUnsaved, renderPicked, setTool, startDrawing} from './drawing.js';
import {loadMacd, macdActions, render as renderMacd} from './macd.js';
import {$, act, attempt, clockTime, escapeHtml, FLOAT, HERE, readLocal, request, say, setHtml, setSwitch, writeLocal} from './util.js';

const PANELS = {snr: 'snrPanel', macd: 'macdPanel', set: 'setPanel'};
let tab = 'snr', offline = false;
let receivedAt = 0;             // when the last state came: the age on the chart keeps counting between two of them
const feed = () => view.state?.feed_setup || {mode: 'disconnected'};

/* ---------- Keeping up with the server ---------- */

let refreshing = null, again = false;
/** One at a time. Asked for meanwhile = once more afterwards, so what is shown is never older than the last question. */
function refresh() {
  if (refreshing) { again = true; return refreshing; }
  refreshing = (async () => {
    do {
      again = false;
      try {
        const [state, macd] = await Promise.all([request('/api/state'), loadMacd()]);
        offline = false;
        show(state, macd);
      } catch { offline = true; }
      showFeed();
    } while (again);
    refreshing = null;
  })();
  return refreshing;
}

function show(state, macd) {
  const first = !view.state || view.state.session !== state.session;
  keepUnsaved(state);
  view.state = state;
  receivedAt = Date.now();
  if (first) { stopDemo(); setTool('move'); }
  announce(state, macd, first);
  const price = state.meta.snr_chart_price?.toFixed(2) ?? '—';
  $('price').textContent = price;
  $('floatprice').textContent = price;
  document.title = price === '—' ? 'Gold Radar' : `${price} · Gold Radar`;
  setSwitch('auto', state.snr_auto_on);
  setSwitch('levels', state.snr_levels_on);
  setSwitch('levelalerts', state.snr_level_alerts_on);
  $('levelalerts').disabled = !state.snr_levels_on;
  setSwitch('kindzone', state.snr_auto_kinds.includes('zone'));
  setSwitch('kindline', state.snr_auto_kinds.includes('line'));
  setSwitch('kindbreakout', state.snr_auto_kinds.includes('breakout'));
  $('floatauto').textContent = state.snr_auto_on ? `Auto ${state.snr_auto_tf}` : 'Auto off';
  $('floatauto').classList.toggle('on', state.snr_auto_on);
  setHtml('autotfs', ['1m', '3m', '5m'].map(tf =>
    `<button type="button" class="${tf === state.snr_auto_tf ? 'on' : ''}" data-do="reminderTimeframe" data-tf="${tf}">${tf}</button>`).join(''));
  showDemo(state);
  showSource();
  renderPicked();
  if (state.feed_setup.mode === 'disconnected' && first) openConnect(); else if (first) closeConnect();
  loadCandles();
  queueDraw();
}

/** The server says so the moment something changes. The timer is only for when that line breaks. */
function listen() {
  new EventSource('/api/live').onmessage = refresh;
  setInterval(refresh, 10000);
  setInterval(showFeed, 1000);
}

function showFeed() {
  const {mode, status, stream, quoteMaxAgeSeconds, message} = feed(), age = view.state?.meta.snr_chart_age;
  const seconds = age == null ? null : age + Math.floor((Date.now() - receivedAt) / 1000);
  const fresh = status === 'connected' && seconds != null && seconds <= quoteMaxAgeSeconds;
  const ago = seconds == null ? '' : seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)} min`;
  const [text, tone] = offline ? ['Stopped', 'bad'] : mode === 'replay' ? ['Demo', 'warn'] : mode !== 'live' ? ['Not connected', '']
    : fresh ? [stream === 'streaming' ? `Live · ${ago}` : `Every 2 min · ${ago}`, 'ok']
      : status === 'unavailable' ? ['No price', 'bad'] : ['Waiting for a price', 'warn'];
  $('feed').textContent = text;
  $('feed').className = `pill ${tone}`;
  $('floatage').textContent = text;
  $('floatfeed').className = `float-price ${tone}`;
  $('dot').className = `dot ${tone}`;
  const trouble = offline ? 'Gold Radar has stopped. Start it again on this computer.' : mode === 'live' && status === 'unavailable' ? message : '';
  $('trouble').hidden = !trouble;
  $('trouble').textContent = trouble;
  document.body.classList.toggle('stale', Boolean(trouble));
}

/* ---------- Alerts ---------- */

const told = {snr: 0, macd: 0};
const NAMES = {target: 'Take profit reached', stop: 'Stop loss reached'};
const alertName = event => event.kind === 'reminder' ? `New ${event.tf} candle` : event.kind === 'rr' ? NAMES[event.level]
  : event.kind === 'breakout' ? 'Breakout pullback' : `${event.line ? 'Line' : 'Zone'} reached`;

/** Everything since the last look: a bar on the chart, a sound and a notification. */
function announce(state, macd, first) {
  const history = state.alert_history, notices = macd.notifications;
  const fresh = [
    ...history.filter(event => event.seq > told.snr).map(event => [alertName(event), event.price.toFixed(2), event.kind]),
    ...notices.filter(notice => notice.seq > told.macd).map(notice => [notice.title, notice.detail, 'macd']),
  ];
  told.snr = history.at(-1)?.seq || 0;
  told.macd = notices.at(-1)?.seq || 0;
  const hits = history.filter(event => event.kind !== 'reminder'), open = state.snr_hit_seq - state.snr_acked_seq, last = hits.at(-1);
  document.body.classList.toggle('hit', open > 0);
  $('alertbar').hidden = open <= 0 || !last;
  if (last) $('alerttext').textContent = `${alertName(last)} · ${last.price.toFixed(2)}${open > 1 ? ` · ${open} alerts` : ''}`;
  const rows = [...hits.map(event => ({at: event.at, name: alertName(event), detail: event.price.toFixed(2)})),
    ...notices.map(notice => ({at: notice.at, name: notice.title, detail: ''}))].sort((a, b) => Date.parse(b.at) - Date.parse(a.at)).slice(0, 8);
  setHtml('alerts', rows.map(row => `<div class="alert"><time>${clockTime(row.at)}</time><b>${escapeHtml(row.name)}</b><span>${row.detail}</span></div>`).join(''));
  $('alertlist').hidden = !rows.length;
  if (first || !fresh.length) return;                            // what happened before this page opened is not news
  const [title, detail, kind] = fresh.at(-1);
  if (kind === 'macd' || kind === 'reminder') say(`${title} · ${detail}`);
  if (fresh.some(([, , what]) => what !== 'reminder')) stopDemo();
  if (soundOn()) beep(fresh.some(([, , what]) => what !== 'reminder') ? 'alert' : 'reminder');
  if (notifyOn() && !FLOAT) new Notification(title, {body: detail, icon: '/icon.png', tag: 'gold-radar'}).onclick = () => window.focus();
}

const soundOn = () => readLocal('sound', 'on') === 'on';
const notifyOn = () => readLocal('notify', 'off') === 'on' && window.Notification?.permission === 'granted';
let audio = null;
// A browser allows sound only after the first tap on the page.
document.addEventListener('pointerdown', () => { audio ||= new AudioContext(); if (audio.state === 'suspended') audio.resume(); });

/** Every sound is a few notes: pitch, start and length in seconds. */
const SOUNDS = {
  Chime: [[740, 0, .16], [988, .12, .35]],
  Bell: [[1047, 0, 1.2], [2094, 0, .7], [3140, 0, .3]],
  Beeps: [[880, 0, .1], [880, .17, .1], [880, .34, .1]],
  Alarm: [[988, 0, .2], [740, .2, .2], [988, .4, .2], [740, .6, .2], [988, .8, .2], [740, 1, .2]],
};
const soundFor = use => { const name = readLocal(`${use}Sound`); return SOUNDS[name] ? name : 'Chime'; };

function beep(use) {
  if (audio?.state !== 'running') return;
  for (const [pitch, start, length] of SOUNDS[soundFor(use)]) {
    const tone = audio.createOscillator(), volume = audio.createGain(), at = audio.currentTime + start;
    tone.frequency.value = pitch;
    volume.gain.setValueAtTime(.1, at);
    volume.gain.exponentialRampToValueAtTime(.001, at + length);
    tone.connect(volume).connect(audio.destination);
    tone.start(at);
    tone.stop(at + length);
  }
}

async function toggleNotify() {
  if (notifyOn()) writeLocal('notify', 'off');
  else if (await window.Notification?.requestPermission() === 'granted') writeLocal('notify', 'on');
  else say('Your browser blocks notifications for this page.', 'error');
  showChoices();
}
function showChoices() {
  setSwitch('sound', soundOn());
  setSwitch('notify', notifyOn());
  for (const use of ['alert', 'reminder']) {
    setHtml(`${use}sounds`, Object.keys(SOUNDS).map(name =>
      `<button type="button" data-do="chooseSound" data-use="${use}" data-name="${name}" class="${name === soundFor(use) ? 'on' : ''}" aria-pressed="${name === soundFor(use)}">${name}</button>`).join(''));
  }
}

/* ---------- Demo ---------- */

let playing = null;
function showDemo({mode, replay}) {
  const on = mode === 'replay', over = on && !replay.remaining;
  $('demo').hidden = !on;
  $('floatnext').hidden = !on;
  $('demoleft').textContent = over ? 'The end. Reset to start again.' : `Fictional · ${replay.remaining} left`;
  for (const id of ['demoplay', 'demonext', 'floatnext']) $(id).disabled = over;
  if (over) stopDemo();
}
const nextPrice = () => attempt(async () => {
  await act({action: 'replay_step'});
  await refresh();
  await loadCandles();
  if (farFromNow(EDGE) && view.tool === 'move') goToNow();           // the demo moves fast: keep its price in sight
});
/** One demo minute after the other. It stops at every alert, so there is time to look. */
async function playDemo() {
  const run = playing = {};
  $('demoplay').textContent = 'Pause';
  while (playing === run) {
    await nextPrice();
    await new Promise(done => setTimeout(done, 450));
  }
}
function stopDemo() {
  playing = null;
  $('demoplay').textContent = 'Play';
}

/* ---------- Where the prices come from ---------- */

function showSource() {
  const {mode, message} = feed(), live = mode === 'live';
  $('source').firstChild.textContent = live ? 'Twelve Data' : mode === 'replay' ? 'Demo' : 'Not connected';
  $('sourcenote').textContent = message || '';
  $('sourcebutton').textContent = live ? 'Disconnect' : 'Connect';
  $('sourcebutton').dataset.do = live ? 'disconnect' : 'openConnect';
  $('connectbutton').hidden = live || !$('connect').hidden;
}
function openConnect() {
  showTab('snr');
  $('connect').hidden = false;
  $('connecterror').hidden = true;
  $('demobutton').hidden = feed().mode === 'replay';
  $('connectclose').hidden = feed().mode === 'disconnected';
  showSource();
}
function closeConnect() {
  $('connect').hidden = true;
  showSource();
}
async function setFeed(payload) {
  $('connectsend').disabled = true;
  $('connectsend').textContent = 'Connecting…';
  try {
    await request('/api/feed', payload, 120);
    await refresh();
  } catch (error) {
    $('connecterror').hidden = false;
    $('connecterror').textContent = error.message;
  }
  $('connectsend').disabled = false;
  $('connectsend').textContent = 'Connect';
}
$('connect').addEventListener('submit', event => {
  event.preventDefault();
  const key = $('apikey').value.trim();
  $('apikey').value = '';                                        // never longer on the page than needed
  if (!HERE) {                                                   // a key does not belong on an open Wi-Fi line
    $('connecterror').hidden = false;
    $('connecterror').textContent = 'Enter the key on the computer that runs Gold Radar.';
    return;
  }
  setFeed({mode: 'live', api_key: key});
});

/* ---------- Levels from TradingView ---------- */

function showTv({chart_url: link}) {
  $('tvlink').value = link || '';
  $('tvrow').hidden = !link;
  if (link) $('tvopen').href = link; else $('tvopen').removeAttribute('href');
}
$('tvform').addEventListener('submit', event => {
  event.preventDefault();
  attempt(async () => {
    showTv(await request('/api/tv', {action: 'configure', chart_url: $('tvlink').value.trim()}));
    say($('tvlink').value ? 'Chart link saved.' : 'Chart link removed.', 'ok');
  });
});
$('tvfile').addEventListener('change', ({target}) => attempt(async () => {
  const [file] = target.files;
  if (!file) return;
  const text = await file.text();
  target.value = '';
  if (text.length > 32000) throw new Error('Choose a level file smaller than 32 KB.');
  let drawings;
  try { ({drawings} = JSON.parse(text)); } catch { throw new Error('That is not a JSON file.'); }
  const result = await request('/api/tv', {action: 'reload', drawings});
  await refresh();
  say(`${result.imported} new or changed, ${result.unchanged} the same, ${result.removed} removed.`, 'ok');
}));

/* ---------- Tabs and windows ---------- */

function showTab(name) {
  tab = name;
  $('wheel').hidden = true;
  for (const [key, panel] of Object.entries(PANELS)) {
    $(panel).hidden = key !== name;
    $('tab' + key).classList.toggle('on', key === name);
  }
  if (name === 'snr') loadCandles();
  if (name === 'macd') renderMacd();
}

let colorsFrom = null;
/** The colours stand next to the chart, so every change is seen at once. Done goes back to where they were opened. */
function openColors() {
  colorsFrom = tab;
  showTab('snr');
  $('colors').hidden = false;
  renderColors();
  $('chartwrap').scrollIntoView({block: 'start'});
  $('colorsdone').focus({preventScroll: true});
}
function closeColors() {
  $('colors').hidden = true;
  showTab(colorsFrom);
  scrollTo(0, 0);
}

/** A small window with only the chart. It stays on top of other programs where the browser can do that. */
async function popOut() {
  const url = `${location.origin}/?float=1`;
  if (!window.documentPictureInPicture) { open(url, 'gold-radar', 'popup,width=420,height=560'); return; }
  const small = await documentPictureInPicture.requestWindow({width: 420, height: 560});
  const frame = small.document.createElement('iframe');
  frame.src = url;
  frame.title = 'Gold Radar';
  frame.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;border:0';
  small.document.body.append(frame);
}

const toggle = (action, key) => attempt(async () => { await act({action, on: !view.state[key]}); await refresh(); });

const actions = {
  ...drawingActions, ...macdActions, ...colorActions,
  showTab({tab: name}) { showTab(name); },
  timeframe({tf}) { setTimeframe(tf); },
  openChart({tf}) { showTab('snr'); setTimeframe(tf); scrollTo(0, 0); },
  goToNow, openColors, closeColors, openConnect, closeConnect, toggleNotify,
  popOut() { attempt(popOut); },
  fullScreen() { attempt(() => document.fullscreenElement ? document.exitFullscreen() : $('snrPanel').requestFullscreen()); },
  acknowledge() { attempt(async () => { await act({action: 'snr_ack_all'}); await refresh(); }); },
  toggleAuto() { toggle('snr_auto', 'snr_auto_on'); },
  toggleLevels() { toggle('snr_levels', 'snr_levels_on'); },
  toggleLevelAlerts() { toggle('snr_level_alerts', 'snr_level_alerts_on'); },
  toggleKind({kind}) {
    attempt(async () => { await act({action: 'snr_auto_kind', kind, on: !view.state.snr_auto_kinds.includes(kind)}); await refresh(); });
  },
  reminderTimeframe({tf}) { attempt(async () => { await act({action: 'snr_auto_tf', tf}); await refresh(); }); },
  chooseSound({use, name}) { writeLocal(`${use}Sound`, name); showChoices(); beep(use); },
  toggleSound() { writeLocal('sound', soundOn() ? 'off' : 'on'); showChoices(); },
  startDemo() { setFeed({mode: 'replay'}); },
  disconnect() { if (confirm('Disconnect? Your zones, lines and tools go away with this session.')) setFeed({mode: 'disconnected'}); },
  demoPlay() { if (playing) stopDemo(); else playDemo(); },
  demoNext() { stopDemo(); nextPrice(); },
  demoReset() { if (confirm('Start the demo again? Your drawings in it go away.')) attempt(async () => { await act({action: 'replay_reset'}); await refresh(); }); },
  chooseFile() { $('tvfile').click(); },
};
document.addEventListener('click', event => {
  const target = event.target.closest('[data-do]');
  if (target && !target.disabled) actions[target.dataset.do](target.dataset);
});
document.addEventListener('fullscreenchange', () => $('fullscreen').classList.toggle('on', Boolean(document.fullscreenElement)));
addEventListener('resize', queueDraw);

document.body.classList.toggle('float', FLOAT);
applyColors();
showTimeframe();
showChoices();
startDrawing(refresh);
attempt(async () => showTv(await request('/api/tv')));
listen();
