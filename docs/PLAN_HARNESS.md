# Plan: the agent's harness

This build turns the pilot's UnderCover Agent into an agent that runs the queue on its own, as `docs/HARNESS.md` asks. One run works every waiting claim, or a capped number of them. The agent plans the run as a to-do list that the team watches on the dashboard, hands each claim to a fresh subagent, and looks up the sections of the claims manual and the policy wording that each claim needs. When something fails, the harness puts it right, so a claim is never left stuck. `docs/PLAN.md` is the pilot's finished plan and stays as it is.

## Approach

**Two agents, one harness.** The *queue agent* runs the queue. It reads the list of waiting claims, plans a to-do list, works the claims one at a time and writes a summary for the handlers. It never reads a claim's story. It sees only the queue and a one-line report on each claim. The *claim agent* is the pilot's agent, grown. It works one claim from a clean start and reports back. The queue agent reaches it through a tool, `work_claim`, so each claim starts a fresh conversation. The queue agent's context then grows by one line per claim instead of a whole claim's reading, which keeps every step cheap however long the run. Both agents are LangChain's `create_agent`, with LangChain's own middleware where it fits. The brief asks for no other agent framework, so the `deepagents` package from the Day 5 lab stays in the lab.

**The prompt guides, the code enforces.** As in the pilot, every rule that must hold is checked in code, because a model can be talked out of an instruction but not past a check:

| Rule | Where it is enforced |
|---|---|
| The cap on a run | `work_claim` refuses a new claim once the cap is used |
| One claim at a time | `work_claim` holds a lock, so two calls in one turn run one after the other |
| No missed claims | `finish_run` refuses to end the run while a waiting claim is within the cap |
| Two tries, then a handler | The backend counts each claim's attempts and moves it on its second failure |
| Never decided or paid twice | The backend starts only a waiting claim, and refuses a second decision and a second payment |
| Sign-off over $1,000 | The backend, unchanged from the pilot |

**Our own to-do tool, modeled on LangChain's.** In the Day 5 lab, LangChain's `TodoListMiddleware` gave the agent a `write_todos` tool. Its items have three statuses (pending, in progress, completed) and live only in the agent's memory. The brief needs a fourth status, left for a handler, and needs the list saved where the dashboard can show it. So the queue agent gets its own `write_todos` tool with the same shape, which takes the whole list each time and saves it to the backend against the current run.

**Reading by section.** The backend serves the policy wording and the claims manual one numbered section at a time, and serves only those two documents. The claim agent's instructions no longer carry the whole wording. In its place they carry the contents of both documents (each document's short introduction and its section titles, built from the documents' own headings so the contents never fall out of date) and a reading guide that says which sections to read for which kind of claim. The agent reads what it needs with `read_section`. Each section read is recorded on the claim as a step of a new kind, `read`, so the claim page can list what the agent read.

**Failures are put right in three layers.**

1. A failed model call, such as a timeout or an error from the provider, is retried by LangChain's `ModelRetryMiddleware`, with a pause that doubles each time. The model client has a timeout, so a call that hangs fails instead of waiting forever.
2. When the claim agent crashes, or ends with its claim unfinished (no decision, or approved and not paid), `work_claim` *releases* the claim. The backend records the problem as a step on the claim and moves the claim back to waiting after its first failure, or to left for a handler after its second. The queue agent gets a one-line report and carries on.
3. A claim left in progress when the whole program stopped, for example with Ctrl+C, is released when the next run starts.

A claim that failed after its decision was recorded, approved but not paid, keeps its decision. The next attempt sees the decision when it reads the claim, and only pays.

**Runs.** Each queue run is a record in the backend: when it started, its cap, its to-do list and, at the end, its summary. The queue page shows the latest run. A run on one named claim (`uv run -m agent CLM-1001`) goes straight to the claim agent, with no run record or to-do list, since one claim needs no plan.

**The model.** DeepSeek V4.1 Flash (`deepseek/deepseek-v4.1-flash`) with low reasoning effort becomes the default for both agents. `MODEL_NAME` still overrides it.

**Comments.** New and changed code is commented the way you would explain it to a beginner learning to become an FDE, as rule 2 of `docs/CODE_STANDARDS.md` asks.

### Claim states

| State | API value | Reached when |
|---|---|---|
| Waiting | `waiting` | Seeded from `data/claims.json`, or released after a first failure |
| In progress | `in_progress` | The claim agent starts the claim, only from waiting |
| Waiting for sign-off | `awaiting_sign_off` | The agent approves a payout over $1,000 |
| Decided | `decided` | As in the pilot |
| Left for a handler | `left_for_handler` | The claim fails a second time |

Left for a handler shows in Raspberry, the brand's fifth color and its color for alerts, and always with its label.

### To-do items

Each item has a `content` and a `status`. The dashboard shows each status with its label, in the colors of the matching claim state.

| Status | API value |
|---|---|
| To do | `pending` |
| In progress | `in_progress` |
| Done | `done` |
| Left for a handler | `left_for_handler` |

### API changes

New operations, each with an `operation_id`, a one-line docstring and no optional inputs:

| Method and path | `operation_id` | Used by | Phase |
|---|---|---|---|
| `GET /api/documents/{document_id}/sections/{section}` | `read_section` | claim agent | 1 |
| `POST /api/claims/{claim_id}/release` | `release_claim` | agent runner | 2 |
| `POST /api/runs` | `start_run` | agent CLI | 3 |
| `PUT /api/runs/{run_id}/todos` | `save_todos` | queue agent | 3 |
| `POST /api/runs/{run_id}/finish` | `finish_run` | queue agent, agent CLI | 3 |
| `GET /api/runs/latest` | `get_latest_run` | dashboard | 3 |

Changed operations: `start_claim` starts only a waiting claim and counts an attempt (Phase 2); `record_decision` refuses a claim that already has a decision (Phase 2); `list_claims` and `get_claim` add `attempts` (Phase 2), and `list_claims` adds `submitted_on` (Phase 4); steps gain the kinds `read` (Phase 1) and `problem` (Phase 2); `get_instructions` returns the queue agent's and the claim agent's instructions (Phase 4).

### The agent's files

- `agent/main.py`: what both agents share: the backend client, the model and the steps.
- `agent/claim_agent.py`: the claim agent's six tools, `run_claim(claim_id, thread_id)`, and `work_claim(claim_id)`, which runs it and reports in a line.
- `agent/queue_agent.py`: the queue agent's four tools and `run_queue(cap)`.
- `agent/__main__.py`: the command line. `uv run -m agent` works every waiting claim, `uv run -m agent --cap 5` caps the run at five claims, and `uv run -m agent CLM-1001` works one claim.

## Phase 1: the manual and the wording, read by section

Builds item 4 of the brief from end to end: the backend serves the sections, the claim agent reads them, and the claim page shows what it read.

- `backend/documents.py` splits `data/policy_wording.md` and `data/claims_manual.md` at their `## ` headings into numbered sections, and keeps each document's introduction, the text before its first section. It reads only these two files, looked up by name in a fixed list, so no request can reach another file in `data/`.
- `read_section`: `GET /api/documents/{document_id}/sections/{section}`, where `document_id` is `policy_wording` or `claims_manual`. It returns the document's title, the section's heading and its text. An unknown document or section gets 404, with a message that says which sections exist.
- The claim agent's instructions move to `backend/instructions/claim.md`. They keep the pilot's way of working a claim and add the manual: the wording comes first, and the manual covers what the wording leaves open. The whole wording comes out. In its place, the backend fills in the contents of both documents, and the instructions give a reading guide written from the two documents. Always read the plan's limits in wording section 1, the section for the claim's benefit, the general exclusions in section 9 and the payout in section 10, along with the manual's sections 5 (documents) and 6 (payout). Read the manual's section 7 when the claim touches one of its notes, which the guide lists by name, section 8 when the story and the documents disagree, section 9 when the customer has earlier claims, and section 10 for meals without receipts.
- `GET /api/instructions` keeps its shape for now and serves the claim agent's instructions. Phase 4 adds the queue agent's.
- The claim agent gets a sixth tool, `read_section(document, section)`. The runner records each section read as a step of kind `read`, whose first line names it, such as "Claims manual, 9. Repeat claims". The limit on model calls per claim rises from 12 to 20, to leave room for the reading.
- The claim page gets a panel, What the agent read, that lists the sections in the order the agent read them. In the steps, a read shows as Read.
- `docs/SPEC.md`: the claims manual comes out of "Not for now". Decisions follow the policy wording and, where the wording leaves a question open, the claims manual.

Success criteria:

- [x] `uv run pytest backend` passes, with tests that read a section of each document and get 404 for an unknown section and for unknown document ids such as `evals` and `decisions`
- [x] A test finds that each document's introduction and sections together hold all its text, so nothing is lost in the split, and that every section of both documents can be read through the API
- [x] A test of `get_instructions` finds the contents of both documents, the $1,000 limit and the reading guide, and does not find the text of the wording's sections, such as the wording's section 10
- [x] `uv run pytest agent` passes with a stub model. A scripted run reads section 9 of the claims manual and records a `read` step whose first line is "Claims manual, 9. Repeat claims"
- [x] A test shows the claim agent's tools are exactly the six, none takes a claim, policy or customer id, and `read_section` takes only the document and the section
- [x] `npx vitest run --root dashboard` passes, with tests that find the sections read listed in order, a message when the agent has read nothing yet, and a read step labeled Read
- [x] `npm run e2e` passes. The instructions test now looks for the contents, and a new test posts read steps through the API and finds them under What the agent read
- [x] With `npm run dev` running, `GET /api/documents/claims_manual/sections/9` returns "9. Repeat claims" with its text, and `GET /api/documents/evals/sections/1` returns 404
- [x] `docs/SPEC.md` no longer lists the claims manual under "Not for now"
- [x] `npm run check:python` and `npm run check:ts` pass

## Phase 2: claims that fail are put right

Builds item 5 of the brief for a single claim and the one-line report of item 3. The claim agent becomes a worker that always leaves its claim in a sound state. The default model changes, as item 6 asks.

- The claims table gains `attempts`. `start_claim` starts only a waiting claim and counts an attempt; it answers 409 for any other state, including in progress, so two workers can never hold one claim.
- `release_claim`: `POST /api/claims/{claim_id}/release` with `thread_id` and `reason`, only for a claim in progress, otherwise 409. It records a step of kind `problem`, such as "Attempt 1 failed: ReadTimeout. Back in the queue.", and moves the claim back to waiting, or to left for a handler on its second attempt.
- `record_decision` refuses a claim that already has a decision with 409, so no claim is decided twice. `pay_claim` already refuses a second payment.
- `list_claims` and `get_claim` give each claim's `attempts`.
- When the backend starts on a database from the pilot, it adds the `attempts` column, counting one attempt for each claim that has left the queue. So `undercover.db` keeps the pilot's work, and no reseed is needed. (The first draft of this plan reseeded instead; adding the column keeps the database working between phases.)
- `work_claim(claim_id)` in `agent/claim_agent.py` runs the claim agent on a new thread, then reads the claim back. If the claim agent crashed or left the claim in progress, `work_claim` releases it with the reason. It returns one line, such as `CLM-1001: approve $340.00, paid`, `CLM-1016: approve $1,200.00, waiting for a handler's sign-off`, `CLM-1003: attempt 1 failed (ReadTimeout), back in the queue`, `CLM-1003: attempt 2 failed (ReadTimeout), left for a handler` or `CLM-1009: skipped, it is decided`.
- The claim agent gets `ModelRetryMiddleware`, which retries a failed model call twice with a doubling pause, and the model client times out after 120 seconds. If the retries run out, the error reaches `work_claim`, which releases the claim.
- The default model becomes `deepseek/deepseek-v4.1-flash` with low reasoning effort. `MODEL_NAME` still overrides it.
- The claim agent's instructions add: if the claim already has a decision, do not decide again, and if it is approved and not paid, pay it.
- The command line works the waiting claims in queue order through `work_claim`, as in the pilot, until the queue agent takes over in Phase 4. Before it starts, it releases any claim that an earlier run left in progress.
- The dashboard shows Left for a handler in Raspberry, with its own count above the queue. Problem steps show as Problem. The page of a claim left for a handler says so, with its number of attempts.

Success criteria:

- [x] `uv run pytest backend` passes, with tests that `start_claim` counts an attempt and answers 409 for a claim in progress, decided, waiting for sign-off or left for a handler
- [x] A test releases a claim once and finds it waiting with a problem step, then starts and releases it again and finds it left for a handler; releasing a claim that is not in progress answers 409
- [x] A test records a decision, finds a second decision refused with 409 and the first unchanged, pays the claim, and finds a second payment refused
- [x] A test starts the backend on a database made with the pilot's tables and finds the column added, with one attempt on the claim the pilot had started; reseeding it gives 25 waiting claims, each with no attempts
- [x] `uv run pytest agent` passes. A stub model that fails on its first call and then works shows the retry: the claim is decided and paid, and `work_claim` reports it in one line
- [x] A stub model that always fails leaves the claim waiting with a problem step, and `work_claim` reports it back in the queue. A second run leaves it left for a handler
- [x] A scripted claim agent that ends without a decision has its claim released. One that approves without paying has its claim released, and the next attempt pays it without recording a second decision
- [x] A test shows the command line carries on past a claim that fails, leaves that claim waiting rather than in progress, and releases a claim that an earlier run left in progress before it starts
- [x] The test of the model choice finds `deepseek/deepseek-v4.1-flash` with low reasoning effort by default, and the model in `MODEL_NAME` when it is set
- [x] `npx vitest run --root dashboard` passes, with tests for the Left for a handler label and count, a problem step, and the claim page of a claim left for a handler
- [x] `npm run e2e` passes, with a new test that releases a claim twice through the API and finds Left for a handler on the queue and both problems on the claim page
- [x] `npm run check:python` and `npm run check:ts` pass

## Phase 3: runs and their to-do list

Builds the storage and the display for item 2 of the brief. The queue agent fills them in Phase 4.

- A `runs` table: an id, the time it started, the cap, the to-do list, the summary and the time it finished. `uv run -m backend.seed` clears it too.
- `start_run` takes the `cap`, at least 1, and returns the new run.
- `save_todos` replaces the run's whole list. Each item needs a content and one of the four statuses, otherwise 422. A finished run answers 409, and an unknown run 404.
- `finish_run` takes the `summary`, which cannot be empty, and ends the run once; a second finish answers 409.
- `get_latest_run` returns the newest run, or nothing when there has been no run.
- The queue page gets a Current run panel above the counts. It shows when the run started and its cap, how many items are done, the to-do list in order with each item's status, and the summary and the finishing time once the run ends. Before any run, it says the agent has not run yet. The queue page now refreshes every two seconds instead of five, so the list moves as the agent works.

Success criteria:

- [x] `uv run pytest backend` passes, with tests for each new route and each refusal above
- [x] A test finds no latest run on a new database, then the newer of two runs
- [x] `npx vitest run --root dashboard` passes, with tests that find each status shown by its label as well as its color, the count of items done, the summary of a finished run, and the message before any run
- [x] A test changes the stubbed run's list and finds the change on the page after the next refresh, with no reload
- [x] `npm run e2e` passes, with a new test that starts a run and saves a list through the API, finds it on the queue page, saves it again with an item done and finds it ticked off without a reload, then finishes the run and finds the summary
- [x] `npm run check:python` and `npm run check:ts` pass

## Phase 4: the queue agent

Builds items 1, 2, 3 and 7 of the brief, and the check for missed claims from item 5, on top of the earlier phases.

- `run_queue(cap)` in `agent/queue_agent.py` starts a run, then runs the queue agent with its instructions, `ModelRetryMiddleware`, and a limit of 10 + 4 × cap model calls. That is enough for two calls per claim, a few retries and the summary.
- The queue agent's four tools:
  - `get_queue()`: the waiting claims, each with its id, the date it was submitted, its type, the amount claimed and its attempts so far, and how many more new claims the cap allows.
  - `write_todos(todos)`: saves the whole to-do list to the run.
  - `work_claim(claim_id)`: Phase 2's worker, guarded for the run. It refuses a new claim once the cap is used; working a claim again after a failure does not count twice. It works one claim at a time.
  - `finish_run(summary)`: refuses while a waiting claim is within the cap, naming each one. That is a claim this run started that went back in the queue, or any waiting claim while the cap is not used up. Otherwise it saves the summary and ends the run.
- The queue agent's instructions, `backend/instructions/queue.md`, written from the wording and the manual and never from `data/evals/`:
  - Plan the run as a to-do list: one item for each claim it will work, within the cap and oldest first by the date submitted, then "Check for missed claims" and "Write the summary for the handlers".
  - Mark an item in progress in the same turn as the `work_claim` call, then mark it done or left for a handler. Work a claim that went back in the queue again later in the run.
  - Check the queue before finishing.
  - End with a summary of a few lines for the handlers: how many claims were approved, declined and referred, the total paid, the claims waiting for sign-off, and the claims left for a handler and why.
- `GET /api/instructions` returns both sets of instructions. The instructions page shows them under Running the queue and Working a claim.
- If the queue agent stops before `finish_run`, for example at its limit of model calls, the command line ends the run with a summary that says it stopped early and gives the counts, so no run is left open. A run left open because its program was stopped, for example when the computer ran out of memory during the first trial, is ended when the next command starts. (Added after that trial.)
- The command line: `uv run -m agent` runs the queue with a cap of every waiting claim, `uv run -m agent --cap 5` caps it at five, and `uv run -m agent CLM-1001` works one claim through `work_claim`. Each prints the summary or the claim's line, then the count of claims in each state.
- `list_claims` adds `submitted_on`, for the queue agent's order.

Success criteria:

- [x] `uv run pytest agent` passes with stub models for both agents
- [x] A scripted run capped at 2 works two claims. A third `work_claim` is refused with the cap's message, and the other 23 claims stay waiting
- [x] A test finds the to-do list the stub writes saved in the run, and each later list replacing it
- [x] A scripted run where one claim's worker crashes works the next claim and finishes, so one bad claim does not stop the run
- [x] A scripted run where a claim fails once works it again later in the same run and decides it, and the cap counts it once
- [x] A scripted run where a claim fails twice leaves it for a handler and still finishes
- [x] A scripted `finish_run` with a waiting claim still within the cap is refused, naming the claim. After `work_claim` on that claim, `finish_run` succeeds and the run has its summary
- [x] A scripted queue agent that stops without `finish_run` has its run ended by the command line with a summary that says it stopped early
- [x] A test ends a run that a stopped program left open, when the next command starts
- [x] A test finds that the claim agent's first model call on its second claim holds only the system prompt and one user message, with nothing from the first claim, and that `work_claim` returns a single line
- [x] A test finds every step of a claim worked in a queue run recorded on that claim
- [x] A test shows the queue agent's tools are exactly the four, and none of them reads a claim's story, decides or pays
- [x] Tests of the command line: `--cap 3` starts a run capped at 3; no arguments starts a run capped at the number of waiting claims; a claim id works that claim and starts no run
- [x] A test of `get_instructions` finds both sets of instructions, with the cap, the to-do list and the summary in the queue agent's
- [x] `git grep -n -E "evals|security" -- backend agent ':!*/tests/*'` finds nothing
- [x] `npx vitest run --root dashboard` and `npm run e2e` pass, with the instructions page showing both sets under their headings
- [x] `npm run check:python` and `npm run check:ts` pass

## Phase 5: the docs, the trial run and the full check

Describes the product as it now is, then runs the trial the brief asks for.

- `docs/SPEC.md`: the agent works the queue in runs, with the to-do list, the sections it read and the Left for a handler state in what the team sees. `docs/TECH_STACK.md`: the queue agent and its claim agents, their middleware, their two entry points and the new default model. `docs/STATUS.md`: what is built, every command, and running `uv run -m backend.seed` once after this build.
- The trial follows the brief: copy `undercover.db` to `undercover-pilot.db` to keep the pilot's work, reseed, and run `uv run -m agent --cap 5` on DeepSeek V4.1 Flash with `npm run dev` running. It costs a few cents; the OpenRouter dashboard shows the actual spend.

Success criteria:

- [x] `docs/SPEC.md`, `docs/TECH_STACK.md` and `docs/STATUS.md` match the code, and every command in `docs/STATUS.md` works as written. `npm run dev`, the reseed, `uv run -m agent --cap 5`, `npm run check` and `npm run e2e` were run for real; `uv run -m agent` and `uv run -m agent CLM-1001` are covered by the tests on stub models, to keep the trial at five claims
- [x] After reseeding, `uv run -m agent --cap 5` works five claims on its own and prints its summary. Afterwards 20 claims are waiting and none is in progress
- [x] While the run works, the Playwright MCP server shows the to-do list on the queue page filling in and its items being ticked off, without a reload
- [x] Afterwards, the Playwright MCP server shows on each of the five claims' pages its steps and the sections it read, including at least one section of the claims manual
- [x] The queue page shows the run's summary
- [x] Every reason in the trial is two or three sentences and names a section. In the first full trial CLM-1018, a referral asking for proof of value, took four sentences; the claim instructions now say never more than three, even when asking for a document, and in the second trial all five reasons had two or three
- [x] `npm run check` passes

Notes from the trial, on 2026-12-02:

- The Playwright MCP server would not connect in this session, so the browser checks used Playwright itself, from a script, with the same headless Chromium.
- The first trial was stopped by the computer running out of memory after two claims. That showed a run could be left open, now fixed (Phase 4). The second trial, after a fresh reseed, ran to the end: five claims in 8 minutes 23 seconds, three approved (one paid, two waiting for sign-off), one declined and one referred, with between 7 and 11 sections read on each claim, the claims manual among them. The to-do list was written at 28 seconds and ticked off one claim at a time, and the summary showed on the queue page.
- The run finished with its last item, the summary, still in progress, because the agent ended the run before ticking it. The queue agent's instructions now say to save the list with every item done before `finish_run`.
- A second trial, after another reseed, checked both changes to the instructions: five claims in 8 minutes 48 seconds, every reason two or three sentences, and the finished run with all seven items done.
- The two trials gave CLM-1011 different payouts: $1,150.00, then $1,290.00. Read against the wording and section 7 of the manual, $1,150.00 holds: the tuxedo's jacket and trousers are one item, a suit, and the four shirts are four items. The second run had it the other way round. Both payouts were over $1,000, so a handler checks the calculation before anything is paid. Measuring how often the agent is right is the job of evaluations, which are not part of this build.

## Not in this build

- Several claims at once. One claim at a time keeps this build simple; a dispatcher with a swarm of claim agents comes later in the course.
- Resuming a claim partway through. A run that stops is put right by releasing its claims, which start again from the beginning.
- Scoring the agent against the handlers' decisions in `data/evals/`.
- A button to start a run from the dashboard, or for a handler to act on a claim left for a handler. The dashboard shows the claim and why it was left.
- Sign-in, real payments and messages to customers, as `docs/SPEC.md` says.
