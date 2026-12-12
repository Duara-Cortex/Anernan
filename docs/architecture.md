# Architecture

Anernan is one central memory hub shared by every harness on every machine. The event schemas, fixtures, the two schema
checkers (see [schema/README.md](../schema/README.md)) and the adapter protocols now exist, while the rest of Phase 1
(contracts) is not complete, and the hub workers, adapters, Skill, MCP tools, and CLI commands are still not built.

## Topology

Every harness talks to one hub, and **only through the hub's authentication gateway**.

The connector connects to the gateway with its API key or client certificate. The gateway checks who the agent is,
publishes writes and recall requests to the queue broker under its own broker credentials, and passes recall replies
and change events back. The broker is internal to the hub: only the gateway and the workers can reach it. No client
touches the broker, the graph store or the hub workers directly, so swapping the broker or the store changes only its
adapter. Ingest and query workers scale separately because they are plain queue consumers.

- **Client binaries:** the connector (the local MCP server on each machine) and the CLI ship as one static Go binary per
  OS and architecture (Linux, macOS and Windows on x86 and ARM), so a client needs nothing else installed. The proposed
  launch command for the connector is `anernan connect` (not built yet).
- **Gateway:** a Go service on the hub in a top-level `gateway/` folder (planned, not yet built); see
  [Authentication Gateway](#authentication-gateway).
- **Hub workers:** ingest and query workers ship as a Python package inside the hub's containers, built with `uv`, where
  the embedding and graph libraries are needed.
- **Shared contract:** the Go connector and gateway and the Python workers share only the JSON event schemas in
  [schema/README.md](../schema/README.md).

## Authentication Gateway

The gateway (planned, not yet built) is the only way into the hub. Identity is checked in this one place, so no broker
needs to identify the sender or map certificates to users, and the four broker names stay fixed with no scope in them.

- **Authentication:** the gateway authenticates each connection with the agent's API key or mutual TLS certificate and
  looks the agent up in its registry (see [Security](security.md#authentication-gateway-and-access-model)). The wire
  protocol (for example gRPC or a WebSocket) is decided later, in the gateway task.
- **Trusted agent id:** the connector puts its `agent_id` in every event; the gateway rejects an event whose `agent_id`
  differs from the authenticated agent with `unauthorised_agent`, so every published event carries the checked id.
- **No scope checks:** scopes are labels and search filters, not permissions, so the gateway does not check them.
- **Confirmed writes:** the gateway confirms a write to the connector only after the broker has stored it (publisher
  confirms on RabbitMQ, the JetStream acknowledgement, the stream-append reply on Redis), so a write cannot be lost
  between the client and the queue.
- **Broker clients:** the gateway needs slim Go clients for NATS JetStream, Redis Streams and RabbitMQ: publish with
  broker acknowledgement, request-reply for recall, and a subscription to `anernan.changed`. They are kept in step with
  the Python queue adapters.
- **Trade-off:** it is one more service on the hub, and every client request passes through it; if it is down, clients
  cannot reach memory.

## Write Path

A write is an event on the queue, and the ingest worker applies each event once even if it is delivered twice (see
[schema/README.md](../schema/README.md) for the event schemas).

1. The harness calls `remember` or `ingest_document` (planned, not yet built) with facts, entities, relations and a
   scope. Extraction already happened in the harness, guided by the Skill.
2. The connector validates the payload against the [event schema](../schema/README.md), adds an `event_id` (ULID) and
   its `agent_id`, and sends the event to the gateway.
3. The gateway checks the event's `agent_id` against the authenticated connection, publishes the event to
   `anernan.write` (with the `scope` carried in the payload), and confirms once the broker has stored it; the connector
   then returns the event id.
4. The broker holds the event durably until the ingest worker acknowledges it.
5. The ingest worker looks up `event_id` in the `events` table; a known id is acknowledged and skipped.
6. Any agent may write to any scope, so there is no scope check. A `forget` is applied only when the sending agent
   created the node (`created_by`) or the admin sent it; any other forget is rejected with `forbidden_forget`.
7. It resolves entities within the event's scope plus `global`: exact name or alias first, then embedding similarity
   above a threshold, else a new entity in the event's scope (`global` facts never link to `project` or `harness`
   entities).
8. It embeds new facts and chunks, writes nodes and edges in one transaction, and applies supersession.
9. It publishes `anernan.changed` with the scope, new ids, and superseded ids, then acknowledges the write.

An event that fails 5 times (configurable) moves to the dead-letter stream `anernan.dead_letter`;
`anernan admin dead-letter` (planned, not yet built) lists and replays them. All three brokers deliver at least once
and none guarantees global order, so supersession compares hub receive times, not arrival order.

## Queue Adapter

The queue adapter is one async Python protocol, [hub/queue/protocol.py](../hub/queue/protocol.py): `publish`,
`subscribe`, `request` (for recall), `ensure_topology` (run at install), and `lag` and `healthy` for `memory_status`.
A subscriber's handler receives a message with `acknowledge()`, `reject(reason)` and `reply(payload)`. A message
rejected after `max_deliveries` deliveries (default 5) is published as a dead-letter envelope on
`anernan.dead_letter`. Only the hub workers use these adapters; the gateway uses its own slim Go broker clients (see
[Authentication Gateway](#authentication-gateway)).

| Need | NATS JetStream | Redis Streams | RabbitMQ |
| :--- | :--- | :--- | :--- |
| Durable writes | Stream on `anernan.write` | Stream `anernan:write` | Durable quorum queue |
| Competing workers | Durable pull consumer | Consumer group, `XREADGROUP` | Several consumers on one queue |
| Ack and redelivery | `ack`, `nak`, `max_deliver` | `XACK`, `XAUTOCLAIM` | `basic.ack`, `basic.nack` |
| Dead letter | Max-deliveries advisory, then dead-letter stream `anernan.dead_letter` | Move after N claims | Dead-letter exchange |
| Change fan-out | Change fan-out on subject `anernan.changed` | Stream read without a group | Topic exchange |
| Request-reply | Core request with inbox | Request stream plus per-client reply key | Direct reply-to |

## Graph Store Adapter

The workers reach the graph only through a store adapter, so every store looks the same to the rest of the system. The
async protocol is in [hub/store/protocol.py](../hub/store/protocol.py):

- `migrate()` creates the schema, text index and vector index for the configured embedding dimension.
- `seen_event(event_id)` and `record_event(event)` give idempotency.
- `async with store.transaction() as transaction:` runs `upsert(nodes, edges)`, `supersede(old_id, new_id, at)`,
  `forget(node_id, at)` and `record_event(event)` in one atomic transaction; `forget` runs the decided cascade.
- `find_entities(names, scopes)` serves entity resolution, and `current_facts(subject, predicate, scope)` serves
  implicit supersession. Whether implicit supersession by subject, predicate and scope stays is still open (Phase 1
  Task 09), so `current_facts` may change.
- `seed_vector` (with an optional `kinds` filter), `seed_keyword` and `seed_entities` return seed candidates within
  the requested scopes; each takes `as_of` and an `include_history` flag.
- `expand(seeds, max_hops, fanout, scopes, as_of)` returns the ego graph's nodes and edges. It also takes the query
  vector: past the fan-out cap it keeps the neighbours most similar to the query.

Sometimes memory needs to be deleted: the system must be able to remove unimportant or incorrect facts, not only close
them with `valid_to`. Hard delete (purge) and pruning are planned in Phase 5; the store protocol has no delete method
yet.

Ranking, trimming and rendering stay in the query worker, so scoring is identical on every store; only the candidate
sets can differ.

| Store | Query language | Runs as | Licence | Note |
| :--- | :--- | :--- | :--- | :--- |
| Postgres + pgvector (default) | SQL with recursive CTEs | Server | PostgreSQL | Most mature; vectors and full text built in |
| FalkorDB | Cypher | Redis module | SSPL | Can share one Redis with the Redis Streams broker |
| LadybugDB | Cypher | Embedded file | MIT | One writer: ingest and query run in one process |
| ArcadeDB | SQL, Cypher, Gremlin | JVM server | Apache 2.0 | Multi-model, with vector and full-text indexes |
| Memgraph | Cypher | In-memory server | BSL (community) | Fast traversals; the whole graph must fit in RAM |

Postgres + pgvector is the default store: it is the most mature option and runs on ARM and x86. Kuzu was left off the
list because it was archived in October 2025; LadybugDB is its community fork.

Vector and full-text support differ between stores and versions, so Phase 1 checks each store against this interface
before its adapter is built. A store without full-text search falls back to name and alias match for keyword seeds.
LadybugDB has one writer, so the ingest and query workers run in one process; Memgraph needs the whole graph to fit in
RAM. A store that cannot compare vectors inside the traversal applies the fan-out cap in the adapter: it fetches every
neighbour of a node over the cap with its embedding and keeps the most similar to the query. The store capability matrix
(Phase 1 Task 12) completes these fallbacks.

Three brokers and five stores make 15 setups. Each adapter passes its contract tests alone; end-to-end CI runs NATS
with Postgres plus one rotating pair.

## Embedder Adapter

The embedder is the third backend picked at install, after the broker and the store.

| Backend | Runs on | Trade-off |
| :--- | :--- | :--- |
| Local (default) | Hub CPU, through ONNX Runtime or sentence-transformers | Private and free; slowest on small hardware |
| Ollama | Another machine on your network | Faster; one more service to keep running |
| Hosted API | The provider's servers | Best quality, no local compute; memory text leaves your network and costs money |

The async protocol, [hub/embed/protocol.py](../hub/embed/protocol.py), is `embed(texts)` returning one embedding per
text (`model_id`, `dimension` and `values`), plus `model_id` and `dimension`. Ingest and query workers use the same
embedder, and every stored vector records the model that made it. A store's vector index is built for one dimension, so
changing model means re-embedding every node; `anernan admin reembed` (planned, not yet built) runs that as a background
job. The default local embedding model remains an open question.

## Ego-Graph Search

`recall` (planned, not yet built) returns a small connected subgraph around the best seeds, not a flat list of hits.

1. The connector sends a request through the gateway on `anernan.query` with query text, `max_hops` (default `2`,
   maximum `4`), a token `budget` (default `2,000`, maximum `16,000`), optional `include_vectors` and `include_history`
   (both default `false`), optional `seed_ids` and `as_of`, an optional `scopes` filter and an optional
   `current_project`. Every scope is searched unless the request gives `scopes`; `current_project` only ranks.
2. **Seeds:** given `seed_ids` are used as they are. Otherwise the query worker takes the top 20 by vector similarity
   and the top 20 by full-text rank, fuses them with reciprocal rank fusion, and keeps 5. Entities whose name or alias
   appears in the query join the seeds.
3. **Expand:** the store adapter walks current edges in the requested scopes (every scope when none are given) up to
   `max_hops` hops, keeping at most 25
   neighbours per node, the ones most similar to the query, so popular entities do not flood the result.
4. **Rank:** personalised PageRank on that subgraph (using NetworkX in the query worker), restarting at the seeds, blended
   with similarity to the query, recency, and a boost for nodes in `global`, `project:<current_project>` or the agent's
   own harness. The boost ranks those nodes higher without hiding any others.
5. **Trim:** drop the lowest scores until the rendered text fits the budget, keeping the path from each kept node to its
   seed.
6. **Reply:** `status` (`"ok"` or `"error"`), returning nodes (vectors included only when `include_vectors` is `true`),
   edges, and a rendered text block the harness can drop straight into context, or a structured `error` object.

### Seed Strategies

`recall` takes an optional `strategy`; step 2 above describes `hybrid`, the default.

| Strategy | Seeds come from | Best for |
| :--- | :--- | :--- |
| `hybrid` (default) | Top 20 vector and top 20 keyword hits, rank-fused to 5, plus named entities | General questions |
| `vector` | Nearest nodes by embedding | Paraphrased or fuzzy questions |
| `keyword` | Full-text rank, or name and alias match on stores without full text | Exact terms, IDs, error strings |
| `entity` | Entities whose name or alias appears in the query | A named project, person or tool |
| `explicit` | The `seed_ids` the agent passes | Following up on a node it already holds |

Each strategy is a seeder registered in the query worker; adding one changes neither the connector nor the store
adapters. The Skill tells the harness when to pick a non-default strategy.

### Scoring Formula

```text
score(n) = alpha * PPR(n) + beta * cos(q, n) + gamma * exp(-delta_t_n / tau)

Starting values (to tune against an evaluation set):
  alpha = 0.5
  beta  = 0.35
  gamma = 0.15
  tau   = 30 days
```

Seed count, fan-out cap and `max_hops` (default `2`, maximum `4`) are bounded settings, not constants. The scope boost
in the Rank step is a further term whose weight is tuned with the others.

## MCP Tools and the Skill

The connector is the planned local stdio MCP server on each machine, with six planned tools (not yet built). Each tool
has an input and an output JSON schema; see [schema/README.md](../schema/README.md#mcp-tool-schemas).

| Tool | Status | Input | Returns |
| :--- | :--- | :--- | :--- |
| `recall` | Planned, not yet built | `query`, `strategy`, `max_hops`, `budget`, `include_vectors`, `include_history`, `seed_ids`, `as_of`, `current_project`, `scopes` | Ego graph (`nodes`, `edges`) plus rendered context (`text`) |
| `remember` | Planned, not yet built | `facts` (each with optional `supersedes`), `entities`, `relations`, `scope` | `event_id`, `accepted` |
| `ingest_document` | Planned, not yet built | `uri`, `text`, `title`, `chunks` with extracted facts, `scope` | `event_id`, `accepted` |
| `forget` | Planned, not yet built | `node_id`, `reason`, `scope` | `event_id`, `accepted`; sets `valid_to` (a soft close; hard delete is planned for Phase 5); only the node's creator or the admin may forget it |
| `neighbours` | Planned, not yet built | `node_id`, `max_hops`, `scopes` | Ego graph around a known node (`nodes`, `edges`, `text`) |
| `memory_status` | Planned, not yet built | none | `agent_id`, `scopes` (the scopes that hold memory), broker and hub health, `write_lag` |

Every tool output carries `status` (`ok` or `error`); on `error` it carries the shared `error` object (`code`,
`message`, `retryable`) instead of its results. `ingest_document` takes the document as `uri` plus `text`, and the
connector never reads local files; a `path` input could be added later as an optional field if a real need appears. How
the connector gets hub health and write lag for `memory_status` is later work; the likely design is a status request
riding `anernan.query` as a separate request type, so no new broker name is needed.

The connector also receives `anernan.changed` through the gateway, unfiltered because every agent may read every scope
(the scope travels in the payload), so a later version can surface changes as MCP resource updates where a harness
supports them.

The Skill is one `SKILL.md` installed for every harness. Where a harness has no skill mechanism, the same text goes into
its rules or instructions file. It covers:

- **When to recall:** at the start of a task, when a project, person or tool is named, and before a decision.
- **When to remember:** decisions, stated preferences, corrections and facts that will matter later; never transient task
  state.
- **How to extract:** one claim per fact, subject–predicate–object when clear, canonical entity names, and the narrowest
  fitting scope.
- **When to supersede or forget:** when the user corrects something or a fact stops being true.
- **Budget:** keep a recall to a small token budget (default 2,000, max 16,000) by default and ask for more only when
  needed.

## Build Plan

Build contracts first, then one broker end to end, then widen.

1. **Contracts:** event schemas, adapter protocol, Postgres schema and MCP tool signatures, reviewed before code.
2. **First slice:** NATS and Postgres adapters, the gateway with its NATS client, ingest and query workers, the
   connector with `remember` and `recall`, one harness (Claude Code).
3. **Other backends:** Redis Streams and RabbitMQ adapters and their gateway clients, then FalkorDB, LadybugDB,
   ArcadeDB and Memgraph, then the Ollama and hosted embedders, each passing the same contract tests.
4. **Search quality:** entity resolution, PageRank ranking, budget trimming and a small evaluation set to tune weights.
5. **Auth and install:** API-key and mutual TLS modes at the gateway, `install` and `join`, the Skill for AGY and
   other harnesses.
6. **Documents:** `ingest_document`, chunking and `DERIVED_FROM` links.

## Open Questions

Per-machine scopes are not in v1, and the `machine:` prefix is reserved and rejected (see
[schema/README.md](../schema/README.md#contract-rules)). The embedding model choice is open, alongside these five design
questions:

- Which default local embedding model and dimension, given the hub's hardware?
- Which machine hosts the hub, and how is Postgres backed up?
- Should clients buffer writes in a local outbox when the gateway is unreachable?
- Are superseded facts ever pruned, or kept forever? Partly answered: removing unimportant or incorrect facts is
  required and planned for Phase 5; the retention rule is still open.
- Who reviews the dead-letter stream, and how often?

## What is removed

The previous repository was a FastAPI document vault with an admin approval queue; every part of it is retired, and
none of the earlier code carries over. `tests/test_integration.py` is retired as well; new contract tests run the
same suite against every broker and store adapter.

### Retired parts

| Current part | What it does today | Replaced by |
| :--- | :--- | :--- |
| FastAPI REST API (`app/routers`) | Login, upload, approve, reject and search endpoints | MCP tools served by the connector through the hub's gateway |
| SQLite in WAL mode (`app/orm`) | `users` and `documents` tables, tags as JSON | Postgres graph schema |
| JWT login and `create_user` script | Username/password tokens; a dev secret hardcoded in `authorisation.py` | Per-agent API keys or mutual TLS, checked by the gateway |
| Admin approval queue | Files wait in `vault/quarantine` until an admin moves them to `vault/active` | Direct writes; supersession and `forget` handle corrections |
| Search | SQL `LIKE` over filename, summary, folder and tags | Ego-graph search |
| React/Vite UI and client-side parsing | Described in the README; no frontend code in the repo | Nothing; the harness does extraction |
| Roadmap phases 2 and 3 | Git-based sync, then MCP | The queue replaces Git sync; MCP becomes the core interface |

### Technology replacement

Every layer of the stack changes; the embedding model is the one choice still open.

| Concern | Before | After | Why |
| :--- | :--- | :--- | :--- |
| Interface | FastAPI REST | The connector, a Go MCP server (official Go MCP SDK), through the hub's gateway | Harness-native, no HTTP client code in agents |
| Transport | HTTP uploads | Adapter for NATS JetStream, Redis Streams or RabbitMQ | Durable, asynchronous, works across machines |
| Storage | SQLite in WAL mode, tags as JSON | Store adapter: Postgres + pgvector (default), FalkorDB, LadybugDB, ArcadeDB or Memgraph | Graph, vectors and text in one store; many writers |
| Search | SQL `LIKE` | Per-query seed strategy, multi-hop expansion, personalised PageRank | Relevant and connected context |
| Graph maths | None | NetworkX on the small subgraph in the query worker | Subgraphs are small; easy to swap later |
| Embeddings | None | Embedder adapter: local model (default), Ollama or hosted API | Model choice is an open question |
| Extraction | Client-side parsing (planned) | The harness's own model, guided by the Skill | No LLM needed on the hub |
| Auth | JWT with bcrypt passwords | Per-agent API keys or mutual TLS, checked by the gateway | Clients are machines and agents, not people |
| Database access | SQLAlchemy ORM, `create_all` | Each store adapter owns its migrations (Alembic for Postgres) | Explicit, versioned schema changes |
| Packaging | `requirements.txt`, run by hand | `uv`-built workers in Docker Compose on the hub; Go binaries for clients | One-command install on any OS |
