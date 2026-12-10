"""Queue adapter protocol.

The workers reach the broker only through this protocol, so NATS JetStream, Redis
Streams and RabbitMQ look the same to them; ``docs/architecture.md`` maps each method to
each broker.

Subjects are the four broker names below. They carry no scope: the scope travels in the
payload only.

Delivery is at least once, with no global order. A handler receives a ``Message`` and
calls exactly one of ``acknowledge`` or ``reject``. If the handler raises, or returns
without calling either, the adapter rejects the message with a reason saying so. A
rejected message is delivered again later. When a message that has already been
delivered ``max_deliveries`` times (default 5) is rejected, the adapter publishes a
dead-letter envelope (``schema/dead_letter.schema.json``) on ``anernan.dead_letter`` and
then acknowledges the original, so it is not delivered again. The envelope holds
``schema_version`` 1, the original payload, the last reject reason as ``reason``,
``delivery_count``, and ``dead_lettered_at`` in UTC. A payload that is a JSON object goes
in ``event``; any other payload goes in ``raw_payload`` as text, decoded as UTF-8 with
bytes that are not valid UTF-8 replaced by U+FFFD.
"""

from collections.abc import Awaitable, Callable
from typing import Final, Protocol

WRITE_SUBJECT: Final = "anernan.write"
QUERY_SUBJECT: Final = "anernan.query"
CHANGED_SUBJECT: Final = "anernan.changed"
DEAD_LETTER_SUBJECT: Final = "anernan.dead_letter"
SUBJECTS: Final = (WRITE_SUBJECT, QUERY_SUBJECT, CHANGED_SUBJECT, DEAD_LETTER_SUBJECT)

INGEST_GROUP: Final = "ingest"
QUERY_GROUP: Final = "query"

DEFAULT_MAX_DELIVERIES: Final = 5


class BrokerUnavailableError(Exception):
    """The broker cannot be reached or refused the operation; agents see the error code
    ``broker_unavailable``.
    """


class Message(Protocol):
    """One delivery of one message to one handler."""

    @property
    def subject(self) -> str:
        """Subject the message was published on."""
        ...

    @property
    def payload(self) -> bytes:
        """Message body exactly as published: UTF-8 encoded JSON."""
        ...

    @property
    def delivery_count(self) -> int:
        """How many times this message has been delivered, counting this delivery; 1 on
        the first.
        """
        ...

    async def acknowledge(self) -> None:
        """Mark the message as processed, so it is never delivered again."""
        ...

    async def reject(self, reason: str) -> None:
        """Mark this delivery as failed with ``reason``.

        The message is delivered again later, or dead-lettered once it has been
        delivered ``max_deliveries`` times; ``reason`` becomes the dead-letter
        ``reason``.
        """
        ...

    async def reply(self, payload: bytes) -> None:
        """Send ``payload`` as the reply to a message published with
        ``QueueAdapter.request``.

        Replying does not acknowledge the message. Raises ``ValueError`` when the
        message was not published with ``request``.
        """
        ...


type MessageHandler = Callable[[Message], Awaitable[None]]


class Subscription(Protocol):
    """A running subscription returned by ``QueueAdapter.subscribe``."""

    async def close(self) -> None:
        """Stop receiving messages. Messages not yet acknowledged are delivered again
        later, to any subscriber.
        """
        ...


class QueueAdapter(Protocol):
    """Publish, subscribe and request-reply over one broker."""

    @property
    def max_deliveries(self) -> int:
        """Deliveries allowed before a rejected message is dead-lettered; set when the
        adapter is built.
        """
        ...

    async def publish(self, subject: str, payload: bytes) -> None:
        """Publish ``payload`` on ``subject``.

        On ``anernan.write`` and ``anernan.dead_letter`` it returns only once the broker
        has stored the message durably. Raises ``BrokerUnavailableError`` when the
        broker cannot be reached.
        """
        ...

    async def subscribe(
        self, subject: str, handler: MessageHandler, *, group: str | None = None
    ) -> Subscription:
        """Deliver messages on ``subject`` to ``handler``.

        Subscribers that share a ``group`` compete: each message goes to one of them, as
        ingest workers do on ``anernan.write`` (``INGEST_GROUP``) and query workers on
        ``anernan.query`` (``QUERY_GROUP``). A group keeps its position while no
        subscriber is running. Without a group every subscriber receives every message
        published while it is subscribed, as on ``anernan.changed``.
        """
        ...

    async def request(
        self, subject: str, payload: bytes, timeout_seconds: float
    ) -> bytes:
        """Publish ``payload`` on ``subject`` and return the reply sent with
        ``Message.reply``.

        Used for recall on ``anernan.query``. Raises ``TimeoutError`` when no reply
        arrives within ``timeout_seconds``, and ``BrokerUnavailableError`` when the
        broker cannot be reached.
        """
        ...

    async def ensure_topology(self) -> None:
        """Create the streams, consumer groups, queues or exchanges the four subjects
        need, including dead-letter routing.

        Run at install. Running it again changes nothing that already exists.
        """
        ...

    async def lag(self) -> int:
        """Number of messages on ``anernan.write`` that ``INGEST_GROUP`` has not yet
        acknowledged.

        ``memory_status`` reports it as write lag.
        """
        ...

    async def healthy(self) -> bool:
        """Return whether the broker is reachable and set up; never raises."""
        ...

    async def close(self) -> None:
        """Close the connection and every subscription. Calling it more than once is
        harmless.
        """
        ...
