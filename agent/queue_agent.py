"""The queue agent: plans a run, hands each claim to a claim agent, and sums up.

It never reads a claim's story or decides a claim. It sees the queue, its own
to-do list and one line back from each claim it hands out, so its conversation
grows by a line per claim instead of a whole claim's reading.
"""

import json
import threading
from typing import Any, Literal, TypedDict

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, tool

from agent import claim_agent
from agent.main import RefusedError, call, describe, fetch, model, queue_counts, retry


class Todo(TypedDict):
    """One item on the to-do list, the same shape the backend keeps."""

    content: str
    status: Literal["pending", "in_progress", "done", "left_for_handler"]


def max_model_calls(cap: int) -> int:
    """Four model calls per claim and ten more for the plan, the check and the summary.

    A claim needs one or two calls, so there is room to work a failed claim
    again, while a model that loops is still cut off.
    """
    return 10 + 4 * cap


def waiting() -> list[dict[str, Any]]:
    """Return the claims waiting in the queue, in queue order."""
    return [c for c in fetch("GET", "/api/claims") if c["status"] == "waiting"]


def missed(cap: int, started: set[str]) -> list[str]:
    """Return the waiting claims a run should still work, within its cap.

    Those are the claims it started that went back in the queue, and as many
    new claims as the cap still has room for.
    """
    claims = [c["claim_id"] for c in waiting()]
    again = [c for c in claims if c in started]
    room = cap - len(started)
    new = [c for c in claims if c not in started][:room]
    return again + new


def hand_out(claim_id: str, cap: int, started: set[str]) -> str:
    """Hand a claim to a claim agent if the run's cap allows, and return its line.

    `started` keeps the claims this run has started. The cap counts each claim
    once, so working a claim again after a failure does not use up another place.
    """
    if claim_id not in started and len(started) >= cap:
        return (
            f"Refused: this run's cap of {cap} claims is used up,"
            f" so {claim_id} stays waiting"
        )
    try:
        claim = fetch("GET", f"/api/claims/{claim_id}")
    except RefusedError as refusal:
        return f"Refused: {refusal}"
    if claim["status"] == "waiting":
        started.add(claim_id)
    return claim_agent.work_claim(claim_id)


def queue_tools(run_id: int, cap: int) -> list[BaseTool]:
    """Return the queue agent's four tools, which share this run's cap."""
    # The claims this run has started, which hand_out counts against the cap.
    started: set[str] = set()
    # A model can ask for two tools in one turn, and LangChain then runs them
    # at the same time. The lock makes a second work_claim wait for the first,
    # and finish_run refuse while a claim is being worked.
    one_at_a_time = threading.Lock()
    # Set once finish_run has ended the run, so no claim starts after it.
    finished = threading.Event()

    @tool
    def get_queue() -> str:
        """List the waiting claims and how many new claims this run may still start."""
        claims = [
            {
                "claim_id": c["claim_id"],
                "submitted_on": c["submitted_on"],
                "claim_type": c["claim_type"],
                "amount_claimed": c["amount_claimed"],
                "attempts": c["attempts"],
            }
            for c in waiting()
        ]
        new_claims_left = cap - len(started)
        return json.dumps({"new_claims_left": new_claims_left, "waiting": claims})

    @tool
    def write_todos(todos: list[Todo]) -> str:
        """Save your whole to-do list for this run, replacing the one before.

        Args:
            todos: every item, each with its content and a status: pending,
                in_progress, done or left_for_handler.
        """
        result = call("PUT", f"/api/runs/{run_id}/todos", {"todos": todos})
        return result if result.startswith("Refused") else f"Saved {len(todos)} items."

    @tool
    def work_claim(claim_id: str) -> str:
        """Hand one claim to a claim agent, which works it from a clean start.

        Answers with one line: the decision and payout, or what went wrong.
        """
        with one_at_a_time:
            if finished.is_set():
                return f"Refused: the run is finished, so {claim_id} stays waiting"
            return hand_out(claim_id, cap, started)

    @tool
    def finish_run(summary: str) -> str:
        """End the run with your summary for the handlers.

        Refused while a claim is being worked, or a claim within your cap is
        still waiting.
        """
        # A claim being worked has not sent its line back yet, so the summary
        # could not include it.
        if not one_at_a_time.acquire(blocking=False):
            return (
                "Refused: a claim is still being worked. Wait for its line,"
                " then finish the run."
            )
        try:
            left = missed(cap, started)
            if left:
                return (
                    "Refused: these claims are still waiting within your cap,"
                    " so work them first: " + ", ".join(left)
                )
            result = call("POST", f"/api/runs/{run_id}/finish", {"summary": summary})
            if result.startswith("Refused"):
                return result
            finished.set()
            return "The run is finished."
        finally:
            one_at_a_time.release()

    return [get_queue, write_todos, work_claim, finish_run]


def run_queue(cap: int, llm: BaseChatModel | None = None) -> str:
    """Run the queue agent on a new run of up to `cap` claims; return its summary.

    Prints what work_claim and finish_run send back as the run goes.
    """
    run_id = fetch("POST", "/api/runs", {"cap": cap})["run_id"]
    instructions = fetch("GET", "/api/instructions")["queue"]
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        retry(),
        # At its limit the agent stops with an error, which the summary names.
        ModelCallLimitMiddleware(run_limit=max_model_calls(cap), exit_behavior="error"),
    ]
    agent = create_agent(
        llm or model(),
        tools=queue_tools(run_id, cap),
        system_prompt=instructions,
        middleware=middleware,
    )
    request = f"Work the queue. This run may work up to {cap} claims."
    stopped = "it ended without calling finish_run"
    try:
        updates = agent.stream(
            {"messages": [{"role": "user", "content": request}]},
            stream_mode="updates",
        )
        for update in updates:
            for node in update.values():
                for message in (node or {}).get("messages", []):
                    if isinstance(message, ToolMessage) and message.name in (
                        "work_claim",
                        "finish_run",
                    ):
                        print(message.text, flush=True)
    except Exception as error:  # the run is still closed below
        stopped = describe(error)
    return close(run_id, stopped)


def close(run_id: int, stopped: str) -> str:
    """Return the run's summary, ending the run first if the agent did not."""
    run = fetch("GET", "/api/runs/latest")
    if run["run_id"] == run_id and run["finished_at"]:
        return run["summary"]
    # The agent stopped before finish_run, for example at its limit of model
    # calls or when it ended without calling it. The run is ended for it, so
    # it never stays open on the dashboard.
    summary = (
        f"The run stopped early, before the agent wrote its summary: {stopped}.\n"
        + queue_counts()
    )
    return fetch("POST", f"/api/runs/{run_id}/finish", {"summary": summary})["summary"]
