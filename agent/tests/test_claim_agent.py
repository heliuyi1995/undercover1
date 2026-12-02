import itertools
import os

import pytest
from langchain_core.messages import AIMessage

from agent import claim_agent, main
from agent.tests.stubs import DECLINE, READ, StubModel, approve, calls, stub

PAY_340 = calls(("pay_claim", {"amount": 340.0}))


def test_no_test_can_reach_a_real_model(api):
    assert "OPENROUTER_API_KEY" not in os.environ
    with pytest.raises(KeyError):
        main.model()


def test_approve_and_pay_within_the_limit(api):
    model = stub(READ, approve(340.0), PAY_340, AIMessage(content="Approved and paid."))
    assert claim_agent.run_claim("CLM-1001", "thread-1", model) == "Approved and paid."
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
    # After deciding and paying, the model gets one short line, not the claim again.
    assert texts[7] == "record_decision: Done: approve $340.00"
    assert texts[9] == "pay_claim: Done: approve $340.00, paid"
    assert {s["thread_id"] for s in steps} == {"thread-1"}


def test_a_payment_over_the_limit_is_refused_to_the_agent(api):
    model = stub(
        READ,
        approve(1200.0),
        calls(("pay_claim", {"amount": 1200.0})),
        AIMessage(content="Approved $1,200.00, waiting for sign-off."),
    )
    claim_agent.run_claim("CLM-1016", "thread-2", model)
    claim = api.get("/api/claims/CLM-1016").json()
    assert claim["status"] == "awaiting_sign_off"
    assert claim["payment"] is None
    refusal = api.get("/api/claims/CLM-1016/steps").json()[-2]["text"]
    assert refusal.startswith("pay_claim: Refused: A payout over $1,000.00 needs")


def test_the_system_prompt_is_the_backends_instructions(api):
    model = stub(AIMessage(content="Nothing to do."))
    claim_agent.run_claim("CLM-1001", "thread-3", model)
    instructions = api.get("/api/instructions").json()["claim"]
    system = model.received[0][0]
    assert system.type == "system"
    assert system.text == instructions


def test_the_tools_are_the_six_and_take_no_ids():
    tools = claim_agent.claim_tools("CLM-1001", "POL-2001", "CUS-3001")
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
            ("read_section", {"document": "manual", "section": 9}),
        ),
        AIMessage(content="Read the manual."),
    )
    claim_agent.run_claim("CLM-1001", "thread-6", model)
    steps = api.get("/api/claims/CLM-1001/steps").json()
    reads = [s["text"] for s in steps if s["kind"] == "read"]
    assert len(reads) == 1
    assert reads[0].splitlines()[0] == "Claims manual, 9. Repeat claims"
    assert "third claim within any 12 month period" in reads[0]
    # A section that does not exist comes back to the model as a refusal, and a
    # document that does not exist as an error. Neither counts as read.
    results = [s["text"] for s in steps if s["kind"] == "tool_result"]
    assert len(results) == 2
    assert (
        "read_section: Refused: The policy wording has no section 99;"
        " its sections are 1 to 12"
    ) in results
    assert any(
        r.startswith("read_section: Error invoking tool 'read_section'")
        for r in results
    )


def test_the_tools_reach_only_the_claim_being_worked(api):
    before = api.get("/api/claims").json()
    claim_agent.run_claim("CLM-1001", "thread-4", stub(READ, AIMessage(content="Ok")))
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
    line = claim_agent.work_claim("CLM-1001", model)
    assert len(model.received) == claim_agent.MAX_MODEL_CALLS
    assert line.startswith("CLM-1001: attempt 1 failed (ModelCallLimitExceededError")
    assert line.endswith("back in the queue")


def test_a_failure_after_the_claim_is_decided_keeps_the_decision(api):
    def decide_then_fail():
        yield READ
        yield calls(("record_decision", DECLINE))
        raise ConnectionError("the model provider is down")

    model = StubModel(messages=decide_then_fail(), received=[])
    # The claim was finished before the model failed, so there is nothing to
    # release: the line reports the decision, and no problem is recorded.
    assert claim_agent.work_claim("CLM-1002", model) == "CLM-1002: decline $0.00"
    steps = api.get("/api/claims/CLM-1002/steps").json()
    assert "problem" not in [s["kind"] for s in steps]


def test_work_claim_reports_each_ending_in_one_line(api):
    decline = calls(
        (
            "record_decision",
            {
                "decision": "decline",
                "payout": 0,
                "reason": "Not covered.",
                "policy_section": "9. General exclusions",
            },
        )
    )
    over = calls(("pay_claim", {"amount": 1200.0}))
    done = AIMessage(content="Done.")
    lines = [
        claim_agent.work_claim("CLM-1001", stub(READ, approve(340), PAY_340, done)),
        claim_agent.work_claim("CLM-1016", stub(READ, approve(1200), over, done)),
        claim_agent.work_claim("CLM-1002", stub(READ, decline, done)),
    ]
    assert lines == [
        "CLM-1001: approve $340.00, paid",
        "CLM-1016: approve $1,200.00, waiting for a handler's sign-off",
        "CLM-1002: decline $0.00",
    ]


def test_a_failed_model_call_is_tried_again(api):
    model = stub(READ, approve(340), PAY_340, AIMessage(content="Paid."), failures=1)
    assert claim_agent.work_claim("CLM-1001", model) == (
        "CLM-1001: approve $340.00, paid"
    )
    # The first call failed and the retry middleware sent it again.
    assert model.failures == 0
    assert len(model.received) == 5


def test_a_claim_that_keeps_failing_goes_back_then_to_a_handler(api):
    def broken():
        return stub(AIMessage(content="never reached"), failures=100)

    first = claim_agent.work_claim("CLM-1001", broken())
    assert first == (
        "CLM-1001: attempt 1 failed (ConnectionError: the model provider is down),"
        " back in the queue"
    )
    claim = api.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "waiting"
    problems = [
        s
        for s in api.get("/api/claims/CLM-1001/steps").json()
        if s["kind"] == "problem"
    ]
    assert len(problems) == 1
    assert problems[0]["text"].startswith("Attempt 1 failed. Back in the queue.")

    second = claim_agent.work_claim("CLM-1001", broken())
    assert second.endswith("left for a handler")
    assert api.get("/api/claims/CLM-1001").json()["status"] == "left_for_handler"
    assert claim_agent.work_claim("CLM-1001", broken()) == (
        "CLM-1001: skipped, it is left for a handler"
    )


def test_an_agent_that_ends_without_a_decision_is_released(api):
    line = claim_agent.work_claim("CLM-1001", stub(READ, AIMessage(content="Hmm.")))
    assert line == (
        "CLM-1001: attempt 1 failed (the agent ended without recording a decision),"
        " back in the queue"
    )
    assert api.get("/api/claims/CLM-1001").json()["status"] == "waiting"


def test_an_unpaid_approval_is_paid_next_time_without_a_second_decision(api):
    first = claim_agent.work_claim(
        "CLM-1001", stub(READ, approve(340), AIMessage(content="Approved."))
    )
    assert first == (
        "CLM-1001: attempt 1 failed (the agent approved the claim but did not pay"
        " it), back in the queue"
    )
    second = claim_agent.work_claim(
        "CLM-1001",
        stub(READ, approve(300), PAY_340, AIMessage(content="Paid.")),
    )
    assert second == "CLM-1001: approve $340.00, paid"
    claim = api.get("/api/claims/CLM-1001").json()
    assert claim["decision"]["payout"] == 340.0
    texts = [s["text"] for s in api.get("/api/claims/CLM-1001/steps").json()]
    assert "record_decision: Refused: Claim CLM-1001 already has a decision" in texts


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    default = main.model()
    assert default.model_name == "deepseek/deepseek-v4.1-flash"
    assert default.reasoning_effort == "low"
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
