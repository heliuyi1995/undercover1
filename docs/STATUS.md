# Status

The pilot is being built from `docs/PLAN.md`. Done so far: Phase 1.

- `backend/`: FastAPI on SQLite. `backend/db.py` creates `undercover.db` at the repo root and seeds it from `data/` the first time the backend starts. Read routes: `GET /api/claims`, `/api/claims/{claim_id}`, `/api/policies/{policy_id}`, `/api/customers/{customer_id}/history`, `/api/handlers` and `/api/health`.
- `agent/`: the hello-world entry point `run(claim_id, thread_id)`, with one tool that calls the health route.
- `dashboard/`: one page that shows whether the backend is up.
- `e2e/`: one test of that page.

## Run it

- `npm run dev` starts the backend on http://localhost:8000 and the dashboard on http://localhost:5173. The API's own docs are at http://localhost:8000/docs.
- `npm run check` runs every check.

## Start over

Stop the backend, delete `undercover.db`, and start it again: it seeds a fresh queue from `data/`. `UNDERCOVER_DB` points the backend at another database file.
