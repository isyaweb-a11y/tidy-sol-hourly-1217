"""Tidy dip-tilt rotation for the Solana hourly bars sprint.

Idea, in one breath: buy-and-hold owns every coin all the time, so the only
ways past it in 72 hours are owning less when the whole board is sliding and
owning the beaten-down coins when it is not. This bot therefore

* opens with a small probe in every symbol on the first tradable bar
  (hello / batch / orders / bar protocol via the vendored shim) -- the
  anti-zero-trade guarantee starts there, never with a signal that may
  never fire;
* every 12 bars ranks symbols by how far they have fallen over 6h/18h
  (buy-the-dip tilt, layered rather than all-in) and targets the four
  most oversold, weighted toward the deepest dip;
* scales total exposure with the broad 12h trend: roughly 20% invested
  when the median coin is down 2%+ over 12h, rising to about 95% when it
  is up 1.5%+, so a falling window mostly sits in cash while a rising
  one is concentrated enough to outrun an equal-weight hold;
* between rebalances, adds one extra layer to a held coin that drops a
  further 3% in 6h (dip scaling), at most once per symbol per 6 bars;
* trims anything that has run far above its target, which is how dip
  profits get harvested into the next rotation.

Deterministic, stdlib only, no clock / env / random. Orders decided on a
bar fill at the next bar's open; a sell's proceeds cannot fund a buy in
the same reply, so rebalance buys are queued for the following batch.
"""

import os
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars  # noqa: E402

SLIP_BPS = 300          # wide enough to fill, tight enough to refuse a gap
PROBE_FRAC = 0.06       # first bar: 6% of equity in each symbol
REBALANCE_EVERY = 12    # bars between rotations
TOP_N = 4
RANK_WEIGHTS = (0.40, 0.30, 0.20, 0.10)
EXPOSURE_LO = 0.18
EXPOSURE_HI = 0.95
TRIM_BAND = 0.035       # ignore target drift under 3.5% of equity (fees!)
DIP_ADD_DROP = -0.035   # extra layer after a further 3.5% 6h drop
DIP_ADD_FRAC = 0.04

history = {}            # symbol -> list of closes (ints, price_scale units)
pending_buys = None     # {symbol: target_frac} queued after a sell batch
last_dip_add = {}       # symbol -> seq of last layered add
started = False
trade_count = 0


def _ret(symbol, bars):
    """Return over the last `bars` closes, or 0.0 without enough history."""
    closes = [c for c in (history.get(symbol) or []) if c]
    if len(closes) < 2:
        return 0.0
    back = closes[max(0, len(closes) - 1 - bars)]
    if not back:
        return 0.0
    return closes[-1] / back - 1.0


def _targets(state):
    """Target weight per symbol for this rotation."""
    symbols = [s["symbol"] for s in state.hello["symbols"]
               if state.close(s["symbol"]) is not None]
    if not symbols:
        return {}
    # Dip score: deeper 6h/18h fall ranks first.
    score = {s: -(0.55 * _ret(s, 6) + 0.45 * _ret(s, 18)) for s in symbols}
    ranked = sorted(symbols, key=lambda s: (-score[s], s))
    broad = statistics.median(_ret(s, 12) for s in symbols)
    # Exposure ramp on the broad trend: -2% -> LO, +1.5% -> HI.
    t = min(1.0, max(0.0, (broad + 0.02) / 0.035))
    exposure = EXPOSURE_LO + (EXPOSURE_HI - EXPOSURE_LO) * t
    cap = state.hello["caps"]["max_weight_bps"] / 10000.0
    want = ranked[:TOP_N]
    weights = RANK_WEIGHTS[:len(want)]
    total_w = sum(weights)
    return {s: min(cap, exposure * w / total_w)
            for s, w in zip(want, weights)}


def _buy_orders(state, targets):
    """Buys that lift held weights toward targets, cash permitting."""
    global trade_count
    orders = []
    cash = state.cash
    min_notional = int(state.hello["fees"]["min_notional_quote_units"])
    for symbol in sorted(targets):
        held = state.positions.get(symbol)
        current = state.value(symbol, held.qty) if held else 0
        want = int(targets[symbol] * state.equity)
        spend = min(want - current, cash, state.weight_room(symbol))
        if want - current > TRIM_BAND * state.equity and spend >= min_notional:
            orders.append({"side": "buy", "symbol": symbol,
                           "notional_quote_units": spend,
                           "max_slippage_bps": SLIP_BPS})
            cash -= spend
            trade_count += 1
    return orders


def _sell_orders(state, targets):
    """Sells that cut held weights down toward targets (0 = exit)."""
    global trade_count
    orders = []
    for symbol in sorted(state.positions):
        held = state.positions[symbol]
        current = state.value(symbol, held.qty)
        want = int(targets.get(symbol, 0.0) * state.equity)
        if current - want > TRIM_BAND * state.equity and current > 0:
            qty = held.qty if want == 0 else held.qty * (current - want) // current
            if qty > 0:
                orders.append({"side": "sell", "symbol": symbol, "qty": qty,
                               "max_slippage_bps": SLIP_BPS})
                trade_count += 1
    return orders


def on_batch(state, batch):
    global pending_buys, started
    for info in state.hello["symbols"]:
        symbol = info["symbol"]
        history.setdefault(symbol, []).append(state.close(symbol))
    if state.warming_up:
        return []

    seq = batch["seq"]
    first_tradable = seq - state.warmup_bars

    # Queued buys from a sell batch land now that proceeds are cash.
    if pending_buys is not None:
        targets, pending_buys = pending_buys, None
        return _buy_orders(state, targets)

    # Bar one: probe every priced symbol. Guaranteed trades, and every
    # later rotation is measured against a real position, not a hope.
    if not started:
        started = True
        targets = {s["symbol"]: PROBE_FRAC for s in state.hello["symbols"]
                   if state.close(s["symbol"]) is not None}
        return _buy_orders(state, targets)

    # Rotation every 12 bars: sell first, buy on the next batch. The
    # trade-count fallback is belt and braces for the 8-trade guardrail:
    # probes alone nearly clear it, but if fills were refused early a
    # forced rotation at bar 48 guarantees the bot never sits idle.
    forced = first_tradable >= 48 and trade_count < 10
    if first_tradable > 0 and (first_tradable % REBALANCE_EVERY == 0 or forced):
        targets = _targets(state)
        sells = _sell_orders(state, targets)
        if sells:
            pending_buys = targets
            return sells
        return _buy_orders(state, targets)

    # Layered dip add between rotations: one extra slice into a held
    # coin that just fell another 3% over 6h, capped by the weight cap.
    adds = {}
    for symbol in sorted(state.positions):
        if _ret(symbol, 6) <= DIP_ADD_DROP and \
                seq - last_dip_add.get(symbol, -99) >= 6:
            held = state.positions[symbol]
            current = state.value(symbol, held.qty)
            adds[symbol] = current / state.equity + DIP_ADD_FRAC \
                if state.equity else 0.0
            last_dip_add[symbol] = seq
    if adds:
        return _buy_orders(state, adds)
    return []


if __name__ == "__main__":
    makefun_bars.run(on_batch)
