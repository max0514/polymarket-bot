"""The collect daemon's decision-bearing parts, network-free.

The asyncio plumbing (reconnects, sleeps) is deliberately thin and untested;
what is tested is everything that decides: the propose cycle (fetch -> match ->
extract -> candidate), the id binding that lets websocket frames reach the
reducer, and the registry hot-reload that makes an approval start collection.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest

from arb.registry import PairStatus, approve, verify_candidate
from arb.shell.candidates import CandidateStore
from arb.shell.collect import (
    planned_subscriptions,
    propose_once,
    series_rules_text,
)
from arb.shell.extract import ExtractorConfig
from arb.verification import Failure
from tests.test_extract import _FakeLLM

FIXTURES = Path(__file__).parent / "fixtures"

KALSHI_MARKETS = json.loads((FIXTURES / "kalshi_mlb_markets.json").read_text())[
    "markets"
]
GAMMA_EVENTS = json.loads((FIXTURES / "gamma_mlb_events.json").read_text())


@pytest.fixture()
def llm() -> Iterator[_FakeLLM]:
    fake = _FakeLLM()
    try:
        yield fake
    finally:
        fake.close()


# The scripted extractions return IDENTICAL term values for both venues - as a
# well-behaved model canonicalising cleanly-stated boilerplate would - but each
# side's evidence quotes ITS OWN text, because the extractor's hallucination
# guard checks quotes against the text of that call. Where a venue's text does
# not state a term (Kalshi never mentions extra innings; the sparse DET
# description states almost nothing), the value is null / the quote is absent,
# and verification fails closed exactly as it would on the real feed.
_TERMS = {
    "settlement_source": "official MLB game result",
    "settling_release": "final game result",
    "settling_release_timestamp": None,
    "revisable": False,
    "void_rule": "cancelled beyond two days resolves per rulebook",
    "postponement_rule": "market waits for the rescheduled game",
    "overtime_rule": None,
    "threshold": "team winning the game",
    "tie_break_rule": None,
}

_KALSHI_EVIDENCE = {
    "settlement_source": "professional baseball game",
    "settling_release": "the market resolves to Yes",
    "void_rule": "cancelled or rescheduled to over two days away",
    "postponement_rule": "postponed or delayed, the market will remain open",
    "threshold": "wins the",
}

_POLY_EVIDENCE = {
    "settlement_source": "the winner of the MLB game",
    "settling_release": "will resolve to the winner",
    "void_rule": "canceled entirely, with no make-up game",
    "postponement_rule": "If the game is postponed",
    "threshold": "resolve to the winner",
}


def kalshi_payload() -> str:
    return json.dumps(
        {"terms": _TERMS, "evidence": _KALSHI_EVIDENCE, "confidence": 0.9}
    )


def poly_payload() -> str:
    return json.dumps(
        {"terms": _TERMS, "evidence": _POLY_EVIDENCE, "confidence": 0.8}
    )


def queue_pairings(fake: _FakeLLM, count: int) -> None:
    """Pairings are processed in sorted order, Kalshi call then Polymarket."""
    for _ in range(count):
        fake.queue_content(kalshi_payload())
        fake.queue_content(poly_payload())


def run_propose(store: CandidateStore, fake: _FakeLLM) -> int:
    return propose_once(
        store,
        ExtractorConfig(base_url=fake.base_url, model="m", timeout_s=5),
        kalshi_markets=KALSHI_MARKETS,
        gamma_events=GAMMA_EVENTS,
        now_ms=1_754_500_000_000,
    )


class TestProposeOnce:
    def test_matched_games_become_stored_candidates(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)

        created = run_propose(store, llm)

        assert created == 4
        assert {c.pair_id for c in store.all()} == {
            "kxmlbgame-26aug082010ladaz-lad",
            "kxmlbgame-26aug082010ladaz-az",
            "kxmlbgame-26aug081915detsf-det",
            "kxmlbgame-26aug081915detsf-sf",
        }

    def test_honest_extraction_verifies_rich_texts_and_fails_sparse_ones(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """The LAD descriptions state void and postponement handling, so both
        sides extract equal terms and the pairs await approval. The DET
        Polymarket description states almost nothing, so its quotes are not in
        the text, the fields null out, and the pairs fail closed - which is
        precisely what should happen to a thin real-world listing."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)

        run_propose(store, llm)

        statuses = {c.pair_id: c.status for c in store.all()}
        assert statuses["kxmlbgame-26aug082010ladaz-lad"] is (
            PairStatus.AWAITING_APPROVAL
        )
        assert statuses["kxmlbgame-26aug082010ladaz-az"] is (
            PairStatus.AWAITING_APPROVAL
        )
        assert statuses["kxmlbgame-26aug081915detsf-det"] is (
            PairStatus.REJECTED_BY_RULES
        )
        assert statuses["kxmlbgame-26aug081915detsf-sf"] is (
            PairStatus.REJECTED_BY_RULES
        )

    def test_contract_ids_are_the_ids_books_arrive_under(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """The binding that makes collection work at all: the registry's
        kalshi id is the market ticker the websocket frames carry, and the
        polymarket id is the CLOB *token* - not the gamma condition id, which
        no book frame ever mentions."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)
        run_propose(store, llm)

        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        matched = approve(
            verify_candidate(candidate), operator="max", at_ms=1
        ).as_matched_pair()

        assert matched.kalshi_contract_id == "KXMLBGAME-26AUG082010LADAZ-LAD"
        assert matched.polymarket_contract_id == "22222222222222222222"

    def test_extraction_runs_once_per_venue_side(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """Independence again, now at the daemon level: 4 pairings over 2
        games = 8 extraction calls, each carrying exactly one venue's text."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)

        run_propose(store, llm)

        assert len(llm.requests) == 8

    def test_a_failed_extraction_stores_an_unverifiable_candidate(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """LLM down mid-cycle: the pair still reaches the queue, fails closed,
        with the verbatim prose on the card. Nothing is silently dropped."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        # Sorted order: det, sf, az, lad. The first three pairings extract;
        # the queue then runs dry mid-cycle and the last call hits a 500.
        queue_pairings(llm, 3)

        created = run_propose(store, llm)

        assert created == 4
        statuses = {c.pair_id: c.status for c in store.all()}
        # az extracted cleanly on both sides -> awaiting. lad lost its kalshi
        # extraction to the dead endpoint -> unverifiable, but still queued.
        assert statuses["kxmlbgame-26aug082010ladaz-az"] is (
            PairStatus.AWAITING_APPROVAL
        )
        assert statuses["kxmlbgame-26aug082010ladaz-lad"] is (
            PairStatus.REJECTED_BY_RULES
        )

    def test_reproposing_does_not_overwrite_an_existing_decision(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """The propose cycle runs every ten minutes forever; an operator's
        approval from this morning must survive the afternoon's cycle."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)
        run_propose(store, llm)
        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        store.save(approve(verify_candidate(candidate), operator="max", at_ms=2))

        queue_pairings(llm, 4)
        created = run_propose(store, llm)

        assert created == 0
        again = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert again is not None and again.status is PairStatus.APPROVED

    def test_the_candidate_carries_resolution_text_and_event_urls(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)
        run_propose(store, llm)

        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        assert "wins" in candidate.kalshi.resolution_text
        assert "resolve to the winner" in candidate.polymarket.resolution_text
        assert candidate.kalshi.event_url.startswith(
            "https://kalshi.com/markets/kxmlbgame/"
        )
        assert candidate.polymarket.event_url == (
            "https://polymarket.com/event/mlb-lad-az-2026-08-08"
        )


class TestSubscriptionPlanning:
    def test_only_approved_pairs_are_subscribed(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """Approval is what starts collection - unapproved pairs cost no
        bandwidth and write no books."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        queue_pairings(llm, 4)
        run_propose(store, llm)

        assert planned_subscriptions(store.registry()) == (frozenset(), frozenset())

        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        store.save(approve(verify_candidate(candidate), operator="max", at_ms=1))

        kalshi, polymarket = planned_subscriptions(store.registry())
        assert kalshi == frozenset({"KXMLBGAME-26AUG082010LADAZ-LAD"})
        assert polymarket == frozenset({"22222222222222222222"})


#: Kalshi's tie clause as it reads in the series rulebook - the sentence the
#: per-market blurb leaves out, and the reason every MLB pair was rejected for
#: a divergence that did not exist.
RULEBOOK = (
    "If the runs credited to each team are equal at the conclusion of the "
    "game, each team strike will resolve to $0.50, so the market will "
    "resolve 50-50."
)


def kalshi_tie_payload() -> str:
    """A model that reads a tie rule and quotes the rulebook as its evidence."""
    return json.dumps(
        {
            "terms": {**_TERMS, "tie_break_rule": "resolve 50-50"},
            "evidence": {
                **_KALSHI_EVIDENCE,
                "tie_break_rule": "the market will resolve 50-50",
            },
            "confidence": 0.9,
        }
    )


def poly_tie_payload() -> str:
    """The same reading, quoting Polymarket's own description."""
    return json.dumps(
        {
            "terms": {**_TERMS, "tie_break_rule": "resolve 50-50"},
            "evidence": {
                **_POLY_EVIDENCE,
                "tie_break_rule": "this market will resolve 50-50",
            },
            "confidence": 0.8,
        }
    )


class TestSeriesRulebookReachesTheExtractor:
    """The fix for the asymmetry that rejected every real MLB pair.

    Polymarket states its tie rule in the market description. Kalshi states
    its own in the series rulebook, which the per-market blurb omits - so
    feeding only the blurb left Kalshi permanently silent about ties and every
    pair failed `unverifiable_tie_break_rule`: a divergence that was never
    there. The two tests below are the same scripted model output over the
    same listings, differing only in whether the rulebook was supplied.
    """

    def queue(self, fake: _FakeLLM) -> None:
        for _ in range(4):
            fake.queue_content(kalshi_tie_payload())
            fake.queue_content(poly_tie_payload())

    def propose(
        self, store: CandidateStore, fake: _FakeLLM, *, series_rules: str = ""
    ) -> None:
        propose_once(
            store,
            ExtractorConfig(base_url=fake.base_url, model="m", timeout_s=5),
            kalshi_markets=KALSHI_MARKETS,
            gamma_events=GAMMA_EVENTS,
            now_ms=1_754_500_000_000,
            series_rules=series_rules,
        )

    def test_without_the_rulebook_kalshi_stays_silent_and_the_pair_rejects(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """The hallucination guard doing its job: the model claimed a tie rule,
        nothing in the blurb states it, so the field drops to unstated."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        self.queue(llm)

        self.propose(store, llm)

        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        assert candidate.kalshi.terms.tie_break_rule is None
        assert candidate.polymarket.terms.tie_break_rule == "resolve 50-50"
        assert candidate.status is PairStatus.REJECTED_BY_RULES
        assert candidate.verdict is not None
        assert Failure.UNVERIFIABLE_TIE_BREAK_RULE in candidate.verdict.failures

    def test_with_the_rulebook_both_sides_state_it_and_the_pair_verifies(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        store = CandidateStore(tmp_path / "pairs.sqlite")
        self.queue(llm)

        self.propose(store, llm, series_rules=RULEBOOK)

        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        assert candidate.kalshi.terms.tie_break_rule == "resolve 50-50"
        assert candidate.status is PairStatus.AWAITING_APPROVAL

    def test_the_rulebook_goes_to_kalshi_only_and_lands_on_the_review_card(
        self, tmp_path: Path, llm: _FakeLLM
    ) -> None:
        """Independence survives the change: the rulebook is one venue's
        document, so only that venue's extraction call may see it. A model
        shown both texts harmonises them and verification compares the model
        with itself."""
        store = CandidateStore(tmp_path / "pairs.sqlite")
        self.queue(llm)

        self.propose(store, llm, series_rules=RULEBOOK)

        kalshi_prompt = llm.requests[0]["messages"][0]["content"]
        poly_prompt = llm.requests[1]["messages"][0]["content"]
        assert "SERIES RULEBOOK" in kalshi_prompt
        assert RULEBOOK in kalshi_prompt
        assert RULEBOOK not in poly_prompt

        candidate = store.get("kxmlbgame-26aug082010ladaz-lad")
        assert candidate is not None
        assert "MARKET RULES" in candidate.kalshi.resolution_text
        assert RULEBOOK in candidate.kalshi.resolution_text


class TestSeriesRulesText:
    """Two sources: what REST exposes, plus the operator's extracted PDF."""

    def test_the_operators_rulebook_file_is_appended(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "arb.shell.collect.fetch_series_rules", lambda ticker: "from REST"
        )
        (tmp_path / "KXMLBGAME.txt").write_text("from the PDF\n")

        text = series_rules_text("KXMLBGAME", rulebook_dir=tmp_path)

        assert text == "from REST\n\nfrom the PDF"

    def test_an_absent_rulebook_file_is_silent(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "arb.shell.collect.fetch_series_rules", lambda ticker: "from REST"
        )

        assert series_rules_text("KXMLBGAME", rulebook_dir=tmp_path) == "from REST"

    def test_a_silent_rest_payload_leaves_only_the_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "arb.shell.collect.fetch_series_rules", lambda ticker: ""
        )
        (tmp_path / "KXMLBGAME.txt").write_text("from the PDF")

        assert series_rules_text("KXMLBGAME", rulebook_dir=tmp_path) == "from the PDF"
