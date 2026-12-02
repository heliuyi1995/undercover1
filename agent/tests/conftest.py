from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from agent import main
from backend.main import app


@pytest.fixture
def api(tmp_path, monkeypatch) -> Iterator[TestClient]:
    """The backend on a fresh database, reached by the agent through its API."""
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    # Retries of a failed model call happen at once, so the tests stay quick.
    monkeypatch.setattr(main, "RETRY_DELAY", 0)
    with TestClient(app) as client:
        yield client
