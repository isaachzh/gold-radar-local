# Gold Radar guide

Setup, the offline demo, live prices and how each page works. The short version is in the [README](../README.md).

## Getting started

All you need to try the demo is Python and a web browser. No account or API key is required.

1. On GitHub, click the green **Code** button, then **Download ZIP**. Extract the downloaded ZIP and open the extracted project folder.
2. Install [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, select **Add Python to PATH** if the installer offers it.
3. **Windows:** Double-click `Start Gold Radar.cmd` in the project folder. Windows may warn you about a file from the internet. It is a short text file, so you can read it first. Then choose **Run**, or **More info** and **Run anyway**. The first start also installs the package for streaming prices, which takes a few seconds. **macOS or Linux:** Follow the terminal instructions below.
4. Your browser should open Gold Radar. If it does not, visit [http://127.0.0.1:8765](http://127.0.0.1:8765) directly. Keep the terminal window open while using the dashboard.

### Start from a terminal

Open a terminal in the extracted project folder (the folder containing `app.py`). On Windows, you can open the folder in File Explorer, type `cmd` in the address bar and press Enter. On macOS or Linux, open your terminal and enter `cd ~/Downloads/gold-radar-local-main` if you extracted the ZIP there. Change the path to match your folder if needed.

Run these commands one at a time:

```sh
python --version
python app.py --open
```

Use `python3` instead of `python` if your macOS or Linux system requires it, or `py -3` with the Windows Python launcher. You should see the local dashboard address printed in the terminal. Press **Ctrl+C** there to stop the app.

If the app says that port 8765 is in use, Gold Radar is probably already running: open [http://127.0.0.1:8765](http://127.0.0.1:8765). If another program uses the port, start Gold Radar with `python app.py --port 8766 --open` instead and visit [http://127.0.0.1:8766](http://127.0.0.1:8766).

### Open it on your phone

The phone shows the page of your computer, so the app has to keep running there and both need the same Wi-Fi.

1. Start the app with `python app.py --open --phone`. On Windows, `"Start Gold Radar.cmd" --phone` works too.
2. If the Windows firewall asks, allow Python on **private networks**.
3. Type the phone address from the terminal into your phone's browser, for example Chrome. It ends with a code that changes at every start.

Connect your Twelve Data key on the computer first. The phone never asks for it. Alerts and sounds come while the page is open on the phone. Tap the page once, because browsers only allow sound after that. Use `--phone` only in a Wi-Fi you trust, because the connection is not encrypted.

## Try the offline demo

The demo uses fictional prices. It is the quickest way to see an alert before connecting live data.

1. Select **Try the demo without a key**. The starting price is 2500 and the chart opens on **1m**.
2. Select **Line** below the chart, move the crosshair to about 2504 and click. On a touchscreen, drag to move the crosshair and tap to place the line.
3. Select **Next price** twice. The price goes to 2502, then to 2505, and jumps straight past your line. The chart gets a green frame, the alert bar shows **Line reached**, and the alert appears under **Recent alerts**.
4. Select **OK** to clear the alert.

**Play** runs the demo by itself, one minute of prices after the other, and stops at every alert. **Reset** starts it again without your drawings. To use real prices, select **Connect live prices** at the top.

## Connect live market data

Streaming prices need one small package. `Start Gold Radar.cmd` installs it for you. If you start from a terminal, stop the app with **Ctrl+C**, then run these commands in the project folder (using your Python command from the previous steps).

```sh
python -m pip install -r requirements.txt
python app.py --open
```

If macOS or Linux answers with `externally-managed-environment`, give Gold Radar its own Python environment.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py --open
```

Without the package everything still works, but the app asks for a price every two minutes instead of streaming.

1. [Create a Twelve Data account](https://twelvedata.com/register) or sign in to your existing account.
2. Open [your API keys dashboard](https://twelvedata.com/account/api-keys) and copy your own API key.
3. Paste it into the form that Gold Radar shows when it starts, and select **Connect**. From the demo, select **Connect live prices** first.
4. Wait for the candles and the first fresh price. You can then draw.

<img src="setup.png" width="420" alt="The form for the Twelve Data key">

The label on the chart shows where the price comes from and how old it is.

| Label | Meaning |
| --- | --- |
| **Live · 3s** | Prices are streaming. The last one is 3 seconds old. |
| **Every 2 min · 40s** | No stream. The app asks for a price every two minutes. |
| **Waiting for a price** | Connected, but there is no fresh price yet, for example while the market is closed. |
| **No price** | No fresh price could be loaded. The app keeps trying every two minutes. |
| **Demo** | Fictional prices. |

Twelve Data lists XAU/USD as a commodity trial symbol. Available history and streaming access depend on your account and current plan. Check [XAU/USD coverage](https://twelvedata.com/exchanges/commodity) and the [WebSocket plan information](https://support.twelvedata.com/en/articles/5194610-websocket-faq) before choosing a subscription. Gold Radar uses your existing key and does not make purchases or change your plan.

Prices requested every two minutes can miss brief moves. While the gold market is closed, the chart still loads, but there is no fresh price and no alert. The demo works at any time.

Your key stays in memory during the session and is sent only to Twelve Data, so you enter it again after a restart. Your live drawings come back then. They are saved in `data/drawings.json` in the project folder. If the price is on the other side of a level than before, the alert comes with the first new price. A move that came and went while the app was closed is missed. MACD trades and demo drawings last for one session. Colours, sounds and timeframe are remembered in your own browser.

## SNR: the chart

**Draw**

- **Zone:** click one corner, then the opposite one. Put the right edge after the newest candle, because a zone alerts until its right edge.
- **Line:** click the price.
- **Risk/reward:** click your entry, then your stop loss. Below the entry is a long trade, above is a short one. The take profit is added at 1 : 1.5.
- **Without the buttons:** click an empty spot on the chart for a wheel with timeframes and drawing tools. Hold still to read a price, then choose **Draw line** to put an alert there.

**Change**

Click the border of a drawing to select it. Drag an edge, a corner or the whole thing. **Delete** removes it and **Done** closes it. **Esc** and the **Delete** key work too.

**Zones and lines**

- Each one alerts once. A used zone turns white, a used line fades.
- **Rearm** makes a used zone ready again. If the price is still inside, it waits until the price has left.

**Risk/reward tool**

- **Auto-fit** keeps the right edge ten candles ahead of the newest one, until the price reaches the stop loss or the take profit. It only ever gets wider. **Stop auto-fit** switches it off for that tool.
- **Locked 1:1.5** keeps the ratio while you drag. Click it to unlock, then each level moves separately.

**Beside the chart**

- **Auto reminder** sounds at every new candle after an alert. Choose 1, 3 or 5 minutes.
- **Breakout levels** shows or hides the levels found by the algorithm on the 1m, 5m and 15m charts. A dashed line means the price has closed beyond it.
- **Breakout alerts** tells you when the price has moved away from a broken level and comes back to it. It looks at finished 1m candles and alerts once.

The two buttons at the right end of the tools open the small window and the full screen. In Chrome and Edge, the small window is an overlay: it stays on top of other programs, and alerts pop up in it with a green frame. Keep it open, because a browser does not let a page open it by itself. Other browsers open a normal window.

## MACD

The scanner looks for MACD setups with the 52 and 104 period moving averages on nine timeframes. **All timeframes** lists what is still missing on each. Click one to open its chart.

A new setup appears under **Forming**. **Valid** watches it for the entry and **Skip** removes it. **Took it** turns it into a trade: type how many points away your stop is, and the app follows it at the stop, the break-even point and the target.

**Remind me before the candle closes** works for any timeframe. The times, the near-zero level and a **Practice setup** are under **MACD settings**. The practice setup lets you try every step without a real signal.

## Settings

- **Prices:** the current source, and **Connect** or **Disconnect**.
- **Chart colours:** every colour on the chart. **Standard** puts one back, **Reset all** all of them.
- **What starts the auto reminder:** zones, lines and breakouts.
- **Alerts:** sound on or off, one of four sounds for alerts and for reminders, and desktop notifications. Click a sound to hear it.
- **Levels from TradingView:** see the [drawing guide](TRADINGVIEW.md).

Gold Radar only watches and alerts. It does not place trades or connect to a brokerage account. The Android app and its notification service are not part of this release.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| Python was not found | Install Python and reopen the terminal. On Windows try `py -3 --version`. |
| Port 8765 is in use | Gold Radar is already running, or another program uses the port. See [Start from a terminal](#start-from-a-terminal). |
| The provider rejected this key | Check that you copied the whole key, and your XAU/USD access on Twelve Data. |
| The request limit was reached | Wait a minute and connect again. Each connection uses several credits of your plan. |
| Waiting for a price, or No price | Gold does not trade at weekends. Use the demo until the market opens again. On a weekday, check your internet connection. |
| Every 2 min instead of Live | Install the package for streaming prices ([how](#connect-live-market-data)) and check that your plan includes WebSocket access. |
| Gold Radar has stopped | Start it again. The terminal window has to stay open. |
| The phone shows nothing | Check that both devices use the same Wi-Fi and that the firewall allows Python on private networks. Type the whole address, with the code. Guest Wi-Fi often blocks this. |
| No sound | Click anywhere on the page once. Browsers only allow sound after that. |
