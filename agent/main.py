"""What the UnderCover Agent's parts share: the backend, the model and the steps."""

import json
import os
from collections import Counter
from collections.abc import Callable
from typing import Any

import httpx
from dotenv import load_dotenv
from langchain.agents.middleware import ModelRetryMiddleware
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash"
# A model call that has not answered in two minutes has hung: it fails, and the
# retry below tries again rather than waiting forever.
MODEL_TIMEOUT = 120
# Seconds before the first retry of a failed model call; each retry doubles it.
RETRY_DELAY = 1.0

LABELS = {
    "waiting": "waiting",
    "in_progress": "in progress",
    "awaiting_sign_off": "waiting for sign-off",
    "decided": "decided",
    "left_for_handler": "left for a handler",
}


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


def call(
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
    answer: Callable[[Any], str] = json.dumps,
) -> str:
    """Call the backend for the model: a refusal comes back as its message.

    `answer` turns the backend's reply into the text the model reads. By default
    the model reads the whole reply, as JSON.
    """
    try:
        return answer(fetch(method, path, body))
    except RefusedError as refusal:
        return f"Refused: {refusal}"


def describe(error: Exception) -> str:
    """Put an error in one short line, such as "ReadTimeout: timed out"."""
    message = str(error).strip().split("\n")[0][:200]
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


def money(amount: float) -> str:
    """Format an amount in US dollars, such as $1,250.00."""
    return f"${amount:,.2f}"


def queue_counts() -> str:
    """Count the queue's claims by state and by decision."""
    queue = fetch("GET", "/api/claims")
    states = Counter(LABELS[c["status"]] for c in queue)
    decisions = Counter(c["decision"] for c in queue if c["decision"])
    made = ", ".join(f"{n} {d}" for d, n in decisions.most_common()) or "none"
    return (
        "Queue: " + ", ".join(f"{n} {s}" for s, n in states.most_common()) + "\n"
        "Decisions: " + made
    )


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or DeepSeek V4.1 Flash by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
        timeout=MODEL_TIMEOUT,
        # The OpenAI client would retry quietly on its own. Retries are left to
        # the middleware below instead, so there is one place that does them.
        max_retries=0,
    )


def retry() -> ModelRetryMiddleware:
    """Retry a failed model call twice, waiting longer each time, then give up.

    A timeout or an error from the model provider usually passes, so trying
    again a moment later puts it right. If it keeps failing, the error is
    raised, and whoever ran the agent decides what happens to the claim.
    """
    return ModelRetryMiddleware(
        max_retries=2, initial_delay=RETRY_DELAY, on_failure="error"
    )


def steps_of(message: BaseMessage) -> list[tuple[str, str]]:
    """Turn one message from the agent into the steps the team sees."""
    if isinstance(message, ToolMessage):
        # A section the agent read gets a kind of its own, so the claim page can
        # list everything the agent read. A refusal, or a call LangChain could
        # not make because the model sent wrong arguments, read nothing.
        read = message.status != "error" and not message.text.startswith("Refused")
        if message.name == "read_section" and read:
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
