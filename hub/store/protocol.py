"""Graph store adapter protocol.

The workers reach the graph only through this protocol, so Postgres + pgvector
(default), FalkorDB, LadybugDB, ArcadeDB and Memgraph look the same to them. Ranking,
trimming and rendering stay in the query worker, so scoring is identical on every store;
only the candidate sets can differ.

Node and edge types mirror ``schema/definitions/graph.json`` and
``schema/definitions/common.json``. Their timestamps are UTC strings as on the wire;
method arguments such as ``at`` and ``as_of`` are timezone-aware ``datetime`` values.

Every write for one event runs in one atomic transaction::

    async with store.transaction() as transaction:
        await transaction.upsert(nodes, edges)
        await transaction.supersede(old_id, new_id, at)
        await transaction.forget(node_id, at)
        await transaction.record_event(event)

Leaving the block normally commits everything; leaving it with an exception rolls
everything back.

Every read takes ``scopes`` and returns only nodes and edges in those scopes. It also
takes ``as_of`` (``None`` means now) and ``include_history``. With ``include_history``
false, only nodes and edges valid at ``as_of`` are returned: ``valid_from`` at or before
``as_of`` and ``valid_to`` empty or after it. With ``include_history`` true, superseded
and forgotten ones are returned too.

Store fallbacks, pending Phase 1 Task 12 (the store capability matrix), which checks
vector and full-text support for each store and version and completes this list:

- A store without full-text search answers ``seed_keyword`` with name and alias match.
- LadybugDB is an embedded file with one writer, so the ingest and query workers run in
  one process.
- Memgraph keeps the whole graph in memory, so the graph must fit in RAM.
- A store that cannot compare vectors inside the traversal applies the fan-out cap in the
  adapter: for a node with more than ``fanout`` neighbours it fetches all of them with
  their embeddings and keeps the most similar to ``query_vector`` in Python. The result
  is the same; popular entities cost more data and time.

Known requirement for later: sometimes memory needs to be deleted. The system must be
able to remove unimportant or incorrect facts, not only close them with ``valid_to``.
Hard delete (purge) and pruning are planned in Phase 5; this protocol has no delete
method yet.

Still open: whether implicit supersession by subject, predicate and scope stays is
decided in Phase 1 Task 09, so ``current_facts`` may change.
"""

from collections.abc import Collection, Mapping, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal, NotRequired, Protocol, TypedDict

from hub.embed.protocol import Embedding

DEFAULT_FANOUT: Final = 25

type NodeKind = Literal["document", "chunk", "entity", "fact"]
type EdgeKind = Literal[
    "MENTIONS", "DERIVED_FROM", "PART_OF", "RELATES_TO", "SUPERSEDES"
]
type FactType = Literal["fact", "decision", "preference", "event"]


class RecordMetadata(TypedDict):
    """Fields every node and edge carries; mirrors
    ``definitions.common#/$defs/metadata``.
    """

    id: str
    scope: str
    created_by: str
    created_at: str
    valid_from: str
    valid_to: str | None
    event_id: str


class DocumentNode(RecordMetadata):
    """A source document; mirrors ``definitions.graph#/$defs/document``."""

    kind: Literal["document"]
    uri: str
    content_hash: str
    title: str
    text: NotRequired[str]
    model_id: str


class ChunkNode(RecordMetadata):
    """A slice of a document; mirrors ``definitions.graph#/$defs/chunk``."""

    kind: Literal["chunk"]
    text: str
    model_id: str
    embedding: NotRequired[Embedding]


class EntityNode(RecordMetadata):
    """A named thing; mirrors ``definitions.graph#/$defs/entity``."""

    kind: Literal["entity"]
    entity_type: str
    canonical_name: str
    aliases: list[str]
    model_id: str
    embedding: NotRequired[Embedding]


class FactNode(RecordMetadata):
    """One statement; mirrors ``definitions.graph#/$defs/fact``."""

    kind: Literal["fact"]
    fact_type: FactType
    text: str
    subject: NotRequired[str]
    predicate: NotRequired[str]
    object: NotRequired[str]
    model_id: str
    embedding: NotRequired[Embedding]


type Node = DocumentNode | ChunkNode | EntityNode | FactNode


class Edge(RecordMetadata):
    """A directed edge; mirrors ``definitions.graph#/$defs/edge``. ``relation`` is set
    only on ``RELATES_TO``.
    """

    kind: EdgeKind
    source_id: str
    target_id: str
    relation: NotRequired[str]


@dataclass(frozen=True)
class SeedCandidate:
    """A node that may seed a search, with the store's own score (higher is better,
    comparable within one call).
    """

    node_id: str
    score: float


@dataclass(frozen=True)
class Subgraph:
    """Nodes and edges returned by ``GraphStore.expand``."""

    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]


@dataclass(frozen=True)
class EventRecord:
    """A write event as the hub received it, kept for idempotency and replay."""

    event_id: str
    agent_id: str
    received_at: datetime
    payload: Mapping[str, object]


class StoreUnavailableError(Exception):
    """The store cannot be reached or failed; agents see the error code
    ``store_unavailable``.
    """


class StoreTransaction(Protocol):
    """The writes for one event; all of them commit together or not at all."""

    async def upsert(self, nodes: Sequence[Node], edges: Sequence[Edge]) -> None:
        """Insert nodes and edges, or replace those whose ``id`` already exists.

        Raises ``ValueError`` for an embedding whose ``dimension`` differs from the
        store's ``dimension`` or whose number of values differs from its ``dimension``.
        """
        ...

    async def supersede(self, old_id: str, new_id: str, at: datetime) -> None:
        """Close fact ``old_id`` because fact ``new_id`` replaces it: set its
        ``valid_to`` to ``at``.

        ``at`` is the hub receive time of the event. ``new_id`` is upserted in the same
        transaction or already stored; the ingest worker adds the ``SUPERSEDES`` edge
        from ``new_id`` to ``old_id`` with ``upsert``.
        """
        ...

    async def forget(self, node_id: str, at: datetime) -> None:
        """Close node ``node_id`` and every current edge touching it, setting
        ``valid_to`` to ``at``.

        Forgetting a document also closes its chunks and the facts derived only from
        that document or its chunks, with their edges. Nothing is deleted.
        """
        ...

    async def record_event(self, event: EventRecord) -> None:
        """Record ``event`` so that ``GraphStore.seen_event`` returns true once the
        transaction commits.
        """
        ...


class GraphStore(Protocol):
    """Graph, vector and text storage behind one interface."""

    @property
    def dimension(self) -> int:
        """Embedding dimension the vector index is built for."""
        ...

    async def migrate(self) -> None:
        """Create or update the schema, the full-text index and the vector index for
        ``dimension``.

        Running it again changes nothing that already exists.
        """
        ...

    async def seen_event(self, event_id: str) -> bool:
        """Return whether the event was already recorded with
        ``StoreTransaction.record_event``.
        """
        ...

    def transaction(self) -> AbstractAsyncContextManager[StoreTransaction]:
        """Open one atomic transaction; see the module documentation."""
        ...

    async def find_entities(
        self, names: Sequence[str], scopes: Sequence[str]
    ) -> list[EntityNode]:
        """Return current entities in ``scopes`` whose ``canonical_name`` or any alias
        equals one of ``names``, ignoring case.

        The ingest worker uses it for entity resolution.
        """
        ...

    async def current_facts(
        self, subject: str, predicate: str, scope: str
    ) -> list[FactNode]:
        """Return current facts in ``scope`` with this ``subject`` and ``predicate``.

        The ingest worker uses it for implicit supersession, which may change in Phase 1
        Task 09.
        """
        ...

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
        """Return at most ``limit`` nodes nearest to ``vector``, best first, only of
        ``kinds`` when given.
        """
        ...

    async def seed_keyword(
        self,
        text: str,
        limit: int,
        scopes: Sequence[str],
        as_of: datetime | None,
        *,
        include_history: bool = False,
    ) -> list[SeedCandidate]:
        """Return at most ``limit`` nodes ranked by full-text match to ``text``, best
        first.

        A store without full-text search matches entity names and aliases instead.
        """
        ...

    async def seed_entities(
        self,
        text: str,
        limit: int,
        scopes: Sequence[str],
        as_of: datetime | None,
        *,
        include_history: bool = False,
    ) -> list[SeedCandidate]:
        """Return at most ``limit`` entities whose ``canonical_name`` or an alias
        appears in ``text``.
        """
        ...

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
        """Return the ego graph around ``seeds``: the seeds and every node within
        ``max_hops`` edges, with the edges between them.

        Each node keeps at most ``fanout`` neighbours (``DEFAULT_FANOUT`` is 25), so
        popular entities do not flood the result. When a node has more, it keeps the
        ``fanout`` neighbours whose embeddings are most similar (cosine) to
        ``query_vector``; neighbours without an embedding, such as documents, rank after
        those with one, and ties go to the most recent ``valid_from``. ``query_vector``
        is ``None`` when recall has no query text (``seed_ids`` only); the most recent
        ``valid_from`` is then kept. Nodes carry their ``embedding`` only when
        ``include_vectors`` is true.
        """
        ...

    async def healthy(self) -> bool:
        """Return whether the store is reachable and migrated; never raises."""
        ...

    async def close(self) -> None:
        """Close connections. Calling it more than once is harmless."""
        ...
