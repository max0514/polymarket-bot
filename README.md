# NBA paper study

2026-12-18T02:58:58.711536+00:00 · In progress · Ends 2027-01-14T09:10:00+00:00

Inconclusive. No settled paper trades.

| Metric | Value |
|---|---:|
| One-second attempts | 19763 |
| Ticks with eligible quotes | 19294 |
| Unique games priced | 66 |
| Eligible two-leg quotes | 230456 |
| Positive after fees alone | 1 |
| Positive after fees and slippage | 0 |
| Confirmed paper trades | 0 |
| Settled | 0 |
| Settled net P&L | $0.0000 |
| Return on settled cost | N/A |

Each sample checks NBA moneylines by teams and date. Ten contracts per side, one trade per game.
Both best asks must have size 10 and price at least $0.10. Reads must complete within one second.
Polymarket book timestamps must be within two seconds. Kalshi book age is unknown.
We model Kalshi's 7% quadratic fee rounded up to cents, Polymarket's quoted quadratic fee and $0.01 slippage per contract per side.
Positive trades require a second profitable quote on the next tick (0.5–1.5 seconds later). The second price sets cost.
Settlement uses each exchange's own payout. Cancellation rules can differ.
Sampling misses short opportunities. Fills and simultaneous execution are assumptions.
No funds, order submissions or live returns. See study.json for skips and trades and windows.jsonl for timing and gaps.
Quotes include the initial pilot observations in observations.jsonl. Subsequent positive quotes are in signals.jsonl.
Scheduled test windows target one tick per second. Runner delays and stale books reduce coverage.
