# Anernan

Anernan is one shared memory hub for Claude, AGY and any other MCP-capable harness across Linux, macOS and Windows.
Every harness reads and writes the same memory graph through the connector, a local Go MCP server on each machine,
which talks only to an authentication gateway on the hub. Behind the gateway sit a queue broker (`NATS JetStream`,
`Redis Streams` or `RabbitMQ`), a pluggable graph store (`Postgres` with `pgvector`, `FalkorDB`, `LadybugDB`, `ArcadeDB`
or `Memgraph`) and a pluggable embedder (local model, `Ollama` or hosted API). Search finds seed nodes and returns their
ego graph, ranked and trimmed to a context budget, while a shared Skill tells each harness when to remember and when to
recall.

## Status

This repository is undergoing a redesign to the Shared Memory Hub. The event schemas, the MCP tool schemas, fixtures,
the two schema checkers (see [schema/README.md](schema/README.md)) and the adapter protocols in `hub/queue/`,
`hub/store/` and `hub/embed/` now exist, while the rest of Phase 1 (contracts) is not complete, and the hub workers,
adapters, Skill, MCP tools, and CLI commands are still not built.

What exists today:

- The target repository folder skeleton
- Stub `main` packages in `connector/` and `cli/`
- The async adapter protocols for the queue broker, graph store and embedder (`hub/*/protocol.py`)
- The `make` targets (`build`, `test`, `lint`, `schema-check`, `docs`, `integration`, `package`) and CI workflows
  described in [CONTRIBUTING.md](CONTRIBUTING.md)

## Architecture

Every harness connects only through its connector (the local Go MCP server on each machine) and the hub's
authentication gateway (planned, not yet built). The queue broker is internal to the hub: only the gateway and the
workers reach it, and no client touches the broker, the graph store or the workers directly.

```mermaid
flowchart LR
    Harnesses["Harnesses (Claude / AGY / MCP clients)"] -->|"stdio MCP"| Connector["Connector (local Go MCP server)"]
    Connector <-->|"API key or mutual TLS"| Gateway["Authentication gateway (Go, on the hub)"]
    Gateway -->|"anernan.write"| Broker["Queue broker (nats / redis / rabbitmq)"]
    Gateway <-->|"anernan.query"| Broker
    Broker -->|"anernan.changed"| Gateway
    Broker -->|"anernan.write"| Ingest["Python ingest worker"]
    Ingest -->|"anernan.changed"| Broker
    Broker <-->|"anernan.query"| Query["Python query worker"]
    Ingest --> Store["Graph store (postgres / falkordb / ladybug / arcadedb / memgraph)"]
    Ingest --> Embed["Embedder (local / ollama / api)"]
    Query --> Store
    Query --> Embed
```

## Target Repository Layout

- `connector/` — Go: the connector, the local MCP server on each machine (launch command `anernan connect`, proposed)
- `gateway/` — Go: the authentication gateway on the hub, with slim broker clients (planned)
- `hub/ingest/` — ingest worker
- `hub/query/` — query worker (seeds, expansion, ranking)
- `hub/queue/` — adapter protocol + `nats.py`, `redis.py`, `rabbitmq.py`
- `hub/store/` — adapter protocol + `postgres`, `falkordb`, `ladybug`, `arcadedb`, `memgraph`
- `hub/embed/` — embedder adapter protocol + `local`, `ollama`, `api`
- `schema/` — JSON schemas, shared by Go and Python
- `skill/` — `SKILL.md` and per-harness install notes
- `cli/` — Go: `install`, `join`, `agent`, `admin`
- `deploy/` — Docker Compose profile per broker
- `tests/` — contract tests per broker and per store

## Quick start (planned)

> **Planned, not yet built.** The CLI commands below (`anernan install`, `anernan agent add`, `anernan join`, as well
> as `anernan admin dead-letter` and `anernan admin reembed`) are planned and not yet implemented.

Install the hub by choosing a broker, auth mode, graph store and embedder:

```text
anernan install --broker nats|redis|rabbitmq --auth apikey|mutual-tls --store postgres|falkordb|ladybug|arcadedb|memgraph --embedder local|ollama|api
```

Register an agent on the hub to obtain a one-time join token, then join a client machine:

```text
anernan agent add --name claude@laptop --harness claude
```

```text
anernan join <hub> --token <token>
```

## What is removed

The previous FastAPI and SQLite document vault with JWT login and an admin approval queue is retired, and none of that
code carries over. See [What is removed](docs/architecture.md#what-is-removed) for the full retirement and technology
replacement tables.

## Documentation

- [Architecture](docs/architecture.md) — topology, write path, adapters, ego-graph search, MCP tools, build plan, open
  questions and retired components
- [Data Model](docs/data-model.md) — node kinds, edges, common fields, scopes, supersession and the Postgres mapping
- [Security](docs/security.md) — the authentication gateway, the open access model, scopes, credential handling and
  deletion policy
- [Contributing](CONTRIBUTING.md) — local prerequisites, `make` targets and CI parity
