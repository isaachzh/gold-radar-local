# Gold Radar

I trade gold on the 1-minute chart, and most of that is waiting for price to reach the right level. Gold Radar does the waiting for me. It watches the price, finds the levels that matter and alerts me when something happens there.

![Gold chart with a purple zone and red breakout levels found by the algorithm](docs/breakout-levels.png)

*Real 1-minute gold prices from 13 November 2026, replayed. I drew the purple zone. The algorithm found the red levels: a solid line hasn't been broken yet, a dashed one has.*

**Built with:** Python, JavaScript, WebSockets and REST. The full version also has an Android app in Java.

## The algorithm

A 1-minute chart is full of small ups and downs, and most of them mean nothing. The hard part is telling a real swing high or swing low from that noise.

A low only counts if:

- price then moves at least $3 away from it, and
- it is the lowest point of the 15 minutes before it and the 10 minutes after it.

Highs work the same way, the other way up. Everything smaller is ignored.

Each level it keeps is then followed through three steps:

1. **Break:** a candle closes past the level.
2. **Real move:** price has to keep going. A small poke through the line doesn't count.
3. **Pullback:** price comes back to the level. That is the moment I want to know about.

To get the rules right, I marked up past trading days by hand and compared my lines with what the code drew. On the morning in the picture, it finds the same four levels I had marked myself.

The code is in [`breakout_demo.py`](breakout_demo.py). It's an early version that runs as a demo here. The full version draws the levels on the live chart.

## What else it does

**Alerts on anything you draw.** Draw a zone or a line on the chart and it alerts you once when price gets there. If price jumps right over a level between two updates, you still get the alert.

![The app with a zone and two lines, showing which alerts have fired](docs/zones-and-lines.png)

**A MACD scanner.** It checks nine timeframes, from 15 minutes to 12 hours, and shows which ones have a setup forming and what is holding back the rest.

![The MACD page with a 15-minute setup and the timeframe list](docs/macd.png)

**Live prices that recover by themselves.** Prices stream in over a WebSocket. If the connection drops, the app reconnects, and asks for the price every two minutes in the meantime.

*Both screenshots are this app running on real past gold prices (13 November and 22 December 2026).*

## On my phone

The version I actually use runs on a server and sends alerts to my phone. It has a chart that floats over other apps, a home screen widget and a risk/reward tool, and it picks up the zones I draw on my charting site. That code is private because it contains my own trading rules, but this is what it looks like:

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

57 tests cover the alerts, the level detector, the MACD scanner, and what happens when the price feed drops. They run on GitHub after every push.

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
