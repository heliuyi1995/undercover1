import itertools
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from agent import claim_agent, queue_agent
from agent.main import fetch
from agent.tests.stubs import DECLINE, StubModel, calls, stub

DONE = AIMessage(content="The run is over.")


def work(claim_id: str) -> AIMessage:
    return calls(("work_claim", {"claim_id": claim_id}))


def finish(summary: str = "Summary for the handlers.") -> AIMessage:
    return calls(("finish_run", {"summary": summary}))


def results(model: StubModel) -> list[tuple[str | None, str]]:
    """The tool results the queue agent saw, in the order it saw them."""
    return [(m.name, m.text) for m in model.received[-1] if isinstance(m, ToolMessage)]


@pytest.fixture
def claims(api, monkeypatch):
    """A scripted claim agent: it declines each claim, or fails when told to."""
    failures: dict[str, int] = {}
    worked: list[str] = []

    def run_claim(claim_id, thread_id, llm=None):
        worked.append(claim_id)
        fetch("POST", f"/api/claims/{claim_id}/start")
        if failures.get(claim_id):
            failures[claim_id] -= 1
            raise ConnectionError("the network dropped")
        fetch("POST", f"/api/claims/{claim_id}/decision", DECLINE)

    monkeypatch.setattr(claim_agent, "run_claim", run_claim)
    return SimpleNamespace(failures=failures, worked=worked)


def test_the_queue_agent_has_four_tools_and_none_reads_decides_or_pays():
    tools = queue_agent.queue_tools(run_id=1, cap=5)
    assert [t.name for t in tools] == [
        "get_queue",
        "write_todos",
        "work_claim",
        "finish_run",
    ]
    assert set(tools[2].args) == {"claim_id"}


def test_a_capped_run_works_only_its_cap(api, claims):
    model = stub(
        calls(("get_queue", {})),
        work("CLM-1001"),
        work("CLM-1002"),
        work("CLM-1003"),
        finish(),
        DONE,
    )
    assert queue_agent.run_queue(2, model) == "Summary for the handlers."
    assert claims.worked == ["CLM-1001", "CLM-1002"]
    seen = results(model)
    queue = json.loads(seen[0][1])
    assert queue["new_claims_left"] == 2
    assert len(queue["waiting"]) == 25
    assert queue["waiting"][0]["submitted_on"]
    assert seen[3] == (
        "work_claim",
        "Refused: this run's cap of 2 claims is used up, so CLM-1003 stays waiting",
    )
    statuses = [c["status"] for c in api.get("/api/claims").json()]
    assert statuses.count("waiting") == 23


def test_the_to_do_list_is_saved_and_each_list_replaces_the_last(api, claims):
    plan = [
        {"content": "Work CLM-1001", "status": "in_progress"},
        {"content": "Write the summary for the handlers", "status": "pending"},
    ]
    ticked = [{**item, "status": "done"} for item in plan]
    model = stub(
        calls(
            ("write_todos", {"todos": plan}), ("work_claim", {"claim_id": "CLM-1001"})
        ),
        calls(("write_todos", {"todos": ticked})),
        finish(),
        DONE,
    )
    queue_agent.run_queue(1, model)
    assert results(model)[0] == ("write_todos", "Saved 2 items.")
    run = api.get("/api/runs/latest").json()
    assert run["cap"] == 1
    assert run["todos"] == ticked


def test_a_claim_that_fails_goes_back_and_is_worked_again_in_the_run(api, claims):
    claims.failures["CLM-1001"] = 1
    model = stub(
        work("CLM-1001"),
        work("CLM-1002"),
        finish(),
        work("CLM-1001"),
        finish(),
        DONE,
    )
    queue_agent.run_queue(2, model)
    assert [text for _, text in results(model)] == [
        # The bad claim does not stop the run: the next claim is worked.
        "CLM-1001: attempt 1 failed (ConnectionError: the network dropped),"
        " back in the queue",
        "CLM-1002: decline $0.00",
        # The run cannot end while the failed claim is waiting within the cap.
        "Refused: these claims are still waiting within your cap, so work them"
        " first: CLM-1001",
        # Worked again, it counts once against the cap of 2.
        "CLM-1001: decline $0.00",
        "The run is finished.",
    ]
    assert claims.worked == ["CLM-1001", "CLM-1002", "CLM-1001"]


def test_a_claim_that_fails_twice_is_left_for_a_handler(api, claims):
    claims.failures["CLM-1001"] = 2
    model = stub(work("CLM-1001"), work("CLM-1001"), finish(), DONE)
    queue_agent.run_queue(1, model)
    assert results(model)[1][1].endswith("left for a handler")
    assert api.get("/api/claims/CLM-1001").json()["status"] == "left_for_handler"
    assert api.get("/api/runs/latest").json()["finished_at"]


def test_the_run_cannot_end_before_its_cap_is_used(api, claims):
    model = stub(
        work("CLM-1001"),
        finish(),
        work("CLM-1002"),
        finish("Two claims declined."),
        calls(("write_todos", {"todos": []})),
        DONE,
    )
    assert queue_agent.run_queue(2, model) == "Two claims declined."
    seen = results(model)
    assert seen[1][1] == (
        "Refused: these claims are still waiting within your cap, so work them"
        " first: CLM-1002"
    )
    run = api.get("/api/runs/latest").json()
    assert run["summary"] == "Two claims declined."
    # A finished run's list can no longer change.
    assert seen[4][1] == f"Refused: Run {run['run_id']} has finished"


def test_two_claims_asked_for_in_one_turn_are_worked_one_at_a_time(api, claims):
    model = stub(
        calls(
            ("work_claim", {"claim_id": "CLM-1001"}),
            ("work_claim", {"claim_id": "CLM-1002"}),
        ),
        finish(),
        DONE,
    )
    queue_agent.run_queue(1, model)
    # LangChain runs both at once; whichever goes first fills the cap of 1.
    assert len(claims.worked) == 1
    lines = [text for name, text in results(model) if name == "work_claim"]
    refused = [line for line in lines if line.startswith("Refused: this run's cap")]
    assert len(refused) == 1


def test_the_run_cannot_finish_while_a_claim_is_worked_nor_start_one_after(
    api, monkeypatch
):
    run_id = api.post("/api/runs", json={"cap": 1}).json()["run_id"]
    tools = {t.name: t for t in queue_agent.queue_tools(run_id, cap=1)}
    answers = []

    def run_claim(claim_id, thread_id, llm=None):
        # While this claim is worked, the model also asks to finish the run.
        answers.append(tools["finish_run"].invoke({"summary": "Too early."}))
        fetch("POST", f"/api/claims/{claim_id}/start")
        fetch("POST", f"/api/claims/{claim_id}/decision", DECLINE)

    monkeypatch.setattr(claim_agent, "run_claim", run_claim)
    tools["work_claim"].invoke({"claim_id": "CLM-1001"})
    assert answers == [
        "Refused: a claim is still being worked. Wait for its line, then finish"
        " the run."
    ]
    summary = {"summary": "One claim declined."}
    assert tools["finish_run"].invoke(summary) == "The run is finished."
    assert tools["work_claim"].invoke({"claim_id": "CLM-1002"}) == (
        "Refused: the run is finished, so CLM-1002 stays waiting"
    )


def test_a_queue_agent_that_never_stops_is_cut_off(api):
    endless = (calls(("get_queue", {})) for _ in itertools.count())
    model = StubModel(messages=endless, received=[])
    summary = queue_agent.run_queue(1, model)
    assert len(model.received) == queue_agent.max_model_calls(1)
    assert "ModelCallLimitExceededError" in summary
    assert api.get("/api/runs/latest").json()["finished_at"]


def test_work_claim_refuses_an_unknown_claim(api, claims):
    model = stub(work("CLM-9999"), DONE)
    queue_agent.run_queue(1, model)
    assert results(model)[0][1] == "Refused: Claim CLM-9999 not found"


def test_a_queue_agent_that_stops_without_finishing_has_its_run_ended(api):
    model = stub(calls(("get_queue", {})), AIMessage(content="I am done."))
    summary = queue_agent.run_queue(3, model)
    assert summary.startswith(
        "The run stopped early, before the agent wrote its summary:"
        " it ended without calling finish_run."
    )
    assert "Queue: 25 waiting" in summary
    run = api.get("/api/runs/latest").json()
    assert run["finished_at"]
    assert run["summary"] == summary


def test_a_queue_agent_whose_model_keeps_failing_still_ends_its_run(api):
    summary = queue_agent.run_queue(1, stub(DONE, failures=100))
    assert "ConnectionError: the model provider is down" in summary
    assert api.get("/api/runs/latest").json()["finished_at"]


def test_each_claim_agent_starts_clean_and_records_its_steps(api, monkeypatch):
    decline = calls(("record_decision", DECLINE))
    claim_model = stub(
        decline,
        AIMessage(content="Declined."),
        decline,
        AIMessage(content="Declined."),
    )
    monkeypatch.setattr(claim_agent, "model", lambda: claim_model)
    queue_model = stub(work("CLM-1001"), work("CLM-1002"), finish(), DONE)
    queue_agent.run_queue(2, queue_model)
    # The claim agent's first call on its second claim holds only its
    # instructions and one message: nothing from the first claim.
    second = claim_model.received[2]
    assert [m.type for m in second] == ["system", "human"]
    assert second[1].text == "Work claim CLM-1002."
    lines = [text for name, text in results(queue_model) if name == "work_claim"]
    assert lines == ["CLM-1001: decline $0.00", "CLM-1002: decline $0.00"]
    for claim_id in ("CLM-1001", "CLM-1002"):
        steps = api.get(f"/api/claims/{claim_id}/steps").json()
        assert [s["kind"] for s in steps] == ["tool_call", "tool_result", "answer"]
        threads = {s["thread_id"] for s in steps}
        assert len(threads) == 1
        assert threads.pop().startswith(claim_id)
