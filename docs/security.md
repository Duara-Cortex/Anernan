# Security

Anernan authenticates machines and agents rather than interactive human users. None of the authentication gateway,
hub workers, broker configs, or CLI commands (`anernan install`, `anernan agent add`, `anernan join`, `anernan admin dead-letter`,
`anernan admin reembed`) are built yet. The event schemas are defined in [schema/README.md](../schema/README.md);
API-key and mutual TLS modes, `install` and `join` are planned for the auth and install step of the
[build plan](architecture.md#build-plan).

## Authentication Gateway and Access Model

Every client talks to the hub only through the authentication gateway (planned, not yet built; see
[Authentication Gateway](architecture.md#authentication-gateway)). The connector, the local MCP server on each machine,
never reaches the queue broker, the graph store or the workers.

### Trusted Agent Identity

The gateway authenticates every connection and takes the trusted `agent_id` from its registry, never from the payload:

| Auth mode | What the connector presents | Where the gateway gets the trusted `agent_id` |
| :--- | :--- | :--- |
| API key | The API key from the OS keychain | The registry record whose stored key hash matches the key |
| Mutual TLS | The client certificate and key | The verified certificate: its common name (CN) must equal a registered `agent_id`, and its fingerprint must match the one recorded for that agent |

The connector also writes its `agent_id` into every event. The gateway rejects an event whose `agent_id` differs from
the authenticated agent, and any request from an unknown or disabled agent, with `unauthorised_agent`, so every event it
publishes carries the checked id.

The source is the same for all three brokers. NATS JetStream, Redis Streams and RabbitMQ see only the gateway's and the
workers' own broker users, never an agent, so no broker needs to identify the sender or map certificates to users. The
broker is reachable only from the gateway and the workers.

`agent_id` uses `<harness>@<machine>` (two lower-case slug segments, set by `anernan agent add`; see
[schema/README.md](../schema/README.md)).

### Agent Registry

The registry is a SQLite file owned by the gateway on the hub's data volume. Each record holds `agent_id`, `harness`,
the credential (an API key hash or a certificate fingerprint) and `disabled`; it has no allowed-scopes field. Only
`anernan agent add`, `anernan agent disable` and `anernan agent remove`, run with the admin credential, change it.

### Open Access

Anernan is shared memory, so ownership limits only forgetting:

- Every authenticated agent can read all memory and write to any scope. Scopes are labels and search filters, not
  permissions, and neither the gateway nor the workers check them.
- Only a node's creator (`created_by`) or the admin, through `anernan admin` (planned, not yet built), may forget a
  node. The gateway cannot see `created_by`, so the ingest worker enforces this and rejects any other forget with
  `forbidden_forget`. How the gateway marks an admin event is decided in the gateway task.

## Scopes

A scope is a key with one of three forms:

- `global`
- `project:<slug>`
- `harness:<slug>`

Each `<slug>` matches `^[a-z0-9-]{1,64}$`; clients lower-case input and turn spaces and underscores into `-` before
sending. Per-machine scopes are not in v1, and the `machine:` prefix is reserved and rejected (see
[schema/README.md](../schema/README.md#contract-rules)).

Each node has exactly one scope. A scope labels a node and narrows a search; it never hides memory. A recall searches
every scope unless the agent passes a `scopes` filter, and nodes in `global`, the current project (the optional
`current_project` recall input) and the agent's own harness rank higher.

## Hub Install and Client Join Credential Handling

The install and join CLI commands described below are planned and not yet built.

### Hub Install (Planned)

1. `anernan install` (with `--broker`, `--auth`, `--store` and `--embedder`) writes the hub configuration and starts the
   chosen store and broker from Docker Compose profiles (LadybugDB runs inside the workers and needs no container).
2. It runs database migrations and calls the queue adapter's `ensure_topology` to create streams, consumer groups or
   queues.
3. It creates the admin credential used by the `anernan agent` and `anernan admin` commands, and broker users only for
   the gateway and the workers; agents get no broker credential.

### Client Join (Planned)

1. On the hub, registering an agent sets its `<harness>@<machine>` `agent_id`, records it in the gateway's registry and
   prints a one-time join token:

   ```text
   anernan agent add --name claude@laptop --harness claude
   ```

2. On the client machine, joining exchanges the one-time token with the gateway (`<hub>` is the gateway's address) and
   stores credentials locally:

   ```text
   anernan join <hub> --token <token>
   ```

   - In API-key mode, the API key is stored in the OS keychain.
   - In mutual TLS mode, the client certificate and key are stored on the client.

3. `anernan join` writes the harness's MCP configuration to launch the connector (the local Go MCP server; proposed
   launch command `anernan connect`) and installs the Skill (`SKILL.md` or the harness's rules/instructions file).

## Deletion and History

The `forget` MCP tool (planned, not yet built) takes `node_id`, `reason` and `scope`, sends an event through the
gateway, and returns an event id. Only the node's creator or the admin may forget a node (see
[Open Access](#open-access)). It sets `valid_to` on the target node, closes its connected edges (and for a document,
closes its chunks and facts derived only from it). `forget` is a soft close: it does not delete the node.

Similarly, superseding a fact sets `valid_to` on the old fact and adds a `SUPERSEDES` edge without deleting historical
nodes. Recall returns current facts unless asked for `as_of` or history. A separate hard delete
(purge) and the removal of unimportant or incorrect facts are required and planned for Phase 5; the retention rule is
still open.
