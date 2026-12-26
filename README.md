# Gold Radar

Draw a line or zone on a chart and Gold Radar alerts you when the price reaches it, even if it jumps straight past the line between updates. The dashboard tracks live gold prices and includes a prototype algorithm that filters out small fluctuations.

![Gold chart with a purple zone and red breakout levels found by the algorithm](docs/breakout-levels.png)

*Replay of one-minute gold prices from 13 November 2026. I drew the purple zone. The algorithm identified the red levels. A dashed line marks a level the price has already crossed.*

**Built with:** Python, JavaScript, WebSockets and REST. The full version also has an Android app in Java.

## The algorithm

The challenge on a one-minute chart is filtering out small fluctuations. I used two checks to identify a significant low.

- The price must move at least $3 away from the low.
- The low must be the lowest point in the preceding 15 minutes and the following 10 minutes.

The same checks apply in reverse for highs.

The algorithm then tracks each level through three stages.

1. **Break.** A candle closes beyond the level.
2. **Confirmation.** The price keeps moving in the same direction, filtering out brief crossings.
3. **Pullback.** The price returns to the level.

I marked up historical charts by hand and compared them with the algorithm’s output. For the morning shown above, the algorithm identified the same four levels I had marked.

The code is in [`breakout_demo.py`](breakout_demo.py). It's an early version that runs as a demo here. The full version draws the levels on the live chart.

## What else it does

**Alerts on anything you draw.** Draw a zone or a line on the chart and it alerts you once when price gets there. If price jumps right over a level between two updates, you still get the alert.

![The app with a zone and two lines, showing which alerts have fired](docs/zones-and-lines.png)

**A MACD scanner.** It checks nine timeframes ranging from 15 minutes to 12 hours. For each one, it shows which conditions are met and which are still missing.

![The MACD page with a 15-minute setup and the timeframe list](docs/macd.png)

**Automatic feed recovery.** Prices stream over a WebSocket. If the connection drops, the app requests a price update every two minutes while it tries to reconnect.

*Both screenshots are this app running on real past gold prices (13 November and 22 December 2026).*

## Android companion

The private server version sends alerts to an Android app. It includes a floating chart, a home screen widget and a risk/reward calculator. It also syncs zones drawn on a separate charting platform. The screenshot shows the Android version, which is separate from this public demo.

<img src="docs/phone.png" width="560" alt="The floating phone chart, with breakout levels on the left and a risk/reward tool on the right">

*Replay of 13 November 2026. The trade on the right is an example.*

## Try it

You need Python 3.10 or newer. The demo needs no account and nothing else to install.

```sh
git clone https://github.com/isaachzh/gold-radar-local.git
cd gold-radar-local
python app.py --open
```

Then choose **Setup → Try offline demo**. The demo uses made-up prices, so you can trigger alerts yourself. For real prices, connect your own Twelve Data key. The [guide](docs/GUIDE.md) covers that, plus every page and common problems.

## Tests

```sh
python -m pip install -r requirements.txt
python -m unittest
```

The 57 automated tests cover price alerts, level detection, the MACD scanner and recovery from feed interruptions. GitHub Actions runs them on pushes to main.

## Where things are

| File | What it does |
| --- | --- |
| `breakout_demo.py` | Finds swing highs and lows, breaks and pullbacks |
| `snr_engine.py` | Alert rules for zones and lines |
| `macd_runtime.py`, `indicators_lite.py` | MACD scanner and its calculations |
| `live_feed.py` | Live prices, reconnecting and the backup |
| `radar_runtime.py` | Candles, timeframes and drawings |
| `app.py` | Local server that connects it all |
| `web/` | The dashboard |

Gold Radar only watches and alerts. It never places trades.

Charts use [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/) (Apache 2.0, licence in [web/vendor](web/vendor)).
