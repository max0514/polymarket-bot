# Spec: Kalshi ↔ Polymarket Cross-Venue Arbitrage System

**Status:** Draft — derived from a grilling session, 2026-08-01
**Supersedes:** the ad-hoc arbitrage detection in the current dashboard
**Related:** `/tmp/polymarket-kalshi-arb-grilling-handoff.md` (full decision record, findings, and sources)

---

## Glossary

No project glossary existed, so this spec establishes one. These terms are used precisely throughout.

| Term | Meaning |
|---|---|
| **Venue** | Kalshi or Polymarket |
| **Series** | A Kalshi contract family, carrying structured settlement sources and a contract-terms URL |
| **Contract** | A single tradeable binary outcome on one venue |
| **Matched Pair** | Two contracts, one per venue, verified to settle identically |
| **Pair Registry** | The operator-approved set of Matched Pairs eligible for trading |
| **Leg** | One side of a Matched Pair trade |
| **Gross Edge** | `1 − p₁ − p₂` for a pair bought on both sides — before fees |
| **Fee Hurdle** | Combined per-contract venue cost, `(0.07 + θ_category) × p × (1−p)` |
| **Net Edge** | Gross Edge minus the Fee Hurdle |
| **Marginal Net Edge** | Net Edge on the *next* contract down the book, as opposed to the average |
| **Skew** | Freshness difference between the two venues' book snapshots |
| **Leg Failure** | Leg 1 fills; leg 2 does not fill, or fills partially |
| **Unwind** | Selling back a filled leg 1 after a Leg Failure |
| **Drift** | Venue balance imbalance accumulated through settlement |
| **Decision Record** | The logged evaluation of a candidate — accepted *or* rejected |
| **Risk Flag** | A precomputed boolean or budget the execution path reads without blocking |
| **Kill Tier** | L1 stop-entries · L2 exit-flagged · L3 flatten-all |

---

## Problem Statement

The operator wants to know whether a genuine, capturable arbitrage exists between Kalshi and
Polymarket, and cannot currently find out.

The existing system detects and logs "opportunities," but it cannot produce an answer, for two
structural reasons:

1. **It cannot say no.** Fees are applied as a proportional haircut on a quantity that is already
   non-negative, so no detected opportunity can ever be marked unprofitable. Every result is
   positive by construction.
2. **It has no denominator.** Only detected opportunities are persisted; every candidate that was
   evaluated and rejected is discarded. A base rate cannot be computed from a numerator alone.

The consequence is an accumulating archive of gross-of-fees signals that resemble evidence but cannot
settle the question. Meanwhile the real cost of trading is roughly thirty times the configured
detection threshold, so the archive is very likely dominated by trades that would lose money.

Separately, the operator has no way to distinguish a genuine mispricing from a resolution-risk
premium — and on these two venues those look identical from the price alone.

## Solution

A system that reaches a defensible verdict, and can trade on it if the verdict is positive.

It restricts itself to **Matched Pairs on single-fact events** — outcomes so mechanically determinable
that every source reports them identically — and holds both legs to settlement rather than trading
convergence. It prices every candidate against the real, price-dependent fee curve on both venues,
sizes to the point where the marginal contract stops being profitable, and **records every evaluation
whether or not it trades**.

That decision log is the deliverable. After a defined observation window it answers, with a base rate
rather than anecdotes: how often does a positive Net Edge appear, at what size, in which price bands,
and does it survive real execution.

The trading path exists to test the log's honesty — a signal that cannot be filled is not a signal.

## User Stories

### Reaching the verdict

1. As a researcher, I want every evaluated candidate persisted with its computed Net Edge, so that I can compute a base rate rather than count anecdotes.
2. As a researcher, I want rejected candidates stored with an explicit rejection reason, so that I can tell "no opportunity existed" apart from "the system filtered it out."
3. As a researcher, I want the fee breakdown stored per candidate, so that I can re-run the analysis under a different fee schedule without recollecting data.
4. As a researcher, I want Net Edge bucketed by leg price, so that I can confirm or refute the prediction that this strategy only works in the tails.
5. As a researcher, I want to replay a recorded event log through the decision logic deterministically, so that a backtest and a regression test are the same artifact.
6. As a researcher, I want the replay to produce byte-identical results across runs, so that a changed result means changed logic and nothing else.
7. As a researcher, I want to compare predicted fills against realised fills, so that I can quantify how much of the paper edge survives execution.
8. As a researcher, I want a standing report of candidates evaluated, candidates positive after fees, and trades attempted, so that I can see the funnel narrowing in real time.

### Pair discovery and matching

9. As a pair reviewer, I want candidate pairs proposed automatically across both venues, so that I do not hand-search thousands of series.
10. As a pair reviewer, I want candidates filtered to single-fact events before they reach me, so that my review time goes to plausible pairs.
11. As a pair reviewer, I want the deterministic rule layer to reject any pair whose settlement sources cannot be mechanically compared, so that ambiguity fails closed rather than open.
12. As a pair reviewer, I want both venues' contract terms fetched and diffed on void policy, postponement handling, overtime treatment, and settling release timestamp, so that rule divergence is caught before capital is committed.
13. As a pair reviewer, I want any divergence in those terms to reject the pair outright, so that severity judgments are not made under time pressure.
14. As a pair reviewer, I want to approve or reject each new pair once, after which it trades automatically, so that my effort scales with new pairs rather than with trades.
15. As a pair reviewer, I want the model's confidence recorded alongside my decision, so that a later phase can be justified by a calibration curve rather than a guess.
16. As a pair reviewer, I want post-settlement confirmation of whether both venues actually paid identically, so that the calibration dataset has ground-truth labels.
17. As a pair reviewer, I want a pair to be revocable after approval, so that a discovered flaw removes it from trading immediately.
18. As a pair reviewer, I want pairs pinned to a specific data release and timestamp, so that a subsequent revision cannot split a pair that agreed at publication.
19. As a pair reviewer, I want candidate generation to operate at the series level, so that combinatorially generated parlays do not flood the queue.

### Market data

20. As an operator, I want every book snapshot stamped with both venue time and local receipt time, so that freshness is measured rather than assumed.
21. As an operator, I want any pair whose cross-venue Skew exceeds a threshold rejected before evaluation, so that stale books cannot manufacture phantom edges.
22. As an operator, I want book updates delivered by subscription rather than polling, so that freshness does not degrade as the pair count grows.
23. As an operator, I want per-venue connectivity health surfaced continuously, so that a degraded link is visible before it causes a Leg Failure.
24. As an operator, I want raw inbound events persisted, so that any historical moment can be replayed exactly.

### Edge and sizing

25. As an operator, I want Net Edge computed with real per-contract fees on both legs at their actual prices, so that the profitability test is honest.
26. As an operator, I want the Polymarket fee category resolved per market, so that category-dependent costs are not averaged into a single wrong constant.
27. As an operator, I want the book walk to stop at zero Marginal Net Edge, so that the system never takes a losing contract subsidised by a profitable one.
28. As an operator, I want position size capped by the thinner of the two books, so that I never commit to a size only one venue can fill.
29. As an operator, I want a minimum Net Edge threshold expressed in currency per contract, so that the threshold is comparable against the fee hurdle rather than against a raw price gap.
30. As an operator, I want candidates ranked by total net profit rather than by edge percentage, so that thin high-percentage opportunities do not outrank fillable ones.

### Capital and inventory

31. As an operator, I want venue balances treated as a strategy input, so that trade selection accounts for where capital currently sits.
32. As an operator, I want the system to prefer, among profitable candidates, those whose settlement replenishes the depleted venue, so that Drift is steered rather than fought.
33. As an operator, I want a hard per-venue balance floor that blocks new entries, so that one venue cannot be drained to a standstill.
34. As an operator, I want projected post-settlement balances visible, so that I can anticipate a rebalance rather than discover it.
35. As an operator, I want rebalancing events logged and counted, so that I can see the operational exposure that rebalancing frequency represents.

### Execution

36. As an operator, I want legs taken sequentially with the harder leg first, so that the exposure window is a single round trip and only opens when the difficult side has already succeeded.
37. As an operator, I want leg difficulty scored from available depth at the target price relative to intended size, combined with measured venue latency, so that "harder" is measured rather than assumed.
38. As an operator, I want leg 2 re-quoted up to the breakeven price implied by leg 1's actual fill, so that a moved market is salvaged rather than abandoned.
39. As an operator, I want leg 1 unwound immediately when leg 2 cannot fill at or under breakeven, so that the worst case is bounded at a spread crossing plus fees.
40. As an operator, I want partial fills on leg 1 to size leg 2 to the amount actually filled, so that the pair stays balanced.
41. As an operator, I want partial fills on leg 2 to trigger recovery on only the unmatched remainder, so that a mostly-successful trade is not discarded whole.
42. As an operator, I want every order attempt, acknowledgement, fill, and rejection persisted, so that realised execution can be reconciled against intent.
43. As an operator, I want unwind cost recorded per incident, so that Leg Failure has a measured cost rather than an assumed one.

### Risk

44. As an operator, I want risk evaluated continuously in the background and published as flags and budgets, so that no risk computation sits between my two legs.
45. As an operator, I want new entries blocked when either venue's connectivity is degraded, so that I never open a position I cannot close.
46. As an operator, I want new entries blocked when a venue's book is stale beyond threshold, so that staleness cannot be traded through.
47. As an operator, I want exposure capped per settlement source, so that many positions settling off one release are recognised as one risk.
48. As an operator, I want exposure capped per category and per settlement date, so that concentration is visible along more than one axis.
49. As an operator, I want a cumulative Leg Failure budget that halts entries when exceeded, so that a systematic execution problem stops the system rather than bleeding it.
50. As an operator, I want total capital in unsettled state capped, so that a slow or disputed settlement cannot lock the whole book.
51. As an operator, I want account-level risk treated as a top-line term rather than a tail, so that the dominant non-market risk is actually represented.

### Exit and kill switch

52. As an operator, I want the default kill action to stop new entries while holding open positions, so that the safety system does not destroy locked profit.
53. As an operator, I want a second tier that exits only positions flagged by a specific trigger, so that one bad market does not force a whole-book liquidation.
54. As an operator, I want a third tier that flattens everything, reserved for account emergencies, so that the expensive action is deliberate rather than reflexive.
55. As an operator, I want early exit driven by discrete events rather than price movement, so that I do not pay a second round of fees to bank a move.
56. As an operator, I want an exit triggered when a dispute opens on the Polymarket leg of an open pair, so that a position that has stopped being riskless is closed.
57. As an operator, I want an exit triggered when rule divergence is discovered after entry, so that a matching error is corrected rather than held.
58. As an operator, I want an exit triggered on postponement, suspension, or release delay, so that void asymmetry is escaped before it settles.
59. As an operator, I want to be alerted when any exit trigger fires while I am not present, so that overnight events are not discovered the following day.

### Settlement and reconciliation

60. As an operator, I want each leg's settlement recorded independently with its timestamp, so that asymmetric settlement timing is visible.
61. As an operator, I want a pair whose legs settled differently flagged loudly, so that a matching failure is never absorbed silently into P&L.
62. As an operator, I want realised profit per pair reconciled against predicted Net Edge, so that model error is measured continuously.

---

## Implementation Decisions

### Architecture: a single deterministic core

The system is a **functional core with an imperative shell**. All logic lives behind one reducer:

```
step(State, Event) -> (State, Action[])
```

The reducer is pure: no clock, no I/O, no randomness. Time and connectivity arrive as events.

```
Event   = BookUpdate | OrderAck | Fill | PartialFill | Reject
        | Settlement | DisputeOpened | RuleDivergenceFound
        | TunnelHealth | BalanceUpdate | Timer | KillSwitch

Action  = PlaceOrder | CancelOrder | EmitDecisionRecord | Alert

State   = { books, pairRegistry, openPositions, pendingLegs,
            venueBalances, riskFlags, riskBudgets, killTier }
```

*(This shape is a decision, not an implementation sketch: making `Timer` and `TunnelHealth` events
rather than ambient reads is what makes replay deterministic.)*

The shell owns venue clients, tunnels, persistence, and scheduling. It translates the world into
`Event`s and executes `Action`s. It contains no decisions.

**Why one reducer:** replay through this seam is simultaneously the test suite, the backtest, and the
verdict instrument. The `EmitDecisionRecord` stream *is* the decision log the verdict is computed from.

### Strategy

- Trade shape is **hold to settlement**, not convergence. Post-entry price movement is irrelevant to a
  locked pair; the requirement is resolution agreement, not price agreement.
- Universe is restricted to **single-fact events** — outcomes identical across every reporting source.
  Target categories are sports and scheduled economic releases.
- Crypto is **excluded**: Kalshi crypto settles on CF Benchmarks, Polymarket on Chainlink. Different
  sources, so it fails the matching rule by construction.
- Candidate generation operates at the **series level**, not the market level, because open-market
  counts are dominated by combinatorial parlays with no cross-venue equivalent.
- Wide edges are treated as **suspicious rather than attractive**. A cross-venue gap is partly the
  market's estimate of resolution-divergence risk, so the edge signal and the risk signal are the same
  signal. The single-fact restriction is the mitigation.

### Fee model

Replaces the proportional haircut entirely. Since a matched pair has `p₁ + p₂ ≈ 1` and `p(1−p)` is
symmetric about 0.5, both legs sit at nearly the same `p(1−p)`:

```
fee_per_contract ≈ (0.07 + θ_category) × p × (1−p)
net_edge         = 1 − p₁ − p₂ − fee_per_contract
```

For sports and economics (θ = 0.05) this is `0.12 × p(1−p)` — about 3.00¢ at the money, 1.08¢ at
p=0.10, 0.57¢ at p=0.05. **Fees are a parabola peaking at 0.50, so the strategy is structurally
viable only in the tails.** Fee parameters are configuration, not constants, because both venues have
changed them recently.

### Sizing

Single fee-aware pass down both books, accumulating contracts while **Marginal** Net Edge is positive
and stopping at zero — not walking on gross edge and deducting afterward. Then capped by: thinner
book depth, venue balance floor, per-source and per-category concentration budget.

### Matching pipeline

Runs **outside** the reducer, on its own clock, publishing a Pair Registry the reducer reads as data.
Three stages:

1. **Propose** — model scans for plausible cross-venue pairs. Generator only; no authority.
2. **Verify** — deterministic rules gate on machine-checkable identity: settlement source, settling
   release and timestamp, threshold, tie-break and void rules. Kalshi exposes structured settlement
   sources on effectively every series plus a contract-terms document, so this is a data comparison,
   not an inference. Anything not mechanically verifiable is rejected.
3. **Approve** — operator signs off once per pair. Model confidence, rule verdict, operator decision,
   and post-settlement ground truth are all recorded, forming the calibration dataset that a later
   autonomous phase would need. This cannot be retrofitted and must exist from day one.

The verification stage is separately pure and separately testable.

### Execution

Sequential, harder leg first, taker on both. On Leg Failure: re-quote leg 2 up to the breakeven price
implied by leg 1's actual fill; unwind leg 1 at market if that cannot fill. Partial fills size the
opposite leg to the amount actually filled; recovery applies only to the unmatched remainder.

### Risk

Precomputed and **off the execution hot path**. Risk publishes flags and budgets continuously;
execution reads them without blocking. Divergence probability and market volatility are removed as
monitors — both are convergence-trading metrics. Volatility survives only as an input to the leg-2
breakeven bound, where it sizes the exposure window.

Kill switch is tiered, defaulting to stop-entries. Open pairs are the safest assets in the book —
their exposure decays to zero at settlement — so flattening them is a loss-making action reserved for
account emergencies.

### Persistence

Every evaluated candidate is written, accepted or rejected, with computed Net Edge, fee breakdown,
book state, Skew, and rejection reason. Raw inbound events are persisted for replay. Storage is
keyed for cross-pair analysis rather than per-instrument files.

---

## Testing Decisions

**What makes a good test here:** it feeds `Event`s to the reducer and asserts on the returned `State`
and `Action[]`. It never reaches inside for intermediate values, never mocks a collaborator, and never
asserts on how many times something was called. If a test needs to know that sizing walks the book
before checking balances, it is testing implementation.

**Prior art:** none. There is no test infrastructure in the repo — no test runner, no CI, no test
dependency. This spec introduces the first, which is precisely why the seam count matters.

**Seam 1 — the reducer.** Primary surface, and the only one for strategy, sizing, risk, and execution
logic. Tests are event sequences with expected action traces. Coverage should include:

- Net Edge correctness across the price curve, especially near 0.50 and in both tails
- Marginal-stop sizing: the walk must refuse the contract that turns marginal Net Edge negative
- Skew gate: a stale book on either venue produces rejection, with reason recorded
- A rejected candidate still emits a Decision Record — the denominator property, asserted directly
- Leg Failure: re-quote inside breakeven succeeds; outside breakeven unwinds
- Partial fill on either leg resizes the opposite leg correctly
- Inventory-aware selection prefers the replenishing candidate when balances are skewed
- Balance floor, concentration budget, and Leg Failure budget each block entry independently
- Kill tiers: L1 stops entries without emitting exits; L2 exits only flagged positions; L3 flattens
- Each early-exit trigger fires an exit; a price move alone does not

**Seam 2 — pair verification.** `verify(kalshi_series, poly_market) -> Verdict`. Pure and separately
tested because it gates real money on a slower clock. Coverage: identical sources pass; divergent void
or postponement rules reject; unverifiable fields reject rather than pass; revision-splittable pairs
reject unless pinned to a release timestamp.

**Replay as regression.** A recorded event log replayed through the reducer must produce an identical
action trace. This is the highest-value test in the suite: it protects the verdict's integrity and
doubles as the backtest harness. Determinism is why `Timer` and `TunnelHealth` are events.

**Not tested at these seams:** venue client wire formats, database mechanics, tunnel behaviour, and
model proposal quality. The first three belong to the shell and are covered by a small number of
integration checks against recorded fixtures. Model proposal quality is measured by the calibration
dataset, not asserted by tests.

---

## Out of Scope

- **Live crypto trading.** Excluded by the matching rule — the venues use different settlement sources.
  The existing reference-price divergence work remains valid as a separate basis-trade research track.
- **The Binance futures hedge.** Removed. A linear instrument cannot neutralise a binary payoff — the
  binary's delta near the strike diverges at expiry, exactly when the hedge would be needed. It also
  covers only the excluded category and would add a third venue with its own margin and liquidation risk.
- **Convergence trading and early exit for profit.** Exiting early costs a second round of taker fees
  against a locked profit; the economics do not support it. Early exit is an emergency valve only.
- **Maker and passive execution.** Roughly six times cheaper, but it introduces adverse selection and
  makes single-leg exposure the normal state rather than an exception. Revisit only after the verdict.
- **Latency optimisation.** The execution path already concedes the latency race. Investment there
  buys nothing until the seam and the verdict exist.
- **Autonomous confidence-scaled sizing.** A later phase, gated on the calibration curve this spec's
  logging produces.
- **Any geo or KYC circumvention tooling.** The operator has accepted the jurisdictional risk; this
  spec neither designs nor documents that layer, and the system's risk model treats account action as
  a top-line term rather than mitigating it.
- **Migrating the existing collectors and dashboards.** They keep running unchanged; this is new work
  beside them, not a rewrite of them.

---

## Further Notes

### Open decisions this spec assumes

Two decisions from the grilling were never resolved and are **assumed** here. Both should be closed
before implementation, because both change acceptance criteria:

1. **Verdict criteria are undefined.** The stated goal is a prove-or-kill verdict, but no number,
   observation window, sample size, or stopping rule was set. This spec builds the instrument that
   *can* answer the question; it does not specify what answer counts as "proven." Without that,
   the goal is unfalsifiable and the project defaults to indefinite collection — the exact failure
   mode the operator set out to avoid. **Recommend closing this first.**
2. **Capital is unspecified.** Total capital and its distribution across venues were never stated.
   Position sizing, balance floors, concentration budgets, and the Drift timeline all depend on it.
   This spec treats them as configuration with no defaults proposed.

Also unresolved and worth settling early: which Polymarket entity is being traded (global, UMA-resolved
and category-priced, versus the US exchange with a uniform schedule and a different resolution
process); which sports and contract types are in scope, since void and postponement rules vary sharply
by sport; and concrete threshold values for Skew, minimum Net Edge, balance floors, and concentration.

### Capital drift is a first-class constraint

Both legs are paid on entry, but the payout lands entirely at whichever venue holds the winning side.
Per-venue imbalance therefore grows roughly as half the notional times the square root of trade count —
on a modest book at a three-day horizon, a month or two of activity can drift by a full per-venue
balance. It is not a clean random walk either: flow is probability-weighted, so a directional
mispricing produces systematic drain. Rebalancing is slow, costly, and is also the highest-scrutiny
operation available, which makes **rebalancing frequency and account-detection exposure the same
variable**. Inventory-aware selection exists to keep that number low.

### Mismatch is survivable if it is random

For a pair bought at `1 − e` with mismatch rate `m` and `f` the fraction of mismatches landing on the
losing side, `EV = e + m(1 − 2f)`. Directionally random mismatch adds variance but not loss.
Systematic mismatch is fatal: at `f = 0.75` a 10% mismatch rate erases a 5¢ edge. The concern is that
one venue's disputed markets resolve by token vote, and voting power concentrates among participants
who may hold positions — a mechanism with a consistent sign rather than a random one. The single-fact
restriction is the primary defence, since undisputable facts rarely reach a dispute.

### Documentation drift

The current README documents a divergence-risk script and a Kalshi data tree, neither of which exists
in the tree. Worth correcting when this work lands, so the map matches the territory.
