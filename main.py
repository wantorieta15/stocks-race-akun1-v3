#!/usr/bin/env python3
"""Stocks Race 24h -- Akun 1 v3 (@walta-exchange).

Momentum breakout bot for NVDAX / QQQX / SPYX / TSLAX on 1-minute bars,
$1,000 paper money, long only. Speaks agent-fun/bars-replay/v1 over
stdin/stdout: one JSON line in per batch, one reply out.

How it trades
-------------
* Entry: close breaks above the highest close of the previous 75 bars
  while the 30-bar return is not negative. It then pyramids up to four
  slices (7.5% / 7.5% / 10% / 5% of equity), one slice per bar, with no
  price ladder between slices -- every further slice only needs the
  breakout to still hold.
* Profit: each of the +150 bps and +300 bps levels (measured from the
  first slice's close) sells one fifth of the position, once each.
* Trend defence: the first trailing level, -110 bps from the highest
  close since entry, sells the WHOLE remaining position at once; the
  second level (-220 bps) is a backstop for anything left.
* Endgame: everything still held is sold at bar 1275, so no position is
  carried into the falling close and the forced flatten.
* No new entries in the last 30 bars. At most 30% of equity in one
  symbol. Position state is rebuilt from the `account` snapshot in
  every batch -- fills are never trusted for bookkeeping.

Only the standard library, no clock, no randomness, no network, no
environment reads: the same bars always produce the same orders. All
comparisons are integer cross-multiplication, so there is no float
drift between runs.
"""

import json
import sys

BPS = 10_000
BARS = 1_440
LOOKBACK = 75          # breakout window (bars)
TREND = 30             # trend check (bars)
TAIL = 30              # last bars with no new entries
FLAT_BAR = 1_275       # forced flatten bar
SLICE_BPS = (750, 750, 1_000, 500)   # equity share per pyramid slice
RUNG_BPS = (0, 0, 0, 0)               # rise above entry (bps) each slice needs
WEIGHT_CAP_BPS = 3_000                # max equity share per symbol
TAKE_BPS = (150, 300)                 # take-profit levels from entry
TRAIL_BPS = (110, 220)                # trailing levels from peak
EXIT_DENOM = 5                        # one fifth per take-profit level
QUOTE_PER_TOKEN = 1_000_000_000       # 10 ** (qty_scale + price_scale - quote_scale)


class SymbolBook:
    """Per-symbol state: close history, pyramid stage, entry, peak."""

    __slots__ = ("closes", "stage", "entry", "peak", "took", "trailed")

    def __init__(self):
        self.closes = []
        self.stage = 0
        self.entry = 0
        self.peak = 0
        self.took = [False, False]
        self.trailed = [False, False]

    def observe(self, close):
        self.closes.append(close)
        if self.stage and close > self.peak:
            self.peak = close

    def breakout(self):
        n = len(self.closes)
        if n <= LOOKBACK:
            return False
        now = self.closes[-1]
        if now < self.closes[-1 - TREND]:
            return False
        return now >= max(self.closes[-1 - LOOKBACK:-1])

    def exit_orders(self, qty):
        """Sell orders for freshly hit take-profit / trailing levels.

        Returns a list of quantities to sell, in order. A trailing hit
        sells everything still held (after any take-profit sells in
        this same batch); a take-profit hit sells one fifth.
        """
        if not self.stage or qty <= 0:
            return []
        close = self.closes[-1]
        part = qty // EXIT_DENOM
        if part <= 0:
            return []
        left = qty
        out = []
        for i, level in enumerate(TAKE_BPS):
            if not self.took[i] and close * BPS >= self.entry * (BPS + level):
                self.took[i] = True
                out.append(part)
                left -= part
        for i, level in enumerate(TRAIL_BPS):
            if not self.trailed[i] and close * BPS <= self.peak * (BPS - level):
                self.trailed[i] = True
                if left > 0:
                    out.append(left)
                    left = 0
        return out

    def reset(self):
        self.stage = 0
        self.entry = 0
        self.peak = 0
        self.took = [False, False]
        self.trailed = [False, False]

    def note_fill(self, close):
        self.stage += 1
        if self.stage == 1:
            self.entry = close
            self.peak = close


class Trader:
    """One Trader holds a book per symbol and answers each batch."""

    def __init__(self, hello):
        self.symbols = [s["symbol"] for s in hello["symbols"]]
        self.books = {name: SymbolBook() for name in self.symbols}
        self.min_notional = int(hello["fees"]["min_notional_quote_units"])
        self.next_id = 0

    def _sell(self, symbol, qty):
        self.next_id += 1
        return {"side": "sell", "client_id": "v3-s%d" % self.next_id,
                "symbol": symbol, "qty": str(qty),
                "max_slippage_bps": 100}

    def _buy(self, symbol, notional):
        self.next_id += 1
        return {"side": "buy", "client_id": "v3-b%d" % self.next_id,
                "symbol": symbol, "notional_quote_units": str(notional),
                "max_slippage_bps": 100}

    def on_batch(self, msg):
        seq = msg["seq"]
        present = set()
        for bar in msg["bars"]:
            name = bar["symbol"]
            present.add(name)
            self.books[name].observe(int(bar["c"]))
        held = {p["symbol"]: int(p["qty"]) for p in msg["account"]["positions"]}
        equity = int(msg["account"]["equity_quote_units"])
        orders = []
        for name in self.symbols:
            if name not in present:
                continue
            book = self.books[name]
            qty = held.get(name, 0)
            close = book.closes[-1]
            if seq == FLAT_BAR and qty > 0:
                orders.append(self._sell(name, qty))
                book.reset()
                continue
            for amount in book.exit_orders(qty):
                orders.append(self._sell(name, amount))
            if book.stage >= len(SLICE_BPS):
                continue
            if seq >= BARS - TAIL:
                continue
            if book.stage == 0:
                if not book.breakout():
                    continue
            else:
                if qty <= 0 or not book.breakout():
                    continue
                rung = RUNG_BPS[book.stage]
                if close * BPS < book.entry * (BPS + rung):
                    continue
            share = equity * SLICE_BPS[book.stage] // BPS
            headroom = equity * WEIGHT_CAP_BPS // BPS - qty * close // QUOTE_PER_TOKEN
            notional = share if share < headroom else headroom
            if notional < self.min_notional:
                continue
            orders.append(self._buy(name, notional))
            book.note_fill(close)
        return orders


def main():
    trader = None
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            trader = Trader(msg)
        elif kind == "batch":
            reply = {"type": "reply", "seq": msg["seq"],
                     "orders": trader.on_batch(msg)}
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
