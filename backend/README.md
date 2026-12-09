# MedulaAPI backend

Run commands below from `backend/` unless otherwise specified. Settings load `.env` relative to the working directory, so start backend commands here.

## Prerequisites

- uv, which manages this project's Python 3.12 environment.
- A running native PostgreSQL 18 server, with an administrative connection available for initial setup.
- A SQL client such as pgAdmin or `psql`.

Use your existing PostgreSQL installation. If using Postgres.app, start the server there; if using Homebrew, start its service. Do not start two servers on the same port. pgAdmin is a client: opening it is not proof that it started the server.

The current development connection uses `::1` (IPv6 localhost), port `5432`. Change these values in your private `.env` if your installation differs.

## Prepare your own development database

Skip creation if you already created and verified these objects. Each teammate performs setup independently on their own machine.

Using an administrative connection in pgAdmin:

1. Under **Login/Group Roles**, create `medula_app` with a private password and **Can login** enabled. Leave superuser, role creation, and database creation privileges disabled.
2. Create a database named exactly `MedullaAPI` if it does not exist.
3. Open the Query Tool connected to **MedullaAPI** as your administrator and execute:

```sql
GRANT CONNECT ON DATABASE "MedullaAPI" TO medula_app;
GRANT USAGE, CREATE ON SCHEMA public TO medula_app;
```

The database is spelled `MedullaAPI`; the repository is `MedulaAPI`. Database names in the connection settings must match exactly. Schema grants apply to the database you are connected to.

These permissions support local development and future migrations. They are not the final production permission model; migration and runtime access will be separated before production. No application tables are created by this setup.

Verify a new connection as `medula_app`, not the administrator:

```bash
psql -h ::1 -p 5432 -U medula_app -d MedullaAPI -W
```

If `psql` is not on PATH but Homebrew `libpq` is installed, use:

```bash
"$(brew --prefix libpq)/bin/psql" -h ::1 -p 5432 -U medula_app -d MedullaAPI -W
```

Enter your password at the prompt, then run:

```sql
SELECT
    current_user,
    current_database(),
    has_schema_privilege(current_user, 'public', 'USAGE') AS can_use_schema,
    has_schema_privilege(current_user, 'public', 'CREATE') AS can_create_tables;
```

Expect `medula_app`, `MedullaAPI`, and two true values. Exit `psql` with `\q`.

## Install and configure

```bash
uv sync --locked
```

If `.env` does not already exist, copy the template:

```bash
cp .env.example .env
```

Edit your private `.env` to contain the following settings, with each key appearing once:

```dotenv
CORS_ALLOWED_ORIGINS=["http://localhost:5173"]
DB_HOST=::1
DB_PORT=5432
DB_NAME=MedullaAPI
DB_USER=medula_app
DB_PASSWORD='YOUR_LOCAL_ROLE_PASSWORD'
```

Replace the password placeholder locally; do not commit or share it. Choose dotenv quoting/escaping appropriate to your password if it contains quotes. The Python connection factory uses `URL.create`, so the password is supplied as its original value, not URL-encoded text. Real environment variables override values from `.env`.

The settings loader rejects unexpected `.env` keys. `DB_PASSWORD` must be nonempty when constructing a database engine. The health endpoint does not construct one.

## Verify Python-to-database connectivity

This read-only check creates no tables and prints no password:

```bash
uv run python - <<'PYTHON'
from sqlalchemy import text

from backend.config import Settings
from backend.database import create_database_engine

engine = create_database_engine(Settings())
try:
    with engine.connect() as connection:
        database, user = connection.execute(
            text("SELECT current_database(), current_user")
        ).one()
        print(f"Connected to database: {database}")
        print(f"Connected as user: {user}")
finally:
    engine.dispose()
PYTHON
```

Expected database: `MedullaAPI`; user: `medula_app`.

## Run the API

```bash
uv run uvicorn backend.main:app --reload
```

Health: http://127.0.0.1:8000/health

Interactive documentation: http://127.0.0.1:8000/docs

Restart after editing `.env`. CORS origins must match the browser's exact scheme, hostname, and port. CORS is a browser access policy, not authentication.

## Run ingestion processes

Run each durable ingestion process separately from `backend/`:

```bash
uv run outbox-publisher
uv run ingestion-worker
uv run ingestion-recovery
```

The recovery process detects expired worker leases and schedules a delayed retry,
or marks the job failed when its attempt budget is exhausted. Run only one
recovery process locally; production can run multiple instances because recovery
claims rows with database locks.

## Quality checks

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q
```

To format Python files: `uv run ruff format .`.

Existing tests do not require a running PostgreSQL server; the connectivity check above is separate. Current health CORS tests expect `http://localhost:5173` to be permitted. Alembic is configured below; migration commands are run by the user.

## Troubleshooting

- **Connection refused:** confirm the existing server is running and `.env` has its actual host/port.
- **Password authentication failed:** verify the password belongs to `medula_app`, not your administrator.
- **Database does not exist:** check the exact `MedullaAPI` spelling and the server you connected to.
- **Missing DB_PASSWORD:** run from `backend/` and set a nonempty password in its `.env`.
- **Permission denied for schema:** run the schema grants as an administrator connected to `MedullaAPI`, then reconnect as `medula_app`.

## Authentication foundation (step 1)

`src/backend/models/` defines users and browser login sessions. These are
schema definitions only: no auth endpoints or database tables are created yet.
One user can have multiple sessions. Each session stores a refresh-token hash,
an absolute expiry, and an optional revocation timestamp. Access JWTs will
reference the session ID; protected requests will check session/account status.
Usernames will be normalized to lowercase by the account/login service.

The user runs all migration commands. Do not use `create_all` to bypass migrations.
Refresh rotation and replay/concurrency handling are not implemented yet.

## Database migrations (step 2)

Alembic tracks schema changes as versioned Python files. `alembic/env.py` loads
`Base.metadata` and uses the same Settings/connection factory as the application.
Credentials stay in your private environment; no database URL is stored in
`alembic.ini`. Run from `backend/` so Settings reads the intended `.env`.
The application does not run migrations on startup.

The user runs every migration command. To generate the initial revision against
your existing development database:

```bash
uv run --locked alembic revision --autogenerate -m "create users and auth sessions"
```

This connects to PostgreSQL to inspect the schema and writes a candidate Python
revision under `alembic/versions/`; it does not apply the proposed table changes.
Review that file before proceeding. Expect creation of `users`, `auth_sessions`,
the user foreign key, unique constraints, check constraints, and the session
user-ID index. Investigate unexpected drops or unrelated changes. Autogenerate
is not a substitute for reviewing schema changes, particularly CHECK constraints
and any future renames or data transformations.

After review, apply and verify:

```bash
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
```

`upgrade` changes the database and records the revision in `alembic_version`.
`current` reports the applied revision. `check` detects supported schema
differences that would produce another autogenerated revision; it is not a
complete proof of schema correctness. Commit the reviewed revision with the
models. Other developers apply that same revision rather than generating it again.

No initial revision has been generated or applied as part of setup. Production
migration access must be separated from the runtime account before release.

## Password hashing (step 3)

`backend.auth.passwords` provides Argon2id hashing, verification, and detection
of hashes that need updated parameters. Only the encoded hash belongs in
`users.password_hash`. The library generates a fresh salt for every hash and
includes the salt and parameters in the encoded result; no separate salt column
is needed. Password input is preserved exactly, including whitespace and Unicode.
The helper rejects empty passwords and input above 1024 UTF-8 bytes without
truncation. This resource bound is not the account password-strength policy.

The explicit RFC 9106 low-memory profile uses 64 MiB per hashing operation.
Benchmark deployment concurrency and bound password-check work before exposing
login publicly. These synchronous helpers must not block an async event loop.
The login service must still implement rate limits, missing-user timing handling,
account status checks, and generic authentication failures. After successful
verification, it can rehash older credentials and persist the new hash.

No registration/login endpoint or session token issuance exists yet. This step
does not change the database schema and requires no migration.

## Account creation (step 4)

Set `REGISTRATION_ENABLED=true` in your private `.env` and restart the API to
allow `POST /auth/register`. It defaults to false. Submit JSON with `username`
and `password`; success returns HTTP 201 with only `id`, `username`, and
`created_at`. Registration now also creates a session and sets login cookies (see step 5).
Usernames are trimmed/lowercased and limited to 3-64 ASCII letters, digits,
underscores, dots and hyphens. Passwords are 15-128 characters, preserved exactly.
Duplicate normalized usernames return 409; this intentionally exposes username
availability. Invalid requests return 422 without echoing input/passwords.

Before public deployment, add shared abuse/rate limits, request-size limits,
and compromised-password screening. The registration switch alone is not an
abuse defense. Login/session endpoints are the next step. No schema migration
is required. Tests use an isolated in-memory SQLite database; PostgreSQL
integration and concurrent-registration verification remain release checks.

## Central logging and errors

Application modules use `from backend.logging import get_logger`, followed by
`logger = get_logger(__name__)`. Standard `debug`, `info`, `warning`, `error`, and
`exception` methods work. Set `LOG_LEVEL=INFO` (default) or `DEBUG` in `.env`.
Logs are JSON lines on stdout for collection by the deployment platform.

```python
logger.info("Account created", extra={"event": "auth.account_created"})
```

Use static messages. Never interpolate passwords, tokens, request bodies, SQL,
or exception strings into messages. The formatter permits only selected extra
fields and cannot redact arbitrary secrets deliberately placed in message text.
Exception logging includes type and stack locations, but omits exception values,
source lines and locals. Request logs include method, route template, status,
duration and a server-generated request ID; no headers, raw URLs or bodies.
Request IDs propagate into synchronous endpoint logs and return in X-Request-ID.
CORS exposes that header to the configured frontend. CORS preflight responses
are handled by CORS middleware before reaching application request logging.

Raise an expected public error using:

```python
from backend.errors import AppError

raise AppError("USERNAME_UNAVAILABLE", "Username is unavailable.", 409)
```

Errors now use `{"error": {"code": "...", "message": "...", "request_id": "..."}}`.
Validation errors additionally include safe locations/types, without raw input.
This replaces the earlier `detail` response format. Unknown failures return a
generic 500; expected errors retain their status. HTTP authentication headers
are preserved. Streaming failures after headers have been sent cannot replace
the response and are logged and re-raised.

Use `uv run uvicorn backend.main:app --reload --no-access-log` locally to avoid
Uvicorn's duplicate raw-URL access logs. This config owns the `backend` logger
namespace; Uvicorn lifecycle and third-party logs retain their own configuration.
Review server/proxy log policy separately for production. No database migration
is needed for logging or error handling.

## Login and session issuance (step 5)

`POST /auth/register` creates the user and session atomically, then sets cookies.
`POST /auth/login` accepts username/password and creates a session for an existing
active user. `GET /auth/me` returns the authenticated user after validating JWT
claims, stored session status/expiry, and account status. Database failures fail
closed. Tokens never appear in JSON responses or application logs.

Configure a cryptographically random `AUTH_SIGNING_KEY` of at least 32 bytes in
your private environment. For localhost HTTP only, set `AUTH_COOKIE_SECURE=false`;
production HTTPS must use true (the default). Access JWTs expire in 15 minutes;
sessions and random refresh credentials expire after 7 days. The database stores
only a SHA-256 verifier of the high-entropy refresh credential. Access cookies
use Path=/; refresh cookies use Path=/auth. Both are HttpOnly, SameSite=Lax,
host-only cookies. CORS permits credentialed requests from configured origins;
React must use `credentials: "include"`. Use the same hostname consistently.

Signup/login require JSON. Browser Origin is checked against explicit
AUTH_ALLOWED_ORIGINS and cross-site fetches are rejected; do not broaden these
origins with wildcards or derive trust from the Host header. Non-browser clients
may omit Origin. Future cookie-authenticated write endpoints must apply CSRF
protection as well.

Refresh rotation and logout endpoints are implemented in the following sections. No migration is needed.
Shared rate limits, compromised-password screening, PostgreSQL concurrency tests,
and deployment load testing remain required before production release.

## Refresh rotation (step 6)

`POST /auth/refresh` with JSON `{}` uses the HttpOnly refresh cookie, not the access
JWT. A successful response is 204 with new cookies. The database performs an
atomic compare-and-swap of the old refresh verifier; only one request using that
verifier can succeed. The original session deadline never moves. Cookie lifetimes
and the new access JWT expiry are capped by the remaining session lifetime.
Invalid/expired/revoked/inactive-account credentials return REFRESH_REJECTED (401).
Stale requests never clear cookies or revoke the session, avoiding destruction of
a concurrent successful refresh. No migration is required.

This implements single-use rotation, not historical token-family replay detection:
old verifiers are replaced, not retained. A replay cannot refresh, but does not
revoke a successor that may have been issued to an attacker. A lost successful
refresh response can require signing in again. Historical replay policy and
PostgreSQL multi-connection concurrency tests remain production hardening work.

Frontend refresh integration is deferred. Current work is backend-only.
The future client will need coordinated refresh requests and bounded retries;
the browser does not call the refresh endpoint automatically.

## Logout (step 7)

Send JSON `{}` to `POST /auth/logout` to revoke the current session and clear both
cookies using their original paths. It returns 204 even if already logged out.
A signed expired access JWT may identify its own session for revocation only;
otherwise the current refresh cookie identifies the session. This permits logout
when the browser has already discarded an expired access cookie. Invalid tokens
never select arbitrary sessions. Database changes commit before clearing cookies.

`POST /auth/logout-all` requires a currently valid access JWT and active account/
session; refresh first if access has expired. It revokes the user's existing
sessions and clears cookies on the calling browser. Other browsers keep their
cookies but fail subsequent authentication and refresh checks. Both endpoints
apply the existing origin and JSON checks and return no-store responses.

Revoked rows remain for inspection; `revoked_at` is populated instead of deleting
them. Logout does not cancel requests already authorized or prevent a new login
with valid credentials. Sessions from logins concurrent with logout-all may be
outside its database statement snapshot; stronger account-wide serialization
requires further design. PostgreSQL multi-connection race verification remains
pending. No migration or frontend change is required.

Manual check: login, call /me (200), logout with {}, then /me (401). For logout-all,
log in from two browsers and confirm both are rejected after either logs out all.

## Knowledge bases (issue #5 — backend)

Knowledge bases belong to a workspace and inherit its owner. Authenticated users
can create/list at `/workspaces/{workspace_id}/knowledge-bases`, and view/rename
at `/workspaces/{workspace_id}/knowledge-bases/{knowledge_base_id}` using GET/PATCH.
Create uses POST (201); other successful operations return 200. Writes accept
only `{"name": "Product documentation"}`. Names are trimmed, required, and limited
to 100 characters; duplicate names are allowed. Responses include UUID id,
workspace_id, name, created_at, and updated_at.

Lists return items, limit, offset, and total, ordered by created_at descending
then id descending. Limit defaults to 20 (1–100); offset defaults to 0 (nonnegative).
Every operation checks workspace ownership, and detail operations also check
the knowledge base's workspace. Missing/inaccessible resources return 404;
unauthenticated requests return 401. Writes reuse cookie origin protection.
Successful writes commit before returning; the session context rolls back
failed transactions when closing.

The hand-authored migration `e5a1b2c3d4f6` follows `c0b80fd0cb36`. It adds the
knowledge_bases table, workspace index, name checks, and a RESTRICT foreign key
preventing deletion of a referenced workspace. No tables are created at startup.

Per AGENTS.md, migration commands must be run by the developer, from backend/:

```bash
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

Before considering this issue complete, verify migration application against
PostgreSQL on both an empty disposable database and one at the workspace revision.
Confirm persisted create/rename behavior, timezone-aware timestamps, and rejection
of workspace deletion while it contains a knowledge base. Unit/API tests use SQLite
and do not establish PostgreSQL migration correctness. The frontend is implemented; frontend automated tests are deferred. Real PostgreSQL
integration and remote CI verification remain pending; deletion, transfer, and document upload are out of scope.


### Lexical retrieval (issue #40, first slice)

`POST /workspaces/{workspace_id}/knowledge-bases/{knowledge_base_id}/search`
uses the existing authenticated session and trusted-origin policy. Example body:

```json
{"query": "Who leads Orion?", "limit": 20, "offset": 0}
```

The response contains `knowledge_base_id`, `mode: "lexical"`, `items`, `limit`,
`offset`, and `has_more`. Hits include document name/ID, chunk ID/index, text,
PostgreSQL rank, content hash, and embedding configuration hash. Private object
storage keys and vectors are not returned. Missing/foreign scopes return 404;
unauthenticated requests return 401 and invalid bodies return 422.

This baseline uses English `plainto_tsquery` (all non-stopword terms must match),
`to_tsvector`, and `ts_rank_cd`; it is not BM25 or semantic question answering.
Punctuation-only/stopword-only queries return no hits. Only STORED, READY documents
are searched; partially processed documents are excluded. Ranking ties use the
indexed row ID. Offset pagination is deterministic for an unchanged index.

Migration `e8f9a0b1c2d3` adds the matching English full-text GIN expression index.
Apply it manually before measuring query plans/latency. Query timeouts remain
a separate follow-up. Dense search, fusion, graph
expansion, context assembly, and page/source-span provenance remain follow-ups.


### Dense retrieval

The same search endpoint accepts `{"query": "Who manages Orion?", "mode": "dense"}`.
The default remains `lexical`. Dense mode embeds the question with Vertex AI's
RETRIEVAL_QUERY task, then ranks compatible chunks by cosine similarity
(`score = 1 - cosine_distance`, not a probability). Existing GCP project, model,
location, dimensions and embedding timeout settings apply; API credentials need
Vertex AI access. Unauthorized requests never call the embedding provider.
Only READY/STORED chunks with matching provider/model/dimensions are searched.
An empty or incompatible index returns an empty list without calling Vertex AI.
Provider unavailability returns 503; rejected/malformed embeddings return 502.
There is no silent lexical fallback. Embedding calls can incur provider charges.

Dense ranking currently uses an exact, materialized tenant-scoped candidate set
for predictable results; it does not use approximate HNSW acceleration. Benchmark
before scaling. Hybrid fusion and graph/context assembly remain separate steps.
No schema changes or migrations are required.


### Hybrid retrieval

Send `{"query": "Who manages Orion?", "mode": "hybrid", "limit": 20, "offset": 0}`
to the same search endpoint. After ownership checks, the service retrieves the
first 100 lexical and first 100 dense candidates and combines their rankings
with equal-weight reciprocal-rank fusion: `sum(1 / (60 + rank))`, ranks starting
at one. Raw lexical and cosine scores are not added. The returned `score` is an
RRF score, not similarity or a probability. Duplicate document/chunk pairs count
once per channel; ties sort by document ID then chunk ID. Evidence and index
provenance are retained from the first channel containing the chunk.

Pagination applies AFTER fusion over this fixed candidate window (at most 200
unique chunks). `has_more` describes that window, not all matching documents;
offsets past it return no hits. Rankings remain stable across pages only while
the underlying data and embedding results remain unchanged. Candidate lookahead
rows are excluded. Empty channels are valid; provider errors still fail the
request explicitly (no silent fallback). The default remains lexical. Channel
queries run sequentially using the existing database session. Hybrid mode adds
embedding cost and both channel latencies. No migrations are needed.

Graph expansion and context assembly are the next separate implementation step.


### Context endpoint

`POST /workspaces/{workspace_id}/knowledge-bases/{knowledge_base_id}/context`
accepts `{"query": "Who leads Orion?", "mode": "hybrid", "max_passages": 10,
"max_facts": 20, "max_characters": 12000}`. It reuses authorized search, then
expands one hop from entities on up to 100 edges evidenced by retrieved chunks.
At most 50 facts and 30 passages may be requested; max_facts=0 disables expansion.
Neighbors are selected deterministically by relationship ID, not relevance score.
Only facts joined to current READY/STORED chunks in the authorized scope appear.
The graph currently records only the first source chunk per deduplicated edge,
so this endpoint cannot expose all supporting sources or source spans.

The response contains passages, facts (including evidence text), text_context,
characters_used, and budget_exhausted. Passages are prioritized, followed by facts.
Whole evidence blocks that cannot fit are skipped; text is never truncated.
The character budget applies to text_context INCLUDING citation labels and
separators, not the JSON envelope, and is not a model-token budget. A small budget
can return no content. Each fact carries its own evidence even when its supporting
chunk was not selected as a passage. This endpoint supplies context, not an
LLM-generated answer. No migrations are required. Query plans, retrieval quality,
latency/timeouts, and live provider/database integration remain release checks.


### Apply the lexical GIN index migration manually

From `backend/`, with the intended database configured:

```bash
uv run --locked alembic current
uv run --locked alembic upgrade e8f9a0b1c2d3
uv run --locked alembic current
```

Expected revision afterward: `e8f9a0b1c2d3`. The migration is already written;
do not generate another revision. It follows `d7e8f9a0b1c2` and adds
`ix_chunk_embeddings_text_gin` on `to_tsvector('english'::regconfig, chunk_text)`.
The normal transactional build includes existing rows, blocks writes to the
chunk table during creation, and should run with ingestion paused or during a
maintenance window. New/updated rows maintain the index automatically; no
re-ingestion is needed. The model only declares the index, and does not create
it at application startup. SQLite test schema creation omits this PostgreSQL-only
index. Index existence does not guarantee selection by the planner, especially
on small tables; representative EXPLAIN ANALYZE verification remains pending.


### Retrieval database timeouts

`RETRIEVAL_STATEMENT_TIMEOUT_MS=5000` (1–120000 ms) limits each SQL statement
within search/context retrieval, including ownership checks and graph expansion.
It is not a total request deadline: hybrid mode issues multiple queries and Vertex
AI calls retain their separate `EMBEDDING_TIMEOUT_SECONDS` setting.
PostgreSQL uses transaction-local `statement_timeout` inside a savepoint. Successful
requests restore the preceding value; failed requests roll back the savepoint,
restoring it without leaving an aborted transaction or changing pooled defaults.
SQLite tests skip the PostgreSQL configuration statements. SQLSTATE 57014 (timeout
or explicit query cancellation) becomes HTTP 504 / RETRIEVAL_QUERY_CANCELLED;
other database errors are not mislabeled. No migrations are required. Restart the
API after changing configuration. Live verification can be run with a disposable
TEST_POSTGRESQL_URL and `pytest tests/test_retrieval_timeout.py -q`.


### Worker RabbitMQ heartbeats during ingestion

The consumer runs document processing on one background thread while the
connection-owning thread pumps RabbitMQ I/O every 0.2 seconds. Broker operations,
including acknowledgements, remain on the connection thread. This prevents slow
embedding/extraction calls from starving the 60-second heartbeat. Processing stays
serial and the existing database lease heartbeat remains independent. Unexpected
processing errors are not acknowledged. Genuine broker disconnects still terminate
the worker: restart it; unacknowledged messages and database lease recovery govern
redelivery. No migrations or heartbeat disabling are required.

The outbox publisher closes its broker connection when a batch finds no work.
It reconnects lazily for the next publication, avoiding idle heartbeat expiry
without keeping a second I/O thread. This trades an extra connection setup per
isolated burst for simple idle behavior. Restart the publisher to apply changes.


### Context quality update: shared evidence and scoped roles

The `/context` response contract now has `evidence: [{evidence_id, text, sources}]`.
Each source contains document_id, chunk_id, and content_hash. Passages and facts
reference evidence_id instead of repeating text/evidence fields; `/search` is
unchanged. Identical exact text across documents shares one evidence entry and
one representative passage, retaining both source citations. `text_context`
renders each evidence body once and facts reference its ID. Citation labels,
additional source references, and fact lines all count toward max_characters.
Whole additions are rolled back if they cannot fit, avoiding dangling references.
Clients consuming the previous context shape must read text via evidence_id.

Graph seeds now match complete entity names mentioned in the question, within
the bounded retrieved-chunk seed set. Ownership questions prioritize/filter to
LEADS, OWNS, and HAS_ROLE. No recognized entity yields passages without graph
facts, rather than unrelated graph expansion. Alias resolution and semantic
fact reranking are not yet implemented. Candidate scanning remains bounded
(100 seed edges, at most 200 expanded candidates), so recall is not exhaustive.

Extraction prompt v2 preserves activity scope and distinguishes project leadership
from leadership of a review/feature. Deterministic validation requires endpoints
in evidence and conservatively checks explicit English LEADS/OWNS constructions.
The same checks suppress unsupported legacy LEADS/OWNS facts in context responses.
These checks are not general semantic entailment: indirect wording, pronouns,
other languages, and some valid paraphrases can be omitted; other predicates
only receive endpoint-presence checks. Live extraction quality still needs review.

Restart the ingestion worker to use the new prompt and restart the API to use the
new context contract. No migration is required. Stored graph rows/artifacts are
not rewritten or deleted. The existing graph store is additive: re-uploading into
the same KB does not remove old bad edges. For a clean extraction retest, use a
new test knowledge base and upload the sample once; old-KB cleanup/reconciliation
needs a separate explicit data repair. Existing retrieval can be retested now,
because the read-time role guard also applies to already stored facts.
