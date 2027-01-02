/** What a finger, a mouse or a key does on the chart: the tap wheel, drawing with a crosshair, and dragging what is there. */
import {chartMovedAt, isLong, iso, itemAt, logicalToTime, pane, pickedItem, priceScale, priceToY, queueDraw, radarNow, ready, seconds,
  setTimeframe, step, timeScale, timeToLogical, toolHandles, toolRect, view, WHEEL_TFS, xToTime, yToPrice, zoneEnded, zoneRect,
  zoneShape, zoneUsed} from './chart.js';
import {$, act, attempt, clockTime, dayAndTime, FLOAT, say} from './util.js';

const HELP = {
  zone: 'Tap one corner, then the opposite one. Put the right edge after the newest candle.',
  rr: 'Tap your entry, then your stop loss. Below the entry = long, above = short.',
  line: 'Tap the price for your line.',
};
const RATIO = 1.5;              // the same as in rr_tool.py
const REACH = 16;               // a finger's room around an edge or a handle
const ECHO = 350;               // ms: the tap that opened something can arrive a second time as a click
const isPlacing = () => view.tool in HELP;
const cents = price => Math.round(price * 100) / 100;

let refresh = async () => {};   // app.js gives its own: a fresh state after every change
let saving = false;
let openedAt = 0, wheelPoint = null;
let tap = null, lastPinch = 0, holdTimer = null, holdPoint = null, offeredPrice = null;

/* ---------- Tools ---------- */

export function setTool(tool = 'move') {
  view.tool = tool;
  if (tool !== 'edit') view.picked = null;
  Object.assign(view, {preview: null, drag: null, first: null, cross: isPlacing() && ready() ? startCross() : null});
  closeOffer();
  closeWheel();
  $('overlay').classList.toggle('drawing', tool !== 'move');
  $('cancel').hidden = !isPlacing();
  document.querySelectorAll('[data-do="pickTool"]').forEach(button => button.classList.toggle('on', button.dataset.tool === tool));
  if (isPlacing()) say(HELP[tool]);
  renderPicked();
  queueDraw();
}

function pick(item) {
  openedAt = performance.now();
  setTool('edit');
  view.picked = item;
  renderPicked();
  queueDraw();
}

function startCross() {
  const {w, h} = pane(), y = priceToY(view.bars.at(-1).close);
  return {x: w / 2, y: y > 0 && y < h ? y : h / 2};
}

function moveCross(x, y) {
  const {w, h} = pane();
  view.cross = {x: Math.min(Math.max(x, 0), w), y: Math.min(Math.max(y, 0), h)};
  const price = yToPrice(view.cross.y), time = xToTime(view.cross.x), {first} = view;
  view.preview = null;
  if (first && price != null && time != null) {
    if (view.tool === 'zone') view.preview = {low: first.price, high: price, from: Math.min(first.time, time), until: Math.max(first.time, time)};
    if (view.tool === 'rr') view.preview = {tool: draft(price)};
  }
  queueDraw();
}

/** The tool from the entry to this stop loss, 20 candles wide. Null while the two are too close. */
function draft(price) {
  const {price: entry, time} = view.first, stop = cents(price);
  if (Math.abs(entry - stop) < .05) return null;
  return {entry, stop, target: entry + RATIO * (entry - stop), from: iso(time), until: iso(time + 20 * step())};
}

/** One drawing per pick: afterwards the chart moves again. */
async function save(payload, text) {
  if (saving) return;
  saving = true;
  await attempt(async () => {
    const result = await act(payload);
    setTool('move');
    await refresh();
    say(typeof text === 'function' ? text(result) : text, 'ok');
  });
  saving = false;
}

async function placePoint() {
  const price = yToPrice(view.cross.y), time = xToTime(view.cross.x), newest = view.bars.at(-1).time;
  if (price == null || time == null || saving) return;
  if (view.tool === 'line') {
    await save({action: 'snr_line_add', price: cents(price)}, `Line at ${price.toFixed(2)}. You get one alert when price reaches it.`);
  } else if (view.tool === 'rr') {
    await placeTool(price, Math.round(Math.min(time, newest) / 60) * 60);      // a trade cannot start in the future
  } else await placeZone(price, time);
}

async function placeTool(price, time) {
  if (!view.first) {
    view.first = {price: cents(price), time};
    moveCross(view.cross.x, view.cross.y);
    say(`Entry ${price.toFixed(2)}. Now tap your stop loss: below = long, above = short.`);
    return;
  }
  const tool = draft(price);
  if (!tool) { say('The stop loss is too close to the entry.', 'error'); return; }
  const {entry, stop, from, until} = tool;
  await save({action: 'snr_rr_add', entry, stop, from, until}, ({done}) => done
    ? 'Price already reached a level of this tool, so it does not alert.' : 'You get one alert at the stop loss or the take profit.');
}

async function placeZone(price, time) {
  if (!view.first) {
    view.first = {price, time};
    moveCross(view.cross.x, view.cross.y);
    say('Now tap the opposite corner.');
    return;
  }
  const {low, high, from, until} = view.preview, [bottom, top] = [low, high].sort((a, b) => a - b);
  if (top - bottom < .05) say('That zone is too thin. Move further up or down.', 'error');
  else if (until - from < step() / 2) say('Move sideways too: a zone needs a start and an end.', 'error');
  else if (until <= radarNow()) say('Put the right edge after the newest candle: a zone alerts until its right edge.', 'error');
  else {
    await save({action: 'snr_add', low: bottom, high: top, active_from: iso(from), active_until: iso(until)},
      `Zone ready until ${dayAndTime(until * 1000)}. You get one alert when price reaches it.`);
  }
}

/* ---------- Tap and hold on the chart ---------- */

/** Our own tap test: one finger, under 350 ms and 8 pixels, while the chart stands still and no pinch has just ended. */
function bindTaps() {
  const chart = $('chart');
  const pinch = event => {
    if (event.isPrimary || event.pointerType === 'mouse') return;
    tap = null;
    stopHold();
    lastPinch = performance.now();
  };
  for (const name of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel']) document.addEventListener(name, pinch, true);

  chart.addEventListener('pointerdown', event => {
    tap = null;
    stopHold();
    if (!event.isPrimary || event.button > 0 || !ready()) return;
    if (offeredPrice != null) { closeOffer(); return; }          // a tap next to the offer = no
    const now = performance.now();
    if (now - chartMovedAt() < 300 || now - lastPinch < 500) return;
    tap = {x: event.clientX, y: event.clientY, at: now, from: timeScale().getVisibleLogicalRange()?.from};
    if (!event.target.classList.contains('edge')) startHold(event);
  });
  chart.addEventListener('pointermove', event => {
    if (tap && Math.hypot(event.clientX - tap.x, event.clientY - tap.y) > 8) tap = null;
    moveHold(event.clientX, event.clientY, event.pointerType === 'mouse');
  });
  // The browser can take over the pointer during a hold, while the touch itself goes on.
  chart.addEventListener('pointercancel', () => { tap = null; if (!view.holding) stopHold(); });
  chart.addEventListener('touchmove', ({touches}) => { if (touches.length === 1) moveHold(touches[0].clientX, touches[0].clientY); }, {passive: true});
  chart.addEventListener('touchend', endHold);
  chart.addEventListener('touchcancel', stopHold);
  chart.addEventListener('contextmenu', event => { if (holdPoint || offeredPrice != null) event.preventDefault(); });
  chart.addEventListener('pointerup', event => {
    const started = tap, now = performance.now();
    tap = null;
    if (view.holding) { endHold(); return; }
    stopHold();
    if (!started || now - started.at > 350 || now - lastPinch < 500) return;
    if (Math.abs(timeScale().getVisibleLogicalRange()?.from - started.from) > .01) return;      // the chart moved
    const at = chartPoint(event.clientX, event.clientY);
    if (!at) return;
    const item = itemAt(at.x, at.y);
    if (item) pick(item); else openWheel(at.x, at.y);
  });
}

function chartPoint(clientX, clientY) {
  const box = $('chart').getBoundingClientRect(), {w, h} = pane(), x = clientX - box.left, y = clientY - box.top;
  return x < 0 || y < 0 || x > w || y > h ? null : {x, y};
}

/** Held still, the crosshair comes out and follows the finger. Letting go offers a line at that price. */
function startHold(event) {
  holdPoint = {x: event.clientX, y: event.clientY, startX: event.clientX, startY: event.clientY};
  holdTimer = setTimeout(() => { view.holding = true; tap = null; queueDraw(); }, 350);
}
function moveHold(x, y, mouse = false) {
  if (!holdPoint) return;
  const moved = Math.abs(x - holdPoint.startX) + Math.abs(y - holdPoint.startY) >= 5;
  if (moved && (!view.holding || mouse)) stopHold(); else Object.assign(holdPoint, {x, y});
}
function stopHold() {
  clearTimeout(holdTimer);
  holdPoint = null;
  view.holding = false;
}
function endHold() {
  const point = view.holding && holdPoint;
  stopHold();
  const at = point && chartPoint(point.x, point.y), price = at && yToPrice(at.y);
  if (price != null && at) offerLine(at.x, at.y, price);
}

function offerLine(x, y, price) {
  const box = $('holdline'), wrap = $('chartwrap');
  offeredPrice = cents(price);
  openedAt = performance.now();
  $('holdprice').textContent = offeredPrice.toFixed(2);
  box.hidden = false;
  const above = y - box.offsetHeight - 44;                       // clear of the finger
  box.style.left = `${Math.max(4, Math.min(x - box.offsetWidth / 2, wrap.clientWidth - box.offsetWidth - 4))}px`;
  box.style.top = `${Math.max(4, Math.min(above >= 4 ? above : y + 36, wrap.clientHeight - box.offsetHeight - 4))}px`;
  view.preview = {line: offeredPrice};
  queueDraw();
}
function closeOffer() {
  if (offeredPrice == null) return;
  offeredPrice = null;
  view.preview = null;
  $('holdline').hidden = true;
  queueDraw();
}

/* ---------- The wheel ---------- */

/** Timeframes round the ring, drawing tools in the middle. A chart too small for it gets a smaller wheel. */
function openWheel(x, y) {
  const {clientWidth: w, clientHeight: h} = $('chartwrap'), radius = 76, ring = $('ring');
  const scale = Math.max(.6, Math.min(1, (Math.min(w, h) / 2 - 4) / (radius + 24))), room = (radius + 24) * scale + 4;
  ring.style.left = `${Math.min(Math.max(x, room), Math.max(room, w - room))}px`;
  ring.style.top = `${Math.min(Math.max(y, room), Math.max(room, h - room))}px`;
  ring.style.transform = scale < 1 ? `scale(${scale})` : '';
  ring.innerHTML = WHEEL_TFS.map((tf, i) => {
    const angle = i / WHEEL_TFS.length * 2 * Math.PI - Math.PI / 2;
    return `<button type="button" class="${tf === view.tf ? 'on' : ''}" data-do="wheelTimeframe" data-tf="${tf}"
      style="left:${radius * Math.cos(angle)}px;top:${radius * Math.sin(angle)}px">${tf}</button>`;
  }).join('') + [['zone', 'Zone', -32], ['rr', 'R/R', 0], ['line', 'Line', 32]].map(([tool, name, top]) =>
    `<button type="button" class="tool" data-do="wheelTool" data-tool="${tool}" style="left:0;top:${top}px">${name}</button>`).join('');
  wheelPoint = {x, y};
  openedAt = performance.now();
  $('wheel').hidden = false;
}
function closeWheel() { $('wheel').hidden = true; }
const isEcho = () => performance.now() - openedAt < ECHO;

/* ---------- The box of the picked drawing ---------- */

const side = long => long ? '<span class="side long">LONG</span>' : '<span class="side short">SHORT</span>';
const button = (name, what, id, extra = '') => `<button type="button" data-do="${what}" data-id="${id}" ${extra}>${name}</button>`;

export function renderPicked() {
  const box = $('picked'), item = pickedItem();
  if (!item && view.picked) { setTool('move'); return; }         // deleted somewhere else
  box.hidden = !item;
  if (!item) { endLift(); return; }
  const {kind} = view.picked;
  let head, buttons = '', low = item.low, high = item.high;
  if (kind === 'rr') {
    const state = item.done ? (item.hit === 'target' ? 'Take profit reached' : 'Stop loss reached') : `Auto-fit ${item.fit ? 'on' : 'off'}`;
    [low, high] = [item.stop, item.target].sort((a, b) => a - b);
    head = `${side(isLong(item))}<span class="why">${state}</span>`;
    buttons = `<div class="buttons">${button(item.locked ? 'Locked 1:1.5' : 'Unlocked', 'lockTool', item.id, `aria-pressed="${item.locked}"`)}
      ${item.done ? '' : button(item.fit ? '✕ Stop auto-fit' : 'Start auto-fit', 'fitTool', item.id)}</div>`;
  } else if (kind === 'line') {
    head = `<span>${side(item.bull)} <b>${item.low.toFixed(2)}</b></span><span class="why">${item.touched_at ? `Reached at ${clockTime(item.touched_at)}` : 'Waiting for price'}</span>`;
  } else {
    const used = zoneUsed(item), over = zoneEnded(item);
    const state = over ? '<span class="side off">Ended</span>' : used ? '<span class="side off">Used</span>'
      : item.rearm ? '<span class="why">Ready when price leaves it</span>' : side(item.bull);
    head = `<span>${state}</span><b>${item.low.toFixed(2)} – ${item.high.toFixed(2)}</b>`;
    if (used && !over) buttons = `<div class="buttons">${button('Rearm', 'rearmZone', item.id, 'class="solid"')}</div>`;
  }
  const html = `<div class="row">${head}</div>${buttons}<div class="buttons">
    ${button('Delete', 'deletePicked', item.id, 'class="danger"')}${button('Done', 'closePicked', item.id)}</div>`;
  if (box.shown !== html) { box.shown = html; box.innerHTML = html; }
  liftAboveBox(low, high);
}

let lift = null;                // was = the view before, now = the one it got
/** In the small window the box lies over the bottom of the chart. What was picked moves up just enough, and back after Done. */
function liftAboveBox(low, high) {
  if (!FLOAT || view.drag || !ready()) return;
  const range = priceScale().getVisibleRange(), end = $('picked').offsetTop - REACH;
  if (!range || !(priceToY(low) > end + 1)) return;
  const top = 60, bottom = priceToY(range.from), span = range.to - range.from;
  const zoom = Math.max(1, (priceToY(low) - priceToY(high)) / Math.max(60, end - top));
  const from = low - (bottom - end) * zoom * span / (bottom - priceToY(range.to));
  priceScale().setVisibleRange({from, to: from + span * zoom});
  lift = {was: lift ? null : range, now: priceScale().getVisibleRange()};
  queueDraw();
}
function endLift() {
  const now = lift?.was && priceScale().getVisibleRange();
  if (now && ['from', 'to'].every(side => Math.abs(now[side] - lift.now[side]) < .01)) priceScale().setVisibleRange(lift.was);
  lift = null;
}

async function change(payload, text) {
  await attempt(async () => {
    await queue;                                                 // a drag that was just let go of comes first
    await act(payload);
    await refresh();
    if (text) say(text, 'ok');
  });
}

const DROP = {zone: ['snr_drop', 'Zone'], line: ['snr_line_drop', 'Line'], rr: ['snr_rr_drop', 'Risk/reward tool']};
async function deletePicked() {
  const {kind, id} = view.picked, [action, name] = DROP[kind];
  unsaved.delete(kind + id);
  setTool('move');
  await change({action, id}, `${name} deleted.`);
}

/* ---------- Dragging ---------- */

// What is let go of stays there and can be taken again at once. The saves go out behind it, one after the other.
let queue = Promise.resolve();
const unsaved = new Map();      // kind + id -> its newest version
export function keepUnsaved(state) {
  for (const [kind, items] of [['zone', state.snr_zones], ['line', state.snr_lines], ['rr', state.snr_rr]]) {
    for (const item of items) Object.assign(item, unsaved.get(kind + item.id));
  }
}
function saveLater(kind, id, action, mine, text) {
  const key = kind + id, latest = {...unsaved.get(key), ...mine};
  unsaved.set(key, latest);
  keepUnsaved(view.state);
  queue = queue.then(async () => {
    if (unsaved.get(key) !== latest) return;                     // moved again or deleted meanwhile
    let failed = '';
    try { await act({action, id, ...latest}); } catch (error) { failed = error.message; }
    if (unsaved.get(key) !== latest) return;
    unsaved.delete(key);
    await refresh();                                             // from here on the server's version, also if it refused
    if (failed) say(failed, 'error'); else if (!FLOAT) say(text, 'ok');
  });
}

/** What a finger on a zone takes: a corner both ways, an edge that edge (high, low, from, until), the inside all of it. */
function zoneSides(rect, x, y, timed) {
  const dy = Math.min(14, (rect.y2 - rect.y1) / 3), dx = Math.min(14, (rect.x2 - rect.x1) / 3);
  const vertical = y < rect.y1 + dy ? 'h' : y > rect.y2 - dy ? 'l' : '';
  const sideways = !timed ? '' : x < rect.x1 + dx ? 'f' : x > rect.x2 - dx ? 'u' : '';
  return vertical + sideways || 'hlfu';
}
/** On a risk/reward tool: a handle, the whole stop loss or take profit line, or all of it. */
function toolSides(tool, rect, x, y) {
  const near = toolHandles(tool, rect).map(([sides, hx, hy]) => ({sides, d: Math.hypot(hx - x, hy - y)})).sort((a, b) => a.d - b.d)[0];
  const inside = x > rect.x1 && x < rect.x2, reach = inside ? Math.min(REACH + 4, (rect.x2 - rect.x1) / 3) : REACH + 4;
  if (near.d <= reach) return near.sides;
  const line = ['stop', 'target'].map(key => ({key, d: Math.abs(priceToY(tool[key]) - y)})).sort((a, b) => a.d - b.d)[0];
  return line.d <= Math.min(12, (rect.y2 - rect.y1) / 6) ? line.key[0] : 'estfu';
}

const point = event => {
  const box = $('overlay').getBoundingClientRect();
  return {x: event.clientX - box.left, y: event.clientY - box.top};
};
const within = (rect, x, y) => rect && x >= rect.x1 - REACH && x <= rect.x2 + REACH && y >= rect.y1 - REACH && y <= rect.y2 + REACH;

function dragStart(event) {
  if (view.tool === 'move' || saving || !ready() || event.button > 0 || !event.isPrimary) return;
  const {x, y} = point(event), price = yToPrice(y);
  if (price == null) return;
  event.preventDefault();
  const drag = {pointer: event.pointerId, x, y, price, logical: timeScale().coordinateToLogical(x), moved: false};
  if (isPlacing()) {
    if (event.pointerType === 'mouse') moveCross(x, y);          // a finger moves the crosshair from where it is, so it never hides it
    view.drag = {...drag, mode: 'cross', cross: view.cross};
  } else {
    const item = pickedItem(), kind = view.picked?.kind;
    const rect = kind === 'zone' ? zoneRect(item) : kind === 'rr' ? toolRect(item) : null;
    if (kind === 'line' && Math.abs(priceToY(item.low) - y) <= REACH) {
      view.drag = {...drag, mode: 'line', item: {...item}};
      view.preview = {line: item.low};
    } else if (within(rect, x, y)) {
      const shape = kind === 'zone' ? zoneShape(item) : {...item, from: seconds(item.from), until: seconds(item.until)};
      const sides = kind === 'zone' ? zoneSides(rect, x, y, shape.from != null && shape.until != null) : toolSides(item, rect, x, y);
      view.drag = {...drag, mode: kind, item: {...shape, id: item.id}, sides};
      view.preview = kind === 'zone' ? shape : {rr: {}};
    } else { setTool('move'); return; }                          // a touch anywhere else = done
  }
  try { $('overlay').setPointerCapture(event.pointerId); } catch { /* the pointer is already gone */ }
  queueDraw();
}

function dragMove(event) {
  const {x, y} = point(event), {drag} = view;
  if (!drag) {
    if (view.cross && event.pointerType === 'mouse') moveCross(x, y);
    return;
  }
  if (event.pointerId !== drag.pointer) return;
  if (Math.hypot(x - drag.x, y - drag.y) > (drag.mode === 'cross' ? 6 : 3)) drag.moved = true;
  if (drag.mode === 'cross') {
    if (event.pointerType === 'mouse') moveCross(x, y);
    else if (drag.moved) moveCross(drag.cross.x + x - drag.x, drag.cross.y + y - drag.y);
    return;
  }
  const price = yToPrice(y);
  if (price == null) return;
  const up = price - drag.price, sideways = (timeScale().coordinateToLogical(x) ?? drag.logical) - drag.logical;
  if (drag.mode === 'line') view.preview = {line: drag.item.low + up};
  else view.preview = drag.mode === 'zone' ? draggedZone(drag, up, sideways) : {rr: draggedTool(drag, up, sideways)};
  queueDraw();
}

const slide = (time, by) => time == null ? null : logicalToTime(timeToLogical(time) + by);

function draggedZone({item, sides}, up, sideways) {
  const takes = name => sides.includes(name);
  let [low, high] = [item.low + (takes('l') ? up : 0), item.high + (takes('h') ? up : 0)].sort((a, b) => a - b);
  if (high - low < .05) high = low + .05;
  let from = takes('f') ? slide(item.from, sideways) : item.from, until = takes('u') ? slide(item.until, sideways) : item.until;
  if (from == null || until == null) return {low, high, from, until};
  if (from > until) [from, until] = [until, from];               // dragged past the other side = turned over
  until = Math.max(until, from + step());
  // It alerts up to its right edge, so that stops just after the newest candle.
  const late = Math.max(view.bars.at(-1).time + step(), radarNow() + 60) - until;
  if (late > 0 && takes('u')) { until += late; if (takes('f')) from += late; }
  return {low, high, from, until};
}

function draggedTool({item, sides}, up, sideways) {
  const takes = name => sides.includes(name), all = sides.length > 2, long = isLong(item) ? 1 : -1, gap = .05 * long;
  const atLeast = (a, b) => long * Math.max(long * a, long * b), atMost = (a, b) => long * Math.min(long * a, long * b);
  let {entry, stop, target} = item;                              // stop loss, entry and take profit stay in this order
  if (all) { entry += up; stop += up; target += up; }
  else {
    if (takes('e')) entry = atLeast(entry + up, stop + gap);
    if (takes('s')) stop = atMost(stop + up, entry - gap);
    if (takes('t')) target = atLeast(target + up, entry + gap * RATIO);
    if (item.locked && takes('t')) stop = entry - (target - entry) / RATIO;
    else if (item.locked) target = entry + RATIO * (entry - stop);
    else if (takes('e')) entry = atMost(entry, target - gap);
  }
  const change = {entry, stop, target}, minute = time => Math.round(time / 60) * 60;
  let from = takes('f') ? minute(slide(item.from, sideways)) : item.from, until = takes('u') ? minute(slide(item.until, sideways)) : item.until;
  if (!all && takes('f')) from = Math.min(from, until - step());
  if (!all && takes('u')) until = Math.max(until, from + step());
  if (takes('f')) change.from = iso(from);
  if (takes('u')) change.until = iso(until);
  return change;
}

async function dragEnd(event) {
  const {drag} = view;
  if (!drag || event.pointerId !== drag.pointer) return;
  dragMove(event);                                               // a touch can end without a last move
  const {preview} = view, {id} = drag.item || {};
  view.drag = null;
  if (drag.mode === 'cross') {
    if (!drag.moved) await placePoint();                         // a tap places, a drag only moved the crosshair
    return;
  }
  view.preview = null;
  if (drag.moved && preview) {
    if (drag.mode === 'line') saveLater('line', id, 'snr_line_move', {price: cents(preview.line), low: cents(preview.line)}, 'Line moved.');
    else if (drag.mode === 'rr') saveLater('rr', id, 'snr_rr_move', preview.rr, 'Risk/reward tool changed.');
    else {
      const {low, high, from, until} = preview, times = {active_from: from && iso(Math.round(from)), active_until: until && iso(Math.round(until))};
      saveLater('zone', id, 'snr_redraw', {low, high, ...times}, 'Zone moved.');
    }
  }
  queueDraw();
}

function dragCancel(event) {
  if (!view.drag || event.pointerId !== view.drag.pointer) return;
  if (view.drag.mode !== 'cross') view.preview = null;
  view.drag = null;
  queueDraw();
}

/* ---------- Connecting it all ---------- */

export const drawingActions = {
  pickTool({tool}) { if (ready()) setTool(view.tool === tool ? 'move' : tool); },
  cancelTool() { setTool('move'); },
  closeWheel() { if (!isEcho()) closeWheel(); },
  wheelTimeframe({tf}) { if (!isEcho()) { closeWheel(); setTimeframe(tf); } },
  wheelTool({tool}) {
    if (isEcho()) return;
    setTool(tool);
    moveCross(wheelPoint.x, wheelPoint.y);                       // the crosshair starts where the chart was tapped
  },
  offeredLine() {
    if (isEcho()) return;
    const price = offeredPrice;
    save({action: 'snr_line_add', price}, `Line at ${price.toFixed(2)}. You get one alert when price reaches it.`);
  },
  closeOffer() { if (!isEcho()) closeOffer(); },
  closePicked() { setTool('move'); },
  deletePicked,
  rearmZone({id}) { change({action: 'snr_rearm', id: Number(id)}, 'Zone is ready again.'); },
  fitTool({id}) { change({action: 'snr_rr_set', id: Number(id), fit: !pickedItem('rr').fit}); },
  lockTool({id}) { change({action: 'snr_rr_set', id: Number(id), locked: !pickedItem('rr').locked}); },
};

export function startDrawing(refreshState) {
  refresh = refreshState;
  bindTaps();
  const overlay = $('overlay');
  overlay.addEventListener('pointerdown', dragStart);
  overlay.addEventListener('pointermove', dragMove);
  overlay.addEventListener('pointerup', dragEnd);
  overlay.addEventListener('pointercancel', dragCancel);
  // The box opens right under the finger: its first moment ignores taps, or one tap could pick a drawing and delete it.
  $('picked').addEventListener('click', event => { if (isEcho()) event.stopPropagation(); }, true);
  document.addEventListener('keydown', event => {
    if (event.target.closest('input')) return;
    if (event.key === 'Escape') { closeWheel(); closeOffer(); if (view.tool !== 'move') setTool('move'); }
    if (event.key === 'Delete' && view.picked) deletePicked();
  });
}
