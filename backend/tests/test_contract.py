from typing import Any

from backend import db
from backend.main import app

ANSWER_KEY_FIELDS = {
    "difficulty",
    "failure_class",
    "over_approval_limit",
    "tone",
    "tiny",
    "needs",
    "calculation",
}


def resolve(schema: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        return spec["components"]["schemas"][name]
    return schema


def test_every_operation_follows_the_api_rules():
    spec = app.openapi()
    operations = [op for item in spec["paths"].values() for op in item.values()]
    assert operations
    for op in operations:
        assert op["operationId"], op
        assert op["description"].strip(), op["operationId"]
        assert "\n" not in op["description"].strip(), op["operationId"]
        for parameter in op.get("parameters", []):
            assert parameter["required"], (op["operationId"], parameter["name"])
        if "requestBody" in op:
            assert op["requestBody"]["required"], op["operationId"]
            body = resolve(
                op["requestBody"]["content"]["application/json"]["schema"], spec
            )
            assert set(body["properties"]) == set(body["required"]), op["operationId"]


def keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()


def test_no_response_carries_the_answer_key(client):
    responses = [client.get("/api/claims").json(), client.get("/api/handlers").json()]
    for claim in db.load("claims.json"):
        responses.append(client.get(f"/api/claims/{claim['claim_id']}").json())
        responses.append(client.get(f"/api/policies/{claim['policy_id']}").json())
        history = f"/api/customers/{claim['customer_id']}/history"
        responses.append(client.get(history).json())
    assert not keys(responses) & ANSWER_KEY_FIELDS
