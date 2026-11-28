# Saramsa

Next.js frontend (`saramsa-ai/`) and a FastAPI backend (`backend/`). Long-running work
(analysis runs, imports, tracker pushes) runs as Hatchet jobs in a separate worker
process built from the same code. See `backend/docs/architecture.md`.

## Prerequisites

- Python 3.11 with a virtualenv at `backend/venv`
- Node.js 20 and npm
- PostgreSQL 16 (local, or any reachable instance)

## Backend

```bash
cd backend
python -m venv venv && venv/Scripts/pip install -r requirements.test.txt   # Windows; venv/bin/pip elsewhere
cp .env.example .env                                                      # then fill in DATABASE_URL, Azure OpenAI, ...

venv/Scripts/python -m app.cli migrate                 # apply Alembic migrations (advisory-locked)
venv/Scripts/python -m uvicorn app.main:app --reload   # API on http://127.0.0.1:8000 (docs: /api/v1/docs)
```

With `JOB_RUNNER=inline` (the default) jobs run inside the API process and no worker is
needed. To use Hatchet, set `JOB_RUNNER=hatchet` and `HATCHET_CLIENT_TOKEN` for both
processes and start the worker:

```bash
venv/Scripts/python -m app.worker
```

Tests run against a real Postgres (`TEST_DATABASE_URL`, default
`postgresql://saramsa:saramsa@localhost:5432/saramsa_test`; the user must be allowed to
create databases):

```bash
venv/Scripts/python -m pytest -q          # default run (skips tests marked slow)
venv/Scripts/python -m pytest -q -m ""    # everything, as CI runs it
```

Schema changes: edit the models, then
`venv/Scripts/python -m alembic revision --autogenerate -m "..."` and review the file.

## Frontend

```bash
cd saramsa-ai
npm install
npm run dev     # http://localhost:3001
```

`honcho start` (with `pip install honcho`) from the repo root runs the API (after
migrating) and the frontend together, using the `Procfile` (Windows syntax).

## Deployment

See [`docs/deployment.md`](docs/deployment.md). In short: a push to `staging` tests, builds the
`saramsa-backend` (API + worker + migrations, `Dockerfile.backend`) and `saramsa-web` (Next.js,
`Dockerfile.web`) images once (`:<git-sha>`, Azure Container Registry `saramsaacr`) and deploys
them to the staging Azure Container Apps (`deploy-staging.yml`); a `v*` tag promotes the same
backend digest to production after approval, with the production frontend on Vercel
(`promote.yml`); `rollback.yml` redeploys an earlier release. Migrations run as a separate
Container Apps job before the apps roll.

Until the cutover, `master` still deploys to App Service through the legacy workflows
`legacy-appservice-api.yml` (`Dockerfile.api`, `backend/startup.sh`: migrate, then gunicorn) and
`legacy-appservice-worker.yml` (`Dockerfile.worker`, `python -m app.worker`).
