/** The MACD tab: setups on nine timeframes, the trades taken from them, and reminders before a candle closes. */
import {$, clockTime, escapeHtml, request, say, setHtml, setSwitch} from './util.js';

const TF_MINUTES = {'1m': 1, '3m': 3, '5m': 5, '15m': 15, '30m': 30, '45m': 45, '1h': 60, '2h': 120, '3h': 180, '4h': 240, '6h': 360, '12h': 720};
const TFS = Object.keys(TF_MINUTES);
const NEAR_ZERO = ['auto', 2, 2.2, 2.4, 2.6];

let data = null, loading = 0;
let editTf = '30m', draft = [], changed = false;                 // the reminder times being edited

export async function loadMacd() {
  const number = ++loading, next = await request('/api/macd/state');
  if (number !== loading) return data;                           // a newer one is on its way
  data = next;
  if (!$('macdPanel').hidden) render();
  return data;
}

async function send(payload) {
  try { return await request('/api/macd/action', payload); }
  catch (error) { say(error.message, 'error'); return null; }
  finally { await loadMacd().catch(() => {}); }
}

/* ---------- Cards ---------- */

const side = long => long ? '<span class="side long">LONG</span>' : '<span class="side short">SHORT</span>';
const head = (item, right) => `<div class="row"><div><span class="tf">${item.tf}</span> ${side(item.bull)}${
  item.is_test ? ' <span class="why">practice</span>' : ''}</div>${right}</div>`;
const button = (name, action, id, style = '') =>
  `<button type="button" class="${style}" data-do="macd" data-action="${action}" data-id="${id}">${name}</button>`;
const chartButton = tf => `<button type="button" data-do="openChart" data-tf="${tf}">Chart</button>`;

function setupCard(setup) {
  const check = (ok, name) => `<span class="${ok ? 'good' : 'bad'}">${ok ? '✓' : '✕'} ${name}</span>`;
  return `<div class="card">${head(setup, `<div class="tf">${setup.price.toFixed(2)}</div>`)}
    <div class="checks">${check(setup.curl_bars > 0, 'Curl')}${check(setup.color_ok, 'Candle')}<span class="why">${clockTime(setup.at)}</span></div>
    <div class="buttons">${button('Valid', 'accept', setup.id, 'solid')}${button('Skip', 'skip', setup.id)}${chartButton(setup.tf)}</div></div>`;
}

function watchCard(watch) {
  const died = watch.status === 'died';
  const note = died ? `<span class="bad">${escapeHtml(watch.death_reason)}</span>` : '<span class="why">Waiting for the entry</span>';
  return `<div class="card">${head(watch, note)}<div class="buttons">${
    died ? button('Keep watching', 'keep', watch.id, 'solid') : button('Took it', 'took', watch.id, 'solid')}${button('Stop', 'stop', watch.id)}</div></div>`;
}

/** From -1R to the target. The fill grows from 0: red to the left when losing, green to the right when winning. */
function progressBar(trade, now) {
  const end = Math.max(trade.rr, 1), at = r => Math.max(0, Math.min(100, (r + 1) / (end + 1) * 100));
  const every = end > 6 ? 2 : 1, marks = [-1, 0];
  for (let r = every; r < end; r += every) marks.push(r);
  const ticks = marks.map(r => `<i class="tick${r ? '' : ' zero'}" style="left:${at(r)}%"></i>`).join('');
  const labels = [...marks, end].map(r => `<span style="left:${at(r)}%">${r ? `${+r.toFixed(2)}R` : 0}</span>`).join('');
  const fill = now == null ? '' : `<i class="fill ${now < 0 ? 'loss' : ''}" style="left:${Math.min(at(0), at(now))}%;width:${Math.abs(at(now) - at(0))}%"></i>`;
  const even = trade.be == null ? '' : `<i class="tick even" style="left:${at(trade.be_rr)}%"></i>`;
  const marker = now == null ? '' : `<i class="marker" style="left:${at(now)}%"></i>`;
  return `<div class="progress"><div class="track">${fill}${ticks}${even}${marker}</div><div class="labels">${labels}</div></div>`;
}

const field = (trade, name, step = .01) =>
  `<input type="number" step="${step}" value="${trade[name]}" inputmode="decimal" aria-label="${name}" data-trade="${trade.id}" data-field="${name}">`;
const choices = (trade, name, values, unit) => values.map(value => `<button type="button" class="chip ${Math.abs(value - trade[name]) < 1e-6 ? 'on' : ''}"
  data-do="setTrade" data-id="${trade.id}" data-field="${name}" data-value="${value}">${value ? value + unit : 'Off'}</button>`).join('');

function tradeCard(trade, price) {
  const result = {tp: 'Take profit reached', sl: 'Stop loss reached', closed: 'Closed'}[trade.status];
  if (result) {
    return `<div class="card">${head(trade, `<b class="${trade.status === 'sl' ? 'bad' : 'good'}">${result}</b>`)}
      <div class="buttons">${button('Restore', 'trade_restore', trade.id, 'solid')}${button('Remove', 'trade_drop', trade.id)}</div></div>`;
  }
  const watched = trade.status === 'open' && trade.sl_points > 0;
  const now = watched && price ? (trade.bull ? 1 : -1) * (price - trade.entry) / trade.sl_points : null;
  const top = head(trade, watched ? `<span class="tf ${now < 0 ? 'bad' : 'good'}">${now == null ? '—' : `${now < 0 ? '' : '+'}${now.toFixed(2)}R`}</span>`
    : '<span class="why">Not watched yet</span>');
  if (watched && trade.collapsed) {
    return `<div class="card">${top}${progressBar(trade, now)}
      <div class="facts"><span>Entry <b>${trade.entry}</b></span><span>Stop <b>${trade.sl}</b></span>
        <span>Target <b>${trade.tp}</b></span><span>Break-even <b>${trade.be ?? 'off'}</b></span></div>
      <div class="buttons">${button('Edit', 'trade_collapse', trade.id)}${button('Close trade', 'trade_close', trade.id)}</div></div>`;
  }
  return `<div class="card">${top}${watched ? progressBar(trade, now) : '<p class="why">Type how many points away your stop is. Nothing is watched until you do.</p>'}
    <div class="fields"><span>Entry</span>${field(trade, 'entry')}<span>Stop, points away</span>${field(trade, 'sl_points', .1)}
      <span>Stop price</span>${field(trade, 'sl')}<span>Target price</span>${field(trade, 'tp')}</div>
    ${watched ? `<h3>Reward for 1R of risk</h3><div class="chips">${choices(trade, 'rr', [2, 2.5, 3], 'R')}</div>
    <h3>Break-even alert on the way to the target</h3><div class="chips">${choices(trade, 'be_pct', [0, 50, 60, 75], '%')}</div>` : ''}
    <div class="buttons">${watched ? button('Save', 'trade_collapse', trade.id, 'solid') : ''}${button('Close trade', 'trade_close', trade.id)}</div></div>`;
}

function boardRow(row) {
  const distance = row.price - row.ema52, near = Math.abs(distance) <= (row.atr_pts || Infinity) * .15;
  const [text, tone] = row.tracking === false ? ['Not enough candles', 'bad'] : row.blocked.length ? [row.blocked.join(', '), 'why']
    : row.touching ? ['At the average', 'gold'] : ['Clear', 'good'];
  return `<button type="button" class="tfrow" data-do="openChart" data-tf="${row.tf}"><b>${row.tf}</b>
    <span class="${row.bull ? 'good' : 'bad'}">${row.bull ? 'Long' : 'Short'}</span>
    <span class="${near ? 'gold' : ''}">${distance > 0 ? '+' : ''}${distance.toFixed(2)}</span><span class="${tone}">${escapeHtml(text)}</span></button>`;
}

/* ---------- The tab ---------- */

/** No cards = no heading either. */
function fill(id, cards) {
  setHtml(id, cards.join(''));
  $(id).parentElement.hidden = !cards.length;
}

export function render() {
  if (!data) return;
  const {meta} = data, setups = data.alerts.filter(a => a.status === 'pending');
  const watches = data.watches.filter(w => ['watching', 'died'].includes(w.status));
  setSwitch('macdon', !meta.macd_muted);
  setSwitch('entryon', !meta.watcher_muted);
  fill('setups', setups.map(setupCard));
  fill('watches', watches.map(watchCard));
  fill('board', data.board.map(boardRow));
  if (!$('trades').contains(document.activeElement) || document.activeElement.tagName !== 'INPUT') {
    fill('trades', data.trades.map(trade => tradeCard(trade, meta.live_price)));
  }
  $('nosetup').hidden = setups.length + watches.length + data.trades.length > 0;
  renderCountdowns();
  renderTimes();
  const level = meta.nz15, row = data.board.find(b => b.tf === '15m');
  setHtml('nearzero', NEAR_ZERO.map(value => `<button type="button" class="chip ${(value === 'auto' ? null : value) === level ? 'on' : ''}"
    data-do="nearZero" data-value="${value}">${value === 'auto' ? 'Auto' : value}</button>`).join(''));
  $('nearzeronow').textContent = level ?? row?.nz_level ?? '—';
}

/** What is left of each candle, by the server's clock: in the demo it is not today. */
function renderCountdowns() {
  const left = tf => {
    const seconds = Math.max(0, Math.round(Date.parse(data.meta.closes[tf]) / 1000 - data.meta.now)), minutes = Math.floor(seconds / 60);
    return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m` : minutes ? `${minutes}m` : `${seconds}s`;
  };
  setHtml('reminders', TFS.map(tf => {
    const on = data.reminders.includes(tf);
    return `<button type="button" class="chip ${on ? 'on' : ''}" aria-pressed="${on}" data-do="remind" data-tf="${tf}">${tf}${on ? ` · ${left(tf)}` : ''}</button>`;
  }).join(''));
}

/* ---------- Reminder times ---------- */

const spoken = seconds => seconds % 60 ? `${seconds} s` : `${seconds / 60} min`;

function renderTimes() {
  if (!changed) draft = [...data.meta.remind_at[editTf]];
  setHtml('timetfs', TFS.map(tf => `<button type="button" class="chip ${tf === editTf ? 'on' : ''}" data-do="editTimes" data-tf="${tf}">${tf}</button>`).join(''));
  setHtml('times', draft.map(seconds => `<button type="button" class="chip on" aria-label="Remove ${spoken(seconds)}"
    data-do="removeTime" data-seconds="${seconds}">${spoken(seconds)} ✕</button>`).join('') || '<span class="why">No reminder yet</span>');
  $('savetimes').disabled = !changed || !draft.length;
}

function editDraft(times) {
  draft = times.sort((a, b) => b - a);
  changed = true;
  renderTimes();
}

async function saveTimes(seconds) {
  const saved = await send({action: 'remind_times', tf: editTf, seconds});
  if (!saved) return;
  changed = false;
  renderTimes();
  say(`${editTf} reminders saved.`, 'ok');
}

export const macdActions = {
  macd({action, id}) { send({action, id: Number(id)}); },
  setTrade({id, field, value}) { send({action: 'trade_set', id: Number(id), [field]: Number(value)}); },
  macdSignals() { send({action: 'macd_alerts', muted: !data.meta.macd_muted}); },
  entryAlerts() { send({action: 'watcher', muted: !data.meta.watcher_muted}); },
  remind({tf}) { send({action: 'remind', tf, on: !data.reminders.includes(tf)}); },
  editTimes({tf}) { editTf = tf; changed = false; renderTimes(); },
  removeTime({seconds}) { editDraft(draft.filter(time => time !== Number(seconds))); },
  addTime() {
    const input = $('newtime'), seconds = Number(input.value), most = TF_MINUTES[editTf] * 60 - 1;
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > most) { say(`Type whole seconds from 1 to ${most}.`, 'error'); return; }
    input.value = '';
    if (!draft.includes(seconds)) editDraft([...draft, seconds]);
  },
  saveTimes() { saveTimes(draft); },
  standardTimes() { saveTimes(null); },
  nearZero({value}) { send({action: 'nz', value: value === 'auto' ? value : Number(value)}); },
  practiceSetup() { send({action: 'test_setup'}); },
  clearPractice() { send({action: 'test_clear'}); },
};

$('trades').addEventListener('change', ({target}) => {
  if (target.dataset.trade && target.value !== '') macdActions.setTrade({id: target.dataset.trade, field: target.dataset.field, value: target.value});
});
$('newtime').addEventListener('keydown', event => { if (event.key === 'Enter') macdActions.addTime(); });
