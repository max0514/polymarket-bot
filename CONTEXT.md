# Cross-Venue Arbitrage

This context describes how contract identity, operator approval, and settlement
evidence determine which cross-venue opportunities may trade.

## Language

**Candidate**:
A proposed pairing of one Kalshi contract and one complementary Polymarket
contract, together with the evidence and decisions collected during its life.
_Avoid_: proposal, market match

**Matched Pair**:
An approved Candidate whose complementary contracts are eligible for evaluation
and collection.
_Avoid_: pair candidate, approved market

**Contract Terms**:
The machine-checkable settlement facts stated by one venue, including source,
release, void, postponement, overtime, threshold, and tie-break rules.
_Avoid_: rules payload, extracted fields

**Verdict**:
The deterministic result of comparing both contracts' Contract Terms, including
every reason the Candidate could not be verified.
_Avoid_: verification status, rule result

**Pair Registry**:
The current set of Matched Pairs available to the decision core.
_Avoid_: approved list, active markets

**Settlement Record**:
The recorded payouts for a Matched Pair, including whether the venues settled
identically.
_Avoid_: result, outcome row

