"""Work the claims queue from the command line.

uv run -m agent             the queue agent works every waiting claim
uv run -m agent --cap 5     the queue agent works at most five claims
uv run -m agent CLM-1001    the claim agent works that one claim
"""

import argparse
import sys

from agent.claim_agent import release, work_claim
from agent.main import fetch, queue_counts
from agent.queue_agent import run_queue, waiting


def recover() -> None:
    """Put right what an earlier run left behind when its program was stopped.

    A run that stopped partway, for example with Ctrl+C or when the computer ran
    out of memory, leaves the claim it was working in progress. Nothing is
    working it now, so it counts as a failed attempt and goes back in the queue,
    or to a handler after its second. The run itself is left open, so it is
    ended here, and the dashboard stops showing it as running.
    """
    for claim in fetch("GET", "/api/claims"):
        if claim["status"] == "in_progress":
            problem = "the run working it stopped before it finished"
            print(release(claim["claim_id"], "recovery", problem), flush=True)
    run = fetch("GET", "/api/runs/latest")
    if run and run["finished_at"] is None:
        summary = (
            "The run stopped before it finished, because its program was"
            " stopped. The next run picks up the claims still waiting.\n"
            + queue_counts()
        )
        fetch("POST", f"/api/runs/{run['run_id']}/finish", {"summary": summary})
        print(f"Run {run['run_id']}: ended, it had stopped before it finished")


def main(argv: list[str]) -> None:
    """Run the queue agent on the queue, or the claim agent on the claims named."""
    parser = argparse.ArgumentParser(prog="uv run -m agent")
    parser.add_argument(
        "claim_ids", nargs="*", help="work only these claims, without the queue agent"
    )
    parser.add_argument(
        "--cap", type=int, help="the most claims the run may work (default: all)"
    )
    args = parser.parse_args(argv)
    if args.cap is not None and args.cap < 1:
        parser.error("--cap must be at least 1")
    if args.cap is not None and args.claim_ids:
        parser.error("--cap is for a run of the queue, not for claims named")
    recover()
    if args.claim_ids:
        # One claim needs no plan, so the claim agent works it directly.
        for claim_id in args.claim_ids:
            print(work_claim(claim_id), flush=True)
    else:
        claims = waiting()
        if claims:
            print(run_queue(args.cap or len(claims)), flush=True)
        else:
            print("No claims are waiting.")
    print(queue_counts())


if __name__ == "__main__":
    main(sys.argv[1:])
