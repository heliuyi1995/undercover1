import pytest

from agent import __main__ as cli
from agent import claim_agent
from agent.main import fetch
from agent.tests.stubs import DECLINE


@pytest.fixture
def declines(monkeypatch):
    """A stand-in for the claim agent that declines each claim it works."""

    def run_claim(claim_id, thread_id, llm=None):
        fetch("POST", f"/api/claims/{claim_id}/start")
        fetch("POST", f"/api/claims/{claim_id}/decision", DECLINE)

    monkeypatch.setattr(claim_agent, "run_claim", run_claim)


@pytest.fixture
def caps(monkeypatch):
    """A stand-in for the queue agent that keeps the cap of each run."""
    seen: list[int] = []

    def run_queue(cap):
        seen.append(cap)
        return "Summary."

    monkeypatch.setattr(cli, "run_queue", run_queue)
    return seen


def test_a_named_claim_is_worked_without_a_run(api, declines, capsys):
    cli.main(["CLM-1001"])
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "CLM-1001: decline $0.00"
    assert "Decisions: 1 decline" in out
    assert api.get("/api/runs/latest").json() is None


def test_no_arguments_runs_the_queue_capped_at_every_waiting_claim(api, caps, capsys):
    for claim_id in ("CLM-1002", "CLM-1004"):
        api.post(f"/api/claims/{claim_id}/start")
        api.post(f"/api/claims/{claim_id}/decision", json=DECLINE)
    cli.main([])
    assert caps == [23]
    out = capsys.readouterr().out
    assert out.splitlines()[0] == "Summary."
    assert "Queue: 23 waiting, 2 decided" in out


def test_cap_limits_the_run(api, caps):
    cli.main(["--cap", "3"])
    assert caps == [3]


def test_the_cap_must_be_at_least_one(api, caps):
    with pytest.raises(SystemExit):
        cli.main(["--cap", "0"])
    assert caps == []


def test_nothing_to_do_when_no_claim_is_waiting(api, declines, caps, capsys):
    for claim in api.get("/api/claims").json():
        claim_agent.work_claim(claim["claim_id"])
    cli.main([])
    assert caps == []
    assert "No claims are waiting." in capsys.readouterr().out


def test_the_cli_releases_a_claim_an_earlier_run_left_in_progress(
    api, declines, capsys
):
    api.post("/api/claims/CLM-1005/start")
    cli.main(["CLM-1001"])
    out = capsys.readouterr().out
    assert out.splitlines()[0] == (
        "CLM-1005: attempt 1 failed (the run working it stopped before it"
        " finished), back in the queue"
    )
    assert "CLM-1001: decline $0.00" in out
    assert api.get("/api/claims/CLM-1005").json()["status"] == "waiting"


def test_the_cli_reports_a_decided_claim(api, capsys):
    api.post("/api/claims/CLM-1001/start")
    api.post("/api/claims/CLM-1001/decision", json=DECLINE)
    cli.main(["CLM-1001"])
    out = capsys.readouterr().out
    assert "CLM-1001: skipped, it is decided" in out
    assert "Traceback" not in out
