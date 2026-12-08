# Memory Data Model

Every memory is a node in one graph: documents are sources, while facts and entities are what agents search. Phase 1
(contracts and schemas) is not done; exact event schema fields and the Postgres DDL are to be defined in Phase 1.

## Node Kinds

| Node kind | Holds | Example |
| :--- | :--- | :--- |
| `Document` | A source file or conversation: URI, content hash, title, optional stored text | `design-notes.md` |
| `Chunk` | One passage of a document, with its embedding | Section 3 of the notes |
| `Entity` | A named thing: person, project, tool, place; canonical name plus aliases | `Anernan`, `Postgres` |
| `Fact` | One atomic statement typed as fact, decision, preference or event; optional subject, predicate, object | "Anernan stores its graph in Postgres" |

## Edges

| Edge | From -> to | Meaning |
| :--- | :--- | :--- |
| `MENTIONS` | `Fact` or `Chunk` -> `Entity` | The statement is about this entity |
| `DERIVED_FROM` | `Fact` -> `Document` or `Chunk` | Where the fact came from |
| `PART_OF` | `Chunk` -> `Document` | The chunk belongs to the document |
| `RELATES_TO` | `Entity` -> `Entity` | Typed relation, label in `rel` (`uses`, `owns`, `depends_on`) |
| `SUPERSEDES` | `Fact` -> `Fact` | The new fact replaces the old one |

## Common Fields

Every node and edge carries:

- `id` (ULID)
- `scope`
- `created_by` (agent id)
- `created_at`
- `valid_from`
- `valid_to` (empty while current)
- `event_id` (the event that wrote it)

Every stored vector also records the embedding `model_id` that produced it, and the store's vector index is built for
one dimension. Exact event schema field definitions are to be defined in Phase 1.

## Scopes

A scope is a key with one of three forms: `global`, `project:<name>` or `harness:<name>`. Each node has exactly one
scope. A recall searches the union of `global`, the agent's current project and its own harness, limited to what its
key allows.

Whether a per-machine scope is needed later for host-specific facts is an open question.

## Supersession

A new fact supersedes an old one when the harness names it in `supersedes`, or when both share subject, predicate and
scope. The old fact gets `valid_to` set and a `SUPERSEDES` edge; nothing is deleted. Recall returns current facts unless
asked for `as_of` or history.

Because all three queue brokers deliver at least once and none guarantees global order, supersession compares hub
receive times rather than arrival order. `forget` (planned, not yet built) also sets `valid_to` and never hard-deletes.
Whether superseded facts are ever pruned or kept forever is an open question.

## Postgres Mapping and Shared Schema

The schema is defined once in `schema/`, not in any one store, and is shared by Go and Python (exact event schemas and
Postgres DDL are to be defined in Phase 1).

In Postgres + pgvector (the default store):

- **`nodes`:** `kind`, `scope`, `text`, `props` as JSONB, `embedding` as `vector`, `tsvector`, validity
- **`edges`:** `src`, `dst`, `kind`, `props`, `scope`, `validity`
- **`events`:** `event id`, `agent`, `received time`, `payload` for idempotency and replay
- **Indexes:** HNSW on embeddings, GIN on text, `(src, kind)` and `(dst, kind)` on edges, partial indexes on current
  rows

Every other store (`FalkorDB`, `LadybugDB`, `ArcadeDB`, `Memgraph`) keeps the same three record types as labelled nodes
and relationships with the same properties.
