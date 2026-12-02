from agent import __main__ as cli
from agent import claim_agent
from agent.main import fetch
from agent.tests.stubs import DECLINE


def decline_or_fail(failing: str):
    """A stand-in for the claim agent: declines each claim, but fails on one."""
    worked = []

    def run_claim(claim_id, thread_id, llm=None):
        worked.append(claim_id)
        fetch("POST", f"/api/claims/{claim_id}/start")
        if claim_id == failing:
            raise ConnectionError("the network dropped")
        fetch("POST", f"/api/claims/{claim_id}/decision", DECLINE)

    return run_claim, worked


def test_the_cli_works_waiting_claims_in_order_past_a_failure(api, monkeypatch, capsys):
    for claim_id in ("CLM-1002", "CLM-1004"):
        api.post(f"/api/claims/{claim_id}/start")
        api.post(f"/api/claims/{claim_id}/decision", json=DECLINE)
    run_claim, worked = decline_or_fail("CLM-1003")
    monkeypatch.setattr(claim_agent, "run_claim", run_claim)
    cli.main([])
    out = capsys.readouterr().out
    assert worked[:3] == ["CLM-1001", "CLM-1003", "CLM-1005"]
    assert len(worked) == 23
    assert "CLM-1001: decline $0.00" in out
    assert (
        "CLM-1003: attempt 1 failed (ConnectionError: the network dropped),"
        " back in the queue"
    ) in out
    # No claim is left in progress: the failed one is waiting to be tried again.
    assert "Queue: 24 decided, 1 waiting" in out
    assert "Decisions: 24 decline" in out


def test_the_cli_releases_a_claim_an_earlier_run_left_in_progress(
    api, monkeypatch, capsys
):
    api.post("/api/claims/CLM-1005/start")
    run_claim, _ = decline_or_fail("none")
    monkeypatch.setattr(claim_agent, "run_claim", run_claim)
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
