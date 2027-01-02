/** The candlestick chart and everything painted on top of it. What a finger or a mouse does with it is in drawing.js. */
import {col, fade, ink, light} from './colors.js';
import {$, dayAndTime, FLOAT, readLocal, request, say, writeLocal} from './util.js';

const TF_SECONDS = {'1m': 60, '3m': 180, '5m': 300, '15m': 900, '30m': 1800, '45m': 2700,
  '1h': 3600, '2h': 7200, '3h': 10800, '4h': 14400, '6h': 21600, '12h': 43200};
export const WHEEL_TFS = ['1m', '5m', '15m', '30m', '45m', '1h', '4h'];
const LEVEL_TFS = ['1m', '5m', '15m'];          // breakout levels come from one-minute candles: on slower charts they only clutter
const GRAB = 10;                                // how near a tap has to be

/** What the chart shows right now. drawing.js changes it, this file paints it. */
export const view = {
  state: null,        // the server's last answer
  bars: [],
  tf: '1m',
  tool: 'move',       // move | zone | rr | line | edit
  picked: null,       // {kind: 'zone' | 'line' | 'rr', id}
  preview: null,      // what is being drawn or dragged: {low, high, from, until} | {line} | {tool} | {rr}
  drag: null,
  cross: null,        // the drawing crosshair, in chart pixels
  first: null,        // the first of two taps: {price, time}
  hover: null,
  holding: false,     // a finger held still pulls out the crosshair
};

let chart = null, series = null;
let loaded = {session: null, tf: null, at: 0}, loadNumber = 0, fitDue = false;
let movedAt = 0;
export const chartMovedAt = () => movedAt;
export const timeScale = () => chart.timeScale();
export const priceScale = () => chart.priceScale('right');
export const ready = () => Boolean(series && view.bars.length);

/* ---------- Setting up ---------- */

/** White and black candles. The library's own outline is as thick on a 2-pixel candle as on a big one, so zoomed out only the outline
 *  is left. Here it gets thinner with the candle, and candles that touch share it. Measured in the screen's own pixels, so it is sharp. */
function candleView() {
  let data = null;
  const draw = (target, toY) => target.useBitmapCoordinateSpace(({context: c, horizontalPixelRatio: rx, verticalPixelRatio: ry}) => {
    if (!data || !data.visibleRange) return;
    const space = data.barSpacing, slot = space * rx;
    let body = slot < 9 ? Math.floor(slot) + 1 : Math.floor(slot * (1 - .4 / Math.PI * Math.atan(Math.max(4, space) - 4)));
    const edge = Math.max(1, Math.min(Math.floor(rx), Math.floor(body / 6)));
    if ((body - edge) % 2) body -= body > 3 ? 1 : -1;            // the wick stands in the middle
    const y = price => Math.round(toY(price) * ry);
    const edges = {up: [], down: []}, bodies = {up: [], down: []};
    for (let i = data.visibleRange.from; i < data.visibleRange.to; i++) {
      const {x: middle, originalData: {open, high, low, close}} = data.bars[i];
      const x = Math.round(middle * rx), left = x - (body >> 1), side = close >= open ? 'up' : 'down';
      const top = y(Math.max(open, close)), bottom = Math.max(top + edge, y(Math.min(open, close))), tip = y(high);
      edges[side].push([x - (edge >> 1), tip, edge, Math.max(1, y(low) - tip)], [left, top, body, bottom - top]);
      if (body > 2 * edge && bottom - top > 2 * edge) bodies[side].push([left + edge, top + edge, body - 2 * edge, bottom - top - 2 * edge]);
    }
    for (const [key, boxes] of [['down_edge', edges.down], ['up_edge', edges.up], ['down', bodies.down], ['up', bodies.up]]) {
      c.fillStyle = col(key);
      boxes.forEach(box => c.fillRect(...box));
    }
  });
  return {
    priceValueBuilder: bar => [bar.high, bar.low, bar.close],
    isWhitespace: bar => bar.close === undefined,
    defaultOptions: () => ({}),
    update(next) { data = next; },
    renderer: () => ({draw}),
  };
}

/** The chart has no axes. Dragging along its right edge still zooms the price, along the bottom edge the time. */
function bindEdge(side) {
  const edge = document.createElement('div'), along = event => side === 'y' ? event.clientY : event.clientX;
  let start = null;
  edge.className = `edge ${side}`;
  chart.chartElement().append(edge);                             // inside the chart, so its mouse wheel zoom keeps working there
  edge.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button) return;
    start = {at: along(event)};
    edge.setPointerCapture(event.pointerId);
  });
  edge.addEventListener('pointermove', event => {
    if (!start || !event.isPrimary) return;
    const box = edge.parentElement.getBoundingClientRect();
    if (!start.from) {
      const range = priceScale().getVisibleRange();
      if (Math.abs(along(event) - start.at) <= 8 || !range) return;      // still a tap
      start = {from: along(event), range, space: timeScale().options().barSpacing};
      edge.classList.add('on');
    }
    const end = side === 'y' ? box.bottom : box.right, slack = (side === 'y' ? box.height : box.width) * .2;
    const zoom = (end - start.from + slack) / (Math.max(0, end - along(event)) + slack);
    if (side === 'x') timeScale().applyOptions({barSpacing: start.space * zoom});
    else {
      const middle = (start.range.from + start.range.to) / 2, half = (start.range.to - start.range.from) / 2 * zoom;
      priceScale().setVisibleRange({from: middle - half, to: middle + half});
    }
    queueDraw();
  });
  for (const over of ['pointerup', 'pointercancel']) edge.addEventListener(over, () => { start = null; edge.classList.remove('on'); });
}

function paintChartColors() {
  if (!series) return;
  const grid = {color: col('grid')}, cross = {color: col('cross')};
  chart.applyOptions({layout: {background: {type: 'solid', color: col('bg')}}, grid: {vertLines: grid, horzLines: grid},
    crosshair: {vertLine: cross, horzLine: cross}});
  series.applyOptions({priceLineColor: col('price')});
  queueDraw();
}
document.addEventListener('colors', paintChartColors);

/** Made when it is first seen: a chart built out of sight gets a wrong first view. */
function createChart() {
  const library = window.LightweightCharts;
  chart = library.createChart($('chart'), {
    autoSize: true,
    layout: {attributionLogo: false},                            // the credit stands in Settings and in the README
    rightPriceScale: {visible: false},
    timeScale: {visible: false, rightOffset: 4, barSpacing: 8},
    crosshair: {mode: library.CrosshairMode.Normal},
    trackingMode: {exitMode: library.TrackingModeExitMode.OnTouchEnd},
  });
  series = chart.addCustomSeries(candleView(), {priceFormat: {type: 'price', precision: 2, minMove: .01}});
  paintChartColors();
  chart.subscribeCrosshairMove(at => {
    view.hover = at.point && at.logical != null ? {...at.point, time: logicalToTime(at.logical)} : null;
    queueDraw();
  });
  timeScale().subscribeVisibleLogicalRangeChange(() => { movedAt = performance.now(); queueDraw(); });
  bindEdge('y');
  bindEdge('x');
  for (const name of ['pointermove', 'pointerup', 'wheel', 'touchmove']) $('chart').addEventListener(name, queueDraw, {passive: true});
  new ResizeObserver(queueDraw).observe($('chartwrap'));
}

/* ---------- Candles ---------- */

const candlesUrl = (tf, since = 0) => `/api/snr/candles?tf=${tf}&since=${since}`;

/** Other prices or another timeframe = all candles and a fresh view. Otherwise only the newest ones. */
export async function loadCandles({fit = false} = {}) {
  if ($('snrPanel').hidden || !view.state) return;
  if (!chart) createChart();
  const {session} = view.state, {tf} = view, number = ++loadNumber;
  const other = loaded.session !== session || loaded.tf !== tf;
  fitDue = fitDue || fit || other;
  const everything = other || !view.bars.length || Date.now() - loaded.at > 300000;
  try {
    const {bars} = await request(candlesUrl(tf, everything ? 0 : view.bars.at(-1).time));
    if (number !== loadNumber) return;                           // a newer one is on its way
    if (everything) {
      const range = timeScale().getVisibleLogicalRange();
      view.bars = bars;
      series.setData(bars);
      loaded = {session, tf, at: Date.now()};
      if (range && !fitDue) timeScale().setVisibleLogicalRange(range);
    } else {
      for (const bar of bars) {
        if (bar.time === view.bars.at(-1).time) view.bars[view.bars.length - 1] = bar; else view.bars.push(bar);
        series.update(bar);
      }
    }
    if (fitDue && bars.length) fitChart();
    queueDraw();
  } catch (error) {
    if (number === loadNumber) say(error.message, 'error');
  }
}

export function setTimeframe(tf) {
  if (!(tf in TF_SECONDS)) return;
  view.tf = tf;
  writeLocal('timeframe', tf);
  showTimeframe();
  loadCandles({fit: true});
}

export function showTimeframe() {
  document.querySelectorAll('#timeframes button').forEach(button => button.classList.toggle('on', button.dataset.tf === view.tf));
  $('tfchip').textContent = view.tf;
  $('tfchip').hidden = !FLOAT && WHEEL_TFS.includes(view.tf);
}
view.tf = readLocal('timeframe', '1m') in TF_SECONDS ? readLocal('timeframe', '1m') : '1m';

/** The first view: two hours of 1m candles. The small window shows four, with the price half way up and room for what comes next. */
export function fitChart() {
  if (!ready()) return;
  fitDue = false;
  const last = view.bars.length - 1, shown = Math.min(FLOAT ? 240 : 120, view.bars.length);
  let right = Math.max(12, Math.round(shown * .2)), margin = .1;
  if (FLOAT) {
    const top = Math.min(.3, 60 / pane().h), middle = (1 + top) / 2;      // the glass bar lies over the chart
    const now = view.bars[last].close, seen = view.bars.slice(-shown);
    const far = Math.max(.01, ...seen.map(bar => Math.max(bar.high - now, now - bar.low)));
    const all = far / ((1 - top) / 2 - .03);
    series.applyOptions({autoscaleInfoProvider: () => ({priceRange: {minValue: now - all * (1 - middle), maxValue: now + all * middle}})});
    right = Math.round(shown * .56);
    margin = 0;
  }
  priceScale().applyOptions({autoScale: true, scaleMargins: {top: margin, bottom: margin}});
  timeScale().setVisibleLogicalRange({from: last - shown + 1, to: last + right});
  lockPriceScale();
}

/** From here on the price scale only moves by hand. Locked after a few frames: before that it still has the last timeframe's prices. */
function lockPriceScale(frame = 0) {
  const y = ready() ? priceToY(view.bars.at(-1).close) : null;
  if (frame >= 3 && y > 1) { priceScale().applyOptions({autoScale: false}); queueDraw(); return; }
  if (document.hidden) document.addEventListener('visibilitychange', () => lockPriceScale(frame), {once: true});
  else if (frame < 120) requestAnimationFrame(() => lockPriceScale(frame + 1));
}

/** The newest candle is out of sight: a round button brings it back. */
export const EDGE = 40;      // pixels
/** Is the newest price out of sight, or closer than `edge` pixels to the top or bottom? */
export function farFromNow(edge = 0) {
  const last = view.bars.length - 1, range = timeScale().getVisibleLogicalRange();
  if (last < 0 || !range) return false;
  const y = priceToY(view.bars[last].close);
  return y != null && (last > range.to || last < range.from || y < edge || y > pane().h - edge);
}

/** Back to it at the same zoom. The price moves along only if it would still be out of sight or at the very edge. */
export function goToNow() {
  const last = view.bars.length - 1, range = timeScale().getVisibleLogicalRange();
  if (last < 0 || !range) return;
  const wide = range.to - range.from, to = last + wide * (FLOAT ? .36 : .17);
  timeScale().setVisibleLogicalRange({from: to - wide, to});
  const prices = priceScale().getVisibleRange(), now = view.bars[last].close, y = priceToY(now);
  if (prices && (y == null || y < EDGE || y > pane().h - EDGE)) {
    const half = (prices.to - prices.from) / 2;
    priceScale().setVisibleRange({from: now - half, to: now + half});
  }
  queueDraw();
}

/* ---------- Price and time <-> pixels ---------- */

export function pane() {
  const {width, height} = $('overlay').getBoundingClientRect();
  return {w: Math.max(1, width), h: Math.max(1, height)};
}
export const priceToY = price => series.priceToCoordinate(Number(price));
export function yToPrice(y) {
  const price = series && series.coordinateToPrice(y);
  return Number.isFinite(price) ? price : null;
}
export const step = () => TF_SECONDS[view.tf];
export const iso = seconds => new Date(seconds * 1000).toISOString();
export const seconds = text => text ? Date.parse(text) / 1000 : null;

/** Candles are counted, not timed: a closed market leaves no gap. After the last candle each step is one timeframe. */
export function timeToLogical(time) {
  const {bars} = view, last = bars.length - 1;
  if (last < 0) return null;
  if (time >= bars[last].time) return last + (time - bars[last].time) / step();
  if (time <= bars[0].time) return (time - bars[0].time) / step();
  let low = 0, high = last;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (bars[middle].time <= time) low = middle; else high = middle;
  }
  return low + (time - bars[low].time) / (bars[high].time - bars[low].time);
}
export function logicalToTime(at) {
  const {bars} = view, last = bars.length - 1;
  if (last < 0) return null;
  if (at >= last) return bars[last].time + (at - last) * step();
  if (at <= 0) return bars[0].time + at * step();
  const i = Math.floor(at);
  return bars[i].time + (at - i) * (bars[i + 1].time - bars[i].time);
}
function timeToX(time) {
  const at = timeToLogical(time), i = Math.floor(at);            // the library only knows whole candles: go between two of them
  const a = timeScale().logicalToCoordinate(i), b = timeScale().logicalToCoordinate(i + 1);
  return a == null || b == null ? null : a + (at - i) * (b - a);
}
export function xToTime(x) {
  const at = chart && timeScale().coordinateToLogical(x);
  return at == null || !view.bars.length ? null : Math.round(logicalToTime(at));
}

/** A box in chart pixels. Without a start or an end it runs to that side of the chart. */
function rectOf({low, high, from, until}) {
  const top = priceToY(high), bottom = priceToY(low);
  const x1 = from == null ? -Infinity : timeToX(from), x2 = until == null ? Infinity : timeToX(until);
  if (top == null || bottom == null || x1 == null || x2 == null) return null;
  return {x1: Math.min(x1, x2), x2: Math.max(x1, x2), y1: Math.min(top, bottom), y2: Math.max(top, bottom)};
}

/* ---------- What is on the chart, and what a tap hits ---------- */

/** The server's clock: in the demo it is not today. */
export const radarNow = () => view.state?.meta.now || Date.now() / 1000;
export const zones = () => view.state?.snr_zones || [];
export const lines = () => view.state?.snr_lines || [];
export const tools = () => view.state?.snr_rr || [];
const levels = () => LEVEL_TFS.includes(view.tf) && view.state?.snr_levels || [];

const LISTS = {zone: zones, line: lines, rr: tools};
export const pickedItem = kind => view.picked && (!kind || view.picked.kind === kind)
  ? LISTS[view.picked.kind]().find(item => item.id === view.picked.id) : undefined;

export const zoneShape = zone => ({low: zone.low, high: zone.high, from: seconds(zone.active_from), until: seconds(zone.active_until)});
export const zoneEnded = zone => zone.active_until && seconds(zone.active_until) <= radarNow();
/** Its alert is used: it stays off until Rearm is tapped. */
export const zoneUsed = zone => !zone.rearm && (zone.status === 'stopped' || Boolean(zone.touched_at));
export const zoneRect = zone => rectOf(zoneShape(zone));
export const toolRect = tool => rectOf({low: Math.min(tool.stop, tool.target), high: Math.max(tool.stop, tool.target),
  from: seconds(tool.from), until: seconds(tool.until)});
export const isLong = tool => tool.target > tool.entry;

/** The four handles of a risk/reward tool: entry, stop loss, take profit, right edge. */
export function toolHandles(tool, rect) {
  return [['ef', rect.x1, priceToY(tool.entry)], ['s', rect.x1, priceToY(tool.stop)], ['t', rect.x1, priceToY(tool.target)],
    ['u', rect.x2, priceToY(tool.entry)]];
}

/** Only a border can be tapped, so the inside stays free for the wheel and for other drawings. */
function borderDistance(rect, x, y) {
  if (!rect || x < rect.x1 - GRAB || x > rect.x2 + GRAB || y < rect.y1 - GRAB || y > rect.y2 + GRAB) return Infinity;
  return Math.min(Math.abs(x - rect.x1), Math.abs(x - rect.x2), Math.abs(y - rect.y1), Math.abs(y - rect.y2));
}

/** The nearest drawing at this point, as {kind, id}. */
export function itemAt(x, y) {
  const found = [
    ...lines().map(line => ({kind: 'line', id: line.id, d: Math.abs(priceToY(line.low) - y)})),
    ...tools().map(tool => {
      const rect = toolRect(tool), inside = rect && x >= rect.x1 && x <= rect.x2;
      return {kind: 'rr', id: tool.id, d: Math.min(borderDistance(rect, x, y), inside ? Math.abs(priceToY(tool.entry) - y) : Infinity)};
    }),
    ...zones().map(zone => ({kind: 'zone', id: zone.id, d: borderDistance(zoneRect(zone), x, y)})),
  ].filter(item => item.d <= GRAB).sort((a, b) => a.d - b.d)[0];
  return found && {kind: found.kind, id: found.id};
}

/* ---------- Painting ---------- */

let drawQueued = false;
/** Once per frame, however many moves and prices ask for it. */
export function queueDraw() {
  if (drawQueued) return;
  drawQueued = true;
  requestAnimationFrame(() => { drawQueued = false; paint(); });
}

function paint() {
  const canvas = $('overlay'), size = canvas.getBoundingClientRect(), ratio = devicePixelRatio || 1;
  if (!series || size.width < 20 || size.height < 20) return;
  const width = Math.round(size.width * ratio), height = Math.round(size.height * ratio);
  if (canvas.width !== width || canvas.height !== height) Object.assign(canvas, {width, height});
  const c = canvas.getContext('2d'), {w, h} = pane();
  c.setTransform(ratio, 0, 0, ratio, 0, 0);
  c.clearRect(0, 0, w, h);
  $('now').hidden = !farFromNow();
  if (!view.bars.length) return;
  c.font = `600 11px ${getComputedStyle(document.body).fontFamily}`;
  const tags = [];                                               // prices at the right edge
  paintZones(c, w);
  paintLevels(c, w, h, tags);
  tools().forEach(tool => paintTool(c, w, h, tool, tags));
  if (view.preview?.tool) paintTool(c, w, h, view.preview.tool, tags, true);
  let free = -Infinity;
  tags.sort((a, b) => a.y - b.y).forEach(({y, x = w, text, color}) => {      // never over each other
    free = Math.max(y, free + 19);
    paintTag(c, w, text, x, free, color, 1);
  });
  lines().forEach(line => {
    const picked = view.picked?.kind === 'line' && view.picked.id === line.id;
    if (!(picked && view.drag)) paintLine(c, w, h, line.low, {used: line.touched_at, picked});
  });
  if (view.preview?.line != null) paintLine(c, w, h, view.preview.line, {picked: true});
  paintCrosshair(c, w, h);
}

/** `part` = which part of the label stands at x: .5 the middle, 1 the right end. */
function paintTag(c, w, text, x, y, color, part = .5) {
  const wide = Math.round(c.measureText(text).width) + 12, left = Math.max(4, Math.min(x - wide * part, w - wide - 4));
  c.fillStyle = color;
  c.beginPath();
  c.roundRect(left, Math.round(y) - 9, wide, 18, 5);
  c.fill();
  c.fillStyle = light(color) ? '#161616' : '#ffffff';
  c.fillText(text, left + 6, Math.round(y) + 4);
}

/** Round = both ways, square = one way. */
function paintHandle(c, x, y, square) {
  c.beginPath();
  if (square) c.roundRect(x - 4, y - 4, 8, 8, 2); else c.arc(x, y, 4.5, 0, 2 * Math.PI);
  c.fillStyle = '#ffffff';
  c.fill();
  c.strokeStyle = '#2962ff';
  c.lineWidth = 1.5;
  c.stroke();
  c.lineWidth = 1;
}

function paintBox(c, w, shape, fill, stroke, {dashed = false, picked = false} = {}) {
  const rect = rectOf(shape);
  if (!rect) return;
  const x1 = Math.max(0, rect.x1), x2 = Math.min(w, rect.x2), y = rect.y1, high = Math.max(2, rect.y2 - rect.y1);
  if (x2 <= x1) return;
  c.fillStyle = fill;
  c.fillRect(x1, y, x2 - x1, high);
  c.strokeStyle = stroke;
  c.setLineDash(dashed ? [5, 4] : []);
  c.beginPath();
  c.moveTo(x1, y + .5); c.lineTo(x2, y + .5);
  c.moveTo(x1, y + high - .5); c.lineTo(x2, y + high - .5);
  if (rect.x1 >= 0) { c.moveTo(Math.round(x1) + .5, y); c.lineTo(Math.round(x1) + .5, y + high); }
  if (rect.x2 <= w) { c.moveTo(Math.round(x2) - .5, y); c.lineTo(Math.round(x2) - .5, y + high); }
  c.stroke();
  c.setLineDash([]);
  if (!picked) return;
  const xm = (x1 + x2) / 2, ym = y + high / 2, below = y + high;
  [[rect.x1, y], [rect.x2, y], [rect.x1, below], [rect.x2, below], [xm, y], [xm, below], [rect.x1, ym], [rect.x2, ym]]
    .forEach(([hx, hy], i) => paintHandle(c, hx, hy, i > 3));
}

function paintZones(c, w) {
  const isPicked = zone => view.picked?.kind === 'zone' && view.picked.id === zone.id;
  const all = zones(), held = view.drag?.mode === 'zone' && view.preview;
  for (const zone of [...all.filter(z => !isPicked(z)), ...all.filter(isPicked)]) {
    const picked = isPicked(zone), over = zoneEnded(zone), part = over ? .5 : 1;
    paintBox(c, w, picked && held || zoneShape(zone), fade(col(zoneUsed(zone) ? 'zone_off' : 'zone'), part),
      picked ? ink() : fade(col('zone_edge'), part), {dashed: over, picked});
  }
  if (view.tool === 'zone' && view.preview?.low != null) {
    const {low, high, ...times} = view.preview;
    paintBox(c, w, {low: Math.min(low, high), high: Math.max(low, high), ...times}, '#2962ff29', '#2962ff', {dashed: true});
  }
}

/** Two areas around the entry. The part between the entry and the price is darker; at a level it stops there for good. */
function paintTool(c, w, h, saved, tags, draft = false) {
  const picked = draft || (view.picked?.kind === 'rr' && view.picked.id === saved.id);
  const tool = picked && view.preview?.rr ? {...saved, ...view.preview.rr} : saved;
  const rect = toolRect(tool), y0 = priceToY(tool.entry);
  if (!rect) return;
  const x1 = Math.max(0, rect.x1), x2 = Math.min(w, rect.x2), {entry, stop, target, mark} = tool;
  if (x2 <= x1) return;
  const area = (price, key) => {
    const y = priceToY(price);
    c.fillStyle = col(key);
    c.fillRect(x1, Math.min(y0, y), x2 - x1, Math.abs(y - y0));
  };
  area(target, 'rr_profit');
  area(stop, 'rr_loss');
  if (mark != null) {
    const inside = Math.max(Math.min(stop, target), Math.min(Math.max(stop, target), mark));
    area(inside, (inside > entry) === isLong(tool) ? 'rr_profit' : 'rr_loss');
  }
  c.strokeStyle = col('rr_entry');
  c.beginPath();
  c.moveTo(x1, Math.round(y0) + .5);
  c.lineTo(x2, Math.round(y0) + .5);
  c.stroke();
  if (!picked) return;
  c.strokeStyle = ink();
  c.strokeRect(rect.x1 + .5, rect.y1 + .5, rect.x2 - rect.x1 - 1, rect.y2 - rect.y1 - 1);
  toolHandles(tool, rect).forEach(([sides, x, y]) => paintHandle(c, x, y, sides !== 'ef'));
  const ratio = `1 : ${+(Math.abs(target - entry) / Math.abs(entry - stop)).toFixed(2)}`;
  paintTag(c, w, ratio, (x1 + x2) / 2, Math.max(12, Math.min(h - 12, y0 + (stop > entry ? -18 : 18))), '#4c525e');
  const beside = rect.x2 + 100 > w && rect.x1 > 100 ? {x: rect.x1 - 8} : {};      // never over its own handles
  for (const [name, price, key] of [['TP ', target, 'rr_profit'], ['SL ', stop, 'rr_loss'], ['', entry, 'rr_entry']]) {
    const y = priceToY(price), arrow = y < 0 ? '↑ ' : y > h ? '↓ ' : '';
    if (arrow && !name) continue;
    tags.push({y: Math.max(10, Math.min(h - 10, y)), ...beside, text: `${arrow}${name}${price.toFixed(2)}`, color: col(key).slice(0, 7)});
  }
}

/** From the swing low or high they come from to the right. Dashed = a candle has closed beyond it. */
function paintLevels(c, w, h, tags) {
  for (const {side, price, formed, broken} of levels()) {
    const y = priceToY(price), x = timeToX(seconds(formed));
    if (y == null || x == null || y < 0 || y > h) continue;
    const color = col(side === 'low' ? 'level_low' : 'level_high');
    c.strokeStyle = color;
    c.lineWidth = 1.25;
    c.setLineDash(broken ? [4, 4] : []);
    c.beginPath();
    c.moveTo(Math.max(0, x), Math.round(y) + .5);
    c.lineTo(w, Math.round(y) + .5);
    c.stroke();
    c.setLineDash([]);
    c.lineWidth = 1;
    tags.push({y, text: price.toFixed(2), color: color.slice(0, 7)});
  }
}

function paintLine(c, w, h, price, {used = false, picked = false}) {
  const y = Math.round(priceToY(price)) + .5;
  if (!(y > 0 && y < h)) return;
  const part = used ? .45 : 1;
  c.strokeStyle = fade(col('line'), part);
  c.lineWidth = picked ? 2 : 1;
  c.setLineDash([7, 5]);
  c.beginPath();
  c.moveTo(0, y);
  c.lineTo(w, y);
  c.stroke();
  c.setLineDash([]);
  c.lineWidth = 1;
  if (picked) paintHandle(c, w / 2, y);
  paintTag(c, w, price.toFixed(2), w, y, fade(col('line').slice(0, 7), part), 1);
}

/** Price and time where the finger or the mouse points. */
function paintCrosshair(c, w, h) {
  const {cross} = view;
  if (cross) {
    c.strokeStyle = ink();
    c.setLineDash([4, 3]);
    c.beginPath();
    c.moveTo(0, Math.round(cross.y) + .5); c.lineTo(w, Math.round(cross.y) + .5);
    c.moveTo(Math.round(cross.x) + .5, 0); c.lineTo(Math.round(cross.x) + .5, h);
    c.stroke();
    c.setLineDash([]);
    c.beginPath();
    c.arc(cross.x, cross.y, 5, 0, 2 * Math.PI);
    c.stroke();
  }
  const at = cross ? {...cross, time: xToTime(cross.x)} : view.hover, price = at && yToPrice(at.y);
  if (!at || price == null || at.time == null || !$('holdline').hidden) return;
  const when = dayAndTime(at.time * 1000);
  if (cross || !view.holding) {
    paintTag(c, w, price.toFixed(2), w, at.y, ink(), 1);
    paintTag(c, w, when, at.x, h - 14, ink());
    return;
  }
  // Held with a finger: a label above it, so the hand never hides the price.
  const wide = 124, high = 50, left = Math.max(6, Math.min(at.x - wide / 2, w - wide - 6));
  const above = at.y - high - 34, top = above >= 6 ? above : at.y + 40, family = getComputedStyle(document.body).fontFamily;
  c.fillStyle = 'rgba(20,20,22,.92)';
  c.beginPath();
  c.roundRect(left, top, wide, high, 13);
  c.fill();
  c.textAlign = 'center';
  c.fillStyle = '#f2f2f0';
  c.font = `600 18px ${family}`;
  c.fillText(price.toFixed(2), left + wide / 2, top + 23);
  c.fillStyle = '#a9a9a6';
  c.font = `500 12px ${family}`;
  c.fillText(when, left + wide / 2, top + 40);
  c.textAlign = 'start';
}
