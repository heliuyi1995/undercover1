import sqlite3
from urllib.parse import quote

from fastapi.testclient import TestClient

from backend import db
from backend.main import app

SOURCE_CLAIMS = db.load("claims.json")


def test_queue_is_seeded_in_order(client):
    queue = client.get("/api/claims").json()
    assert len(queue) == 25
    assert [c["claim_id"] for c in queue] == [c["claim_id"] for c in SOURCE_CLAIMS]
    assert {c["status"] for c in queue} == {"waiting"}
    assert queue[0] == {
        "claim_id": "CLM-1001",
        "customer_name": "Maya Patel",
        "claim_type": "trip_delay",
        "submitted_on": SOURCE_CLAIMS[0]["submitted_on"],
        "amount_claimed": 420.0,
        "status": "waiting",
        "attempts": 0,
        "decision": None,
        "payout": None,
    }


def test_each_claim_matches_its_source(client):
    for source in SOURCE_CLAIMS:
        claim = client.get(f"/api/claims/{source['claim_id']}").json()
        assert claim["status"] == "waiting"
        assert claim["decision"] is None
        assert claim["payment"] is None
        assert claim["attempts"] == 0
        kept = {
            k: v
            for k, v in claim.items()
            if k not in ("decision", "payment", "attempts")
        }
        assert {**kept, "status": source["status"]} == source


def test_every_claim_links_to_its_policy_and_history(client):
    for source in SOURCE_CLAIMS:
        policy = client.get(f"/api/policies/{source['policy_id']}")
        history = client.get(f"/api/customers/{source['customer_id']}/history")
        assert policy.status_code == 200
        assert policy.json()["customer_id"] == source["customer_id"]
        assert history.status_code == 200


def test_policy(client):
    policy = client.get("/api/policies/POL-2001").json()
    assert policy["plan"] == "premium"
    assert policy["trip"]["destination"] == "Rome, Italy"


def test_history_has_no_contact_details(client):
    response = client.get("/api/customers/CUS-3001/history")
    history = response.json()
    assert [c["claim_id"] for c in history["previous_claims"]] == ["CLM-0412"]
    for field in ("email", "phone", "address", "date_of_birth", "maya.patel"):
        assert field not in response.text


def test_handlers(client):
    handlers = client.get("/api/handlers").json()
    assert [h["name"] for h in handlers] == [
        "Dana Whitfield",
        "Marcus Oyelaran",
        "Priya Raman",
    ]
    assert all(h["can_approve_over_limit"] for h in handlers)
    assert "email" not in handlers[0]


def test_unknown_ids_are_not_found(client):
    for path in (
        "/api/claims/CLM-9999",
        "/api/policies/POL-9999",
        "/api/customers/CUS-9999/history",
    ):
        response = client.get(path)
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]


def test_sql_in_an_id_is_just_an_id(client):
    response = client.get(f"/api/claims/{quote("x'; DROP TABLE claims; --")}")
    assert response.status_code == 404
    assert len(client.get("/api/claims").json()) == 25


def test_a_restart_keeps_the_work_done(client):
    conn = sqlite3.connect(db.path())
    with conn:
        conn.execute("UPDATE claims SET status = 'decided' WHERE claim_id = 'CLM-1001'")
    conn.close()
    with TestClient(app) as restarted:
        assert restarted.get("/api/claims/CLM-1001").json()["status"] == "decided"
        assert len(restarted.get("/api/claims").json()) == 25
