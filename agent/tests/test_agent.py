import itertools
import os
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult

from agent import __main__ as cli
from agent import main
from backend.main import app


class StubModel(GenericFakeChatModel):
    """A chat model that gives scripted replies and keeps what it was sent."""

    received: list[list[BaseMessage]] = []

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
        return super()._generate(messages, stop, run_manager, **kwargs)


def calls(*tool_calls: tuple[str, dict[str, Any]]) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"call-{name}-{i}"}
            for i, (name, args) in enumerate(tool_calls)
        ],
    )


def stub(*replies: AIMessage) -> StubModel:
    return StubModel(messages=iter(replies), received=[])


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


@pytest.fixture
def api(tmp_path, monkeypatch) -> Iterator[TestClient]:
    """The backend on a fresh database, reached by the agent through its API."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    with TestClient(app) as client:
        yield client


def test_no_test_can_reach_a_real_model(api):
    assert "OPENROUTER_API_KEY" not in os.environ
    with pytest.raises(KeyError):
        main.model()


def test_approve_and_pay_within_the_limit(api):
    model = stub(
        READ,
        approve(340.0),
        calls(("pay_claim", {"amount": 340.0})),
        AIMessage(content="Approved $340.00 and paid."),
    )
    assert main.run("CLM-1001", "thread-1", model) == "Approved $340.00 and paid."
    claim = api.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 340.0
    steps = api.get("/api/claims/CLM-1001/steps").json()
    assert [s["kind"] for s in steps] == [
        *["tool_call"] * 3,
        *["tool_result"] * 3,
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_result",
        "answer",
    ]
    texts = [s["text"] for s in steps]
    assert "get_claim({})" in texts[:3]
    assert any(t.startswith('get_claim: {"claim_id": "CLM-1001"') for t in texts[3:6])
    assert {s["thread_id"] for s in steps} == {"thread-1"}


def test_a_payment_over_the_limit_is_refused_to_the_agent(api):
    model = stub(
        READ,
        approve(1200.0),
        calls(("pay_claim", {"amount": 1200.0})),
        AIMessage(content="Approved $1,200.00, waiting for sign-off."),
    )
    main.run("CLM-1016", "thread-2", model)
    claim = api.get("/api/claims/CLM-1016").json()
    assert claim["status"] == "awaiting_sign_off"
    assert claim["payment"] is None
    refusal = api.get("/api/claims/CLM-1016/steps").json()[-2]["text"]
    assert refusal.startswith("pay_claim: Refused: A payout over $1,000.00 needs")


def test_the_system_prompt_is_the_backends_instructions(api):
    model = stub(AIMessage(content="Nothing to do."))
    main.run("CLM-1001", "thread-3", model)
    instructions = api.get("/api/instructions").json()["instructions"]
    system = model.received[0][0]
    assert system.type == "system"
    assert system.text == instructions


def test_the_tools_are_the_six_and_take_no_ids():
    tools = main.claim_tools("CLM-1001", "POL-2001", "CUS-3001")
    assert [t.name for t in tools] == [
        "get_claim",
        "get_policy",
        "get_claim_history",
        "read_section",
        "record_decision",
        "pay_claim",
    ]
    for t in tools:
        assert not {"claim_id", "policy_id", "customer_id"} & set(t.args)
    assert set(tools[3].args) == {"document", "section"}
    assert set(tools[4].args) == {"decision", "payout", "reason", "policy_section"}
    assert set(tools[5].args) == {"amount"}


def test_the_agent_reads_sections_and_each_read_is_a_step(api):
    model = stub(
        calls(
            ("read_section", {"document": "claims_manual", "section": 9}),
            ("read_section", {"document": "policy_wording", "section": 99}),
        ),
        AIMessage(content="Read the manual."),
    )
    main.run("CLM-1001", "thread-6", model)
    steps = api.get("/api/claims/CLM-1001/steps").json()
    reads = [s["text"] for s in steps if s["kind"] == "read"]
    assert len(reads) == 1
    assert reads[0].splitlines()[0] == "Claims manual, 9. Repeat claims"
    assert "third claim within any 12 month period" in reads[0]
    # A section that does not exist comes back to the model as a refusal.
    refused = [s["text"] for s in steps if s["kind"] == "tool_result"]
    assert refused == [
        "read_section: Refused: The policy wording has no section 99;"
        " its sections are 1 to 12"
    ]


def test_the_tools_reach_only_the_claim_being_worked(api):
    before = api.get("/api/claims").json()
    main.run("CLM-1001", "thread-4", stub(READ, AIMessage(content="Read it.")))
    steps = api.get("/api/claims/CLM-1001/steps").json()
    results = {
        s["text"].split(":")[0]: s["text"] for s in steps if s["kind"] == "tool_result"
    }
    assert '"claim_id": "CLM-1001"' in results["get_claim"]
    assert '"policy_id": "POL-2001"' in results["get_policy"]
    assert '"customer_id": "CUS-3001"' in results["get_claim_history"]
    after = api.get("/api/claims").json()
    changed = [b["claim_id"] for b, a in zip(before, after, strict=True) if b != a]
    assert changed == ["CLM-1001"]


def test_a_model_that_never_stops_is_cut_off(api):
    endless = (calls(("get_claim", {})) for _ in itertools.count())
    model = StubModel(messages=endless, received=[])
    main.run("CLM-1001", "thread-5", model)
    assert len(model.received) == main.MAX_MODEL_CALLS


def test_the_cli_reports_unfinished_claims(api, monkeypatch, capsys):
    scripts = {
        "CLM-1001": [READ, AIMessage(content="I think it is covered.")],
        "CLM-1002": [READ, approve(300.0), AIMessage(content="Approved.")],
    }
    monkeypatch.setattr(
        cli,
        "run",
        lambda claim_id, thread_id: main.run(
            claim_id, thread_id, stub(*scripts[claim_id])
        ),
    )
    cli.main(["CLM-1001", "CLM-1002"])
    out = capsys.readouterr().out
    assert "CLM-1001  unfinished: no decision recorded" in out
    assert "CLM-1002  approve $300.00, unfinished: approved but not paid" in out
    assert api.get("/api/claims/CLM-1001").json()["status"] == "in_progress"
    assert api.get("/api/claims/CLM-1002").json()["status"] == "in_progress"


def test_the_cli_works_waiting_claims_in_order_past_a_failure(api, monkeypatch, capsys):
    for claim_id in ("CLM-1002", "CLM-1004"):
        api.post(f"/api/claims/{claim_id}/start")
        api.post(
            f"/api/claims/{claim_id}/decision",
            json={
                "decision": "decline",
                "payout": 0,
                "reason": "Not covered.",
                "policy_section": "9. General exclusions",
            },
        )
    worked = []

    def fake_run(claim_id, thread_id):
        worked.append(claim_id)
        if claim_id == "CLM-1003":
            raise ConnectionError("the network dropped")

    monkeypatch.setattr(cli, "run", fake_run)
    cli.main([])
    out = capsys.readouterr().out
    assert worked[:3] == ["CLM-1001", "CLM-1003", "CLM-1005"]
    assert len(worked) == 23
    assert "CLM-1003  failed, still in progress: the network dropped" in out
    assert "Queue: 23 waiting, 2 decided" in out
    assert "Decisions: 2 decline" in out


def test_the_cli_reports_a_decided_claim(api, capsys):
    api.post("/api/claims/CLM-1001/start")
    api.post(
        "/api/claims/CLM-1001/decision",
        json={
            "decision": "refer",
            "payout": 0,
            "reason": "A document is missing.",
            "policy_section": "11. How to claim",
        },
    )
    cli.main(["CLM-1001"])
    out = capsys.readouterr().out
    assert "CLM-1001  skipped: Claim CLM-1001 is decided" in out
    assert "Traceback" not in out


def test_outcomes(api):
    api.post("/api/claims/CLM-1016/start")
    api.post(
        "/api/claims/CLM-1016/decision",
        json={
            "decision": "approve",
            "payout": 1500.0,
            "reason": "Covered.",
            "policy_section": "7. Emergency Medical",
        },
    )
    assert cli.outcome("CLM-1016") == (
        "approve $1,500.00, waiting for a handler's sign-off"
    )
    api.post("/api/claims/CLM-1016/sign-off", json={"handler_id": "HND-01"})
    assert cli.outcome("CLM-1016") == "approve $1,500.00"


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    default = main.model()
    assert default.model_name == "openai/gpt-6-luna"
    assert default.reasoning_effort == "low"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
