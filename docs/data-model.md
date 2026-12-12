# Memory Data Model

Every memory is a node in one graph: documents are sources, while facts and entities are what agents search. Phase 1
(contracts and schemas) is not done; the event schemas are defined in [schema/README.md](../schema/README.md), while
the Postgres DDL is still to be defined in Phase 1.

## Node Kinds

Every node carries the seven common fields, `kind`, and required `model_id`; `Chunk`, `Entity`, and `Fact` nodes may
also carry `embedding` when requested with `include_vectors`.

| Node kind | Holds | Example |
| :--- | :--- | :--- |
| `Document` | A source file or conversation: URI, `sha256` content hash, title, `model_id`, optional stored text | `design-notes.md` |
| `Chunk` | One passage of a document, `model_id`, and optional `embedding` | Section 3 of the notes |
| `Entity` | A named thing: person, project, tool, place; canonical name, aliases, `model_id`, optional `embedding` | `Anernan`, `Postgres` |
| `Fact` | One atomic statement typed as fact, decision, preference or event; optional subject, predicate, object, `model_id`, optional `embedding` | "Anernan stores its graph in Postgres" |

## Edges

Every edge carries `source_id` and `target_id` (validated by the hub for endpoint kinds):

| Edge | From -> to | Meaning |
| :--- | :--- | :--- |
| `MENTIONS` | `Fact` or `Chunk` -> `Entity` | The statement is about this entity |
| `DERIVED_FROM` | `Fact` -> `Document` or `Chunk` | Where the fact came from |
| `PART_OF` | `Chunk` -> `Document` | The chunk belongs to the document |
| `RELATES_TO` | `Entity` -> `Entity` | Typed relation, label in `relation` (`uses`, `owns`, `depends_on`) |
| `SUPERSEDES` | `Fact` -> `Fact` | The new fact replaces the old one |

## Common Fields

Every node and edge carries:

- `id` (ULID)
- `scope`
- `created_by` (agent id in `<harness>@<machine>` form)
- `created_at`
- `valid_from`
- `valid_to` (empty while current)
- `event_id` (the event that wrote it)

Every node records the embedding `model_id` associated with it, and the store's vector index is built for one dimension.
Exact event schema field definitions are in [schema/README.md](../schema/README.md).

## Scopes

A scope is a key with one of three forms: `global`, `project:<slug>` or `harness:<slug>`, where `<slug>` matches
`^[a-z0-9-]{1,64}$`. Clients normalise inputs by lower-casing and converting spaces and underscores into `-` before
sending. Each node has exactly one scope. A scope is a label and search filter, not a permission: a recall searches
every scope unless the agent passes a `scopes` filter, and nodes in `global`, the current project and the agent's own
harness rank higher.

Per-machine scopes are not in v1; the `machine:` prefix is reserved and rejected (see
[schema/README.md](../schema/README.md#contract-rules)).

## Supersession, Forget, and Entity Scope

The following graph mutation rules are documented in
[schema/README.md](../schema/README.md):

- **Supersession:** Each `fact_input` entry may carry its own `supersedes` list of existing fact ULIDs (replacing the
  earlier top-level `supersedes` field). In addition, the hub supersedes an existing current fact whenever a new fact
  shares its `subject`, `predicate`, and `scope`. The old fact gets `valid_to` set and a `SUPERSEDES` edge; supersession
  deletes nothing. Because all three queue brokers deliver at least once and none guarantees global order,
  supersession compares hub receive times rather than arrival order. Recall returns current facts unless asked for
  `as_of` or history.
- **Forget cascade:** `forget` (planned, not yet built) is a soft close: it sets `valid_to`. Forgetting any node
  always closes its connected edges; forgetting a `Document` also closes its `Chunk` nodes and the `Fact` nodes derived
  only from it, leaving `Entity` nodes and other facts untouched.
- **Entity scope:** Entity resolution matches the event's own `scope` plus `global`; new entities are created in the
  event's `scope`; `global` facts never link to `project` or `harness` entities.

Memory must also be removable: a separate hard delete (purge) and the removal of unimportant or incorrect facts are
required and planned for Phase 5. The pruning question is partly answered: removal is required, but the retention rule
is still open.

## Postgres Mapping and Shared Schema

The schema is defined once in `schema/`, not in any one store, and is shared by Go and Python (see
[schema/README.md](../schema/README.md) for the event schemas; the Postgres DDL is still to be defined in Phase 1).

In Postgres + pgvector (the default store):

- **`nodes`:** `kind`, `scope`, `text`, `properties` as JSONB, `embedding` as `vector`, `tsvector`, validity
- **`edges`:** `source_id`, `target_id`, `kind`, `properties`, `scope`, `validity`
- **`events`:** `event id`, `agent`, `received time`, `payload` for idempotency and replay
- **Indexes:** HNSW on embeddings, GIN on text, `(source_id, kind)` and `(target_id, kind)` on edges, partial indexes
  on current rows

Every other store (`FalkorDB`, `LadybugDB`, `ArcadeDB`, `Memgraph`) keeps the same three record types as labelled nodes
and relationships with the same properties.
