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

INSTRUCTIONS = Path(__file__).parent / "instructions" / "claim.md"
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
    """Get the agent's instructions, with the contents of the documents it reads."""
    # The instructions carry only the contents of the wording and the manual.
    # The agent reads the sections it needs with read_section, below.
    text = (
        INSTRUCTIONS.read_text(encoding="utf-8")
        .replace("{payout_limit}", money(payout_limit(conn)))
        .replace("{contents}", documents.contents())
    )
    return {"instructions": text}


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
    status = claim_row(conn, claim_id)["status"]
    if status != "waiting":
        # Only a waiting claim can start, so two workers never hold one claim.
        raise refuse(409, f"Claim {claim_id} is {LABELS[status]}")
    with conn:
        conn.execute(
            "UPDATE claims SET status = 'in_progress', attempts = attempts + 1"
            " WHERE claim_id = ?",
            (claim_id,),
        )
    return claim_detail(conn, claim_id)


@app.post("/api/claims/{claim_id}/release", operation_id="release_claim")
def release_claim(claim_id: str, body: Release, conn: Conn) -> dict[str, Any]:
    """Put back a claim the agent could not finish, in the queue or for a handler."""
    row = claim_row(conn, claim_id)
    if row["status"] != "in_progress":
        raise refuse(
            409, f"Claim {claim_id} is {LABELS[row['status']]}, not in progress"
        )
    attempts = row["attempts"]
    if attempts < MAX_ATTEMPTS:
        status, outcome = "waiting", "Back in the queue."
    else:
        status, outcome = "left_for_handler", "Left for a handler."
    # The problem is recorded as a step, so the claim page shows what went wrong.
    text = f"Attempt {attempts} failed. {outcome} {body.reason.strip()}"
    with conn:
        conn.execute(
            "INSERT INTO steps (claim_id, thread_id, at, kind, text)"
            " VALUES (?, ?, ?, 'problem', ?)",
            (claim_id, body.thread_id, now(), text),
        )
        conn.execute(
            "UPDATE claims SET status = ? WHERE claim_id = ?", (status, claim_id)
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
