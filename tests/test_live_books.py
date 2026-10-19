"""The asynchronous book-source seam and its three adapters."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from arb.shell.ingest import BookMessage, IngestionPipeline
from arb.shell.live_books import (
    AsyncBookSource,
    AsyncRecordedSource,
    KalshiBookSource,
    PolymarketBookSource,
    feed_async,
)


class RecordingPipeline(IngestionPipeline):
    messages: list[BookMessage]

    def __init__(self) -> None:
        self.messages = []

    def accept(self, message: BookMessage) -> bool:
        self.messages.append(message)
        return True


class FakeSocket:
    def __init__(self, *frames: object) -> None:
        self.frames = [json.dumps(frame) for frame in frames]
        self.sent: list[str] = []

    async def send(self, message: str) -> None:
        self.sent.append(message)

    async def recv(self) -> str:
        return self.frames.pop(0)


class FakeConnection:
    def __init__(self, socket: FakeSocket) -> None:
        self.socket = socket

    async def __aenter__(self) -> FakeSocket:
        return self.socket

    async def __aexit__(self, *args: object) -> None:
        return None


class BrokenConnection:
    async def __aenter__(self) -> FakeSocket:
        raise OSError("connection dropped")

    async def __aexit__(self, *args: object) -> None:
        return None


async def first(source: AsyncBookSource) -> BookMessage:
    async for message in source:
        return message
    raise AssertionError("source ended without a book")


def connect_to(socket: FakeSocket) -> Any:
    def connect(*args: object, **kwargs: object) -> FakeConnection:
        return FakeConnection(socket)

    return connect


def test_recorded_messages_cross_the_async_ingestion_seam() -> None:
    message = BookMessage("kalshi", "T", {"orderbook": {}}, 10)
    pipeline = RecordingPipeline()

    accepted = asyncio.run(
        feed_async(AsyncRecordedSource((message,)), pipeline)
    )

    assert accepted == 1
    assert pipeline.messages == [message]


def test_kalshi_adapter_owns_subscription_and_frame_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    socket = FakeSocket(
        {
            "type": "orderbook_snapshot",
            "msg": {
                "market_ticker": "T",
                "yes": [[40, 10]],
                "no": [[58, 20]],
            },
        }
    )
    monkeypatch.setattr(
        "arb.shell.live_books.kalshi_ws_headers",
        lambda **kwargs: {},
    )
    source = KalshiBookSource(
        wanted=lambda: frozenset({"T"}),
        key_id="key",
        private_key_pem=b"pem",
        connect=connect_to(socket),
        clock_ms=lambda: 123,
    )

    message = asyncio.run(first(source))

    assert message.venue == "kalshi"
    assert message.contract_id == "T"
    assert message.received_time_ms == 123
    assert json.loads(socket.sent[0])["params"]["market_tickers"] == ["T"]


def test_polymarket_adapter_owns_subscription_and_frame_state() -> None:
    socket = FakeSocket(
        {
            "event_type": "book",
            "asset_id": "token",
            "bids": [{"price": "0.4", "size": "10"}],
            "asks": [{"price": "0.6", "size": "20"}],
            "timestamp": "100",
        }
    )
    source = PolymarketBookSource(
        wanted=lambda: frozenset({"token"}),
        connect=connect_to(socket),
        clock_ms=lambda: 456,
    )

    message = asyncio.run(first(source))

    assert message.venue == "polymarket"
    assert message.contract_id == "token"
    assert message.received_time_ms == 456
    assert json.loads(socket.sent[0])["assets_ids"] == ["token"]


def test_polymarket_adapter_reconnects_after_a_failed_session() -> None:
    socket = FakeSocket(
        {
            "event_type": "book",
            "asset_id": "token",
            "bids": [],
            "asks": [],
            "timestamp": "100",
        }
    )
    connections = iter([BrokenConnection(), FakeConnection(socket)])
    delays: list[float] = []

    def connect(*args: object, **kwargs: object) -> object:
        return next(connections)

    async def sleep(delay: float) -> None:
        delays.append(delay)

    source = PolymarketBookSource(
        wanted=lambda: frozenset({"token"}),
        connect=connect,
        sleep=sleep,
    )

    message = asyncio.run(first(source))

    assert message.contract_id == "token"
    assert delays == [5.0]
