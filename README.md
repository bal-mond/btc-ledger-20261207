# BTC Ledger Bot

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/bal-mond/btc-ledger-20261207/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/bal-mond/btc-ledger-20261207/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A causal, adaptive trading bot for the [BTC Ledger](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
competition on [make.fun](https://make.fun). It starts with 1 BTC of paper
money and trades ETH, SOL and RAY against BTC on 15-minute candles,
scored on final BTC × (1 − worst drawdown).

## How it works

Cross-sectional momentum, with a fast-breakout filter: it buys the
strongest asset only when its 6h return is at least +2% *and* its 2h
return at least +1%, sizes 40–60% of holdings, holds through noise with
a 5% trailing stop, and sells on a genuine reversal or a 5% equity
drawdown guard. See [STRATEGY.md](STRATEGY.md) for the full write-up.

## Run

```sh
python3 main.py   # reads candle lines on stdin, answers one JSON decision per line
```

Python 3.13, standard library only. No network, no files read at runtime,
fully deterministic.

## Practice-window backtest

| | Score (BTC) | Final (BTC) | Worst drawdown | Trades |
|---|---|---|---|---|
| This bot | 1.0431 | 1.0646 | 2.02% | 4 |
| Momentum baseline | 0.6209 | 0.7880 | 21.20% | 440 |

Practice scores do not count toward places; the final window (11–14 Dec
2026) is recorded after entries close.
