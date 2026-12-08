# Repo-Visual

Paste a GitHub link to a React + FastAPI + PostgreSQL project and get an interactive map of how
its code is organised, with structural problems highlighted and explained.

The app **reads** the analysed code as text. It never installs, imports or runs it.

## How it works

```
GitHub URL ─► clone (shallow, hooks off, size limits) ─► parse every file
   Python: ast            TypeScript/TSX: tree-sitter
        └──────────► resolve imports (relative, packages, tsconfig aliases, barrel files)
                       └──► one typed graph (NetworkX) ─► deterministic rules ─► findings
                                                 │
                            PostgreSQL ◄─────────┘   React Flow + ELK map, Monaco code view,
                                                     AI explanations (Claude) streamed over SSE
```

- **Nodes:** folder, file, component, hook, api_client, route, schema, service, orm_model, table,
  unresolved
- **Edges:** contains, imports, renders, calls, http_request, uses_schema, reads_table,
  writes_table, references (table → table, from foreign keys and relationships). Each one is
  marked `confirmed` or `inferred`.
- **Generated API clients** (hey-api / openapi-typescript-codegen) are recognised, so their
  methods link to the FastAPI routes they call. Router prefixes such as `settings.API_V1_STR`
  are filled in from the constant's value when it is a plain string.
- **Rules:** circular imports, routes using the DB session directly, components calling
  `fetch`/`axios` directly, shared `utils` used by only one feature, and features scattered across
  more folders than is typical *for that repo*.

## Run it locally

Backend (Python 3.12 via [uv](https://docs.astral.sh/uv/)):

```bash
cd backend
uv sync
uv run alembic upgrade head        # creates the tables (SQLite by default)
uv run uvicorn app.main:app --reload
# API docs: http://localhost:8000/docs
```

Frontend (Node 22):

```bash
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

AI explanations are optional. Copy `backend/.env.example` to `backend/.env` and set
`ANTHROPIC_API_KEY`.

Everything in Docker (PostgreSQL + backend + frontend):

```bash
docker compose up --build          # http://localhost:8080
```

## Checks

```bash
cd backend && uv run pytest && uv run ruff check . && uv run mypy app
cd frontend && npm run lint && npm run build
```
