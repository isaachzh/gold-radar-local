# Gold Radar

**Market-data monitoring with chart-drawn alerts and a multi-timeframe setup workflow.**

Gold Radar is a local dashboard for monitoring gold prices (XAU/USD) and managing price alerts. Its SNR (support and resistance) workspace lets you draw price zones and horizontal levels directly on a live candlestick chart. Its MACD workspace monitors technical indicators across multiple timeframes, tracks trading setups and manages price-level and candle-close reminders.

**Stack:** Python · JavaScript · REST · WebSockets · TradingView Lightweight Charts

![Compact Gold Radar chart showing a triggered line alert](docs/compact-demo.png)

*Actual chart in the reproducible offline demo; fictional prices, no market account required.*

[Explore the offline demo](#try-the-offline-demo) · [Get started](#getting-started) · [Connect live data](#connect-live-market-data)

## Why Gold Radar?

Gold Radar is intended for traders who already watch price levels and want a dedicated monitoring workspace instead of repeatedly checking the chart. Place an alert directly on a candlestick chart, monitor multiple timeframes, and track reminders from a single local browser dashboard. You decide what levels and setups to monitor; it does not place trades.

### A compact workspace for price alerts

![Gold Radar SNR dashboard in offline demo mode showing drawings, touched zones and recent alerts](docs/dashboard-demo.png)

The SNR chart can be opened as a small companion window, while your main workspace holds the drawing and alert controls. Draw horizontal levels or price zones, and let a crossing trigger a latched alert; acknowledge or re-arm it when you want to monitor the level again.

### Monitor multi-timeframe setups and follow-through

![MACD workspace with timeframe board and setup monitoring](docs/macd-dashboard.png)

The MACD view follows configurable indicator conditions across timeframes. Review forming setups, accept or skip them, and move accepted setups into an entry-watch list. For manually recorded trades, follow risk, target and break-even levels and candle-close reminders.

The offline demo uses clearly labelled fictional prices to explore alerts without an account. Live monitoring is optional and requires your own compatible Twelve Data key.

## Engineering highlights

| Challenge | Implementation |
| --- | --- |
| Handling unreliable market feeds | Twelve Data historical candles and WebSocket quotes feed the runtime; reconnection and REST polling fallback preserve a usable monitoring view. Polling can miss brief movements. |
| Avoiding missed crossings and repeated alerts | The alert engine detects moves across a whole zone between sampled prices, latches the alert and requires an explicit re-arm. |
| Separating monitoring workflows | The SNR engine tracks price drawings; the MACD runtime tracks setups, watches and manually recorded trade reminders across timeframes. |
| Verifying without a paid account | 57 automated tests passed for crossings, latching, indicator workflows, feed isolation, reconnection and fallback. Live data was tested separately; access depends on the user's account. |

## Getting started

All you need to try the demo is Python and a web browser. No account or API key is required.

1. On GitHub, click the green **Code** button, then **Download ZIP**. Extract the downloaded ZIP and open the extracted project folder.
2. Install [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, select **Add Python to PATH** if the installer offers it.
3. **Windows:** Double-click `Start Gold Radar.cmd` in the project folder. **macOS or Linux:** Follow the terminal instructions below.
4. Your browser should open Gold Radar. If it does not, visit [http://127.0.0.1:8765](http://127.0.0.1:8765) directly. Keep the terminal window open while using the dashboard.

### Start from a terminal

Open a terminal in the extracted project folder (the folder containing `app.py`). On Windows, you can open the folder in File Explorer, type `cmd` in the address bar and press Enter. On macOS or Linux, open your terminal and enter `cd ~/Downloads/gold-radar-local-main` if you extracted the ZIP there. Change the path to match your folder if needed.

Run these commands one at a time:

```sh
python --version
python app.py --open
```

Use `python3` instead of `python` if your macOS or Linux system requires it, or `py -3` with the Windows Python launcher. You should see the local dashboard address printed in the terminal. Press **Ctrl+C** there to stop the app.

If port 8765 is already in use, start Gold Radar with `python app.py --port 8766 --open` instead and visit [http://127.0.0.1:8766](http://127.0.0.1:8766).

## Try the offline demo

Gold Radar uses fictional prices in demo mode. This is the quickest way to try the alert system before connecting live data.

1. In Gold Radar, select **Setup → Try offline demo**. If the setup form is already open, click **Try offline demo** directly.
2. Open **SNR** and select the **1m** chart. The starting fictional price is 2500.
3. Select **Draw line**, move your cursor to around 2504 on the chart and click to create an alert. You can also draw a zone around this price, with its right edge several candles into the future.
4. Select **Next price** twice. The fictional price moves to 2502, then 2505, crossing the alert level. Look for the alert in **Recent alerts**.
5. Select **Acknowledge** to clear the alert indicator. The drawing records one touch until re-armed.

Select **Reset demo** to start again or **Connect live** to enter your API key. **Run detector demo** explores the separate original swing high/low breakout and retest experiment on fictional candles.

## Connect live market data

For real-time streaming, install the optional WebSocket dependency. Stop the app with **Ctrl+C**, then run the following commands in the project folder (using your Python command from the previous steps).

```sh
python -m pip install -r requirements.txt
python app.py --open
```

The offline demo and REST fallback use only the Python standard library and the bundled chart assets.

1. [Create a Twelve Data account](https://twelvedata.com/register) or sign in to your existing account.
2. Open [your API keys dashboard](https://twelvedata.com/account/api-keys) and copy your own API key.
3. In Gold Radar, open **Setup**, paste your key into the connection form and choose **Connect live**.
4. Wait for the historical candles to load and for the first fresh quote. You can then draw alert levels. **LIVE** means prices are streaming. **LIVE POLL** means prices are fetched periodically instead.

![First-launch Twelve Data connection form](docs/setup.png)

Twelve Data lists XAU/USD as a commodity trial symbol. Available history and streaming access depend on your account and current plan. Check [XAU/USD coverage](https://twelvedata.com/exchanges/commodity) and the [WebSocket plan information](https://support.twelvedata.com/en/articles/5194610-websocket-faq) before choosing a subscription. Gold Radar uses your existing key and does not make purchases or change your plan.

If streaming is unavailable, Gold Radar requests a quote every two minutes and periodically fills recent candle history. During a market closure or connection interruption, the chart can display historical candles while the dashboard waits for fresh prices. REST polling may miss brief price changes.

Your key stays in memory during the session and is sent only to Twelve Data. A disconnected or restarted server starts with an empty workspace. Drawings, MACD watches, trades and settings are session-local. Selecting a different feed starts a separate workspace.

## SNR workspace

- **Draw zone** to place a rectangle. Position the crosshair at one corner and click, then position it at the opposite corner and click again. Extend the right edge beyond the latest candle. You can select, move or resize a drawn zone, and pause or re-arm it.
- **Draw line** to set a horizontal price alert. Move the crosshair to the desired price level and click. On a touchscreen, drag to position the crosshair and tap to place it.
- Each armed drawing produces one touch alert, including a move past the entire range between sampled prices. The alert stays latched until you re-arm the drawing. The chart marks touched, armed and paused drawings.
- **Acknowledge** clears the alert indicator. The optional automatic reminder tracks candle boundaries following a touch.
- Use the timeframe chips, fit and full-screen controls to inspect candles. After connecting in the main dashboard, open [the compact chart](http://127.0.0.1:8765/?float=1#snr) for a smaller browser window with the same feed and drawings.

### Optional TradingView workflow

The dashboard supports independent operation. To reference your own TradingView chart, expand **TradingView (optional)** and save its chart link. You can import or reload rectangles and horizontal levels from a local JSON file. Gold Radar preserves manual drawings and unchanged imported alert state when reloading. Follow the [TradingView drawing guide](docs/TRADINGVIEW.md) for examples and the supported format. This integration opens your own chart in the browser and loads your local file; it has no access to your TradingView account or browser session.

## MACD workspace

The original EMA-52/104 and MACD scanner monitors multiple timeframes using volatility-based conditions. Forming setups can be accepted or skipped. Accepted setups enter an entry-watch list, and a manually recorded trade can be monitored at configured risk, target and break-even price levels. Configure candle-close reminders, adjust the near-zero threshold, and review the timeframe board. The interface offers an explicitly marked test setup so the workflow can be rehearsed.

Gold Radar provides local monitoring and notifications. It does not submit trades or connect to a brokerage account. The original Android overlay and cloud notification services are outside the local browser release.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Python is unavailable | Install Python and reopen the terminal. On Windows try `py -3 --version`. |
| Gold Radar asks to connect | Copy your own key from the Twelve Data API keys page and select **Connect live**. |
| The connection is rejected | Check the key, your XAU/USD access and API credit limits. The connection form shows the provider error. |
| Historical chart but no fresh price | Wait for the market/feed to resume. The chart enables new alert drawings after receiving a fresh quote. |
| LIVE POLL | Install `requirements.txt` and check your plan's WebSocket access if you want streaming. Periodic quotes still work when your REST access is available. |

## Verification

```sh
python -m unittest -v
```

The tests cover the original alert engine, zone crossings, latching, editing and expiration, MACD scanning and the setup-to-trade workflow, reminders, data-source isolation, TradingView file reload, historical candle validation, simulated WebSocket ticks, reconnection, and REST fallback. Tests use fictional prices and mocked provider responses. Live connectivity requires your own compatible Twelve Data account.

## Project structure

| Component | Responsibility |
| --- | --- |
| `app.py` | Local server, feed lifecycle and dashboard API |
| `radar_runtime.py` | Price series, chart resampling and drawing state |
| `snr_engine.py` | Original zone and line alert rules |
| `macd_runtime.py` | Original MACD setup, watch, trade and reminder logic |
| `indicators_lite.py` | Pure-Python indicator calculations |
| `live_feed.py` | Twelve Data historical data, quotes and WebSocket adapter |
| `tv_bridge.py` | User-provided TradingView chart link and drawing import |
| `web/` | Original dashboard layout, interaction and bundled charts |

Charting is provided by [TradingView Lightweight Charts](https://www.tradingview.com/lightweight-charts/). Its Apache 2.0 licence and notice are included in [web/vendor](web/vendor).
