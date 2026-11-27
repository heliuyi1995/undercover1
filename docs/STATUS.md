# Status

The pilot is being built from `docs/PLAN.md`. Done so far: Phases 1 to 5.

- `backend/`: FastAPI on SQLite. `backend/db.py` creates `undercover.db` at the repo root and seeds it from `data/` the first time the backend starts. Read routes: `GET /api/claims`, `/api/claims/{claim_id}`, `/api/policies/{policy_id}`, `/api/customers/{customer_id}/history`, `/api/handlers`, `/api/claims/{claim_id}/steps`, `/api/instructions` and `/api/health`. Actions: `POST /api/claims/{claim_id}/start`, `/steps`, `/decision`, `/payment` and `/sign-off`. The backend refuses a payment over the $1,000 limit in `data/company.json` until a handler signs off, and checks every decision before it records it.
- `backend/instructions.md`: the agent's instructions, served with the policy wording inserted.
- `agent/`: the UnderCover Agent, LangChain's `create_agent` on OpenRouter with five tools tied to the claim it works: `get_claim`, `get_policy`, `get_claim_history`, `record_decision` and `pay_claim`. It reaches the backend only through the API, posts each step as it works, and stops after 12 model calls. The entry point is `run(claim_id, thread_id)`.
- `dashboard/`: React, Vite and TypeScript in the UnderCover brand, light and dark, with a small hash router.
  - `#/`: the queue, every claim in order with its state, decision and payout, and the count in each state. It refreshes every five seconds.
  - `#/claims/<id>`: one claim in full: the story, items, documents, policy and earlier claims; the decision with its reason, section and payout; the agent's steps, each opening to its detail; and, for a payout over the limit, the sign-off by a handler with the authority. It refreshes every two seconds, so the steps appear as the agent works.
  - `#/instructions`: the agent's instructions with the policy wording, rendered with `react-markdown`, read only.
- `e2e/`: one test that the queue loads from the backend.

## Run it

- `npm run dev` starts the backend on http://localhost:8000 and the dashboard on http://localhost:5173. The API's own docs are at http://localhost:8000/docs.
- With `npm run dev` running:
  - `uv run -m agent` works every waiting claim in queue order, then prints the queue's counts by state and by decision.
  - `uv run -m agent CLM-1001` works one claim. A claim left in progress, for example after a network error, can be worked again this way.
- The agent uses `openai/gpt-6-luna` with low reasoning effort and needs `OPENROUTER_API_KEY` in `.env`. Set `MODEL_NAME`, such as `openrouter/free`, to use another model.
- `npm run check` runs every check.

## Start over

Stop the backend, delete `undercover.db`, and start it again: it seeds a fresh queue from `data/`. `UNDERCOVER_DB` points the backend at another database file.
