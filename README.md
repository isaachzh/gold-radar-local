# Gold Radar

Gold Radar is a local XAU/USD market-monitoring dashboard with two independent strategies. Its SNR workspace lets you draw price ranges and horizontal levels directly on a live candlestick chart. Its MACD workspace monitors multi-timeframe conditions, tracks setups and entry watches, and manages price-level and candle-close reminders.

![Gold Radar SNR dashboard in offline demo mode](docs/dashboard-demo.png)

## Getting started

1. Download the repository using **Code → Download ZIP**, then extract it to a folder on your computer. You can also clone it with Git.
2. Install [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, enable the option to add Python to PATH during installation. Open a terminal in the extracted folder and check the installation:

   ```sh
   python --version
   ```

3. For streaming market prices, install the WebSocket dependency once:

   ```sh
   python -m pip install -r requirements.txt
   ```

4. Start the dashboard:

   ```sh
   python app.py --open
   ```

   On Windows, you can also double-click **Start Gold Radar.cmd** after installing Python. If your terminal uses the `py` launcher, use `py -3` in place of `python` in the commands above. Open [localhost:8765](http://127.0.0.1:8765) if your browser does not open automatically. Press Ctrl+C to stop the local server.

The offline demo and REST fallback use only the Python standard library and the bundled chart assets. Use `--port 8766` if the default port is occupied.

## Connect market data

1. [Create a Twelve Data account](https://twelvedata.com/register) or sign in to your existing account.
2. Open [your API keys dashboard](https://twelvedata.com/account/api-keys) and copy your own API key.
3. Gold Radar opens with the connection form when there is no market data connection. Paste your key and choose **Connect live**. You can reopen the form anytime using **Setup**.
4. Historical candles load first. Once the feed receives a fresh quote, the chart is ready for drawing and monitoring alerts. A **LIVE** badge indicates a streaming connection. **LIVE POLL** indicates periodic REST quotes.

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

![Gold Radar MACD workspace](docs/macd-dashboard.png)

The original EMA-52/104 and MACD scanner monitors multiple timeframes using volatility-based conditions. Forming setups can be accepted or skipped. Accepted setups enter an entry-watch list, and a manually recorded trade can be monitored at configured risk, target and break-even price levels. Configure candle-close reminders, adjust the near-zero threshold, and review the timeframe board. The interface offers an explicitly marked test setup so the workflow can be rehearsed.

Gold Radar provides local monitoring and notifications. It does not submit trades or connect to a brokerage account. The original Android overlay and cloud notification services are outside the local browser release.

## Try the offline demo

If you want to explore Gold Radar before connecting, select **Setup → Try offline demo**. The chart uses fictional prices and works without an API key or network connection.

1. Open **SNR** and select the **1m** chart. The initial fictional price is 2500.
2. Choose **Draw line**, position the crosshair around 2504, and click the chart to arm the alert. You can also draw a zone around that price, with its right edge several candles into the future.
3. Select **Next price** twice. The fictional price moves to 2502, then 2505, crossing the alert level. Check the alert in **Recent alerts**.
4. Select **Acknowledge** and advance again. The armed drawing records one touch until re-armed.
5. Choose **Reset demo** to start again or **Connect live** to enter your API key. **Run detector demo** explores the separate original swing high/low breakout and retest experiment on fictional candles.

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
