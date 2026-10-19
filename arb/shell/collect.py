"""The collector daemon: propose candidates, collect books, start the clock.

    python3 -m arb.shell.collect

Three loops in one process:

* **Propose** (every 10 min): fetch open MLB markets from Kalshi and events
  from gamma, match games deterministically, extract each side's terms
  independently through the local LLM, and upsert new candidates. Existing
  candidates are never overwritten - an operator's decision from this morning
  survives the afternoon's cycle.
* **Reconcile** (every 30 s): re-read the candidate store's registry into the
  reducer's state and adjust websocket subscriptions. This is what makes an
  approval on the dashboard *start collection* without a restart.
* **Collect** (continuous): both venues' websockets feed frames through the
  pure book-upkeep functions into the ingestion pipeline; the reducer writes
  Decision Records - the verdict clock. A `Timer` fires every second so
  staleness and stuck-entry sweeps run.

Credentials: `KALSHI_API_KEY_ID` and `KALSHI_PRIVATE_KEY_PATH` are required -
startup fails naming the missing variable rather than degrading silently.
The LLM endpoint comes from `ARB_LLM_BASE_URL` (default vLLM's
`http://localhost:8000/v1`) and `ARB_LLM_MODEL` (required).

**One binding rule** keeps the whole chain connected: a candidate's kalshi
contract id is the *market ticker* and its polymarket contract id is the CLOB
*token id* - the identifiers websocket frames actually carry. The gamma
condition id appears nowhere downstream of matching, and books for the token
are the books for the pair's complementary outcome.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Mapping

from arb.config import Config
from arb.contract_terms import empty_contract_terms
from arb.domain import MatchedPair
from arb.events import Timer
from arb.pricing import FeeSchedule
from arb.registry import propose
from arb.shell.candidates import CandidateStore
from arb.shell.candidate_lifecycle import CandidateLifecycle
from arb.shell.event_log import EventLog
from arb.shell.extract import ExtractorConfig, extract_terms
from arb.shell.ingest import IngestionPipeline
from arb.shell.kalshi_client import fetch_mlb_markets, fetch_series_rules
from arb.shell.live_books import (
    KalshiBookSource,
    PolymarketBookSource,
    feed_async,
)
from arb.shell.mlb_matcher import GamePairing, match_games
from arb.shell.polymarket_client import fetch_mlb_events
from arb.shell.runtime import Runtime
from arb.shell.store import DecisionStore, OrderStore
from arb.state import State
from arb.verification import KalshiSeries, PolymarketMarket

__all__ = [
    "main",
    "planned_subscriptions",
    "propose_once",
    "series_rules_text",
]

logger = logging.getLogger("arb.collect")

DATA_DIR = Path("data/live_orderbooks")

#: Operator-extracted rulebook text, one file per series. See
#: `series_rules_text` for why this is a directory and not a fetch.
RULEBOOK_DIR = Path("data/rulebooks")

MLB_SERIES_TICKER = "KXMLBGAME"

#: Verified against both venues' current schedules (Aug 2026): Kalshi taker
#: 0.07, Polymarket sports taker theta 0.05 - which is exactly the spec's
#: worked example. Config, not constants; both venues changed rates this year.
SPORTS_FEES = FeeSchedule(kalshi_rate=Decimal("0.07"), polymarket_rate=Decimal("0.05"))

UNFETCHED = empty_contract_terms()


def collector_config() -> Config:
    """The thresholds agreed for the real run."""
    return Config(
        fee_schedules={"sports": SPORTS_FEES},
        min_net_edge=Decimal("0.005"),
        max_skew_ms=2_000,
        max_book_age_ms=5_000,
    )


def propose_once(
    store: CandidateStore,
    extractor: ExtractorConfig,
    *,
    kalshi_markets: Iterable[dict[str, Any]],
    gamma_events: Iterable[dict[str, Any]],
    now_ms: int,
    series_rules: str = "",
) -> int:
    """One propose cycle over already-fetched listings. Returns new candidates.

    Each venue side is extracted in its own LLM call (independence - a model
    shown both texts harmonises them). A failed extraction leaves that side's
    terms unstated, so the candidate arrives unverifiable and fails closed
    with the verbatim prose still on the review card.
    """
    created = 0
    lifecycle = CandidateLifecycle(store, lambda: now_ms)
    for pairing in match_games(kalshi_markets, gamma_events):
        if store.get(pairing.pair_id) is not None:
            continue  # never overwrite - decisions must survive re-proposal

        kalshi_text = _kalshi_rules_text(
            pairing, kalshi_markets, series_rules=series_rules
        )
        kalshi_extract = extract_terms(kalshi_text, extractor) if kalshi_text else None
        poly_extract = (
            extract_terms(pairing.polymarket_description, extractor)
            if pairing.polymarket_description
            else None
        )

        confidence = min(
            kalshi_extract.confidence if kalshi_extract else Decimal("0"),
            poly_extract.confidence if poly_extract else Decimal("0"),
        )

        candidate = propose(
            pair_id=pairing.pair_id,
            kalshi=KalshiSeries(
                # The market ticker, deliberately: it is the id Kalshi's
                # websocket frames carry, so it must be the registry's id too.
                series_ticker=pairing.kalshi_ticker,
                title=f"{pairing.kalshi_title} ({pairing.kalshi_team})",
                contract_terms_url=pairing.kalshi_event_url,
                terms=kalshi_extract.terms if kalshi_extract else UNFETCHED,
                resolution_text=kalshi_text,
                event_url=pairing.kalshi_event_url,
            ),
            polymarket=PolymarketMarket(
                # The CLOB token id, deliberately: books and subscriptions key
                # on tokens; the gamma condition id never appears in a frame.
                condition_id=pairing.polymarket_token_id,
                question=(
                    f"{pairing.polymarket_question} - "
                    f"{pairing.polymarket_outcome} side"
                ),
                resolution_source_url=pairing.polymarket_event_url,
                terms=poly_extract.terms if poly_extract else UNFETCHED,
                resolution_text=pairing.polymarket_description,
                event_url=pairing.polymarket_event_url,
            ),
            category="sports",
            settlement_date=pairing.game_date,
            model_confidence=confidence,
            proposed_at_ms=now_ms,
        )
        if lifecycle.propose(candidate):
            created += 1

    if created:
        logger.info("propose cycle added %d candidates", created)
    return created


def planned_subscriptions(
    registry: Mapping[str, MatchedPair],
) -> tuple[frozenset[str], frozenset[str]]:
    """(kalshi tickers, polymarket tokens) the collector should be holding.

    Approved pairs only: approval is what starts collection, and an unapproved
    pair costs no bandwidth and writes no books.
    """
    return (
        frozenset(pair.kalshi_contract_id for pair in registry.values()),
        frozenset(pair.polymarket_contract_id for pair in registry.values()),
    )


def series_rules_text(
    series_ticker: str = MLB_SERIES_TICKER,
    *,
    rulebook_dir: Path | None = None,
) -> str:
    """Kalshi's series-level rules: what REST exposes, plus the operator's own.

    Two sources because the rulebook that actually settles a tie is published
    as a PDF and this package reads no PDFs. `data/rulebooks/<SERIES>.txt` is
    that seam: extract the rulebook once per series, drop the text in, and
    every candidate proposed afterwards is verified against it. The file is
    per series rather than per market because one rulebook governs every game
    in the series - and it changes about as often as Kalshi files an
    amendment, which is to say rarely.

    An absent file is normal and silent. The candidate then stays unverifiable
    on whatever terms only the rulebook states, which is the honest verdict.
    """
    directory = RULEBOOK_DIR if rulebook_dir is None else rulebook_dir
    parts = [fetch_series_rules(series_ticker)]
    local = directory / f"{series_ticker}.txt"
    if local.exists():
        parts.append(local.read_text(encoding="utf-8").strip())
    return "\n\n".join(part for part in parts if part)


def _kalshi_rules_text(
    pairing: GamePairing,
    markets: Iterable[dict[str, Any]],
    *,
    series_rules: str = "",
) -> str:
    """One market's rules prose: its own blurb, then the series rulebook.

    The sections are labelled because they are about different things - the
    blurb about this game, the rulebook about every game in the series - and
    this text lands verbatim on the review card, where a reviewer deciding
    real money needs to see which document said what.
    """
    blurb = ""
    for market in markets:
        if market.get("ticker") == pairing.kalshi_ticker:
            primary = str(market.get("rules_primary") or "")
            secondary = str(market.get("rules_secondary") or "")
            blurb = (primary + "\n\n" + secondary).strip()
            break
    if not blurb or not series_rules:
        return blurb
    return f"MARKET RULES\n{blurb}\n\nSERIES RULEBOOK\n{series_rules}"


# --------------------------------------------------------------------------
# The async shell. Thin on purpose: everything above decides, this just runs.
# --------------------------------------------------------------------------


@dataclass
class _Shared:
    """State shared between the loops, mutated only on the event loop."""

    runtime: Runtime
    pipeline: IngestionPipeline
    kalshi_wanted: frozenset[str] = frozenset()
    polymarket_wanted: frozenset[str] = frozenset()


async def _run(store: CandidateStore, extractor: ExtractorConfig) -> None:
    lifecycle = CandidateLifecycle(store, lambda: int(time.time() * 1000))
    runtime = Runtime(
        State(config=collector_config(), pair_registry=dict(store.registry())),
        decisions=DecisionStore(DATA_DIR / "decisions.sqlite"),
        orders=OrderStore(DATA_DIR / "orders.sqlite"),
        event_log=EventLog(DATA_DIR / "events.jsonl"),
        candidate_lifecycle=lifecycle,
    )
    shared = _Shared(runtime=runtime, pipeline=IngestionPipeline(runtime))
    kalshi_source = KalshiBookSource(
        wanted=lambda: shared.kalshi_wanted,
        key_id=os.environ["KALSHI_API_KEY_ID"],
        private_key_pem=Path(
            os.environ["KALSHI_PRIVATE_KEY_PATH"]
        ).expanduser().read_bytes(),
    )
    polymarket_source = PolymarketBookSource(
        wanted=lambda: shared.polymarket_wanted
    )

    await asyncio.gather(
        _propose_loop(store, extractor),
        _reconcile_loop(store, shared),
        _timer_loop(shared),
        feed_async(kalshi_source, shared.pipeline),
        feed_async(polymarket_source, shared.pipeline),
    )


async def _propose_loop(store: CandidateStore, extractor: ExtractorConfig) -> None:
    while True:
        try:
            # One rulebook fetch per cycle, not per market: the series
            # rulebook is the same document for all ~15 of today's games.
            markets, events, series_rules = await asyncio.gather(
                asyncio.to_thread(fetch_mlb_markets),
                asyncio.to_thread(fetch_mlb_events),
                asyncio.to_thread(series_rules_text),
            )
            await asyncio.to_thread(
                propose_once,
                store,
                extractor,
                kalshi_markets=markets,
                gamma_events=events,
                now_ms=int(time.time() * 1000),
                series_rules=series_rules,
            )
        except Exception:
            logger.exception("propose cycle failed; retrying next interval")
        await asyncio.sleep(600)


async def _reconcile_loop(store: CandidateStore, shared: _Shared) -> None:
    from dataclasses import replace

    while True:
        try:
            registry = dict(store.registry())
            if registry.keys() != shared.runtime.state.pair_registry.keys():
                logger.info("registry now %s", sorted(registry) or "empty")
            shared.runtime.state = replace(
                shared.runtime.state, pair_registry=registry
            )
            shared.kalshi_wanted, shared.polymarket_wanted = planned_subscriptions(
                registry
            )
        except Exception:
            logger.exception("registry reconcile failed")
        await asyncio.sleep(30)


async def _timer_loop(shared: _Shared) -> None:
    while True:
        shared.runtime.handle(Timer(int(time.time() * 1000)))
        await asyncio.sleep(1)


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s"
    )

    for var in ("KALSHI_API_KEY_ID", "KALSHI_PRIVATE_KEY_PATH"):
        if not os.environ.get(var):
            sys.exit(f"error: {var} is not set - the Kalshi websocket requires it")
    key_path = Path(os.environ["KALSHI_PRIVATE_KEY_PATH"]).expanduser()
    if not key_path.exists():
        sys.exit(f"error: KALSHI_PRIVATE_KEY_PATH={key_path} does not exist")
    model = os.environ.get("ARB_LLM_MODEL")
    if not model:
        sys.exit("error: ARB_LLM_MODEL is not set - name the model vLLM is serving")

    extractor = ExtractorConfig(
        base_url=os.environ.get("ARB_LLM_BASE_URL", "http://localhost:8000/v1"),
        model=model,
    )
    store = CandidateStore(DATA_DIR / "pair_candidates.sqlite")
    logger.info(
        "collector starting: %d candidates, %d approved",
        len(store.all()),
        len(store.registry()),
    )
    try:
        asyncio.run(_run(store, extractor))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":  # pragma: no cover - entry point
    main()
