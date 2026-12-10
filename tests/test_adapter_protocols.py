"""Checks that the adapter protocols can be implemented, using minimal in-memory fakes.

mypy checks each fake against its protocol through the annotated assignments below.
The fakes are not reference adapters; the contract test suites that every real adapter
must pass come with the adapters.
"""

import asyncio
from collections.abc import AsyncIterator, Collection, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime

from hub.embed.protocol import Embedder, Embedding
from hub.queue.protocol import (
    DEAD_LETTER_SUBJECT,
    DEFAULT_MAX_DELIVERIES,
    SUBJECTS,
    Message,
    MessageHandler,
    QueueAdapter,
    Subscription,
)
from hub.store.protocol import (
    DEFAULT_FANOUT,
    Edge,
    EntityNode,
    EventRecord,
    FactNode,
    GraphStore,
    Node,
    NodeKind,
    SeedCandidate,
    StoreTransaction,
    Subgraph,
)


class FakeEmbedder:
    model_id = "fake-model"
    dimension = 3

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        return [
            {
                "model_id": self.model_id,
                "dimension": self.dimension,
                "values": [0.0, 0.0, 0.0],
            }
            for _ in texts
        ]

    async def close(self) -> None:
        return None


class FakeMessage:
    def __init__(self, subject: str, payload: bytes) -> None:
        self.subject = subject
        self.payload = payload
        self.delivery_count = 1
        self.acknowledged = False
        self.reply_payload: bytes | None = None

    async def acknowledge(self) -> None:
        self.acknowledged = True

    async def reject(self, reason: str) -> None:
        self.delivery_count += 1

    async def reply(self, payload: bytes) -> None:
        self.reply_payload = payload


class FakeSubscription:
    async def close(self) -> None:
        return None


class FakeQueue:
    max_deliveries = DEFAULT_MAX_DELIVERIES

    def __init__(self) -> None:
        self.handlers: dict[str, MessageHandler] = {}

    async def publish(self, subject: str, payload: bytes) -> None:
        handler = self.handlers.get(subject)
        if handler is not None:
            await handler(FakeMessage(subject, payload))

    async def subscribe(
        self, subject: str, handler: MessageHandler, *, group: str | None = None
    ) -> Subscription:
        self.handlers[subject] = handler
        return FakeSubscription()

    async def request(
        self, subject: str, payload: bytes, timeout_seconds: float
    ) -> bytes:
        message = FakeMessage(subject, payload)
        await self.handlers[subject](message)
        if message.reply_payload is None:
            raise TimeoutError(subject)
        return message.reply_payload

    async def ensure_topology(self) -> None:
        return None

    async def lag(self) -> int:
        return 0

    async def healthy(self) -> bool:
        return True

    async def close(self) -> None:
        return None


class FakeTransaction:
    def __init__(self, store: "FakeStore") -> None:
        self.store = store

    async def upsert(self, nodes: Sequence[Node], edges: Sequence[Edge]) -> None:
        return None

    async def supersede(self, old_id: str, new_id: str, at: datetime) -> None:
        return None

    async def forget(self, node_id: str, at: datetime) -> None:
        return None

    async def record_event(self, event: EventRecord) -> None:
        self.store.events.add(event.event_id)


class FakeStore:
    dimension = 3

    def __init__(self) -> None:
        self.events: set[str] = set()

    async def migrate(self) -> None:
        return None

    async def seen_event(self, event_id: str) -> bool:
        return event_id in self.events

    def transaction(self) -> AbstractAsyncContextManager[StoreTransaction]:
        return self._transaction()

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[StoreTransaction]:
        yield FakeTransaction(self)

    async def find_entities(
        self, names: Sequence[str], scopes: Sequence[str]
    ) -> list[EntityNode]:
        return []

    async def current_facts(
        self, subject: str, predicate: str, scope: str
    ) -> list[FactNode]:
        return []

    async def seed_vector(
        self,
        vector: Sequence[float],
        limit: int,
        scopes: Sequence[str],
        as_of: datetime | None,
        *,
        include_history: bool = False,
        kinds: Collection[NodeKind] | None = None,
    ) -> list[SeedCandidate]:
        return []

    async def seed_keyword(
        self,
        text: str,
        limit: int,
        scopes: Sequence[str],
        as_of: datetime | None,
        *,
        include_history: bool = False,
    ) -> list[SeedCandidate]:
        return []

    async def seed_entities(
        self,
        text: str,
        limit: int,
        scopes: Sequence[str],
        as_of: datetime | None,
        *,
        include_history: bool = False,
    ) -> list[SeedCandidate]:
        return [SeedCandidate(node_id="01J00000000000000000000000", score=1.0)]

    async def expand(
        self,
        seeds: Sequence[str],
        max_hops: int,
        fanout: int,
        scopes: Sequence[str],
        as_of: datetime | None,
        *,
        query_vector: Sequence[float] | None,
        include_history: bool = False,
        include_vectors: bool = False,
    ) -> Subgraph:
        return Subgraph(nodes=(), edges=())

    async def healthy(self) -> bool:
        return True

    async def close(self) -> None:
        return None


def test_subjects_are_the_four_broker_names() -> None:
    assert SUBJECTS == (
        "anernan.write",
        "anernan.query",
        "anernan.changed",
        "anernan.dead_letter",
    )
    assert DEAD_LETTER_SUBJECT == "anernan.dead_letter"
    assert DEFAULT_MAX_DELIVERIES == 5
    assert DEFAULT_FANOUT == 25


def test_embedder_fake_matches_protocol() -> None:
    embedder: Embedder = FakeEmbedder()
    embeddings = asyncio.run(embedder.embed(["one", "two"]))
    assert [embedding["model_id"] for embedding in embeddings] == [
        "fake-model",
        "fake-model",
    ]
    assert all(
        len(embedding["values"]) == embedder.dimension for embedding in embeddings
    )


def test_queue_fake_matches_protocol() -> None:
    queue_adapter: QueueAdapter = FakeQueue()

    async def answer(message: Message) -> None:
        await message.reply(b'{"status": "ok"}')
        await message.acknowledge()

    async def run() -> bytes:
        await queue_adapter.subscribe("anernan.query", answer, group="query")
        return await queue_adapter.request("anernan.query", b"{}", timeout_seconds=1.0)

    assert asyncio.run(run()) == b'{"status": "ok"}'


def test_store_fake_matches_protocol() -> None:
    store: GraphStore = FakeStore()
    event = EventRecord(
        event_id="01J00000000000000000000000",
        agent_id="claude@laptop",
        received_at=datetime(2026, 12, 10, tzinfo=UTC),
        payload={},
    )

    async def run() -> tuple[bool, Subgraph]:
        async with store.transaction() as transaction:
            await transaction.upsert([], [])
            await transaction.record_event(event)
        seeds = await store.seed_entities(
            "anernan", 5, ["global"], None, include_history=True
        )
        subgraph = await store.expand(
            [seed.node_id for seed in seeds],
            2,
            DEFAULT_FANOUT,
            ["global"],
            None,
            query_vector=[0.0, 0.0, 0.0],
        )
        return await store.seen_event(event.event_id), subgraph

    seen, subgraph = asyncio.run(run())
    assert seen
    assert subgraph == Subgraph(nodes=(), edges=())
