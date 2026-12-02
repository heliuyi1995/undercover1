# Status

The pilot from `docs/PLAN.md` is built: Phases 1 to 6. The harness from `docs/PLAN_HARNESS.md` is built: Phases 1 to 5, with a trial of five claims on DeepSeek V4.1 Flash.

- `backend/`: FastAPI on SQLite. `backend/db.py` creates `undercover.db` at the repo root and seeds it from `data/` the first time the backend starts, and never again, so a restart keeps the work done. A database from the pilot gains the `attempts` column and the `runs` table when the backend starts.
  - Read routes: `GET /api/claims`, `/api/claims/{claim_id}`, `/api/policies/{policy_id}`, `/api/customers/{customer_id}/history`, `/api/handlers`, `/api/claims/{claim_id}/steps`, `/api/instructions`, `/api/documents/{document_id}/sections/{section}`, `/api/runs/latest` and `/api/health`.
  - Claim actions: `POST /api/claims/{claim_id}/start`, `/release`, `/steps`, `/decision`, `/payment` and `/sign-off`. The backend refuses a payment over the $1,000 limit in `data/company.json` until a handler with the authority signs off, and checks every decision before it records it. It starts only a waiting claim and counts each attempt, checking and changing the status in one statement so two workers can never start the same claim; refuses a second decision or a second payment; and releases a claim the agent could not finish: back to waiting after its first failed attempt, left for a handler after its second, with the problem recorded as a step.
  - Runs: `POST /api/runs` starts a run with its cap, `PUT /api/runs/{run_id}/todos` replaces its to-do list, and `POST /api/runs/{run_id}/finish` ends it with a summary.
  - It never reads `data/evals/`.
- `backend/documents.py`: cuts the policy wording and the claims manual into numbered sections at their `## ` headings. Only these two documents can be read, one section at a time.
- `backend/instructions/`: the agent's instructions, served by `GET /api/instructions`. `queue.md` is for running the queue. `claim.md` is for working a claim, with a reading guide; the backend fills in the contents of both documents, their introductions and section titles, rather than the documents themselves.
- `agent/`: the UnderCover Agent on LangChain's `create_agent` and OpenRouter. It reaches the backend only through the API.
  - `agent/main.py`: what the agent's parts share: the backend client, the model with a two-minute timeout, the retry of a failed model call (twice, with a doubling pause), and the steps.
  - `agent/queue_agent.py`: the queue agent, with four tools: `get_queue`, `write_todos`, `work_claim` and `finish_run`. It plans the run as a to-do list, hands each claim to a claim agent, one at a time, and ends with a summary for the handlers. `work_claim` refuses a new claim once the run's cap is used or the run is finished, and `finish_run` refuses while a claim is being worked or a claim within the cap is still waiting. It stops after 10 + 4 × cap model calls; a run it leaves open is ended with a summary that says it stopped early, and why. `run_queue(cap)` runs it and prints what `work_claim` and `finish_run` send back.
  - `agent/claim_agent.py`: the claim agent, with six tools tied to the claim it works: `get_claim`, `get_policy`, `get_claim_history`, `read_section`, `record_decision` and `pay_claim`. It posts each step as it works, records each section it reads as a `read` step, and stops after 20 model calls. After it records a decision or pays, it gets one short line back rather than the whole claim again, which saves tokens. `run_claim(claim_id, thread_id)` runs it; `work_claim(claim_id)` runs it from a clean start, releases the claim if it was left unfinished, and reports in one line. It judges by where the claim stands, so a failure after the claim is decided releases nothing.
- `dashboard/`: React, Vite and TypeScript in the UnderCover brand, light and dark, with a small hash router.
  - `#/`: the latest run, with when it started, its cap, how many items are done, its to-do list with each item's status, and the summary once it finishes; the count of claims in each state, including Left for a handler; and every claim in order with its state, decision and payout. It refreshes every two seconds, so the list moves as the agent works.
  - `#/claims/<id>`: one claim in full: the story, items, documents, policy and earlier claims; the decision with its reason, section and payout; the sections of the wording and the manual the agent read; the agent's steps, each opening to its detail, with any failed attempt as a Problem; and, for a payout over the limit, the sign-off by a handler with the authority. A claim left for a handler says so. It refreshes every two seconds, so the steps appear as the agent works.
  - `#/instructions`: the instructions for running the queue and for working a claim, rendered with `react-markdown`, read only.
- `e2e/`: Playwright tests of the queue, a worked claim, steps arriving live, the sign-off, a claim left for a handler, the sections read, a run's to-do list being ticked off, and the instructions. They run their own backend on port 8001 with a fresh database and their own dashboard on port 5174, so they never touch `undercover.db`, and they run one at a time, in order, because they share that database.

## Set up

1. `uv sync` and `npm install` at the repo root. They install everything, including the pre-commit hook.
2. Put `OPENROUTER_API_KEY` in `.env`.

## Run it

1. `npm run dev` starts the backend on http://localhost:8000 and the dashboard on http://localhost:5173. The API's own docs are at http://localhost:8000/docs.
2. In a second terminal, with `npm run dev` running:
   - `uv run -m agent --cap 5` starts a run of the queue agent on at most five claims, leaving the rest waiting. It prints the line for each claim as it is worked, then the run's summary and the count of claims in each state and with each decision. Use a cap for trials, so they cost little.
   - `uv run -m agent` starts a run on every waiting claim.
   - `uv run -m agent CLM-1001` works one claim with the claim agent alone, with no run or to-do list. A claim id that does not exist is reported and skipped. `--cap` is only for a run of the queue.
   - Before it starts, each releases any claim a run that stopped partway left in progress, and ends that run, so the dashboard no longer shows it as running.
   - Run one agent at a time. That release cannot tell a stopped run from one still going in another terminal, so starting a second agent would release the first one's claim and end its run.
3. Open http://localhost:5173 to watch the run's to-do list fill in and get ticked off, and open a claim to watch its steps and the sections the agent reads.
4. A payout over $1,000 waits for sign-off: open the claim in the dashboard, choose a handler and press Sign off.

The agent uses `deepseek/deepseek-v4.1-flash` with low reasoning effort. Set `MODEL_NAME` in `.env`, such as `openrouter/free`, to use another model.

## Check it

- `npm run check` runs every check: ruff, pyright and pytest; Prettier, ESLint, tsc and vitest; and the Playwright tests.
- `npm run e2e` runs the Playwright tests alone.

## Start over

`uv run -m backend.seed` resets the database to a fresh queue of 25 waiting claims from `data/`, with no decisions, payments, steps, attempts or runs. It works with the backend running or stopped. To keep the current work, copy `undercover.db` first, for example to `undercover-backup.db`.

Or stop `npm run dev` with Ctrl+C, delete `undercover.db`, and run `npm run dev` again: the backend seeds a fresh queue when it starts. `UNDERCOVER_DB` points the backend at another database file.
