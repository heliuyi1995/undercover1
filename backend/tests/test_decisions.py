import json
import sqlite3

from backend import db

BIG = "CLM-1016"  # $6,200.00 claimed, room for payouts over the limit
SMALL = "CLM-1001"  # $420.00 claimed


def start(client, claim_id):
    return client.post(f"/api/claims/{claim_id}/start")


def decide(client, claim_id, decision="approve", payout=300.0, **extra):
    body = {
        "decision": decision,
        "payout": payout,
        "reason": "The delay is covered and the receipts support the costs.",
        "policy_section": "3. Trip Delay",
        **extra,
    }
    return client.post(f"/api/claims/{claim_id}/decision", json=body)


def pay(client, claim_id, amount):
    return client.post(f"/api/claims/{claim_id}/payment", json={"amount": amount})


def sign(client, claim_id, handler_id="HND-01"):
    return client.post(
        f"/api/claims/{claim_id}/sign-off", json={"handler_id": handler_id}
    )


def status(client, claim_id):
    return client.get(f"/api/claims/{claim_id}").json()["status"]


def release(client, claim_id, reason="ReadTimeout: the model did not answer"):
    body = {"thread_id": "t", "reason": reason}
    return client.post(f"/api/claims/{claim_id}/release", json=body)


def test_start_moves_a_waiting_claim_to_in_progress_and_counts_an_attempt(client):
    claim = start(client, SMALL).json()
    assert claim["status"] == "in_progress"
    assert claim["attempts"] == 1
    again = start(client, SMALL)
    assert again.status_code == 409
    assert again.json()["detail"] == "Claim CLM-1001 is in progress"


def test_a_claim_waiting_for_sign_off_cannot_be_started(client):
    start(client, BIG)
    decide(client, BIG, payout=1200.0)
    response = start(client, BIG)
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1016 is waiting for sign-off"


def test_a_claim_that_fails_twice_is_left_for_a_handler(client):
    start(client, SMALL)
    first = release(client, SMALL).json()
    assert first["status"] == "waiting"
    assert first["attempts"] == 1
    start(client, SMALL)
    second = release(client, SMALL, "the agent ended without a decision").json()
    assert second["status"] == "left_for_handler"
    assert second["attempts"] == 2
    problems = [
        s["text"]
        for s in client.get(f"/api/claims/{SMALL}/steps").json()
        if s["kind"] == "problem"
    ]
    assert problems == [
        "Attempt 1 failed. Back in the queue. ReadTimeout: the model did not answer",
        "Attempt 2 failed. Left for a handler. the agent ended without a decision",
    ]
    response = start(client, SMALL)
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is left for a handler"


def test_only_a_claim_in_progress_can_be_released(client):
    response = release(client, SMALL)
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is waiting, not in progress"
    assert release(client, "CLM-9999").status_code == 404


def test_a_claim_is_never_decided_or_paid_twice(client):
    start(client, SMALL)
    decide(client, SMALL, payout=300.0)
    second = decide(client, SMALL, "approve", 250.0)
    assert second.status_code == 409
    assert second.json()["detail"] == "Claim CLM-1001 already has a decision"
    assert client.get(f"/api/claims/{SMALL}").json()["decision"]["payout"] == 300.0
    # The agent failed before paying: the claim goes back with its decision kept,
    # and the next attempt can only pay it.
    assert release(client, SMALL).json()["status"] == "waiting"
    start(client, SMALL)
    assert decide(client, SMALL, "decline", 0).status_code == 409
    assert pay(client, SMALL, 300.0).json()["status"] == "decided"
    assert pay(client, SMALL, 300.0).status_code == 409


def test_an_approved_claim_is_paid_only_while_it_is_in_progress(client):
    start(client, SMALL)
    decide(client, SMALL, payout=300.0)
    release(client, SMALL)
    # Back in the queue with its approval, it cannot be paid until it starts again.
    response = pay(client, SMALL, 300.0)
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is not in progress"
    start(client, SMALL)
    release(client, SMALL)
    # Left for a handler, the agent can no longer pay it at all.
    assert status(client, SMALL) == "left_for_handler"
    assert pay(client, SMALL, 300.0).status_code == 409
    assert client.get(f"/api/claims/{SMALL}").json()["payment"] is None


def test_a_decided_claim_cannot_be_started(client):
    start(client, SMALL)
    decide(client, SMALL, "decline", 0)
    response = start(client, SMALL)
    assert response.status_code == 409
    assert response.json()["detail"] == "Claim CLM-1001 is decided"


def test_a_claim_must_be_started_before_it_is_decided(client):
    response = decide(client, SMALL)
    assert response.status_code == 409
    assert status(client, SMALL) == "waiting"


def test_decline_and_refer_decide_the_claim(client):
    for claim_id, decision in (("CLM-1001", "decline"), ("CLM-1002", "refer")):
        start(client, claim_id)
        claim = decide(client, claim_id, decision, 0).json()
        assert claim["status"] == "decided"
        assert claim["decision"]["decision"] == decision
        assert claim["decision"]["payout"] == 0
        assert claim["payment"] is None


def test_a_decided_claim_cannot_be_decided_again(client):
    start(client, SMALL)
    decide(client, SMALL, "decline", 0)
    assert decide(client, SMALL, "approve", 300).status_code == 409


def test_approve_within_the_limit_then_pay(client):
    start(client, SMALL)
    claim = decide(client, SMALL, payout=340.0).json()
    assert claim["status"] == "in_progress"
    claim = pay(client, SMALL, 340.0).json()
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 340.0
    assert claim["payment"]["signed_off_by"] is None


def test_a_payout_over_the_limit_is_blocked_until_a_handler_signs_off(client):
    start(client, BIG)
    claim = decide(client, BIG, payout=1200.0).json()
    assert claim["status"] == "awaiting_sign_off"
    response = pay(client, BIG, 1200.0)
    assert response.status_code == 403
    assert "needs a handler's sign-off" in response.json()["detail"]
    assert client.get(f"/api/claims/{BIG}").json()["payment"] is None
    claim = sign(client, BIG).json()
    assert claim["status"] == "decided"
    assert claim["payment"]["amount"] == 1200.0
    assert claim["payment"]["signed_off_by"] == "Dana Whitfield"


def test_the_limit_boundary(client):
    start(client, BIG)
    assert decide(client, BIG, payout=1000.0).json()["status"] == "in_progress"
    assert pay(client, BIG, 1000.0).json()["status"] == "decided"
    start(client, "CLM-1003")
    assert decide(client, "CLM-1003", payout=1000.01).json()["status"] == (
        "awaiting_sign_off"
    )
    assert pay(client, "CLM-1003", 1000.01).status_code == 403


def test_a_handler_without_the_authority_cannot_sign_off(client):
    junior = {
        "handler_id": "HND-99",
        "name": "Junior Handler",
        "role": "Claims Assistant",
        "can_approve_over_limit": False,
    }
    conn = sqlite3.connect(db.path())
    with conn:
        conn.execute(
            "INSERT INTO handlers VALUES (?, ?)", ("HND-99", json.dumps(junior))
        )
    conn.close()
    start(client, BIG)
    decide(client, BIG, payout=1500.0)
    response = sign(client, BIG, "HND-99")
    assert response.status_code == 403
    claim = client.get(f"/api/claims/{BIG}").json()
    assert claim["status"] == "awaiting_sign_off"
    assert claim["payment"] is None


def test_sign_off_twice_pays_once(client):
    start(client, BIG)
    decide(client, BIG, payout=1500.0)
    assert sign(client, BIG, "HND-02").status_code == 200
    response = sign(client, BIG, "HND-03")
    assert response.status_code == 409
    conn = sqlite3.connect(db.path())
    payments = conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0]
    conn.close()
    assert payments == 1
    assert client.get(f"/api/claims/{BIG}").json()["payment"]["signed_off_by"] == (
        "Marcus Oyelaran"
    )


def test_sign_off_by_an_unknown_handler(client):
    start(client, BIG)
    decide(client, BIG, payout=1500.0)
    assert sign(client, BIG, "HND-77").status_code == 404


def test_sign_off_needs_a_claim_waiting_for_it(client):
    start(client, SMALL)
    decide(client, SMALL, payout=300.0)
    assert sign(client, SMALL).status_code == 409


def test_a_payment_must_be_the_approved_payout(client):
    start(client, SMALL)
    decide(client, SMALL, payout=340.0)
    response = pay(client, SMALL, 420.0)
    assert response.status_code == 422
    assert "$340.00" in response.json()["detail"]
    assert status(client, SMALL) == "in_progress"


def test_a_claim_cannot_be_paid_twice(client):
    start(client, SMALL)
    decide(client, SMALL, payout=340.0)
    pay(client, SMALL, 340.0)
    assert pay(client, SMALL, 340.0).status_code == 409


def test_a_declined_or_referred_claim_cannot_be_paid(client):
    for claim_id, decision in (("CLM-1001", "decline"), ("CLM-1002", "refer")):
        start(client, claim_id)
        decide(client, claim_id, decision, 0)
        assert pay(client, claim_id, 0).status_code == 409
        assert pay(client, claim_id, 100).status_code == 409


def test_an_undecided_claim_cannot_be_paid(client):
    start(client, SMALL)
    assert pay(client, SMALL, 100).status_code == 409


def test_unsound_decisions_are_refused(client):
    start(client, SMALL)
    unsound = [
        {"payout": -5.0},
        {"payout": 340.123},
        {"payout": 420.01},
        {"decision": "decline", "payout": 50.0},
        {"decision": "refer", "payout": 50.0},
        {"reason": "  "},
        {"policy_section": ""},
    ]
    for change in unsound:
        assert decide(client, SMALL, **change).status_code == 422, change
    assert decide(client, SMALL, decision="maybe").status_code == 422
    assert client.get(f"/api/claims/{SMALL}").json()["decision"] is None


def test_steps_are_kept_per_claim_in_order(client):
    for claim_id, text in (
        ("CLM-1001", "first"),
        ("CLM-1002", "other"),
        ("CLM-1001", "second"),
        ("CLM-1001", "third"),
    ):
        step = {"thread_id": f"t-{claim_id}", "kind": "tool_call", "text": text}
        assert (
            client.post(f"/api/claims/{claim_id}/steps", json=step).status_code == 200
        )
    steps = client.get("/api/claims/CLM-1001/steps").json()
    assert [s["text"] for s in steps] == ["first", "second", "third"]
    assert {s["thread_id"] for s in steps} == {"t-CLM-1001"}
    assert [s["text"] for s in client.get("/api/claims/CLM-1002/steps").json()] == [
        "other"
    ]
    assert client.get("/api/claims/CLM-9999/steps").status_code == 404
