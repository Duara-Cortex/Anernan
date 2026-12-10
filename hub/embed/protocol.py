"""Embedder adapter protocol.

The embedder is the third backend picked at install, after the broker and the store: a
local model (default), Ollama, or a hosted API. The ingest and query workers use the
same embedder. Every vector it returns is an ``Embedding`` that records the ``model_id``
and ``dimension`` that produced it, matching ``embedding`` in
``schema/definitions/graph.json``, so every stored vector records its model.
"""

from collections.abc import Sequence
from typing import Protocol, TypedDict


class Embedding(TypedDict):
    """One vector and the model that produced it; mirrors
    ``definitions.graph#/$defs/embedding``.
    """

    model_id: str
    dimension: int
    values: list[float]


class EmbedderUnavailableError(Exception):
    """The embedding backend cannot be reached or failed; agents see the error code
    ``embedder_unavailable``.
    """


class Embedder(Protocol):
    """Turns texts into vectors with one fixed model."""

    @property
    def model_id(self) -> str:
        """Identifier of the model, recorded on every vector this embedder returns."""
        ...

    @property
    def dimension(self) -> int:
        """Number of values in every vector this embedder returns."""
        ...

    async def embed(self, texts: Sequence[str]) -> list[Embedding]:
        """Embed ``texts`` in order.

        Returns one ``Embedding`` per text, in the same order, each carrying this
        embedder's ``model_id`` and ``dimension`` and exactly ``dimension`` values. An
        empty input returns an empty list. Raises ``EmbedderUnavailableError`` when the
        backend cannot be reached.
        """
        ...

    async def close(self) -> None:
        """Release connections or loaded models; calling it again is harmless."""
        ...
