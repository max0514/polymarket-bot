"""Outbound actions.

The reducer never performs an effect; it returns a description of one. The shell
interprets these. Keeping them as inert values is what makes the reducer's
output assertable in a test and comparable across a replay.

The union grows as tickets land — placing and cancelling orders, and alerting,
all become actions.
"""

from __future__ import annotations

from dataclasses import dataclass

from arb.records import DecisionRecord


@dataclass(frozen=True)
class EmitDecisionRecord:
    """Persist one evaluation. Emitted for rejections as well as acceptances."""

    record: DecisionRecord


Action = EmitDecisionRecord
