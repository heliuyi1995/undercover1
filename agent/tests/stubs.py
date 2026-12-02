"""Stub models for the tests: scripted replies, so no test ever calls a real model."""

from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies and keeps what it was sent.

    `failures` makes its first calls fail, the way a model provider sometimes does.
    """

    received: list[list[BaseMessage]] = []
    failures: int = 0

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.received.append(messages)
        if self.failures:
            self.failures -= 1
            raise ConnectionError("the model provider is down")
        return super()._generate(messages, stop, run_manager, **kwargs)


def calls(*tool_calls: tuple[str, dict[str, Any]]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"call-{name}-{i}"}
            for i, (name, args) in enumerate(tool_calls)
        ],
    )


def stub(*replies: AIMessage, failures: int = 0) -> StubModel:
    return StubModel(messages=iter(replies), received=[], failures=failures)


READ = calls(("get_claim", {}), ("get_policy", {}), ("get_claim_history", {}))


def approve(payout: float) -> AIMessage:
    return calls(
        (
            "record_decision",
            {
                "decision": "approve",
                "payout": payout,
                "reason": "The delay is covered. The receipts support the costs.",
                "policy_section": "3. Trip Delay",
            },
        )
    )


DECLINE = {
    "decision": "decline",
    "payout": 0,
    "reason": "The loss is not covered.",
    "policy_section": "9. General exclusions",
}
