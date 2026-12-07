# STRATEGY.md — BTC Ledger bot

Causal, adaptive cross-sectional momentum bot trading ETH, SOL and RAY
against BTC on 15-minute candles. It uses only candles it has already
seen plus its own state. It never hardcodes a schedule, never fits to a
specific window, and never reads any file or the network at runtime.

## Signals (all integer arithmetic, no floats, no randomness)

Per asset, from its close prices so far:

- **24-step return** (`r24`): the return over the last 24 closes (6h), in
  basis points.
- **8-step return** (`r8`): the return over the last 8 closes (2h), in bps.
- **Volatility**: mean absolute 1-step return over the last 24 closes, in
  bps.
- **Signal**: `r24 / volatility` (×100). A risk-adjusted momentum score.

## Entries

Buy an asset only when ALL of these hold:

1. Signal ≥ 200 (the 6h return is at least twice the typical 15-minute
   move).
2. `r24` ≥ +200 bps (+2%) — a real 6h move, not a drift.
3. `r8` ≥ +100 bps (+1%) — a *fast* breakout. This is the filter that
   matters most: in the flat first half of the practice window, slow
   drifts with a high risk-adjusted score repeatedly triggered entries
   that lost to fees; requiring a fast 2h breakout removed them.
4. The asset is not in cooldown (6 steps after a sell) and the equity
   drawdown guard is not paused.
5. At most 2 positions open. The asset's signal must be at least as
   strong as every other asset we do *not* already hold, so capital goes
   to the strongest open trend.

Size: 60% of estimated total holdings when the signal is ≥ 300, else
40%, capped by the BTC actually available (spend must fit the estimated
BTC balance minus buys already waiting to fill; if under 20% is
affordable, no buy). Buys fill at the next candle's open with the 0.3%
fee, so the bot tracks its own pending orders and only counts a fill
when the asset's next line closes exactly one step after the decision.

## Exits

Sell 100% of a position when any of these fires:

- **Momentum reversal**: `r24` falls below −100 bps.
- **Trailing stop**: the close falls 5% below the highest close seen
  since entry.
- **Equity drawdown guard**: estimated equity falls 5% below its peak
  while holding. The guard is edge-triggered (it fires once, when equity
  first crosses the line) and pauses new entries for 12 steps — a
  level trigger would lock the bot out forever, because a bot sitting
  flat in BTC stays below an old peak indefinitely.

Exits are deliberately slow. A 15-minute pullback is noise (typical step
volatility is ~0.3–0.5%), and every round trip costs 0.6% in fees. On the
practice window an early version with tight exits made 20–29 trades and
finished below 1.0 BTC; the current version makes 4.

## What it does NOT do

- No hardcoded trade schedule and no fitting to the practice window: the
  parameters are round values (2% / 1% / 5%) chosen for stability across
  the first-half / second-half split, not for the peak full-window score.
- No leverage, no shorting, no reading of high/low (information only) or
  volume (always 0).
- No use of future candles: every decision uses closes up to and
  including the line being answered.

## Practice-window backtest (kit's exact-rules replay)

- Full window (288 steps, 1–4 Dec 2026): score **1.0431 BTC**,
  final **1.0646 BTC**, worst drawdown **2.02%**, **4 trades**.
- Momentum baseline on the same window: score 0.6209 BTC, final
  0.7880 BTC, drawdown 21.20%, 440 trades.
- Walk-forward: first half score 0.9884 BTC (1 trade, roughly
  breakeven in a flat market), second half 1.0395 BTC (2 trades,
  captures the late rally). The strategy is weakest in flat,
  range-bound markets, where it mostly stays out — by design.

## Weaknesses (honest)

- Single-window backtest: the practice window has one regime change
  (flat, then a sharp late rally). A final window that trends down, or
  chops the whole time, would likely score near or below 1.0.
- Entries need a confirmed breakout, so the first ~2% of a fast rally is
  always missed.
- It holds through pullbacks up to the 5% trailing stop, so a sharp
  reversal can cost several percent before the exit fills.
- The drawdown guard only protects open positions; a gap down between
  the signal close and the next open cannot be avoided.
