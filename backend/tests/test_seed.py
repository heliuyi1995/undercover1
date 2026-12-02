import sqlite3

from backend import db, seed

# The tables as the pilot made them, before claims had an attempts column.
ATTEMPTS = ",\n    attempts INTEGER NOT NULL DEFAULT 0"
PILOT_SCHEMA = db.SCHEMA.replace(ATTEMPTS, "")


def pilot_database(tmp_path, monkeypatch) -> None:
    """Make a database the way the pilot did, with CLM-1001 started."""
    assert ATTEMPTS in db.SCHEMA
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "pilot.db"))
    conn = sqlite3.connect(db.path())
    with conn:
        conn.executescript(PILOT_SCHEMA)
        db.seed(conn)
        conn.execute(
            "UPDATE claims SET status = 'in_progress' WHERE claim_id = 'CLM-1001'"
        )
    conn.close()


def test_a_pilot_database_gains_the_attempts_column(tmp_path, monkeypatch):
    pilot_database(tmp_path, monkeypatch)
    db.init()
    conn = db.connect()
    attempts = dict(conn.execute("SELECT claim_id, attempts FROM claims").fetchall())
    conn.close()
    # The claim the pilot had started counts one attempt; the rest none.
    assert attempts.pop("CLM-1001") == 1
    assert set(attempts.values()) == {0}


def test_reset_turns_a_pilot_database_into_a_fresh_queue(tmp_path, monkeypatch):
    pilot_database(tmp_path, monkeypatch)
    assert seed.reset() == 25
    conn = db.connect()
    rows = conn.execute("SELECT status, attempts FROM claims").fetchall()
    conn.close()
    assert {(r["status"], r["attempts"]) for r in rows} == {("waiting", 0)}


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
