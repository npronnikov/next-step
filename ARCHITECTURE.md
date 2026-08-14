# Next Step architecture

## Decision

Next Step evolves as a modular monolith. The browser application, REST API,
realtime gateway, worker and relational database are separate runtime
components, but the product remains one repository and one application domain.

The migration follows a strangler pattern. The existing application remains at
`/`; the React application is available at `/v2`. Features move one vertical
slice at a time only after characterization tests cover their current behavior.

## Runtime components

```text
React/TypeScript SPA
  -> same-origin REST API and HttpOnly cookie session
  -> WebSocket events containing entity ID and revision

FastAPI modular monolith
  -> Pydantic HTTP contracts
  -> application services owning transaction boundaries
  -> pure domain rules
  -> SQLAlchemy repositories

PostgreSQL
  -> normalized tenant-scoped tables
  -> immutable ledger
  -> domain events and transactional outbox

Worker
  -> outbox publication
  -> recurring assignments
  -> image variants and cleanup
```

## Dependency rules

- `app/domain` has no FastAPI, SQLAlchemy or frontend dependencies.
- `app/api` owns public request and response contracts.
- `app/db` owns relational mapping, not business decisions.
- modules must not import the legacy `main` module.
- routers delegate to application services; they do not mutate ORM entities
  directly once a feature has been migrated.
- every family-owned row carries and indexes `household_id`.
- progress, balance and order changes happen in one database transaction and
  write an outbox event before commit.

## Repository layout

```text
app/
  api/          Pydantic contracts
  core/         configuration, time and stable errors
  db/           SQLAlchemy metadata and request-scoped sessions
  domain/       framework-independent rules
  migration/    one-way legacy importer
apps/web/       React, TypeScript, Vite and TanStack Query
migrations/     Alembic revisions
scripts/        OpenAPI export and migration entrypoints
tests/          characterization, domain and integration tests
```

## Data migration

The legacy database is never overwritten. By default the normalized SQLite
development database is `data/next_step_v2.db`; production should set a
PostgreSQL `DATABASE_URL`.

```bash
.venv/bin/alembic upgrade head
.venv/bin/python scripts/import_legacy_state.py
```

The importer is idempotent and can be rerun while validating a migration. A
production cutover still requires a short write freeze followed by one final
import and count/balance reconciliation.

## Frontend contracts

FastAPI OpenAPI is the source of truth. Generate TypeScript declarations with:

```bash
pnpm generate:api
```

Server data belongs to TanStack Query. URL state owns navigable filters; local
React state owns forms and dialogs. Authentication credentials are not written
to localStorage or sessionStorage.

## Verification

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
pnpm generate:api
pnpm typecheck:web
pnpm test:web
pnpm build:web
```
