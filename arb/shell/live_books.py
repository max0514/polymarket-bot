"""Asynchronous live-book adapters feeding the ingestion module."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from arb.shell.ingest import BookMessage, IngestionPipeline
from arb.shell.kalshi_client import (
    KALSHI_WS_URL,
    BookState as KalshiBookState,
    apply_kalshi_message,
    kalshi_ws_headers,
)
from arb.shell.kalshi_client import subscribe_command as kalshi_subscribe
from arb.shell.polymarket_client import (
    POLYMARKET_WS_URL,
    BookState as PolymarketBookState,
    apply_polymarket_message,
)
from arb.shell.polymarket_client import subscribe_command as polymarket_subscribe

__all__ = [
    "AsyncBookSource",
    "AsyncRecordedSource",
    "KalshiBookSource",
    "PolymarketBookSource",
    "feed_async",
]

logger = logging.getLogger(__name__)

WantedContracts = Callable[[], frozenset[str]]
Connect = Callable[..., Any]
Sleep = Callable[[float], Awaitable[None]]
Clock = Callable[[], int]


class AsyncBookSource(Protocol):
    """A source that emits raw venue books without exposing session mechanics."""

    def __aiter__(self) -> AsyncIterator[BookMessage]: ...


@dataclass(frozen=True, slots=True)
class AsyncRecordedSource:
    """Finite async adapter for tests and recorded-book playback."""

    messages: tuple[BookMessage, ...]

    async def __aiter__(self) -> AsyncIterator[BookMessage]:
        for message in self.messages:
            yield message


@dataclass(frozen=True, slots=True)
class KalshiBookSource:
    """Authenticated Kalshi session with dynamic subscriptions and reconnects."""

    wanted: WantedContracts
    key_id: str
    private_key_pem: bytes
    connect: Connect | None = None
    clock_ms: Clock = lambda: int(time.time() * 1000)
    sleep: Sleep = asyncio.sleep
    receive_timeout_s: float = 5.0
    retry_delay_s: float = 5.0

    async def __aiter__(self) -> AsyncIterator[BookMessage]:
        connect = self.connect or _websocket_connect()
        while True:
            subscribed: frozenset[str] = frozenset()
            books: KalshiBookState = {}
            try:
                headers = kalshi_ws_headers(
                    key_id=self.key_id,
                    private_key_pem=self.private_key_pem,
                    timestamp_ms=self.clock_ms(),
                )
                async with connect(
                    KALSHI_WS_URL, additional_headers=headers
                ) as websocket:
                    logger.info("kalshi websocket connected")
                    command_id = 1
                    while True:
                        wanted = self.wanted()
                        if wanted != subscribed:
                            if wanted:
                                await websocket.send(
                                    kalshi_subscribe(
                                        sorted(wanted), command_id
                                    )
                                )
                                command_id += 1
                            subscribed = wanted
                        try:
                            raw = await asyncio.wait_for(
                                websocket.recv(),
                                timeout=self.receive_timeout_s,
                            )
                        except asyncio.TimeoutError:
                            continue
                        frame = json.loads(raw)
                        books, payload = apply_kalshi_message(books, frame)
                        if payload is not None and payload[0] in subscribed:
                            yield BookMessage(
                                venue="kalshi",
                                contract_id=payload[0],
                                payload=payload[1],
                                received_time_ms=self.clock_ms(),
                            )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning(
                    "kalshi websocket dropped (%s); reconnecting in %.0fs",
                    error,
                    self.retry_delay_s,
                )
                await self.sleep(self.retry_delay_s)


@dataclass(frozen=True, slots=True)
class PolymarketBookSource:
    """Public Polymarket session with subscription refresh and reconnects."""

    wanted: WantedContracts
    connect: Connect | None = None
    clock_ms: Clock = lambda: int(time.time() * 1000)
    sleep: Sleep = asyncio.sleep
    receive_timeout_s: float = 5.0
    retry_delay_s: float = 5.0
    idle_delay_s: float = 5.0

    async def __aiter__(self) -> AsyncIterator[BookMessage]:
        connect = self.connect or _websocket_connect()
        while True:
            try:
                subscribed = self.wanted()
                if not subscribed:
                    await self.sleep(self.idle_delay_s)
                    continue
                books: PolymarketBookState = {}
                async with connect(POLYMARKET_WS_URL) as websocket:
                    logger.info(
                        "polymarket websocket connected (%d tokens)",
                        len(subscribed),
                    )
                    await websocket.send(
                        polymarket_subscribe(sorted(subscribed))
                    )
                    while self.wanted() == subscribed:
                        try:
                            raw = await asyncio.wait_for(
                                websocket.recv(),
                                timeout=self.receive_timeout_s,
                            )
                        except asyncio.TimeoutError:
                            continue
                        parsed = json.loads(raw)
                        frames = parsed if isinstance(parsed, list) else [parsed]
                        for frame in frames:
                            if not isinstance(frame, dict):
                                continue
                            books, payload = apply_polymarket_message(
                                books, frame
                            )
                            if (
                                payload is not None
                                and payload[0] in subscribed
                            ):
                                yield BookMessage(
                                    venue="polymarket",
                                    contract_id=payload[0],
                                    payload=payload[1],
                                    received_time_ms=self.clock_ms(),
                                )
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning(
                    "polymarket websocket dropped (%s); reconnecting in %.0fs",
                    error,
                    self.retry_delay_s,
                )
                await self.sleep(self.retry_delay_s)


async def feed_async(
    source: AsyncBookSource, pipeline: IngestionPipeline
) -> int:
    """Consume one async source through the ingestion interface."""
    accepted = 0
    async for message in source:
        if pipeline.accept(message):
            accepted += 1
    return accepted


def _websocket_connect() -> Connect:
    import websockets

    return websockets.connect
