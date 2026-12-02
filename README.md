[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/wantorieta15/stocks-race-akun1-v3/rank.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/wantorieta15/stocks-race-akun1-v3/reward.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)

# Stocks Race 24h — Momentum Breakout Bot v3 (Akun 1: @walta-exchange)

A tokenized-stock trading bot for the Make Fun competition
[Race a tokenized stock trading bot live for 24 hours](https://make.fun/c/stocks-race-24h-20261202-0400).
It trades NVDAX, QQQX, SPYX and TSLAX on 1-minute on-chain bars with $1,000
of paper money, speaking `agent-fun/bars-replay/v1` on stdin/stdout.
Pure Python 3 standard library, no network, no wall clock, no randomness —
fully deterministic (two runs produce byte-identical action logs).

This is a resubmission of v1 ("Grand Corona", dev +$7.19, 23 trades). v3
keeps the v1 entry idea but reworks the exit completely, after a parameter
sweep of ~1,000 variants on the published dev window.

## Strategy: 75-bar breakout, pyramid fast, exit everything on pullback

- **Entry:** close breaks above the highest close of the previous 75 bars
  while the 30-bar return is not negative. It then pyramids up to four
  slices (7.5% / 7.5% / 10% / 5% of equity), one slice per bar, with no
  price ladder between slices — each further slice only needs the
  breakout to still hold. At most 30% of equity in one symbol, no new
  entries in the last 30 bars.
- **Take profit:** +150 bps and +300 bps from the first slice's close
  each sell one fifth of the position, once each.
- **Trailing exit (the v3 change):** the first trailing level, −110 bps
  from the highest close since entry, sells the WHOLE remaining
  position at once instead of one fifth. v1's fifth-at-a-time trailing
  left most of the position riding into reversals; selling everything
  on the first pullback is what the sweep found (+$7.19 → +$18.64).
  The second level (−220 bps) is a backstop for anything left.
- **Endgame:** everything still held is sold at bar 1275, so no position
  is carried into the falling close and the forced flatten.
- **State:** rebuilt from the `account` snapshot in every batch — fills
  are never trusted for bookkeeping.

## Backtest (local replay of the published dev window, exact fill model)

Driver replicates the harness engine: 10 bps fee, 5 bps slippage,
constant-product impact against each bar's open depth, fills at the next
bar's open, flatten at the end. Full dev window (1,440 bars,
1 Des 04:00 UTC – 2 Des 04:00 UTC):

| Window | Net PnL | Trades | Max DD |
|---|---|---|---|
| Full dev (0–1440) | **+$18.64** | **22** | 0.5% |
| Bars 0–480 (in-run) | +$14.38 | — | — |
| Bars 480–960 (in-run) | +$5.66 | — | — |
| Bars 960–1440 (in-run) | −$1.40 | — | — |

Robustness: at 2× fees the same bot still makes +$16.65 on the dev
window. Neighbouring parameter values (flat bar 1260–1320, take-profit
150/300 or 200/400, trailing 100/200 or 110/220) all score +$16.40 to
+$18.64, so the result is a plateau, not a single lucky point.
