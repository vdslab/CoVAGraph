# Quick Start Guide

For the production server, see [CoVAGraph deployment](DEPLOYMENT.md).

## Prerequisites

- Docker and Docker Compose
- An API key for at least one LLM provider — or LM Studio running locally if you
  want to use a local model instead

## Setup

1. **Create your `.env`** from the sample at the repository root:

```bash
cp .env.sample .env
```

`.env.sample` documents every variable. At minimum, set:

- `SECRET_KEY` — generate one with `openssl rand -hex 32`
- `LLM_PROVIDER` — `google`, `anthropic`, `openai`, `lmstudio`, or `vertex-open`
- the API key for the provider you chose (`GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`,
  `OPENAI_API_KEY`), or `LM_STUDIO_BASE_URL` for a local model

The database defaults (`POSTGRES_*`) work as shipped.

2. **Start all services**:

```bash
docker compose up -d
```

| Service | URL |
|---|---|
| Frontend | http://localhost:5173 |
| Backend API + docs | http://localhost:8000 / http://localhost:8000/docs |
| NetworkX API | http://localhost:8001 |
| PostgreSQL | `localhost:5433` on the host (5432 inside the network) |

The Postgres port is **5433 on the host** by default, so it does not collide with
a local Postgres install. Change it with `POSTGRES_PORT` in `.env`.

**NVIDIA GPU (optional).** On a host with an NVIDIA driver and the
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/),
start with the script instead; it adds `docker-compose.gpu.yml` only when a GPU
is usable, so it is safe on any machine:

```bash
scripts/compose-up
```

The networkx-api log then says `Graph backend: nx-cugraph (CUDA GPU) ...`.
`GRAPH_BACKEND` in `.env` overrides the choice: `auto` (default), `cpu`, or
`gpu` (stop at startup when the GPU is not usable). Node centrality, exact edge
betweenness, clustering, core numbers and ForceAtlas2 from 200 nodes run on the
GPU; everything else stays on networkx. ForceAtlas2 does not reproduce a `seed`
there; set `cpu` where identical drawings matter (ADR 0059).

3. **Wait for the services to come up** (about 30 seconds):

```bash
docker compose ps
docker compose logs -f backend
```

## Using the application

1. Open http://localhost:5173 and register an account.
2. Create a new chat.
3. Upload a GraphML file — `sample_data/karate_club.graphml` is a good first one.
4. Ask for what you want in English or Japanese:

```
Show people with many friends as larger
友達が多い人を大きく表示して
```

The agent interprets the request, computes degree centrality, maps it to node
size, and explains what it did. Other things to try:

```
Show bridge nodes as larger          橋渡しをしている人を大きく表示して
Show influential nodes as larger     影響力のある人を大きく表示して
Create a subgraph of the largest connected component
```

You can switch the LLM provider and model from the selector in the chat UI; the
choice is remembered per chat.

With Docker, backend and networkx-api reload when a `.py` file is saved, and
the backend applies new Alembic migrations each time it starts. A changed
`requirements.txt` still needs `docker compose build backend networkx-api`.

## Running without Docker

`scripts/local/start.sh` runs the whole stack on macOS without Docker, keeping
its state under `.local/`. See `scripts/local/README.md`.

To run a single service against an already-running stack:

```bash
cd backend       && uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
cd networkx-api  && uvicorn app.main:app --reload --host 0.0.0.0 --port 8001
cd frontend      && npm install && npm run dev
```

Python dependencies are declared in each service's `requirements.txt` and
resolved into hash-checked `requirements.lock` files. Docker installs the locks.
The root `pyproject.toml` configures lint and typing checks. Run
`scripts/update-python-locks` with uv installed to refresh Python locks, then run
the regression checks. Frontend dependencies are installed with `npm ci`.

## Tests

```bash
cd backend       && pytest
cd networkx-api  && python -m pytest
cd frontend      && npm run test:ci && npm run lint
```

## Browser and PostgreSQL regression checks

The test stack uses a separate, ephemeral database and a deterministic assistant.
HTTP, MCP, graph calculations, tuning, stored messages and SSE are real. No LLM
key or LM Studio is required.

```bash
docker compose -p graphvis-tests -f docker-compose.evaluation.yml -f docker-compose.test.yml up -d --build --wait
cd frontend
npm ci
npx playwright install chromium
npm run test:e2e
cd ..
docker compose -p graphvis-tests -f docker-compose.evaluation.yml exec -T evaluation-db psql -U evaluation -d graphvis_evaluation -c 'CREATE DATABASE graphvis_test'
docker compose -p graphvis-tests -f docker-compose.evaluation.yml exec -T -e TEST_POSTGRES_URL=postgresql+psycopg2://evaluation:evaluation@evaluation-db:5432/graphvis_test evaluation-backend python -m pytest -q
docker compose -p graphvis-tests -f docker-compose.evaluation.yml exec -T -e TEST_POSTGRES_URL=postgresql+psycopg2://evaluation:evaluation@evaluation-db:5432/graphvis_test evaluation-networkx python -m pytest -q
# Stop only the disposable test stack:
docker compose -p graphvis-tests -f docker-compose.evaluation.yml -f docker-compose.test.yml down -v
```

Browser failures retain a screenshot and trace under `frontend/test-results/`.
The lock regression rejects database names other than `*_test` or `test_*`.
GitHub Actions runs these checks on pushes and PRs, and reports dependency
updates weekly. Dependabot proposes npm, Docker and Actions updates.

To update running images, back up PostgreSQL first, then rebuild with
`docker compose build --pull` and recreate with `docker compose up -d`.
A `docker compose up` alone does not refresh an existing base image.
PostgreSQL major upgrades require a separate dump/restore or `pg_upgrade` plan;
do not point a newer major image at the existing data directory.

## Working on several machines

`origin/main` is the only copy every machine shares, so take from it before
starting and give back as soon as a branch is merged.

```bash
# Before starting: --ff-only stops instead of mixing if this main has diverged
git switch main
git pull --ff-only
git switch -c fix/something

# When done and tested: take what the other machine pushed meanwhile
git switch main
git pull --ff-only
git merge --no-ff fix/something
git push origin main
```

- **Leaving a branch unfinished**: commit it and `git push -u origin BRANCH`, so
  the other machine can `git fetch` and `git switch BRANCH`. A stash or an
  uncommitted change stays on the machine that made it.
- **`pull --ff-only` refuses**: this machine has commits that were never pushed.
  Look with `git log origin/main..main`, then `git merge origin/main`. Do not
  force-push or `reset --hard`; both discard work.
- **Push rejected**: the other machine pushed first. `git fetch`, then
  `git merge origin/main`, test, and push again.
- **Two branches that both add an ADR or a migration** merge without a conflict
  but clash. `test_adr_numbers_are_unique` and
  `test_alembic_has_a_single_head` fail then: renumber the ADR that is not on
  `origin/main` yet, or point its migration's `down_revision` at the other one.
- **After pulling**: `docker compose up -d --build` when a `requirements.lock`,
  `package-lock.json` or Dockerfile changed. The backend migrates the database
  as it starts. `.env` is not in git; copy new settings by hand from
  `.env.sample`.

## Troubleshooting

**Services won't start**

```bash
docker compose logs
docker compose down && docker compose up -d
```

**Database connection errors** — reset the volume (this deletes all data):

```bash
docker compose down -v && docker compose up -d
```

**The frontend can't reach the backend** — confirm http://localhost:8000/docs
loads, then check the browser console for CORS errors and `CORS_ORIGINS` in
`.env`.

**The LLM doesn't respond** — check `LLM_PROVIDER` and the matching API key, then
`docker compose logs backend`. If calls hang rather than fail, you may be hitting
the container egress issue described in `.env.sample` (`PREFER_IPV6_GAI_CONF` /
`DISABLE_CONTAINER_IPV6`); pick at most one and recreate the stack.

**SSE connection issues** — confirm you are logged in, then reload the page.

## Driving the app through WebMCP (development, optional)

A coding agent can operate the page through tools the page registers
(ADR 0076): open or create a chat, load a sample, send a message and wait for
the reply, answer a question, change adjustable fields, restore a view.
Everything it sends is stored with `sent_via: "webmcp"`.

1. Set `VITE_WEBMCP=true` in `.env` and recreate the frontend:
   `docker compose up -d frontend`.
2. Use Chrome 150 or later, started with `--enable-features=WebMCP`.
3. For Claude Code, add chrome-devtools-mcp with
   `--categoryExperimentalWebmcp --chromeArg=--enable-features=WebMCP`; its
   `list_webmcp_tools` and `execute_webmcp_tool` reach the page's tools.
   Sign in on the page first. Call `get_app_state` before anything else.

Leave `VITE_WEBMCP` unset for studies and production. Layout and drawing bugs
still need a screenshot: the tools report state, not pixels.

## Gemini CLI (optional)

`.gemini/settings.json` holds the MCP server config. It refers to the GitHub
token as `${GITHUB_MCP_PAT}` (Gemini CLI expands `$VAR` and loads the root
`.env`) and must set `context.fileName` to `AGENTS.md`; without it Gemini CLI
looks for a `GEMINI.md` that does not exist. `.gemini/` is gitignored, so a
fresh clone has to recreate that setting. Do not create `.gemini/.env`: it
takes precedence over the root `.env` and hides the Google credentials.

## Stopping

```bash
docker compose down       # stop
docker compose down -v    # stop and reset the database
```

## Next steps

- [AGENTS.md](AGENTS.md) — how the repository is organised and how to change it
- [specification/](specification/README.md) — the design decisions behind the system (Japanese)
- More sample networks are in `sample_data/`
