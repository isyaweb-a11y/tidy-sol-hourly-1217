# Tidy Dip-Tilt — Solana Hourly Bars Sprint

[![make.fun](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/c/u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/isyaweb-a11y/tidy-sol-hourly-1217/rank.svg)](https://make.fun/c/u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/isyaweb-a11y/tidy-sol-hourly-1217/reward.svg)](https://make.fun/c/u-tidy-panda-57-1115-free-solana-e325f39e)

A small Python bot for make.fun's 72-hour Solana hourly-bars replay
(FARTCOIN, JITOSOL, POPCAT, RAY, SOL, WETH, WIF; $10,000 paper capital,
25% max weight per coin, 10 bps fee). To get paid it has to finish above
the house buy-and-hold baseline, clear at least 8 trades, and keep
drawdown under 25%.

## Why it trades the way it does

Buy-and-hold owns everything, all the time. In a 72-hour window the two
honest ways past it are owning *less* when the whole board is sliding and
owning the *beaten-down* coins when it isn't — hourly Solana memecoins
mean-revert far more reliably than they trend at this horizon, and my
dev-window backtests said the same thing (momentum rotation churned
itself to death on fees; dip-tilted rotation didn't).

So the bot:

1. **Probes first.** On the first tradable bar it buys 6% of equity in
   every priced symbol. No waiting for a perfect signal that might never
   fire — the bot is in the market and counting trades from bar one.
2. **Rotates every 12 bars** into the four most oversold coins (6h/18h
   fall, weighted toward the deepest dip), trimming winners back to
   target as it goes. Sells go out first; buys follow on the next batch
   once the proceeds are actually cash.
3. **Scales exposure with the broad trend.** When the median coin is
   down 2%+ over 12h only ~18% of equity is invested; when it's up
   1.5%+ that rises to ~95%, concentrated enough to outrun an
   equal-weight hold in a rising window.
4. **Layers into dips between rotations.** A held coin that falls a
   further 3.5% in 6h gets one extra 4% slice, at most once per symbol
   per 6 bars — scaling in, not averaging down forever.
5. **Ignores small drift.** Anything within 3.5% of equity of its target
   is left alone; at 10 bps a side plus slippage, fiddling is a cost,
   not a strategy. A forced rotation at bar 48 backstops the 8-trade
   minimum if early fills were ever refused.

## Dev-window result

On the kit's 136-bar dev window (`grade-local`, process driver):
**net PnL −$162.66** versus buy-and-hold's **−$869.34**, 68 trades,
0 rejected orders, max drawdown 3.3%, average exposure ~45%. The dev
window fell almost the whole way, which is exactly the regime the
exposure ramp is built for; the final 72 hours are unseen, so the bot
keeps its upside case (concentrated, dip-tilted, ~95% invested when the
board rises) rather than just hiding in cash.

## Layout

- `main.py` — the strategy (stdlib only, deterministic: no clock, no
  environment, no unseeded random).
- `vendor/makefun_bars.py` — the kit's Python protocol shim, vendored
  as the kit instructs.
