# NBA paper study

2026-12-14T09:04:57.197842+00:00 · In progress · Ends 2027-01-14T09:10:00+00:00

Inconclusive. No settled paper trades.

| Metric | Value |
|---|---:|
| Samples | 2 |
| Unique games priced | 28 |
| Eligible two-leg quotes | 107 |
| Positive after fees alone | 0 |
| Positive after fees and slippage | 0 |
| Confirmed paper trades | 0 |
| Settled | 0 |
| Settled net P&L | $0.0000 |
| Return on settled cost | N/A |

Each sample checks NBA moneylines by teams and date. Ten contracts per side, one trade per game.
Both best asks must have size 10 and price at least $0.10. Reads must complete within three seconds.
Polymarket book timestamps must be within 90 seconds. Kalshi book age is unknown.
We model Kalshi's 7% quadratic fee rounded up to cents, Polymarket's quoted quadratic fee and $0.01 slippage per contract per side.
Positive trades require a second profitable quote after two seconds. The second price sets cost.
Settlement uses each exchange's own payout. Cancellation rules can differ.
Sampling misses short opportunities. Fills and simultaneous execution are assumptions.
No funds, order submissions or live returns. See study.json for skips and trades and observations.jsonl for snapshots.
