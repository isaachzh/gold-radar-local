# Gold Radar

Draw a zone, a line or a trade plan on a live gold chart, and Gold Radar alerts you when the price gets there, even if it jumps straight past the level between two updates.

![The dashboard: a chart with two zones, breakout levels and a risk/reward tool, with the alert controls beside it](docs/dashboard.png)

*The built-in demo. Its prices are made up, so you can try every feature without an account.*

**Built with:** Python, JavaScript, WebSockets and REST. No framework and no build step. The full version also has an Android app in Java.

## What it does

**Alerts on anything you draw.** Draw a zone or a line and it alerts you once when the price gets there. The zone then turns white, so you can see at a glance which ones are used up. **Rearm** makes one ready again.

**A risk/reward tool.** Tap your entry, then your stop loss, and the take profit is added at 1 : 1.5. The tool grows with the chart until the price reaches one of the two levels, and tells you which one it was. Unlock the ratio to move each level separately.

**A chart made for touch.** Tap the chart for a wheel with timeframes and drawing tools. Hold your finger still to read a price and turn it into an alert line. Drag any edge to change it. The whole chart also fits in a small window that stays on top of your other programs (in Chrome and Edge).

**Your own colours.** Background, candles, zones, lines and the risk/reward tool can all be changed while you watch the chart.

![The same chart with a dark background, red and green candles, and the colour settings beside it](docs/colors.png)

**A MACD scanner.** It checks nine timeframes from 15 minutes to 12 hours and shows which conditions are still missing on each. A setup can be followed from the first signal to the finished trade.

<img src="docs/macd.png" width="480" alt="The MACD page with a practice setup, a practice trade and the list of timeframes">

**Automatic feed recovery.** Prices stream over a WebSocket. If the connection drops, the app requests a price update every two minutes while it tries to reconnect.

## The algorithm

Gold Radar also finds breakout levels by itself. The challenge on a one-minute chart is filtering out small fluctuations. I used two checks to identify a significant low.

- The price must move at least $3 away from the low.
- The low must be the lowest point in the preceding 15 minutes and the following 10 minutes.

The same checks apply in reverse for highs.

The algorithm then tracks each level through three stages.

1. **Break.** A candle closes beyond the level.
2. **Confirmation.** The price keeps moving in the same direction, filtering out brief crossings.
3. **Pullback.** The price returns to the level.

![One-minute gold chart with red levels at the lows and green levels at the highs](docs/breakout-levels.png)

*One-minute gold prices from 13 November 2026, replayed in the app. Red levels are lows, green levels are highs. A dashed line marks a level the price has already closed beyond.*

I marked up historical charts by hand and compared them with the algorithm's output. For the morning shown above, the algorithm found the same four lows I had marked.

The code is in [`breakout_demo.py`](breakout_demo.py). The levels are drawn on the chart as new candles arrive. The full version uses a later set of rules and also sends alerts for them.

## How it works

- **No missed levels.** Each new price is compared with the one before it, so a level that lies between the two still counts as reached.
- **No constant reloading.** The server tells the page when something has changed, and the page then asks only for the newest candles.
- **Your key stays with you.** The Twelve Data key is kept in memory, sent only to Twelve Data and never written to disk. The server only answers your own computer.

## Android companion

The private server version sends alerts to an Android app with a floating chart and a home screen widget. It also syncs drawings with a separate charting platform. The screenshot shows the Android version, which is separate from this public release.

<img src="docs/phone.png" width="560" alt="The floating phone chart, with the tap wheel on the left and a risk/reward tool on the right">

*Made-up prices and example drawings.*

## Try it

You need Python 3.10 or newer. The demo needs no account and nothing else to install.

```sh
git clone https://github.com/isaachzh/gold-radar-local.git
cd gold-radar-local
python app.py --open
```

Then choose **Try the demo without a key**. Draw a zone near the price, press **Play** and watch it being reached. For real prices, connect your own Twelve Data key. The [guide](docs/GUIDE.md) covers that, plus every page and common problems.

## Tests

```sh
python -m pip install -r requirements.txt
python -m unittest
```

The 72 automated tests cover price alerts, the risk/reward tool, level detection, the MACD scanner and recovery from feed interruptions. GitHub Actions runs them on pushes to main.

## Where things are

| File | What it does |
| --- | --- |
| `snr_engine.py` | Alert rules for zones and lines |
| `rr_tool.py` | Rules of the risk/reward tool |
| `breakout_demo.py` | Finds swing highs and lows, breaks and pullbacks |
| `macd_runtime.py`, `indicators_lite.py` | MACD scanner and its calculations |
| `live_feed.py` | Live prices, reconnecting and the backup |
| `radar_runtime.py` | Candles, timeframes, drawings and the demo |
| `app.py` | Local server that connects it all |
| `web/chart.js`, `web/drawing.js` | The chart, and drawing on it |
| `web/` | The rest of the dashboard |

Gold Radar only watches and alerts. It never places trades.

Charts use [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/) (Apache 2.0, licence in [web/vendor](web/vendor)).
