"""The claim agent: works one claim from a clean start and reports in one line."""

import uuid
from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool

from agent.main import (
    LABELS,
    RefusedError,
    call,
    describe,
    fetch,
    model,
    money,
    retry,
    steps_of,
)

# Enough for reading the claim, a few sections, deciding and paying; a model
# that loops is cut off here so it cannot run up costs.
MAX_MODEL_CALLS = 20


def reading(part: dict) -> str:
    """Show the model a section it read, under a line that names it.

    That first line, such as "Claims manual, 9. Repeat claims", is also what the
    dashboard lists among the sections the agent read.
    """
    return f"{part['document']}, {part['section']}\n\n{part['text']}"


def done(claim: dict) -> str:
    """Tell the model where the claim stands after it decided or paid.

    The backend answers with the whole claim, which the model has already read,
    so only one short line goes back: the whole claim again would cost tokens.
    """
    return f"Done: {outcome(claim)}"


def claim_tools(claim_id: str, policy_id: str, customer_id: str) -> list[BaseTool]:
    """Return the agent's six tools, each tied to the claim it is working."""

    @tool
    def get_claim() -> str:
        """Read the claim: the customer's story, the items claimed and the documents."""
        return call("GET", f"/api/claims/{claim_id}")

    @tool
    def get_policy() -> str:
        """Read the customer's policy: plan, add-ons, purchase date, trip, travelers."""
        return call("GET", f"/api/policies/{policy_id}")

    @tool
    def get_claim_history() -> str:
        """Read the customer's earlier claims."""
        return call("GET", f"/api/customers/{customer_id}/history")

    @tool
    def read_section(
        document: Literal["policy_wording", "claims_manual"], section: int
    ) -> str:
        """Read one numbered section of the policy wording or the claims manual.

        Args:
            document: policy_wording or claims_manual.
            section: the section's number, from the contents in your instructions.
        """
        path = f"/api/documents/{document}/sections/{section}"
        return call("GET", path, answer=reading)

    @tool
    def record_decision(
        decision: Literal["approve", "decline", "refer"],
        payout: float,
        reason: str,
        policy_section: str,
    ) -> str:
        """Record the decision on the claim.

        Args:
            decision: approve, decline or refer.
            payout: US dollars and cents; 0 when you decline or refer.
            reason: two or three plain sentences the customer could follow.
            policy_section: the section of the wording or manual it rests on.
        """
        body = {
            "decision": decision,
            "payout": payout,
            "reason": reason,
            "policy_section": policy_section,
        }
        return call("POST", f"/api/claims/{claim_id}/decision", body, answer=done)

    @tool
    def pay_claim(amount: float) -> str:
        """Pay the approved claim exactly its payout, in US dollars."""
        path = f"/api/claims/{claim_id}/payment"
        return call("POST", path, {"amount": amount}, answer=done)

    return [
        get_claim,
        get_policy,
        get_claim_history,
        read_section,
        record_decision,
        pay_claim,
    ]


def run_claim(claim_id: str, thread_id: str, llm: BaseChatModel | None = None) -> str:
    """Run the agent on one claim, posting each step, and return its final reply."""
    instructions = fetch("GET", "/api/instructions")["claim"]
    claim = fetch("POST", f"/api/claims/{claim_id}/start")
    # Middleware wraps every model call: the first retries a call that fails,
    # the second stops the agent with an error once it has made MAX_MODEL_CALLS
    # calls, so the claim is released with that as the reason.
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        retry(),
        ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS, exit_behavior="error"),
    ]
    agent = create_agent(
        llm or model(),
        tools=claim_tools(claim_id, claim["policy_id"], claim["customer_id"]),
        system_prompt=instructions,
        middleware=middleware,
    )
    reply = ""
    # A new conversation every time: the agent starts with only its instructions
    # and this one message, and nothing is saved between runs, so nothing from
    # an earlier claim comes with it. The thread id only labels the steps.
    updates = agent.stream(
        {"messages": [{"role": "user", "content": f"Work claim {claim_id}."}]},
        stream_mode="updates",
    )
    for update in updates:
        for node in update.values():
            for message in (node or {}).get("messages", []):
                for kind, text in steps_of(message):
                    step = {"thread_id": thread_id, "kind": kind, "text": text}
                    fetch("POST", f"/api/claims/{claim_id}/steps", step)
                    if kind == "answer":
                        reply = text
    return reply


def unfinished(claim: dict) -> str | None:
    """Say what is left to do on a claim the agent has stopped working, if anything."""
    if claim["status"] != "in_progress":
        return None
    if claim["decision"] is None:
        return "the agent ended without recording a decision"
    return "the agent approved the claim but did not pay it"


def outcome(claim: dict) -> str:
    """Describe a finished claim, such as "approve $340.00, paid"."""
    decision = claim["decision"]
    line = f"{decision['decision']} {money(decision['payout'])}"
    if claim["status"] == "awaiting_sign_off":
        return f"{line}, waiting for a handler's sign-off"
    if claim["payment"]:
        return f"{line}, paid"
    return line


def release(claim_id: str, thread_id: str, problem: str) -> str:
    """Put a claim the agent could not finish back, and say where it went."""
    body = {"thread_id": thread_id, "reason": problem}
    claim = fetch("POST", f"/api/claims/{claim_id}/release", body)
    where = LABELS[claim["status"]]
    if claim["status"] == "waiting":
        where = "back in the queue"
    return f"{claim_id}: attempt {claim['attempts']} failed ({problem}), {where}"


def work_claim(claim_id: str, llm: BaseChatModel | None = None) -> str:
    """Work one claim from a clean start and report how it ended, in one line.

    Whatever happens, the claim is never left in progress: a claim the agent
    could not finish is released, back to the queue or to a handler.
    """
    try:
        claim = fetch("GET", f"/api/claims/{claim_id}")
    except RefusedError as refusal:  # such as a claim id that does not exist
        return f"{claim_id}: skipped, {refusal}"
    if claim["status"] != "waiting":
        return f"{claim_id}: skipped, it is {LABELS[claim['status']]}"
    thread_id = f"{claim_id}-{uuid.uuid4().hex[:8]}"
    error = None
    try:
        run_claim(claim_id, thread_id, llm)
    except Exception as failure:  # one failed claim must never stop the run
        error = describe(failure)
    # Where the claim stands decides what happens next, not whether the agent
    # failed: it may fail after it has already decided the claim and paid it.
    claim = fetch("GET", f"/api/claims/{claim_id}")
    problem = unfinished(claim)
    if problem:
        return release(claim_id, thread_id, error or problem)
    return f"{claim_id}: {outcome(claim)}"
