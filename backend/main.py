"""The UnderCover backend."""

import json
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException

from backend import db


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Create and seed the database when the backend starts."""
    db.init()
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)


def connection() -> Iterator[sqlite3.Connection]:
    """Open a database connection for one request."""
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(connection)]


def found(row: sqlite3.Row | None, what: str) -> sqlite3.Row:
    """Return the row, or answer 404 when there is none."""
    if row is None:
        raise HTTPException(status_code=404, detail=f"{what} not found")
    return row


def claim_detail(conn: sqlite3.Connection, claim_id: str) -> dict[str, Any]:
    """Return a claim in full, with its status, decision and payment."""
    row = found(
        conn.execute(
            "SELECT status, data FROM claims WHERE claim_id = ?", (claim_id,)
        ).fetchone(),
        f"Claim {claim_id}",
    )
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
        "decision": dict(decision) if decision else None,
        "payment": dict(payment) if payment else None,
    }


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/claims", operation_id="list_claims")
def list_claims(conn: Conn) -> list[dict[str, Any]]:
    """List the claims queue in order, with each claim's status and decision."""
    rows = conn.execute(
        "SELECT c.claim_id, c.status, c.data,"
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
    row = found(
        conn.execute(
            "SELECT data FROM policies WHERE policy_id = ?", (policy_id,)
        ).fetchone(),
        f"Policy {policy_id}",
    )
    return json.loads(row["data"])


@app.get("/api/customers/{customer_id}/history", operation_id="get_claim_history")
def get_claim_history(customer_id: str, conn: Conn) -> dict[str, Any]:
    """Get a customer's earlier claims, without their contact details."""
    row = found(
        conn.execute(
            "SELECT data FROM customers WHERE customer_id = ?", (customer_id,)
        ).fetchone(),
        f"Customer {customer_id}",
    )
    customer = json.loads(row["data"])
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
