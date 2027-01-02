# Optional TradingView drawings

Gold Radar's live chart uses your own Twelve Data connection. The TradingView option is independent. You can open a saved TradingView chart in your browser and import a local JSON file containing the levels that you want Gold Radar to monitor.

Gold Radar processes your local drawing file and watches those levels against its own market data feed. It does not authenticate to TradingView or automatically read the drawings from the browser session. TradingView's standard chart data CSV export does not include manually drawn rectangles and horizontal levels.

## Set up a chart

1. Open TradingView using your own browser session and choose the chart you want to reference.
2. Copy the ordinary chart URL, such as https://www.tradingview.com/chart/ . If you choose a saved layout, copy its chart link without query parameters or fragments.
3. In Gold Radar, open **Settings**, paste the link under **Levels from TradingView** and select **Save link**. **Open** then takes you to your chart.
4. Use the following format to record the rectangles and horizontal lines you want Gold Radar to watch. Save the file on your own computer as a JSON file.

Example using fictional prices for the offline replay:

```json
{
  "drawings": [
    {"id": "my-zone-1", "type": "rectangle", "low": 2503, "high": 2504},
    {"id": "my-level-1", "type": "horizontal_line", "price": 2505}
  ]
}
```

You can give a rectangle an optional time window using `"active_from": "2026-01-01T12:00:00Z"` and `"active_until": "2026-01-01T13:00:00Z"`. Use timestamps with an explicit timezone. Rectangle highs must be above their lows. Prices are expressed in USD per troy ounce.

5. In the same place, select **Load** and choose your file. Load it again after every change. Keep the same drawing IDs between edits, so the dashboard can recognise which alerts match the previous file. If you connect Twelve Data, use prices relevant to the current market and wait for the first live quote.

## Reload behaviour

- A newly imported drawing creates an alert in Gold Radar's current replay or live mode.
- An unchanged drawing keeps its state, so a used one stays used.
- A changed drawing is armed again using the current price.
- Moving an imported drawing on the Gold Radar chart keeps its original file ID. Reloading the file restores that drawing's file geometry. Update the file if you want the new location to persist across reloads.
- A drawing removed from the file is removed from the imported-alert collection. Existing drawings created independently in Gold Radar are preserved.
- Gold Radar rejects an invalid file as a whole. You can correct the file and reload it again. A new rectangle containing the current market price or a horizontal line placed exactly on the current price cannot be armed yet.
- You can have up to 20 rectangles and 20 lines, including drawings made directly on the dashboard. An empty drawing list clears the imported drawings in the current mode.

The replay and live alert collections are separate. Your chart link and imported drawings are held by the local process for that session. Keep your own JSON file if you wish to load the same drawings after restarting.

## Reference

- [TradingView policies](https://www.tradingview.com/policies/)
- [TradingView chart-data export and script plots](https://www.tradingview.com/pine-script-docs/faq/indicators/)

The drawing JSON format is a Gold Radar local file format. You provide its contents from your own chart levels.
