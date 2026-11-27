"""Work claims from the command line: `uv run -m agent [CLAIM_ID ...]`."""

import sys
import uuid
from collections import Counter

from agent.main import RefusedError, fetch, run

LABELS = {
    "waiting": "waiting",
    "in_progress": "in progress",
    "awaiting_sign_off": "waiting for sign-off",
    "decided": "decided",
}


def money(amount: float) -> str:
    """Format an amount in US dollars, such as $1,250.00."""
    return f"${amount:,.2f}"


def outcome(claim_id: str) -> str:
    """Describe where a claim stands after the agent has worked it."""
    claim = fetch("GET", f"/api/claims/{claim_id}")
    decision, payment = claim["decision"], claim["payment"]
    if decision is None:
        return "unfinished: no decision recorded"
    line = f"{decision['decision']} {money(decision['payout'])}"
    if claim["status"] == "awaiting_sign_off":
        return f"{line}, waiting for a handler's sign-off"
    if decision["decision"] == "approve" and payment is None:
        return f"{line}, unfinished: approved but not paid"
    return line


def work(claim_id: str) -> str:
    """Run the agent on one claim and say how it ended."""
    try:
        run(claim_id, f"{claim_id}-{uuid.uuid4().hex[:8]}")
    except RefusedError as refusal:
        return f"skipped: {refusal}"
    except Exception as error:  # one failed claim must not stop the queue
        return f"failed, still in progress: {error}"
    return outcome(claim_id)


def summary() -> str:
    """Count the queue's claims by state and by decision."""
    queue = fetch("GET", "/api/claims")
    states = Counter(LABELS[c["status"]] for c in queue)
    decisions = Counter(c["decision"] for c in queue if c["decision"])
    return (
        "Queue: " + ", ".join(f"{n} {s}" for s, n in states.most_common()) + "\n"
        "Decisions: " + ", ".join(f"{n} {d}" for d, n in decisions.most_common())
    )


def main(claim_ids: list[str]) -> None:
    """Work the claims given, or every waiting claim in queue order."""
    queue = fetch("GET", "/api/claims")
    ids = claim_ids or [c["claim_id"] for c in queue if c["status"] == "waiting"]
    for claim_id in ids:
        print(f"{claim_id}  {work(claim_id)}", flush=True)
    print(summary())


if __name__ == "__main__":
    main(sys.argv[1:])
