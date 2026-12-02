"""The UnderCover Agent."""

import json
import os
from typing import Any, Literal

import httpx
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.tools import BaseTool, tool
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"
# Enough for reading the claim, a few sections, deciding and paying; a model
# that loops is cut off here so it cannot run up costs.
MAX_MODEL_CALLS = 20


class RefusedError(Exception):
    """The backend refused a request, with its reason."""


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(base_url=BACKEND_URL, timeout=30)


def fetch(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the backend and return its JSON, raising RefusedError on a refusal."""
    with backend() as client:
        response = client.request(method, path, json=body)
    if response.is_error:
        raise RefusedError(response.json()["detail"])
    return response.json()


def call(method: str, path: str, body: dict[str, Any] | None = None) -> str:
    """Call the backend for the model: a refusal comes back as its message."""
    try:
        return json.dumps(fetch(method, path, body))
    except RefusedError as refusal:
        return f"Refused: {refusal}"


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
            policy_section: the section of the policy wording the decision rests on.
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


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or GPT-6 Luna by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
    )


def steps_of(message: BaseMessage) -> list[tuple[str, str]]:
    """Turn one message from the agent into the steps the team sees."""
    if isinstance(message, ToolMessage):
        if message.name == "read_section" and not message.text.startswith("Refused"):
            # A section the agent read gets a kind of its own, so the claim
            # page can list everything the agent read.
            return [("read", message.text)]
        return [("tool_result", f"{message.name}: {message.text}")]
    if isinstance(message, AIMessage) and message.tool_calls:
        return [
            ("tool_call", f"{c['name']}({json.dumps(c['args'])})")
            for c in message.tool_calls
        ]
    if isinstance(message, AIMessage) and message.text:
        return [("answer", message.text)]
    return []


def run(claim_id: str, thread_id: str, llm: BaseChatModel | None = None) -> str:
    """Run the agent on one claim, posting each step, and return its final reply."""
    instructions = fetch("GET", "/api/instructions")["instructions"]
    claim = fetch("POST", f"/api/claims/{claim_id}/start")
    agent = create_agent(
        llm or model(),
        tools=claim_tools(claim_id, claim["policy_id"], claim["customer_id"]),
        system_prompt=instructions,
        middleware=[ModelCallLimitMiddleware(run_limit=MAX_MODEL_CALLS)],
    )
    reply = ""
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
