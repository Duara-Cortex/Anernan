# Security

Anernan authenticates machines and agents rather than interactive human users. None of the hub workers, broker auth
configs, or CLI commands (`anernan install`, `anernan agent add`, `anernan join`, `anernan admin dead-letter`,
`anernan admin reembed`) are built yet. The event schemas are defined in [schema/README.md](../schema/README.md);
API-key and mutual TLS modes, `install` and `join` are planned for the auth and install step of the
[build plan](architecture.md#build-plan).

## Two-Layer Auth Model

Every client talks to the hub only through the queue broker; no client touches the graph store or the workers directly.
Authentication and authorisation happen in two layers:

1. **Broker layer (authentication and subject/queue permissions):**
   - **API-key mode:** each agent is its own broker user (a NATS user, Redis ACL user, or RabbitMQ user), and the API
     key's hub record maps to its `agent_id`.
   - **Mutual TLS mode:** the client certificate's common name (CN) maps to `agent_id`.
   - Broker permissions limit which subjects or queues the agent may publish to.
2. **Worker layer (scope authorisation):**
   - `agent_id` uses `<harness>@<machine>` (two lower-case slug segments, set by `anernan agent add`; see
     [schema/README.md](../schema/README.md)).
   - The ingest and query workers authorise every event against the agent's allowed scopes before touching the graph
     store.
   - Exact worker scope-claim enforcement rules are to be implemented in Phase 1.

## Scopes

A scope is a key with one of three forms:

- `global`
- `project:<slug>`
- `harness:<slug>`

Each `<slug>` matches `^[a-z0-9-]{1,64}$`; clients lower-case input and turn spaces and underscores into `-` before
sending. Per-machine scopes are not in v1, and the `machine:` prefix is reserved and rejected (see
[schema/README.md](../schema/README.md#contract-rules)).

Each node has exactly one scope. On write, the ingest worker checks that the sending agent is permitted to write to the
event's target scope. On recall, the query worker searches the union of `global`, the agent's current project and its
own harness, limited to what the agent's key allows.

## Hub Install and Client Join Credential Handling

The install and join CLI commands described below are planned and not yet built.

### Hub Install (Planned)

1. `anernan install` (with `--broker`, `--auth`, `--store` and `--embedder`) writes the hub configuration and starts the
   chosen store and broker from Docker Compose profiles (LadybugDB runs inside the workers and needs no container).
2. It runs database migrations and calls the queue adapter's `ensure_topology` to create streams, consumer groups or
   queues.
3. It creates the admin credential used by the `anernan agent` and `anernan admin` commands.

### Client Join (Planned)

1. On the hub, registering an agent sets its `<harness>@<machine>` `agent_id` and prints a one-time join token:

   ```text
   anernan agent add --name claude-laptop --harness claude --scopes global,project:anernan
   ```

2. On the client machine, joining exchanges the one-time token and stores credentials locally:

   ```text
   anernan join <hub> --token <token>
   ```

   - In API-key mode, the API key is stored in the OS keychain.
   - In mutual TLS mode, the client certificate and key are stored on the client.

3. `anernan join` writes the harness's MCP configuration to launch the connector (the local Go MCP server; proposed
   launch command `anernan connect`) and installs the Skill (`SKILL.md` or the harness's rules/instructions file).

## Deletion and History

The `forget` MCP tool (planned, not yet built) takes `node_id`, `reason` and `scope`, publishes an event, and returns an
event id. It sets `valid_to` on the target node, closes its connected edges (and for a document, closes its chunks and
facts derived only from it). `forget` is a soft close: it does not delete the node.

Similarly, superseding a fact sets `valid_to` on the old fact and adds a `SUPERSEDES` edge without deleting historical
nodes. Recall returns current facts unless asked for `as_of` or history. A separate hard delete
(purge) and the removal of unimportant or incorrect facts are required and planned for Phase 5; the retention rule is
still open.
