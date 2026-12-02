"""The claim agent: works one claim from a clean start and reports in one line."""

import uuid
from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware, ModelCallLimitMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool, tool

from agent.main import LABELS, RefusedError, call, fetch, model, money, retry, steps_of

# Enough for reading the claim, a few sections, deciding and paying; a model
# that loops is cut off here so it cannot run up costs.
MAX_MODEL_CALLS = 20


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
        try:
            part = fetch("GET", f"/api/documents/{document}/sections/{section}")
        except RefusedError as refusal:
            return f"Refused: {refusal}"
        # The first line names what was read, such as "Claims manual, 9. Repeat
        # claims". The dashboard shows that line in its list of what was read.
        return f"{part['document']}, {part['section']}\n\n{part['text']}"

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
        return call("POST", f"/api/claims/{claim_id}/decision", body)

    @tool
    def pay_claim(amount: float) -> str:
        """Pay the approved claim exactly its payout, in US dollars."""
        return call("POST", f"/api/claims/{claim_id}/payment", {"amount": amount})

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
    instructions = fetch("GET", "/api/instructions")["instructions"]
    claim = fetch("POST", f"/api/claims/{claim_id}/start")
    # Middleware wraps every model call: the first retries a call that fails,
    # the second stops the agent once it has made MAX_MODEL_CALLS calls.
    middleware: list[AgentMiddleware[Any, Any, Any]] = [
        retry(),
        ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS),
    ]
    agent = create_agent(
        llm or model(),
        tools=claim_tools(claim_id, claim["policy_id"], claim["customer_id"]),
        system_prompt=instructions,
        middleware=middleware,
    )
    reply = ""
    # A new conversation every time: the agent starts with only its instructions
    # and this one message, so nothing from an earlier claim comes with it.
    updates = agent.stream(
        {"messages": [{"role": "user", "content": f"Work claim {claim_id}."}]},
        config={"configurable": {"thread_id": thread_id}},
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


def describe(error: Exception) -> str:
    """Put an error in one short line, such as "ReadTimeout: timed out"."""
    message = str(error).strip().split("\n")[0][:200]
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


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
    claim = fetch("GET", f"/api/claims/{claim_id}")
    if claim["status"] != "waiting":
        return f"{claim_id}: skipped, it is {LABELS[claim['status']]}"
    thread_id = f"{claim_id}-{uuid.uuid4().hex[:8]}"
    try:
        run_claim(claim_id, thread_id, llm)
        claim = fetch("GET", f"/api/claims/{claim_id}")
        problem = unfinished(claim)
    except Exception as error:  # one failed claim must never stop the run
        problem = describe(error)
    if problem:
        return release(claim_id, thread_id, problem)
    return f"{claim_id}: {outcome(claim)}"
