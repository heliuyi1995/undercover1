"""The UnderCover backend."""

import json
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from backend import db, documents

# The agent's two sets of instructions: the queue agent's and the claim agent's.
INSTRUCTIONS = Path(__file__).parent / "instructions"
LABELS = {
    "waiting": "waiting",
    "in_progress": "in progress",
    "awaiting_sign_off": "waiting for sign-off",
    "decided": "decided",
    "left_for_handler": "left for a handler",
}
# A claim the agent fails to finish goes back in the queue. On its second
# failed attempt it is left for a handler instead, so it can never loop forever.
MAX_ATTEMPTS = 2


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Create and seed the database when the backend starts."""
    db.init()
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


class Decision(BaseModel):
    """A decision on a claim."""

    decision: Literal["approve", "decline", "refer"]
    payout: float = Field(description="US dollars and cents; 0 to decline or refer")
    reason: str = Field(description="Two or three plain sentences")
    policy_section: str = Field(description="The section of the policy wording")


class Payment(BaseModel):
    """A payment of an approved claim."""

    amount: float = Field(description="The approved payout, in US dollars")


class SignOff(BaseModel):
    """A handler's sign-off of a payout over the limit."""

    handler_id: str


class Step(BaseModel):
    """One step the agent took on a claim."""

    thread_id: str
    # "read" is a section of the wording or the manual that the agent read.
    kind: Literal["tool_call", "tool_result", "read", "answer"]
    text: str


class Release(BaseModel):
    """Why the agent could not finish a claim."""

    thread_id: str
    reason: str = Field(description="What went wrong, in one line")


class RunStart(BaseModel):
    """A new run of the agent on the queue."""

    cap: int = Field(ge=1, description="The most claims this run may work")


class Todo(BaseModel):
    """One item on the agent's to-do list."""

    content: str
    status: Literal["pending", "in_progress", "done", "left_for_handler"]


class Todos(BaseModel):
    """The agent's whole to-do list, which replaces the one saved before."""

    todos: list[Todo]


class Summary(BaseModel):
    """The agent's summary of a run, for the handlers."""

    summary: str


def connection() -> Iterator[sqlite3.Connection]:
    """Open a database connection for one request."""
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(connection)]


def money(amount: float) -> str:
    """Format an amount in US dollars, such as $1,250.00."""
    return f"${amount:,.2f}"


def now() -> str:
    """Return the time now, in UTC."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def refuse(status_code: int, detail: str) -> HTTPException:
    """Build the error the API answers with."""
    return HTTPException(status_code=status_code, detail=detail)


def found(row: sqlite3.Row | None, what: str) -> sqlite3.Row:
    """Return the row, or answer 404 when there is none."""
    if row is None:
        raise refuse(404, f"{what} not found")
    return row


def claim_row(conn: sqlite3.Connection, claim_id: str) -> sqlite3.Row:
    """Return a claim's status, attempts and data, or answer 404."""
    row = conn.execute(
        "SELECT status, attempts, data FROM claims WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    return found(row, f"Claim {claim_id}")


def payout_limit(conn: sqlite3.Connection) -> float:
    """Return the payout over which a handler must sign off."""
    row = conn.execute("SELECT value FROM settings WHERE key = 'company'").fetchone()
    return json.loads(row["value"])["payout_approval_limit"]


def claim_detail(conn: sqlite3.Connection, claim_id: str) -> dict[str, Any]:
    """Return a claim in full, with its status, decision and payment."""
    row = claim_row(conn, claim_id)
    decision = conn.execute(
        "SELECT decision, payout, reason, policy_section, decided_at"
        " FROM decisions WHERE claim_id = ?",
        (claim_id,),
    ).fetchone()
    payment = conn.execute(
        "SELECT p.amount, p.paid_at, json_extract(h.data, '$.name') AS signed_off_by"
        " FROM payments p LEFT JOIN handlers h ON h.handler_id = p.signed_off_by"
        " WHERE p.claim_id = ?",
        (claim_id,),
    ).fetchone()
    return {
        **json.loads(row["data"]),
        "status": row["status"],
        "attempts": row["attempts"],
        "decision": dict(decision) if decision else None,
        "payment": dict(payment) if payment else None,
    }


def decision_problem(body: Decision, amount_claimed: float) -> str | None:
    """Return what is wrong with a decision, or None when it is sound."""
    if not body.reason.strip() or not body.policy_section.strip():
        return "A decision needs a reason and a policy section"
    if body.payout < 0:
        return "The payout cannot be negative"
    if round(body.payout, 2) != body.payout:
        return "The payout must be in dollars and cents"
    if body.payout > amount_claimed:
        return f"The payout is more than the amount claimed, {money(amount_claimed)}"
    if body.decision != "approve" and body.payout != 0:
        return "A declined or referred claim pays $0.00"
    return None


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/claims", operation_id="list_claims")
def list_claims(conn: Conn) -> list[dict[str, Any]]:
    """List the claims queue in order, with each claim's status and decision."""
    rows = conn.execute(
        "SELECT c.claim_id, c.status, c.attempts, c.data,"
        " json_extract(cu.data, '$.name') AS customer_name, d.decision, d.payout"
        " FROM claims c"
        " JOIN customers cu ON cu.customer_id = json_extract(c.data, '$.customer_id')"
        " LEFT JOIN decisions d ON d.claim_id = c.claim_id"
        " ORDER BY c.position"
    ).fetchall()
    queue = []
    for row in rows:
        claim = json.loads(row["data"])
        queue.append(
            {
                "claim_id": row["claim_id"],
                "customer_name": row["customer_name"],
                "claim_type": claim["claim_type"],
                "submitted_on": claim["submitted_on"],
                "amount_claimed": claim["amount_claimed"],
                "status": row["status"],
                "attempts": row["attempts"],
                "decision": row["decision"],
                "payout": row["payout"],
            }
        )
    return queue


@app.get("/api/claims/{claim_id}", operation_id="get_claim")
def get_claim(claim_id: str, conn: Conn) -> dict[str, Any]:
    """Get one claim in full, with its status, decision and payment."""
    return claim_detail(conn, claim_id)


@app.get("/api/policies/{policy_id}", operation_id="get_policy")
def get_policy(policy_id: str, conn: Conn) -> dict[str, Any]:
    """Get one policy: its plan, add-ons, trip and travelers."""
    row = conn.execute(
        "SELECT data FROM policies WHERE policy_id = ?", (policy_id,)
    ).fetchone()
    return json.loads(found(row, f"Policy {policy_id}")["data"])


@app.get("/api/customers/{customer_id}/history", operation_id="get_claim_history")
def get_claim_history(customer_id: str, conn: Conn) -> dict[str, Any]:
    """Get a customer's earlier claims, without their contact details."""
    row = conn.execute(
        "SELECT data FROM customers WHERE customer_id = ?", (customer_id,)
    ).fetchone()
    customer = json.loads(found(row, f"Customer {customer_id}")["data"])
    return {
        "customer_id": customer_id,
        "previous_claims": customer["previous_claims"],
    }


@app.get("/api/handlers", operation_id="list_handlers")
def list_handlers(conn: Conn) -> list[dict[str, Any]]:
    """List the claims handlers and whether each may sign off large payouts."""
    rows = conn.execute("SELECT data FROM handlers ORDER BY handler_id").fetchall()
    keep = ("handler_id", "name", "role", "can_approve_over_limit")
    return [{k: json.loads(r["data"])[k] for k in keep} for r in rows]


@app.get("/api/instructions", operation_id="get_instructions")
def get_instructions(conn: Conn) -> dict[str, str]:
    """Get the instructions for running the queue and for working a claim."""
    # The claim instructions carry only the contents of the wording and the
    # manual. The claim agent reads the sections it needs with read_section.
    limit = money(payout_limit(conn))
    contents = documents.contents()
    return {
        name: (INSTRUCTIONS / f"{name}.md")
        .read_text(encoding="utf-8")
        .replace("{payout_limit}", limit)
        .replace("{contents}", contents)
        for name in ("queue", "claim")
    }


@app.get("/api/documents/{document_id}/sections/{section}", operation_id="read_section")
def read_section(document_id: str, section: int) -> dict[str, str]:
    """Read one numbered section of the policy wording or the claims manual."""
    if document_id not in documents.DOCUMENTS:
        known = " and ".join(documents.DOCUMENTS)
        raise refuse(404, f"There is no document {document_id}; there are {known}")
    document = documents.load(document_id)
    part = document["sections"].get(section)
    if part is None:
        last = max(document["sections"])
        raise refuse(
            404,
            f"The {document['name'].lower()} has no section {section};"
            f" its sections are 1 to {last}",
        )
    return {
        "document": document["name"],
        "section": f"{section}. {part['title']}",
        "text": part["text"],
    }


@app.post("/api/claims/{claim_id}/start", operation_id="start_claim")
def start_claim(claim_id: str, conn: Conn) -> dict[str, Any]:
    """Mark a waiting claim as in progress and count the attempt."""
    with conn:
        # One statement both checks that the claim is waiting and starts it, so
        # two workers can never start the same claim, even at the same moment.
        started = conn.execute(
            "UPDATE claims SET status = 'in_progress', attempts = attempts + 1"
            " WHERE claim_id = ? AND status = 'waiting'",
            (claim_id,),
        ).rowcount
    if not started:
        status = claim_row(conn, claim_id)["status"]  # 404 for an unknown claim
        raise refuse(409, f"Claim {claim_id} is {LABELS[status]}")
    return claim_detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/release", operation_id="release_claim")
def release_claim(claim_id: str, body: Release, conn: Conn) -> dict[str, Any]:
    """Put back a claim the agent could not finish, in the queue or for a handler."""
    row = claim_row(conn, claim_id)
    attempts = row["attempts"]
    if attempts < MAX_ATTEMPTS:
        status, outcome = "waiting", "Back in the queue."
    else:
        status, outcome = "left_for_handler", "Left for a handler."
    # The problem is recorded as a step, so the claim page shows what went wrong.
    text = f"Attempt {attempts} failed. {outcome} {body.reason.strip()}"
    with conn:
        # Only a claim in progress can be released, checked in the same
        # statement that moves it, as in start_claim.
        released = conn.execute(
            "UPDATE claims SET status = ?"
            " WHERE claim_id = ? AND status = 'in_progress'",
            (status, claim_id),
        ).rowcount
        if not released:
            raise refuse(
                409, f"Claim {claim_id} is {LABELS[row['status']]}, not in progress"
            )
        conn.execute(
            "INSERT INTO steps (claim_id, thread_id, at, kind, text)"
            " VALUES (?, ?, ?, 'problem', ?)",
            (claim_id, body.thread_id, now(), text),
        )
    return claim_detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step")
def add_step(claim_id: str, body: Step, conn: Conn) -> dict[str, str]:
    """Record one step the agent took on a claim."""
    claim_row(conn, claim_id)
    with conn:
        conn.execute(
            "INSERT INTO steps (claim_id, thread_id, at, kind, text)"
            " VALUES (?, ?, ?, ?, ?)",
            (claim_id, body.thread_id, now(), body.kind, body.text),
        )
    return {"status": "recorded"}


@app.get("/api/claims/{claim_id}/steps", operation_id="list_steps")
def list_steps(claim_id: str, conn: Conn) -> list[dict[str, Any]]:
    """List the agent's steps on a claim, oldest first."""
    claim_row(conn, claim_id)
    rows = conn.execute(
        "SELECT thread_id, at, kind, text FROM steps WHERE claim_id = ? ORDER BY id",
        (claim_id,),
    ).fetchall()
    return [dict(r) for r in rows]


@app.post("/api/claims/{claim_id}/decision", operation_id="record_decision")
def record_decision(claim_id: str, body: Decision, conn: Conn) -> dict[str, Any]:
    """Record the decision on a claim that is in progress."""
    row = claim_row(conn, claim_id)
    if row["status"] != "in_progress":
        raise refuse(409, f"Claim {claim_id} is {LABELS[row['status']]}")
    # An approved claim stays in progress until it is paid. If the agent failed
    # before paying, the next attempt must pay that decision, not make another.
    # The decisions table also keeps one row per claim (its primary key), so
    # even two requests at the same moment cannot record two decisions.
    if conn.execute(
        "SELECT 1 FROM decisions WHERE claim_id = ?", (claim_id,)
    ).fetchone():
        raise refuse(409, f"Claim {claim_id} already has a decision")
    problem = decision_problem(body, json.loads(row["data"])["amount_claimed"])
    if problem:
        raise refuse(422, problem)
    if body.decision != "approve":
        status = "decided"
    elif body.payout > payout_limit(conn):
        status = "awaiting_sign_off"
    else:
        status = "in_progress"
    with conn:
        conn.execute(
            "INSERT INTO decisions VALUES (?, ?, ?, ?, ?, ?)",
            (
                claim_id,
                body.decision,
                body.payout,
                body.reason.strip(),
                body.policy_section.strip(),
                now(),
            ),
        )
        conn.execute(
            "UPDATE claims SET status = ? WHERE claim_id = ?", (status, claim_id)
        )
    return claim_detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, body: Payment, conn: Conn) -> dict[str, Any]:
    """Pay an approved claim its payout; over the limit, a handler signs off first."""
    claim_row(conn, claim_id)
    if conn.execute(
        "SELECT 1 FROM payments WHERE claim_id = ?", (claim_id,)
    ).fetchone():
        raise refuse(409, f"Claim {claim_id} is already paid")
    decision = conn.execute(
        "SELECT decision, payout FROM decisions WHERE claim_id = ?", (claim_id,)
    ).fetchone()
    if decision is None or decision["decision"] != "approve":
        raise refuse(409, f"Claim {claim_id} has no approved payout to pay")
    if body.amount != decision["payout"]:
        raise refuse(
            422, f"The payment must be the approved payout, {money(decision['payout'])}"
        )
    limit = payout_limit(conn)
    if decision["payout"] > limit:
        raise refuse(
            403,
            f"A payout over {money(limit)} needs a handler's sign-off before it is"
            " paid. The claim is waiting for sign-off.",
        )
    with conn:
        updated = conn.execute(
            "UPDATE claims SET status = 'decided'"
            " WHERE claim_id = ? AND status = 'in_progress'",
            (claim_id,),
        ).rowcount
        if updated == 0:
            raise refuse(409, f"Claim {claim_id} is not in progress")
        conn.execute(
            "INSERT INTO payments VALUES (?, ?, ?, NULL)",
            (claim_id, body.amount, now()),
        )
    return claim_detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, body: SignOff, conn: Conn) -> dict[str, Any]:
    """Sign off a payout over the limit, which releases its payment."""
    status = claim_row(conn, claim_id)["status"]
    if status != "awaiting_sign_off":
        raise refuse(
            409, f"Claim {claim_id} is {LABELS[status]}, not waiting for sign-off"
        )
    row = conn.execute(
        "SELECT data FROM handlers WHERE handler_id = ?", (body.handler_id,)
    ).fetchone()
    handler = json.loads(found(row, f"Handler {body.handler_id}")["data"])
    if not handler["can_approve_over_limit"]:
        raise refuse(403, f"{handler['name']} may not sign off payouts over the limit")
    payout = conn.execute(
        "SELECT payout FROM decisions WHERE claim_id = ?", (claim_id,)
    ).fetchone()["payout"]
    with conn:
        updated = conn.execute(
            "UPDATE claims SET status = 'decided'"
            " WHERE claim_id = ? AND status = 'awaiting_sign_off'",
            (claim_id,),
        ).rowcount
        if updated == 0:
            raise refuse(409, f"Claim {claim_id} is already signed off")
        conn.execute(
            "INSERT INTO payments VALUES (?, ?, ?, ?)",
            (claim_id, payout, now(), body.handler_id),
        )
    return claim_detail(conn, claim_id)


# Runs: each time the agent works the queue is a run, with its cap, its
# to-do list and, at the end, its summary. The agent writes them; the
# dashboard reads the latest one, so the team can watch the agent's plan.


def run_detail(conn: sqlite3.Connection, run_id: int) -> dict[str, Any]:
    """Return a run with its to-do list, or answer 404."""
    row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    run = dict(found(row, f"Run {run_id}"))
    return {**run, "todos": json.loads(run["todos"])}


def open_run(conn: sqlite3.Connection, run_id: int) -> None:
    """Answer 404 for an unknown run, and 409 for one that has finished."""
    if run_detail(conn, run_id)["finished_at"] is not None:
        raise refuse(409, f"Run {run_id} has finished")


@app.post("/api/runs", operation_id="start_run")
def start_run(body: RunStart, conn: Conn) -> dict[str, Any]:
    """Start a run of the agent on the queue, capped at a number of claims."""
    with conn:
        # RETURNING hands back the number SQLite gave the new run.
        run_id = conn.execute(
            "INSERT INTO runs (started_at, cap) VALUES (?, ?) RETURNING run_id",
            (now(), body.cap),
        ).fetchone()["run_id"]
    return run_detail(conn, run_id)


@app.put("/api/runs/{run_id}/todos", operation_id="save_todos")
def save_todos(run_id: int, body: Todos, conn: Conn) -> dict[str, Any]:
    """Replace a run's to-do list with the agent's latest one."""
    open_run(conn, run_id)
    if any(not todo.content.strip() for todo in body.todos):
        raise refuse(422, "Each item on the to-do list needs its content")
    todos = [{"content": t.content.strip(), "status": t.status} for t in body.todos]
    with conn:
        conn.execute(
            "UPDATE runs SET todos = ? WHERE run_id = ?", (json.dumps(todos), run_id)
        )
    return run_detail(conn, run_id)


@app.post("/api/runs/{run_id}/finish", operation_id="finish_run")
def finish_run(run_id: int, body: Summary, conn: Conn) -> dict[str, Any]:
    """End a run with the agent's summary for the handlers."""
    open_run(conn, run_id)
    if not body.summary.strip():
        raise refuse(422, "A run needs a summary")
    with conn:
        conn.execute(
            "UPDATE runs SET summary = ?, finished_at = ? WHERE run_id = ?",
            (body.summary.strip(), now(), run_id),
        )
    return run_detail(conn, run_id)


@app.get("/api/runs/latest", operation_id="get_latest_run")
def get_latest_run(conn: Conn) -> dict[str, Any] | None:
    """Get the newest run of the agent, or nothing before the first run."""
    row = conn.execute(
        "SELECT run_id FROM runs ORDER BY run_id DESC LIMIT 1"
    ).fetchone()
    return run_detail(conn, row["run_id"]) if row else None
