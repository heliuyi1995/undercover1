"""Work claims from the command line: `uv run -m agent [CLAIM_ID ...]`."""

import sys
from collections import Counter

from agent.claim_agent import release, work_claim
from agent.main import LABELS, fetch


def recover() -> None:
    """Release the claims an earlier run left in progress.

    A run that stopped partway, for example with Ctrl+C, leaves the claim it was
    working in progress. Nothing is working it now, so it counts as a failed
    attempt and goes back in the queue, or to a handler after its second.
    """
    for claim in fetch("GET", "/api/claims"):
        if claim["status"] == "in_progress":
            problem = "the run working it stopped before it finished"
            print(release(claim["claim_id"], "recovery", problem), flush=True)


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
    recover()
    queue = fetch("GET", "/api/claims")
    ids = claim_ids or [c["claim_id"] for c in queue if c["status"] == "waiting"]
    for claim_id in ids:
        print(work_claim(claim_id), flush=True)
    print(summary())


if __name__ == "__main__":
    main(sys.argv[1:])
