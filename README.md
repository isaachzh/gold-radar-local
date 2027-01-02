# Gold Radar

Draw a zone, a line or a trade plan on a live gold chart, and Gold Radar alerts you when the price gets there, even if it jumps straight past the level between two updates.

![A zone is drawn, the price jumps straight over it and the alert still comes, then a trade plan runs to its take profit](docs/demo.gif)

*Recorded in the built-in demo. Its prices are made up, so you can try every feature without an account.*

**Built with:** Python, JavaScript, WebSockets and REST. No framework and no build step.

## What stands out

- **It catches jumps.** The price goes from 2502 to 2505 and your zone lies in between. You still get the alert, and only once.
- **It finds breakout levels by itself.** An algorithm built for this project filters out the noise and tells you when the price comes back to a level it broke.
- **It floats over your other programs.** The whole chart fits in a small overlay window, and alerts pop up in it.
- **It starts with one command.** The demo needs only Python. For real prices, bring your own Twelve Data key.

## What it does

![The dashboard: a chart with two zones, breakout levels and a risk/reward tool, with the alert controls beside it](docs/dashboard.png)

**Alerts on anything you draw.** Draw a zone or a line and it alerts you once when the price gets there. The zone then turns white, so you can see at a glance which ones are used up. **Rearm** makes one ready again. Alerts and reminders each have their own sound, with four to choose from.

**A risk/reward tool.** Tap your entry, then your stop loss, and the take profit is added at 1 : 1.5. The tool grows with the chart until the price reaches one of the two levels, and tells you which one it was. Unlock the ratio to move each level separately.

**A chart made for touch.** Tap the chart for a wheel with timeframes and drawing tools. Hold your finger still to read a price and turn it into an alert line. Drag any edge to change it.

**An overlay with alerts.** One click puts the chart in a small window that stays on top of your other programs, in Chrome and Edge. You can draw in it, and when an alert comes, it pops up right there.

<img src="docs/overlay.png" width="560" alt="The overlay window twice: waiting, and with a green frame and the message that the take profit was reached">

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

The code is in [`breakout_demo.py`](breakout_demo.py). The app draws the levels as new candles arrive and alerts you at the pullback.

## How it works

- **No missed levels.** Each new price is compared with the one before it, so a level that lies between the two counts as reached.
- **No constant reloading.** The server tells the page when something has changed, and the page then asks only for the newest candles.
- **Your key stays with you.** The Twelve Data key is kept in memory, sent only to Twelve Data and never written to disk. The server only answers your own computer, unless you allow your phone.
- **Your drawings stay too.** Live drawings are saved in a file on your computer. If the price crossed a level while the app was closed, the alert comes at the next start.

## On your phone

**In the browser.** Start the app with `--phone` and it shows an address for your phone. Open it in the same Wi-Fi and you can watch, draw with your finger and hear the alerts while the page is open. The address contains a new code at every start, and the API key can only be entered on the computer.

**As an Android app.** My own server version also has an app in Java. The chart floats over other apps, and a home screen widget keeps the price and the drawings in sight.

<img src="docs/android.png" width="760" alt="The floating phone chart with the tap wheel, the same chart with a risk/reward tool, and the home screen widget">

*Made-up prices and example drawings. This app needs my private server, so it is not part of the download.*

## Try it

You need [Python 3.10 or newer](https://www.python.org/downloads/).

**On Windows:** choose **Code**, then **Download ZIP**, extract it and double-click `Start Gold Radar.cmd`.

**On macOS, Linux or from a terminal:**

```sh
git clone https://github.com/isaachzh/gold-radar-local.git
cd gold-radar-local
python app.py --open
```

Then choose **Try the demo without a key**. Draw a zone near the price, press **Play** and watch it being reached.

**For real prices** you need your own [Twelve Data](https://twelvedata.com/register) API key. Paste it into the form on the page. The Windows start file also installs the one package for streaming prices. Elsewhere, run `python -m pip install -r requirements.txt` once.

The [guide](docs/GUIDE.md) covers every page and common problems.

## Tests

```sh
python -m pip install -r requirements.txt
python -m unittest
```

The 77 automated tests cover price alerts, the risk/reward tool, level detection and its alerts, saved drawings, phone access, the MACD scanner and recovery from feed interruptions. GitHub Actions runs them on Windows, macOS and Linux, and also starts the app there without any extra package.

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
