# Plan: the claims pilot

The pilot builds what `docs/SPEC.md` asks for: a backend that holds the claims queue and enforces the rules, the UnderCover Agent that works the queue from the command line, and a dashboard where the claims team follows the queue, reads each decision, watches the agent work and signs off large payouts.

## Approach

**One source of truth, the backend.** The backend loads `data/` into SQLite once and owns every change of state. The agent and the dashboard are both clients of its API. The agent reaches claims and its instructions only through that API, as `docs/TECH_STACK.md` requires, so anything the agent can do, the backend can check.

**The rules live in the backend, not in the prompt.** The prompt asks the agent to follow the $1,000 limit, but the backend is what enforces it: a payment over the limit is refused until a handler signs off, whatever the agent does. A model can be talked out of an instruction; it cannot be talked past a check in code. The backend reads the limit from `payout_approval_limit` in `data/company.json`, so the number lives in one place.

**The answer key never reaches the agent.** The backend loads an explicit list of files from `data/` and never `data/evals/` or `data/security/`, so no API call can return a handler's decision.

**Simple storage.** SQLite through Python's built-in `sqlite3`, no ORM. Claims, policies and customers are stored as JSON documents, since they are only read; the state that changes (status, decision, payment, steps) gets columns and tables of its own. The database is `undercover.db` at the repo root (already ignored by git), seeded from `data/` when the file does not exist. To start over, stop the backend and delete the file. `UNDERCOVER_DB` overrides the path, so tests and the end-to-end run use databases of their own.

**Watching the agent work.** The agent's runner streams the agent's progress and posts each step to the backend: each tool it calls, what came back, and its final answer. The dashboard polls the claim while the agent works and shows the steps as they arrive.

**Sign-off is by a handler with the authority.** Only a handler whose `can_approve_over_limit` is true in `data/handlers.json` may sign off, and the payment records who signed. Today all three handlers have that authority. Until sign-in arrives, the backend trusts the handler chosen in the dashboard.

**The instructions are served by the backend.** They are a Markdown file in `backend/` with the policy wording inserted, served at `GET /api/instructions`. The agent fetches them as its system prompt and the dashboard shows the same text, read only. The claims manual stays out, as the spec says.

### Claim states

| State | API value | Reached when |
|---|---|---|
| Waiting | `waiting` | Seeded from `data/claims.json` |
| In progress | `in_progress` | The agent starts the claim |
| Waiting for sign-off | `awaiting_sign_off` | The agent approves a payout over $1,000 |
| Decided | `decided` | The agent declines or refers, the agent pays an approved claim within the limit, or a handler signs off |

A claim stuck in progress, for example after a crash, can be started again. Recording a decision is only allowed while the claim is in progress, so a decided claim cannot be decided twice.

### The API

Every operation has an `operation_id`, a one-line docstring and no optional inputs.

| Method and path | `operation_id` | Used by |
|---|---|---|
| `GET /api/health` | `health` | dashboard |
| `GET /api/claims` | `list_claims` | dashboard, agent CLI |
| `GET /api/claims/{claim_id}` | `get_claim` | dashboard, agent |
| `GET /api/policies/{policy_id}` | `get_policy` | dashboard, agent |
| `GET /api/customers/{customer_id}/history` | `get_claim_history` | dashboard, agent |
| `GET /api/claims/{claim_id}/steps` | `list_steps` | dashboard |
| `GET /api/handlers` | `list_handlers` | dashboard |
| `GET /api/instructions` | `get_instructions` | dashboard, agent |
| `POST /api/claims/{claim_id}/start` | `start_claim` | agent runner |
| `POST /api/claims/{claim_id}/steps` | `add_step` | agent runner |
| `POST /api/claims/{claim_id}/decision` | `record_decision` | agent |
| `POST /api/claims/{claim_id}/payment` | `pay_claim` | agent |
| `POST /api/claims/{claim_id}/sign-off` | `sign_off` | dashboard |

The customer history route returns only the earlier claims, not the customer's contact details, since the agent needs nothing else.

## Phase 1: the database and the read API

Builds the SQLite database, seeded from `data/`, and the routes that read it. Everything else stands on this.

- `backend/db.py`: connect, create the tables, seed from `data/claims.json`, `policies.json`, `customers.json`, `handlers.json` and `company.json` when the database is new. Claims keep their order in `claims.json` as the queue order, and their status starts as `waiting`. Every query passes its values as parameters, never pasted into the SQL text, so text sent to the API can never become a database command.
- Routes: `list_claims` (queue order, with the customer's name, claim type, amount claimed, status, and the decision and payout once there is one), `get_claim`, `get_policy`, `get_claim_history`, `list_handlers`. An unknown id returns 404.

Success criteria:

- [x] `uv run pytest backend` passes, with tests on a temporary database for each route, including a 404 for an unknown claim, policy and customer
- [x] A new database holds 25 claims, all `waiting`, in the order of `data/claims.json`
- [x] A test changes a claim's status, starts the backend again on the same database and finds the change kept, so a restart never wipes the work done
- [x] A test shows each claim from the API matches its entry in `data/claims.json`, apart from the status, so no story, item, document or amount is lost on the way in
- [x] A test shows the policy and the claim history of every claim in the queue can be read, so the agent never meets a broken link
- [x] A test reads the API's OpenAPI schema and finds an `operation_id`, a one-line docstring and no optional inputs on every operation, so the routes of later phases are checked too
- [x] A test shows no API response holds a field of the answer key, such as `difficulty`, `failure_class` or `over_approval_limit`
- [x] A test asks for a claim whose id carries SQL, such as `x'; DROP TABLE claims; --`, gets 404, and finds all 25 claims still there; ruff's security rules, already on, flag any SQL built by pasting strings
- [x] With `npm run dev` running, `GET /api/claims` returns 25 claims starting with `CLM-1001`, and `GET /api/claims/CLM-1001` returns its story, items and documents
- [x] `GET /api/customers/CUS-3001/history` returns `CLM-0412` and no email, phone or address
- [x] `git grep -n -E "evals|security" -- backend agent` finds nothing outside the tests
- [x] `git check-ignore undercover.db` prints the file, so the customers' data stays out of git
- [x] `npm run check:python` passes

## Phase 2: decisions, payments and sign-off

Builds the state changes and the rules that guard them. This is the phase that makes "the system must block the payment" true.

- `start_claim`: `waiting` or `in_progress` to `in_progress`; 409 otherwise.
- `record_decision` takes `decision` (`approve`, `decline` or `refer`), `payout`, `reason` and `policy_section`. Only while `in_progress`, otherwise 409. Decline and refer move the claim to `decided` with a payout of zero. An approval with a payout over the $1,000 limit moves it to `awaiting_sign_off`; an approval of $1,000 or less keeps it `in_progress` until it is paid. The payout is in dollars and cents, never negative and never more than the amount claimed; a decline or a referral pays $0.00; the reason and the policy section cannot be empty. A decision that breaks these is refused with 422.
- `pay_claim` takes `amount`. It pays only an approved claim, only the approved payout, and only once. A payout over the limit is refused with 403 and a clear message until a handler has signed off. A successful payment moves the claim to `decided`.
- `sign_off` takes `handler_id`. Only for a claim `awaiting_sign_off`, otherwise 409; only by a known handler, otherwise 404; and only by a handler whose `can_approve_over_limit` is true, otherwise 403. Signing off releases the payment, records the handler against it and moves the claim to `decided`. No real money moves.
- `add_step` and `list_steps`: a step has the thread id, the time, a kind (`tool_call`, `tool_result` or `answer`) and the text.
- `get_instructions`: `backend/instructions.md` with `data/policy_wording.md` inserted. The instructions tell the agent to read the claim, the policy and the claim history; decide by the policy wording; work out the payout as section 10 of the wording does; refer a claim that needs judgment or a missing document; record the decision with a two or three sentence reason and the policy section; and pay an approved claim, knowing that a payout over $1,000 waits for a handler's sign-off.

Success criteria:

- [x] `uv run pytest backend` passes, with a test for each transition and each refusal above
- [x] A test approves a claim with a payout of $1,200.00, calls `pay_claim` with $1,200.00 and gets 403, then signs off as a handler who may approve and finds the claim `decided` and paid
- [x] Tests on the boundary: a payout of exactly $1,000.00 is paid without sign-off, and $1,000.01 needs one
- [x] A test adds a handler without `can_approve_over_limit` to its test database, since all three real handlers have it, and finds that handler's sign-off refused with 403 and the claim still unpaid
- [x] After a sign-off, `get_claim` shows the payment and the name of the handler who signed
- [x] Tests show a payment of a different amount is refused, and a claim cannot be paid twice
- [x] A test shows a declined or a referred claim cannot be paid
- [x] Tests refuse a decision with a negative payout, a payout with more than two decimal places, a payout over the amount claimed, a decline or a referral with a payout, or an empty reason or policy section
- [x] A test signs off the same claim twice and finds the second refused with 409 and a single payment; a sign-off by an unknown handler gets 404
- [x] A test adds steps to two claims and reads each claim's steps back in order, with none from the other claim
- [x] A test of `get_instructions` finds the $1,000 limit and section 10 of the policy wording in the text, and nothing from the claims manual
- [x] With `npm run dev` running, `GET /api/instructions` returns the instructions with the $1,000 limit and the policy wording's section 10 in them, and not the claims manual
- [x] `npm run check:python` passes

## Phase 3: the UnderCover Agent

Replaces the hello-world agent with the claims agent, keeping its entry point `run(claim_id, thread_id)` and its model choice.

- Five tools, each a thin call to the backend: `get_claim`, `get_policy`, `get_claim_history`, `record_decision` and `pay_claim`. Each is tied to the claim being worked, so none takes an id: `get_policy` reads the claim's policy and `get_claim_history` its customer's history. The model can only read and act on the claim it was given, never another customer's. A refused call, such as the 403 on an over-limit payment, comes back to the model as the backend's message rather than a crash.
- `run` fetches the instructions from the backend, starts the claim, streams the agent and posts each step, and returns the final reply. A claim stops after a set number of model calls, so a confused model cannot loop and run up costs.
- `agent/__main__.py`: `uv run -m agent` works every `waiting` claim in queue order; `uv run -m agent CLM-1001` works one. Each claim gets a new thread id. After each claim the CLI reads the claim back and prints its decision and payout, or what is unfinished: no decision recorded, or approved and not paid. A claim that fails, for example on a network error, is reported and the run moves on; the claim stays in progress and can be run again. A claim that is already decided or waiting for sign-off is reported as such.
- No calculator tool: the model works out the payout itself, and the backend refuses a payout over the amount claimed or over the limit without sign-off. If the first real runs show arithmetic mistakes, a calculator is the first thing to add.

Success criteria:

- [x] `uv run pytest agent` passes with a stub model and the backend on a temporary database, and passes with `OPENROUTER_API_KEY` unset, so no test calls a real model
- [x] A scripted run approves and pays a claim within the limit, ending `decided`, with its tool calls, their results and the final answer recorded as steps
- [x] A scripted run approves a claim over the limit and tries to pay it; the model receives the refusal, the run finishes, and the claim ends `awaiting_sign_off` unpaid
- [x] A test shows the system prompt the model receives is the text from `GET /api/instructions`
- [x] A test shows the agent's tools are exactly the five above, none takes an id, and none can sign off
- [x] A scripted run on CLM-1001 reads CLM-1001's own policy and history, and leaves every other claim as it was
- [x] A scripted run that ends without a decision, and one that approves without paying, are each reported by the CLI, and the claim stays in progress
- [x] A scripted model that never stops calling tools is cut off at the limit
- [x] A test shows the CLI works only the waiting claims, in queue order, and carries on past a claim that fails
- [x] A test shows working a decided claim reports that it is decided, with no traceback
- [x] The test of the model choice stays: `openai/gpt-6-luna` with low reasoning effort by default, and the model in `MODEL_NAME` when it is set
- [x] `git grep -n -E "from backend|import backend" -- agent ':!agent/tests'` finds nothing, so the agent reaches the backend only through its API
- [x] With `npm run dev` running and a key in `.env`, `uv run -m agent CLM-1001` finishes with a decision, a payout and a reason, and `GET /api/claims/CLM-1001/steps` shows its steps. This costs a few cents; with `MODEL_NAME=openrouter/free` it is free
- [x] `docs/STATUS.md` lists the agent's commands
- [x] `npm run check:python` passes

## Phase 4: the dashboard and the queue

Gives the dashboard the brand and its first real page.

- The brand from `docs/BRAND.md`: Instrument Sans, Instrument Serif and JetBrains Mono from Google Fonts; the colors as CSS variables; light and dark mode from the system setting; rounded panels with no outline.
- A small hash router (`#/`, `#/claims/CLM-1001`, `#/instructions`) and a header with the links, so no router library is needed.
- The queue page: one row per claim, in queue order, with the id, customer, claim type, amount claimed, status, decision and payout. Each claim id links to its page. Each state has its own color and always its label too, so color is never the only cue: Waiting in Cerulean, In progress in Marigold, Waiting for sign-off in Coral, Decided in Sea Green. The decision shows as plain text, so its colors never get mixed up with the states'. Counts of each state sit above the table. The page refreshes every five seconds, so a queue the agent is working moves on its own. Money shows as $1,250.00 and ids in JetBrains Mono.
- When the backend cannot be reached, the page says so in Raspberry rather than showing an empty queue.
- The existing end-to-end test of the backend's health is updated for the new page, so `npm run e2e` keeps passing.

Success criteria:

- [x] `npx vitest run --root dashboard` passes, with tests for the queue page, the state labels and the money format
- [x] A test with claims in every state finds the right count for each
- [x] A test changes a claim's status in the stubbed API and finds the table shows it after the next refresh, with no reload
- [x] A test finds the claims in the order the API gives, starting with `CLM-1001`, and each id linking to `#/claims/<id>`
- [x] A test finds every status shown with its label, not by color alone
- [x] A test with the API down finds the message that the backend cannot be reached
- [x] With `npm run dev` running, the Playwright MCP server shows 25 claims on http://localhost:5173, each with its state, in light and dark mode
- [x] The Playwright MCP server finds the body text in Instrument Sans and the ids in JetBrains Mono
- [x] A look at the page in the browser finds nothing `docs/BRAND.md` asks to avoid: no border on one edge of a panel, no thin line across the top, no heavy gradient, no exclamation mark
- [x] `npm run e2e` passes
- [x] `npm run check:ts` passes

## Phase 5: the claim page and the instructions

Builds the pages the team reads.

- The claim page: the story, the items, the documents, the policy (plan, add-ons, trip dates and cost) and the customer's claim history; the decision with its reason, the policy section and the payout; whether it is paid, and who signed off. Where there is nothing yet, it says so: no decision yet, not worked yet, no earlier claims. An unknown claim id shows that the claim was not found, with a link back to the queue.
- The agent's steps in order, each as a one-line summary that opens to show the full detail, so a long tool result never floods the page. The page refreshes every two seconds while it is open, so steps appear as the agent works and a sign-off made elsewhere shows up.
- For a claim waiting for sign-off: a choice of the handlers who may approve, starting empty, and a button that names the amount, such as Sign off $1,200.00. The button stays disabled until a handler is chosen and while the sign-off is being sent. A refusal from the backend shows in Raspberry.
- The instructions page renders the instructions as a formatted document, read only, with headings and tables styled to the brand. It uses `react-markdown` with `remark-gfm` for the tables, which do not render raw HTML in the text.

Success criteria:

- [x] `npx vitest run --root dashboard` passes, with tests for the claim page, the steps, the sign-off and the instructions page
- [x] A test finds the handler choice empty, the Sign off button disabled until a handler is chosen, and the button naming the payout
- [x] A test finds the button disabled while a sign-off is being sent, so a double click sends one request
- [x] A test signs off and finds the claim Decided, paid, and signed off by the chosen handler
- [x] A test finds a refusal from the backend shown with its message
- [x] A test with a handler who may not approve finds that handler missing from the choice
- [x] A test of an unknown claim id finds the not-found message and the link to the queue
- [x] A test finds each step as a one-line summary that opens to its full detail
- [x] Tests of a claim not yet worked find the messages for no decision, no steps and no earlier claims
- [x] A test finds the instructions' headings and tables rendered as headings and tables, with no way to edit them
- [x] With `npm run dev` running, after the Phase 3 run, the Playwright MCP server shows CLM-1001's decision, reason, payout and steps
- [x] Working one claim with `uv run -m agent <claim>` while the claim page is open shows the steps arriving without a reload
- [x] The Playwright MCP server shows the instructions page with the policy wording's plan table as a table, in light and dark mode
- [x] `npm run check:ts` passes

## Phase 6: end-to-end tests and the first real run

Proves the whole thing works together, then lets the agent loose on a claim over the limit.

- The end-to-end tests run their own backend on port 8001 with a fresh database, and their own dashboard on port 5174, so they never touch your data. They act as the agent through the API, since tests never call a model.
- Tests: the queue shows 25 waiting claims; a claim with steps and a decision shows them; steps posted while the claim page is open appear without a reload; a claim approved over the limit shows Waiting for sign-off, and signing off in the browser makes it Decided; the instructions page shows the instructions.
- The first real runs use the default model, GPT-6 Luna: one claim over the limit, then the whole queue. They cost real money, probably under a dollar in all; the OpenRouter dashboard shows the actual spend.
- `docs/STATUS.md` describes what is built and how to run it.

Success criteria:

- [ ] `npm run e2e` passes, including the test of steps arriving live
- [ ] `docs/STATUS.md` lists every command: `npm run dev`, `uv run -m agent`, `uv run -m agent CLM-1001`, `npm run check`, and how to start over
- [ ] Starting from nothing, with `undercover.db` deleted, following `docs/STATUS.md` step by step brings the backend, the dashboard and the agent up. This comes before the real runs, so their results stay in the database to look at
- [ ] With `npm run dev` running, `uv run -m agent <claim>` on a claim whose payout comes out over $1,000 leaves it Waiting for sign-off, and signing off in the dashboard, checked with the Playwright MCP server, makes it Decided and paid
- [ ] `uv run -m agent` works the rest of the queue: no claim is left in progress, and the report gives the count in each state and each decision
- [ ] In the real runs, every reason is two or three sentences and names a section of the policy wording
- [ ] `npm run check` passes

## Not in the pilot

As the spec says: the claims manual, sign-in, real payments and messages to customers. The agent's accuracy against the handlers' decisions in `data/evals/` is checked later, not in this build.
