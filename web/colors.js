/** Every colour of the chart can be changed. This browser remembers only what was changed. */
import {$, readLocal, setHtml, writeLocal} from './util.js';

/** [name, standard, standard on a dark background], as #rrggbbaa. */
const COLORS = {
  bg: ['Background', '#b9b9b9ff'],
  grid: ['Grid', '#0000000d', '#ffffff12'],
  price: ['Price line', '#3c3c3cff', '#c8c8c8ff'],
  cross: ['Crosshair', '#3c3c3cff', '#c8c8c8ff'],
  up: ['Up candle', '#f5f5f5ff'],
  down: ['Down candle', '#161616ff'],
  up_edge: ['Up outline and wick', '#161616ff', '#d6d6d6ff'],
  down_edge: ['Down outline and wick', '#161616ff', '#d6d6d6ff'],
  zone: ['Zones', '#9c27b033'],
  zone_off: ['Used zones', '#ffffff57', '#ffffff24'],
  zone_edge: ['Zone outline', '#1616168c', '#f5f5f58c'],
  line: ['My lines', '#9c27b0ff'],
  level_low: ['Breakout levels, lows', '#b3261eff'],
  level_high: ['Breakout levels, highs', '#00796bff'],
  rr_profit: ['Take profit', '#08998133'],
  rr_loss: ['Stop loss', '#f2364533'],
  rr_entry: ['Entry line', '#5f6368ff'],
};
const GROUPS = {
  Chart: ['bg', 'grid', 'price', 'cross'],
  Candles: ['up', 'down', 'up_edge', 'down_edge'],
  Zones: ['zone', 'zone_off', 'zone_edge'],
  Lines: ['line', 'level_low', 'level_high'],
  'Risk/reward': ['rr_profit', 'rr_loss', 'rr_entry'],
};
const SOLID = ['bg', 'up', 'down', 'up_edge', 'down_edge'];      // see-through makes no sense for these
const KEY = 'colors';

const hex2 = value => Math.round(value).toString(16).padStart(2, '0');
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const mix = (hex, to, part) => '#' + rgb(hex).map(v => hex2(v + (to - v) * part)).join('');

const HUES = ['#f23645', '#ff9800', '#ffeb3b', '#4caf50', '#089981', '#00bcd4', '#2962ff', '#673ab7', '#9c27b0', '#e91e63'];
const GREYS = [255, 219, 185, 156, 128, 99, 74, 46, 22, 0].map(v => '#' + hex2(v).repeat(3));
const SWATCHES = [...GREYS, ...HUES, ...HUES.map(h => mix(h, 255, .55)), ...HUES.map(h => mix(h, 0, .45))];

let chosen = readChosen();
let open = '';                                                    // the colour whose palette is unfolded

function readChosen() {
  try {
    const saved = Object.entries(JSON.parse(readLocal(KEY, '{}')));
    return Object.fromEntries(saved.filter(([key, value]) => key in COLORS && /^#[0-9a-f]{8}$/i.test(value)));
  } catch { return {}; }
}

export function light(hex) {
  const [r, g, b] = rgb(hex);
  return .299 * r + .587 * g + .114 * b > 150;
}

export function col(key) {
  const dark = !light(chosen.bg || COLORS.bg[1]);
  return chosen[key] || (dark && COLORS[key][2]) || COLORS[key][1];
}

/** The same colour, more see-through. */
export const fade = (hex, part) => hex.slice(0, 7) + hex2(parseInt(hex.slice(7) || 'ff', 16) * part);

/** For what is drawn on the bare background. */
export const ink = () => light(col('bg')) ? '#161616' : '#f5f5f5';

/** The page's own parts follow at once; chart.js listens for the event. */
export function applyColors() {
  const page = document.documentElement.style;
  page.setProperty('--chart', col('bg').slice(0, 7));
  page.setProperty('--ink', ink());
  setHtml('colordots', ['bg', 'up', 'down', 'zone', 'line', 'rr_profit', 'rr_loss']
    .map(key => `<i class="swatch" style="--c:${col(key)}"></i>`).join(''));
  document.dispatchEvent(new Event('colors'));
}

function change(key, value) {
  if (value) chosen[key] = value; else delete chosen[key];
  writeLocal(KEY, JSON.stringify(chosen));
  applyColors();
}

function palette(key) {
  const now = col(key);
  const swatches = SWATCHES.map(hex => `<button type="button" style="--c:${hex}" aria-label="${hex}"
    aria-pressed="${now.startsWith(hex)}" data-do="pickSwatch" data-key="${key}" data-hex="${hex}"></button>`).join('');
  const opacity = SOLID.includes(key) ? '' : `<label>Opacity<input type="range" min="0" max="100"
    value="${Math.round(parseInt(now.slice(7), 16) / 2.55)}" data-opacity="${key}"></label>`;
  const standard = chosen[key] ? `<button type="button" class="chip" data-do="standardColor" data-key="${key}">Standard</button>` : '';
  return `<div class="pick"><div class="palette">${swatches}</div>${opacity}
    <div class="chips"><label class="chip">Any colour<input type="color" value="${now.slice(0, 7)}" data-color="${key}"></label>${standard}</div></div>`;
}

export function renderColors() {
  $('colorlist').innerHTML = Object.entries(GROUPS).map(([group, keys]) => `<h3>${group}</h3>` + keys.map(key =>
    `<button type="button" class="li" id="c_${key}" aria-expanded="${open === key}" data-do="unfoldColor" data-key="${key}">
      <b>${COLORS[key][0]}</b><i class="swatch" style="--c:${col(key)}"></i></button>${open === key ? palette(key) : ''}`).join('')).join('');
}

function pick(key, hex, opacity) {
  const now = col(key);
  change(key, (hex || now.slice(0, 7)) + (SOLID.includes(key) ? 'ff' : opacity ?? now.slice(7)));
}

export const colorActions = {
  unfoldColor({key}) { open = open === key ? '' : key; renderColors(); },
  pickSwatch({key, hex}) { pick(key, hex); renderColors(); },
  standardColor({key}) { change(key, null); renderColors(); },
  resetColors() {
    if (!Object.keys(chosen).length || !confirm('Put every chart colour back to the standard one?')) return;
    chosen = {};
    change('bg', null);
    renderColors();
  },
};

// The slider and the browser's own colour field stay under the finger: only the swatch next to the name changes.
$('colorlist').addEventListener('input', ({target}) => {
  const key = target.dataset.opacity || target.dataset.color;
  if (target.dataset.opacity) pick(key, null, hex2(target.value * 2.55)); else pick(key, target.value);
  $('c_' + key).lastElementChild.style.setProperty('--c', col(key));
});

// A change in another window, for example the pop-out chart.
addEventListener('storage', event => {
  if (event.key !== 'goldRadar:' + KEY) return;
  chosen = readChosen();
  applyColors();
});
