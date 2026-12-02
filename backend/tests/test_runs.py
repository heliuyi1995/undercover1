from backend import seed

PLAN = [
    {"content": "Work CLM-1001", "status": "done"},
    {"content": "Work CLM-1002", "status": "in_progress"},
    {"content": "Work CLM-1003", "status": "pending"},
    {"content": "Work CLM-1004", "status": "left_for_handler"},
]


def start_run(client, cap=5):
    return client.post("/api/runs", json={"cap": cap})


def save(client, run_id, todos):
    return client.put(f"/api/runs/{run_id}/todos", json={"todos": todos})


def finish(client, run_id, summary="Four claims worked."):
    return client.post(f"/api/runs/{run_id}/finish", json={"summary": summary})


def test_a_run_starts_with_its_cap_and_an_empty_list(client):
    run = start_run(client, cap=5).json()
    assert run["cap"] == 5
    assert run["todos"] == []
    assert run["started_at"]
    assert run["summary"] is None
    assert run["finished_at"] is None


def test_a_run_needs_a_cap_of_at_least_one(client):
    assert start_run(client, cap=0).status_code == 422


def test_each_list_replaces_the_one_before(client):
    run_id = start_run(client).json()["run_id"]
    save(client, run_id, PLAN[:1])
    run = save(client, run_id, PLAN).json()
    assert run["todos"] == PLAN


def test_a_list_with_an_unknown_status_or_no_content_is_refused(client):
    run_id = start_run(client).json()["run_id"]
    completed = [{"content": "Work CLM-1001", "status": "completed"}]
    assert save(client, run_id, completed).status_code == 422
    empty = [{"content": "  ", "status": "pending"}]
    response = save(client, run_id, empty)
    assert response.status_code == 422
    assert response.json()["detail"] == "Each item on the to-do list needs its content"


def test_a_run_ends_once_with_its_summary(client):
    run_id = start_run(client).json()["run_id"]
    assert finish(client, run_id, " ").status_code == 422
    run = finish(client, run_id).json()
    assert run["summary"] == "Four claims worked."
    assert run["finished_at"]
    again = finish(client, run_id)
    assert again.status_code == 409
    assert again.json()["detail"] == f"Run {run_id} has finished"
    # A finished run's list can no longer change.
    assert save(client, run_id, PLAN).status_code == 409


def test_an_unknown_run_is_not_found(client):
    assert save(client, 999, PLAN).status_code == 404
    assert finish(client, 999).status_code == 404


def test_the_latest_run(client):
    assert client.get("/api/runs/latest").json() is None
    first = start_run(client, cap=2).json()["run_id"]
    second = start_run(client, cap=3).json()["run_id"]
    assert second > first
    latest = client.get("/api/runs/latest").json()
    assert latest["run_id"] == second
    assert latest["cap"] == 3


def test_reset_clears_the_runs(client):
    start_run(client)
    seed.reset()
    assert client.get("/api/runs/latest").json() is None
