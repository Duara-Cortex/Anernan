# Anernan Schemas

This directory defines the JSON Schema (Draft 2020-12) contracts shared by the Go client tools and Python hub workers,
together with valid and invalid fixture suites. The Go schema checker lives in `schema/` (`check.go`,
`cmd/schemacheck/`), and the Python schema checker lives in [`scripts/schema_check.py`](../scripts/schema_check.py);
the connector (the local MCP server on each machine), CLI commands, and hub workers are planned and not yet built.

## Layout and Naming Conventions

- `definitions/` — shared Draft 2020-12 definition files (`common.json`, `graph.json`, `tool.json`), preloaded into a
  local offline registry keyed by each file's absolute `$id` URN.
- `<name>.schema.json` — top-level event schemas placed directly in `schema/` (for example `write.remember.schema.json`,
  `dead_letter.schema.json`), with no version number in file names, `$id` URNs, or broker names.
- `mcp.<tool>.input.schema.json` and `mcp.<tool>.output.schema.json` — MCP tool schemas (see
  [MCP Tool Schemas](#mcp-tool-schemas)).
- `$id` URNs — top-level event schemas use `urn:anernan:schema:<name>` (such as `urn:anernan:schema:write.remember`);
  definition files use `urn:anernan:schema:definitions.common` and `urn:anernan:schema:definitions.graph`. Cross-file
  `$ref` values are absolute URNs; same-file refs remain `#/$defs/...`.
- `fixtures/<name>/valid/*.json` and `fixtures/<name>/invalid/*.json` — positive and negative test fixtures for each
  schema `<name>` (filename without `.schema.json`), where each invalid fixture breaks one rule and is named after it.

## Common Fields and Primitive Types

Defined in [`definitions/common.json`](definitions/common.json):

- `ulid`: 26-character Crockford Base32 ULID (`^[0-7][0-9A-HJKMNP-TV-Z]{25}$`).
- `timestamp`: RFC 3339 UTC timestamp with a literal `Z` suffix.
- `slug`: lower-case ASCII alphanumeric and hyphen identifier segment (`^[a-z0-9-]{1,64}$`).
- `scope`: `global`, `project:<slug>`, or `harness:<slug>` (`^(global|(project|harness):[a-z0-9-]{1,64})$`).
- `scopes`: a non-empty list of distinct scopes, used as a search filter by `query.request` and the `recall` and
  `neighbours` tool inputs.
- `agent_id`: `<harness>@<machine>` where both segments are slugs (`^[a-z0-9-]{1,64}@[a-z0-9-]{1,64}$`), checked by
  the authentication gateway.
- `model_id`: non-empty string identifying the embedding model.
- `error`: `{code, message, retryable}`, the failure object shared by `query.reply` and every MCP tool output.
- `strategy`, `max_hops` and `budget`: shared by `query.request` and the `recall` and `neighbours` tool inputs.

Every graph node and edge includes these seven metadata fields from `definitions/common.json`:

| Field | Type | Required | Meaning |
| :--- | :--- | :--- | :--- |
| `id` | `ulid` | Yes | Unique 26-character ULID assigned by the hub |
| `scope` | `scope` | Yes | Single visibility scope (`global`, `project:<name>`, or `harness:<name>`) |
| `created_by` | `agent_id` | Yes | Identifier of the agent that created the record |
| `created_at` | `timestamp` | Yes | Hub UTC timestamp (`RFC 3339` with literal `Z`) when created |
| `valid_from` | `timestamp` | Yes | UTC timestamp from which the record is valid |
| `valid_to` | `timestamp \| null` | Yes | UTC timestamp when superseded or forgotten, or `null` while current |
| `event_id` | `ulid` | Yes | ULID of the write event that created the record |

## Node Kinds

Defined in [`definitions/graph.json`](definitions/graph.json). Every node combines the seven common fields with `kind`,
required `model_id`, and its kind-specific fields (`unevaluatedProperties: false`):

| Node kind | Required fields (beyond common) | Optional fields | Meaning |
| :--- | :--- | :--- | :--- |
| `document` | `kind` (`"document"`), `uri`, `content_hash` (`sha256:<64 hex>`), `title`, `model_id` | `text` | Source file or conversation |
| `chunk` | `kind` (`"chunk"`), `text` (`chunk_text`), `model_id` | `embedding` | One passage of a document |
| `entity` | `kind` (`"entity"`), `entity_type`, `canonical_name`, `aliases`, `model_id` | `embedding` | Named person, project, tool, or place (`aliases` may be empty) |
| `fact` | `kind` (`"fact"`), `fact_type` (`fact`, `decision`, `preference`, `event`), `text` (`fact_text`), `model_id` | `subject`, `predicate`, `object`, `embedding` | One atomic statement |

When present on `chunk`, `entity`, or `fact` nodes, `embedding` is a closed object with required `model_id`, `dimension`
(integer `>= 1`), and `values` (non-empty array of numbers).

## Edge Kinds

Defined in [`definitions/graph.json`](definitions/graph.json). Every edge carries the seven common fields plus `kind`,
`source_id`, and `target_id`; `relation` (non-empty string) is required when `kind` is `RELATES_TO` and forbidden
otherwise. Because JSON Schema cannot inspect the node kinds behind `source_id` and `target_id`, the hub enforces the
allowed endpoint kinds:

| Edge `kind` | From -> to (enforced by hub) | Meaning |
| :--- | :--- | :--- |
| `MENTIONS` | `Fact` or `Chunk` -> `Entity` | The statement or passage is about this entity |
| `DERIVED_FROM` | `Fact` -> `Document` or `Chunk` | Where the fact was extracted from |
| `PART_OF` | `Chunk` -> `Document` | The chunk belongs to the document |
| `RELATES_TO` | `Entity` -> `Entity` | Typed relation carrying a required `relation` label (`uses`, `owns`, `depends_on`) |
| `SUPERSEDES` | `Fact` -> `Fact` | The new fact replaces the old one |

## Scope Model

A scope is a key matching `^(global|(project|harness):[a-z0-9-]{1,64})$`:

- `global`
- `project:<slug>`
- `harness:<slug>`

Each `<slug>` segment is 1 to 64 lower-case ASCII letters, digits, or hyphens (`^[a-z0-9-]{1,64}$`). Clients lower-case
input and convert spaces and underscores to `-` before sending. The `machine:` scope prefix is reserved and rejected in
v1. Each node and edge belongs to exactly one scope. Scopes are labels and search filters, not permissions: every
authenticated agent may read every scope and write to any scope. On recall, the query worker searches every scope
unless the request gives `scopes`, and ranks nodes in `global`, `project:<current_project>` and the agent's own harness
higher.

## Event Schemas

All seven event schemas live directly in `schema/`, carry `schema_version` (`const: 1`), and reject unknown fields at
every closed object level:

| Schema | Required fields | Optional fields |
| :--- | :--- | :--- |
| [`write.remember.schema.json`](write.remember.schema.json) | `schema_version`, `operation` (`"remember"`), `event_id`, `agent_id`, `scope` (plus at least one of `facts`, `entities`, `relations`) | `facts` (`maxItems: 500`, each item may carry `supersedes`), `entities` (`maxItems: 500`), `relations` (`maxItems: 500`, items `{from, to, relation}`) |
| [`write.ingest_document.schema.json`](write.ingest_document.schema.json) | `schema_version`, `operation` (`"ingest_document"`), `event_id`, `agent_id`, `scope`, `document` (`uri`, `content_hash`), `chunks` (`text`) | `document.title`, `document.text`, `chunks[].facts` (`maxItems: 500`) |
| [`write.forget.schema.json`](write.forget.schema.json) | `schema_version`, `operation` (`"forget"`), `event_id`, `agent_id`, `scope`, `node_id`, `reason` | — |
| [`query.request.schema.json`](query.request.schema.json) | `schema_version`, `request_id`, `agent_id` (plus at least one of `query`, `seed_ids`) | `query`, `strategy` (default `"hybrid"`), `max_hops` (`1`–`4`, default `2`), `budget` (`1`–`16000`, default `2000`), `include_vectors` (default `false`), `include_history` (default `false`), `seed_ids`, `as_of`, `current_project` (a slug without the `project:` prefix; ranks only), `scopes` (search filter) |
| [`query.reply.schema.json`](query.reply.schema.json) | `schema_version`, `request_id`, `status` (`"ok"` or `"error"`); `"ok"` requires `nodes`, `edges`, `text` and forbids `error`; `"error"` requires `error` (`code`, `message`, `retryable`) and forbids `nodes`, `edges`, `text` | `nodes`, `edges`, `text`, `error` (determined by `status`) |
| [`changed.schema.json`](changed.schema.json) | `schema_version`, `event_id`, `scope`, `new_ids`, `superseded_ids` | — |
| [`dead_letter.schema.json`](dead_letter.schema.json) | `schema_version`, `reason`, `delivery_count`, `dead_lettered_at`, and exactly one of `event` (a JSON object) or `raw_payload` (text, when the payload is not a JSON object) | — |

## MCP Tool Schemas

The connector, the local MCP server on each machine, serves six tools. Each has an input and an output schema in
`schema/`, named `mcp.<tool>.input.schema.json` and `mcp.<tool>.output.schema.json`, with `$id`
`urn:anernan:schema:mcp.<tool>.input` and `urn:anernan:schema:mcp.<tool>.output`. Tool schemas carry no
`schema_version`: the connector adds `schema_version`, `agent_id` and its own ids when it turns a tool call into an
event, applies the input defaults, and sends the event to the authentication gateway, which publishes it on the broker.

| Tool | Input fields | Output on success | Broker event |
| :--- | :--- | :--- | :--- |
| `recall` | `query` or `seed_ids` (at least one), `strategy`, `max_hops`, `budget`, `include_vectors`, `include_history`, `as_of`, `current_project`, `scopes` | `nodes`, `edges`, `text` | `query.request`, answered by `query.reply` |
| `neighbours` | `node_id` (required), `max_hops`, `scopes` | `nodes`, `edges`, `text` | `query.request` with `strategy` `"explicit"` and `seed_ids` `[node_id]` |
| `remember` | `scope` (required), at least one of `facts` (each may carry `supersedes`), `entities`, `relations` | `event_id`, `accepted: true` | `write.remember` |
| `ingest_document` | `scope`, `uri`, `text`, `chunks` (all required), `title` | `event_id`, `accepted: true` | `write.ingest_document` |
| `forget` | `node_id`, `reason`, `scope` (all required) | `event_id`, `accepted: true` | `write.forget` |
| `memory_status` | none | `agent_id`, `scopes` (the scopes that hold memory), `broker.healthy`, `hub.healthy`, `write_lag` (`null` when unknown) | Later work |

Every output carries `status` (`"ok"` or `"error"`). On `"error"` it carries only the shared `error` object from
`definitions/common.json` (`code`, `message`, `retryable`), the same object as in `query.reply`. The shared output
shapes live in `definitions/tool.json`.

- `ingest_document` takes the document as `uri` plus `text`; the connector computes `content_hash` from `text` and never
  reads local files. A `path` input could be added later as an optional field if a real need appears.
- `forget` returns `accepted` before the ingest worker checks the node's creator, so a `forbidden_forget` rejection
  reaches the dead-letter stream, not the tool output.
- The connector does not detect the current project (no environment variable, git root or working folder): the harness
  passes `current_project` as a `recall` input. Example: agent `claude@laptop` calls `recall` with `query`
  `"Which store did we choose?"` and `current_project` `"anernan"`; every scope is searched, and nodes in
  `project:anernan`, `global` and `harness:claude` rank higher.
- How the connector gets hub health and write lag for `memory_status` is later work; the likely design is a status
  request riding `anernan.query` as a separate request type, so no new broker name is needed.
- MCP clients cannot resolve `urn:anernan:schema:` references, so the connector must inline the shared definitions when
  it serves these schemas. Some harnesses may also reject a top-level `anyOf` in a tool input (`recall`, `remember`);
  that is not yet checked.

## Contract Rules

1. **Full-word naming:** Short forms are written out in full everywhere (`source_id`, `target_id`, `max_hops`, `relation`,
   `dead_letter`, `definitions/`), keeping only `id`, `*_id`, `uri`, `url`, `ULID`, `JSON`, `MCP`, and `API` (and JSON
   Schema's own `$defs` keyword).
2. **Version-free identifiers and broker names:** File names, `$id` URNs (`urn:anernan:schema:<name>`), and broker
   subjects/streams (`anernan.write`, `anernan.query`, `anernan.changed`, `anernan.dead_letter`) omit version numbers and
   scope suffixes; `schema_version` (`const: 1`) remains inside each event payload. The broker names are internal to the
   hub: only the authentication gateway and the workers use them.
3. **Scopes and slugs:** Scopes are `global`, `project:<slug>`, or `harness:<slug>` with `^[a-z0-9-]{1,64}$`. Clients
   normalise input by lower-casing and replacing spaces and underscores with `-`. Per-machine scopes are not in v1, and
   the `machine:` prefix is reserved and rejected.
4. **Agent identity:** `agent_id` uses `<harness>@<machine>` (two slugs, e.g. `claude@laptop`), assigned by
   `anernan agent add`. The authentication gateway maps an API key's registry record or a mutual-TLS certificate's
   common name to it and rejects an event whose `agent_id` differs (`unauthorised_agent`).
5. **Content hash:** `content_hash` uses `^sha256:[0-9a-f]{64}$`.
6. **Model identity and embeddings:** Every graph node requires `model_id`. `embedding` is an optional closed
   `{model_id, dimension, values}` object omitted from query replies unless `include_vectors` is `true`.
7. **Bounds and defaults:** `fact_text` max 4,096 characters (4 KiB UTF-8 bytes); `chunk_text` max 32,768 characters
   (32 KiB UTF-8 bytes); `facts`, `entities`, `relations`, and `chunks[].facts` max 500 items per array; 4 MiB max
   event payload; `max_hops` 1–4 (default 2); `budget` 1–16,000 tokens (default 2,000).
8. **Supersession:** `supersedes` sits on each `fact_input` item rather than at the top level of `write.remember`. A new
   fact also supersedes any current fact sharing its `subject`, `predicate`, and `scope`, ordered by hub receive time.
9. **Entity scope:** Entity resolution matches the event's own `scope` plus `global`; new entities are created in the
   event's `scope`; `global` facts never link to `project` or `harness` entities.
10. **Forget rule:** Forgetting a node sets `valid_to` on that node and always closes its edges; forgetting a `document`
    also closes its `chunk` nodes and the `fact` nodes derived only from it. Entities and other facts are untouched.
    Forget is a soft close; a separate hard delete (purge) is required and planned for Phase 5.
11. **Errors:** `query.reply` and every tool output carry `status` (`"ok"` or `"error"`) and structured `error` codes
    (`invalid_request`, `unauthorised_agent`, `forbidden_forget`, `unsupported_version`, `limit_exceeded`, `timeout`,
    `broker_unavailable`, `store_unavailable`, `embedder_unavailable`).
12. **Access:** Every authenticated agent may read all memory and write to any scope; scopes are labels and search
    filters, not permissions. Only a node's creator (`created_by`) or the admin may forget it (`forbidden_forget`).

## Rules Enforced Outside the Schema

JSON Schema Draft 2020-12 cannot express cross-record or UTF-8 byte-level constraints, so the connector, the
authentication gateway and the hub enforce:

- **Agent identity:** The gateway rejects an event whose `agent_id` differs from the authenticated agent, and any request
  from an unknown or disabled agent (`unauthorised_agent`).
- **Forget permission:** The ingest worker applies a forget only from the node's creator (`created_by`) or the admin
  (`forbidden_forget` otherwise).
- **Edge endpoint kinds:** `MENTIONS` (`Fact`/`Chunk` -> `Entity`), `DERIVED_FROM` (`Fact` -> `Document`/`Chunk`),
  `PART_OF` (`Chunk` -> `Document`), `RELATES_TO` (`Entity` -> `Entity`), `SUPERSEDES` (`Fact` -> `Fact`).
- **Embedding consistency:** `embedding.values` length must equal `embedding.dimension`, and `embedding.model_id` must
  match the node's `model_id`.
- **Byte limits:** The connector enforces UTF-8 byte caps of 4 KiB on `fact_text`, 32 KiB on `chunk_text`, and 4 MiB on
  any complete event payload (`maxLength` in JSON Schema counts characters rather than UTF-8 bytes; array caps are 500
  items per array).
- **Scope normalisation:** Clients lower-case scope inputs and turn spaces and underscores into `-` before sending.
- **Entity-scope resolution:** Entity resolution matches the event's own `scope` plus `global`; new entities are created
  in the event's `scope`; `global` facts never link to `project` or `harness` entities.
- **Forget cascade:** Forgetting a node closes its connected edges (`valid_to`); forgetting a document also closes its
  chunks and facts derived solely from it, leaving entities and other facts open.
- **Implicit supersession:** The hub supersedes prior current facts sharing `subject`, `predicate`, and `scope` (in
  addition to explicit `supersedes` ULIDs), using hub receive timestamps.
- **Vector inclusion:** The query worker omits `embedding` objects from reply nodes unless `include_vectors` is `true`
  on the request.
- **Schema upcasting:** Ingest supports exactly one older `schema_version` and upcasts it to the current version before
  applying the event.

## Still Unconfirmed

The following details remain provisional and await confirmation before worker and connector implementation:

- The `operation` discriminator field on write events (`remember`, `ingest_document`, `forget`).
- `from` and `to` field names on `write.remember` relation inputs.
- `mentions` on `fact_input`.
- `recall` requiring at least one of `query` or `seed_ids`.
- `model_id` required on every node including `document`.
- Whether 500 is also a combined per-event cap across `facts`, `entities`, and `relations` (in addition to the 500-per-array
  schema limits).

## Version Policy

- Bump `schema_version` only on breaking changes (removing, renaming, or retyping a field).
- Adding an optional field keeps the existing `schema_version`.
- Ingest upgrades the previous `schema_version` to the current one before applying the event.
- Only one older `schema_version` is supported at a time.

## Validation and Parity Checks

Run both the Python and Go schema validators and verify byte-identical stdout parity with:

```text
make schema-check
```

The Go check relies on the library's own schema parsing while the Python check validates against the Draft 2020-12
metaschema, so Python is the stricter check of the schema files themselves.
