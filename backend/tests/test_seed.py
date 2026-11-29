from backend import db, seed


def test_reset_clears_the_work_while_the_backend_runs(client):
    client.post("/api/claims/CLM-1001/start")
    client.post(
        "/api/claims/CLM-1001/decision",
        json={
            "decision": "approve",
            "payout": 340.0,
            "reason": "Covered.",
            "policy_section": "3. Trip Delay",
        },
    )
    client.post("/api/claims/CLM-1001/payment", json={"amount": 340.0})
    client.post(
        "/api/claims/CLM-1001/steps",
        json={"thread_id": "t", "kind": "answer", "text": "Paid."},
    )
    assert client.get("/api/claims/CLM-1001").json()["status"] == "decided"

    assert seed.reset() == 25

    queue = client.get("/api/claims").json()
    assert len(queue) == 25
    assert {c["status"] for c in queue} == {"waiting"}
    assert {c["decision"] for c in queue} == {None}
    claim = client.get("/api/claims/CLM-1001").json()
    assert claim["payment"] is None
    assert client.get("/api/claims/CLM-1001/steps").json() == []
    assert len(client.get("/api/handlers").json()) == 3


def test_reset_creates_a_missing_database(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "new.db"))
    seed.main()
    assert db.path().exists()
    assert "25 claims waiting" in capsys.readouterr().out
