#!/usr/bin/env python3
"""BTC Ledger bot: causal, adaptive cross-sectional momentum vs BTC.

Reads one 15-minute candle line per asset (ETH/SOL/RAY, quoted in pBTC) on
stdin and answers one JSON decision per line. Standard library only, fully
deterministic (integer arithmetic throughout, no randomness, no wall clock,
no file or network access at runtime).

Strategy (see STRATEGY.md for the full write-up):
  * Per asset, risk-adjusted momentum over the last 24 closes (6h):
    signal = 24-step return / mean absolute 1-step return.
  * Buy the strongest asset(s) only when the signal is clearly positive,
    the 6h return is at least +2% AND the 2h return at least +1% (a fast
    breakout, not a slow drift), and the asset is not in cooldown; at most
    2 positions, sized 40-60% of estimated total holdings, scaled by
    signal strength and capped by available BTC.
  * Sell 100% on a genuine reversal of the 6h return, on a 5% trailing
    stop from the peak close since entry, or on the equity drawdown guard.
  * Equity drawdown guard: if estimated equity falls 5% below its peak,
    sell everything and pause new entries for 12 steps.
  * Cooldown of 6 steps after a sell before re-entering the same asset, to
    cut fee churn (0.3% per trade, min 20% size).

The bot tracks its own ledger estimate (BTC balance, quantities, pending
orders) the same way the replay engine does, so its sizing never asks for
more BTC than it holds and never sells a position it does not hold.
"""

import json
import sys

STEP_MS = 15 * 60_000
PBTC = 10 ** 12
START_PBTC = 10 ** 12
FEE_NUM = 9970
FEE_DEN = 10000

# --- Strategy parameters (robust round values; see STRATEGY.md) ---
W_LONG = 24        # long momentum window, in closes (6h)
W_SHORT = 8        # short momentum window, in closes (2h)
W_VOL = 24         # volatility window, in closes
ENTER_SIG = 200    # min signal (x100) to enter: 24-step return / mean |step ret|
ENTER_R24_MIN = 200  # min 24-step return to enter, in bps (2.00%)
ENTER_R8_MIN = 100   # min 8-step return to enter, in bps (1.00%)
EXIT_R24_BPS = -100  # sell when the 24-step return falls below this (bps)
TRAIL_BPS = 500    # trailing stop: sell when close is 5% below peak since entry
COOLDOWN = 6       # steps after a sell before re-entering the same asset
PAUSE_STEPS = 12   # steps with no new entries after the drawdown guard fires
DD_GUARD_BPS = 500  # equity drawdown guard: 5% below peak -> sell all
MAX_POSITIONS = 2
BUY_PCT_STRONG = 60
BUY_PCT_BASE = 40
STRONG_SIG = 300   # signal (x100) at/above which the strong size applies

HOLD = {"action": "hold"}
ASSETS = ("ETH", "SOL", "RAY")


def after_fee(x):
    return (x * FEE_NUM) // FEE_DEN


class AssetState:
    __slots__ = ("closes", "qty", "pending", "entry_peak", "last_sell_step")

    def __init__(self):
        self.closes = []          # close prices (pBTC ints), oldest first
        self.qty = 0              # units held, in 1e-12 units
        self.pending = None       # (side, t_decided, amount) or None
        self.entry_peak = 0       # highest close seen while holding
        self.last_sell_step = -10 ** 9


class Bot:
    def __init__(self):
        self.assets = {a: AssetState() for a in ASSETS}
        self.btc = START_PBTC     # estimated BTC balance (pBTC)
        self.latest = {}          # asset -> latest close
        self.t0 = None
        self.step = 0
        self.equity_peak = START_PBTC
        self.pause_until = -1
        self.guard_on = False

    # -- ledger estimate -------------------------------------------------
    def equity(self):
        e = self.btc
        for a, st in self.assets.items():
            if st.qty > 0:
                e += (st.qty * self.latest[a]) // PBTC
        return e

    def pending_buy_spend(self):
        return sum(st.pending[2] for st in self.assets.values()
                   if st.pending is not None and st.pending[0] == "buy")

    # -- signals (integer fixed point; returns in bps, signal x100) -------
    def ret_bps(self, closes, n):
        """Return over the last n closes, in basis points."""
        if len(closes) <= n:
            return None
        return (closes[-1] * 10000) // closes[-1 - n] - 10000

    def mean_abs_step_bps(self, closes, n):
        """Mean absolute 1-step return over the last n steps, in bps."""
        if len(closes) <= n:
            return None
        total = 0
        for i in range(len(closes) - n, len(closes)):
            total += abs((closes[i] * 10000) // closes[i - 1] - 10000)
        return total // n

    def signal(self, st):
        """Risk-adjusted momentum x100, or None while warming up."""
        closes = st.closes
        if len(closes) <= W_LONG:
            return None
        r24 = self.ret_bps(closes, W_LONG)
        vol = self.mean_abs_step_bps(closes, W_VOL)
        if vol is None or vol <= 0:
            return None
        return (r24 * 100) // vol

    # -- pending-order settlement ----------------------------------------
    def settle_pending(self, asset, t, open_price):
        """A pending order filled at this candle's open iff this is the very
        next step after the decision; otherwise it was rejected (no candle)."""
        st = self.assets[asset]
        p = st.pending
        if p is None:
            return
        side, t_dec, amount = p
        st.pending = None
        if t != t_dec + STEP_MS:
            return  # rejected: no candle at the next step; nothing changed
        if side == "buy":
            q = (after_fee(amount) * PBTC) // open_price
            if q > 0:
                self.btc -= amount
                st.qty += q
                st.entry_peak = open_price
        else:
            gross = (amount * open_price) // PBTC
            self.btc += after_fee(gross)
            st.qty -= amount
            if st.qty <= 0:
                st.qty = 0
                st.entry_peak = 0

    # -- decision ---------------------------------------------------------
    def decide(self, line):
        try:
            c = json.loads(line)
        except (ValueError, RecursionError):
            return HOLD
        if not isinstance(c, dict):
            return HOLD
        asset = c.get("asset")
        t = c.get("t")
        open_s, close_s = c.get("open"), c.get("close")
        if asset not in self.assets or type(t) is not int:
            return HOLD
        if not (isinstance(open_s, str) and open_s.isascii() and open_s.isdigit()
                and isinstance(close_s, str) and close_s.isascii() and close_s.isdigit()):
            return HOLD
        if len(open_s) > 20 or len(close_s) > 20:
            return HOLD
        if self.t0 is None:
            self.t0 = t
        self.step = (t - self.t0) // STEP_MS
        o, cl = int(open_s), int(close_s)
        st = self.assets[asset]

        self.settle_pending(asset, t, o)
        st.closes.append(cl)
        self.latest[asset] = cl
        if st.qty > 0 and cl > st.entry_peak:
            st.entry_peak = cl

        # Equity drawdown guard (checked on every line). It only fires while
        # holding positions, and only on the edge where equity first drops
        # 5% below its peak: a flat-in-BTC bot sits below an old peak
        # forever, so a level trigger would lock it out for the whole run.
        eq = self.equity()
        if eq > self.equity_peak:
            self.equity_peak = eq
        holding_now = any(s.qty > 0 for s in self.assets.values())
        guard = holding_now and eq * 10000 < self.equity_peak * (10000 - DD_GUARD_BPS)
        if guard and not self.guard_on:
            self.pause_until = self.step + PAUSE_STEPS
        self.guard_on = guard

        sig = self.signal(st)

        # --- exits first -------------------------------------------------
        # Exits are deliberately slow: a 15-minute pullback is noise (step
        # volatility is ~0.3-0.5%), so only a real reversal of the 6h return
        # or a 5% trailing stop gets us out. Tight exits whipsawed the bot
        # into 20+ fee-paying round trips on the practice window.
        if st.qty > 0:
            trail_hit = (st.entry_peak > 0
                         and cl * 10000 < st.entry_peak * (10000 - TRAIL_BPS))
            r24_now = self.ret_bps(st.closes, W_LONG)
            mom_exit = r24_now is not None and r24_now < EXIT_R24_BPS
            if guard or trail_hit or mom_exit:
                if st.pending is None:
                    q = st.qty
                    st.pending = ("sell", t, q)
                    st.last_sell_step = self.step
                    return {"action": "sell", "pct": 100}
                return HOLD

        # --- entries ------------------------------------------------------
        if guard or self.step < self.pause_until:
            return HOLD
        if st.qty > 0 or st.pending is not None:
            return HOLD
        if sig is None or sig < ENTER_SIG:
            return HOLD
        r24 = self.ret_bps(st.closes, W_LONG)
        r8 = self.ret_bps(st.closes, W_SHORT)
        if r24 is None or r24 < ENTER_R24_MIN:
            return HOLD
        if r8 is None or r8 < ENTER_R8_MIN:
            return HOLD
        if self.step < st.last_sell_step + COOLDOWN:
            return HOLD
        held = sum(1 for s in self.assets.values() if s.qty > 0)
        pending_buys = sum(1 for s in self.assets.values()
                           if s.pending is not None and s.pending[0] == "buy")
        if held + pending_buys >= MAX_POSITIONS:
            return HOLD
        # Cross-sectional filter: only enter when this asset is at least as
        # strong as the best other asset we do NOT already hold, so capital
        # goes to the strongest open trend rather than every passing asset.
        for other, ost in self.assets.items():
            if other == asset or ost.qty > 0:
                continue
            if ost.pending is not None and ost.pending[0] == "buy":
                continue
            osig = self.signal(ost)
            if osig is not None and osig > sig:
                return HOLD

        pct = BUY_PCT_STRONG if sig >= STRONG_SIG else BUY_PCT_BASE
        # Cap by affordable BTC: spend must fit the balance less pending buys.
        eq2 = self.equity()
        affordable = ((self.btc - self.pending_buy_spend()) * 100) // eq2 if eq2 > 0 else 0
        if affordable < 20:
            return HOLD
        if pct > affordable:
            pct = affordable
        spend = (eq2 * pct) // 100
        st.pending = ("buy", t, spend)
        return {"action": "buy", "pct": pct}

    def run(self):
        src = sys.stdin.buffer
        out = sys.stdout
        while True:
            raw = src.readline()
            if not raw:
                return
            line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
            out.write(json.dumps(self.decide(line), separators=(",", ":")) + "\n")
            out.flush()


if __name__ == "__main__":
    Bot().run()
