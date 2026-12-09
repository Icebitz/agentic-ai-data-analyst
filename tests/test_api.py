import json

import pytest
from fastapi.testclient import TestClient

from app.api.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def login(client, user, pw):
    r = client.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def hdr(client):
    return {
        "admin": login(client, "alice.admin", "admin-demo"),
        "analyst": login(client, "ana.analyst", "analyst-demo"),
        "viewer": login(client, "victor.viewer", "viewer-demo"),
    }


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert r.headers["X-Request-ID"]


def test_auth_errors_are_structured(client):
    r = client.get("/api/datasets")
    assert r.status_code == 401 and r.json()["error"]["code"] == "authentication_failed"
    r = client.post("/api/auth/login", json={"username": "ana.analyst", "password": "nope"})
    assert r.status_code == 401
    r = client.post("/api/chat", json={"question": ""}, headers={"Authorization": "Bearer x.y"})
    assert r.status_code in (401, 422)


def test_request_validation(client, hdr):
    r = client.post("/api/chat", json={"question": "x"}, headers=hdr["analyst"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_datasets_and_schema(client, hdr):
    names = {d["name"] for d in client.get("/api/datasets", headers=hdr["viewer"]).json()}
    assert "customers" not in names and "transactions" in names
    r = client.get("/api/datasets/customers/schema", headers=hdr["viewer"])
    assert r.status_code == 403
    schema = client.get("/api/datasets/customers/schema", headers=hdr["analyst"]).json()
    assert {c["name"]: c["access"] for c in schema["columns"]}["email"] == "mask"


def test_compare_endpoint(client, hdr, manifest):
    r = client.post(
        "/api/datasets/compare",
        json={"base": "transactions", "candidate": "transactions_v2"},
        headers=hdr["analyst"],
    )
    assert r.status_code == 200
    assert r.json()["missing_in_candidate"] == manifest["transactions_v2_issues"]["missing_records"]


def test_chat_end_to_end(client, hdr):
    r = client.post(
        "/api/chat", json={"question": "What was our total revenue last month?"}, headers=hdr["analyst"]
    )
    body = r.json()
    assert r.status_code == 200 and body["status"] == "completed"
    assert body["sql"] and body["table"]["rows"] and body["evaluation"]["passed"]
    run = client.get(f"/api/runs/{body['run_id']}", headers=hdr["analyst"]).json()
    assert run["run_id"] == body["run_id"]
    assert client.get(f"/api/runs/{body['run_id']}", headers=hdr["viewer"]).status_code == 403


def test_chat_stream(client, hdr):
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"question": "Compare the old and new transaction datasets"},
        headers=hdr["viewer"],
    ) as r:
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "result"
    assert "tool_call_started" in types and events[-1]["result"]["status"] == "completed"


def test_export_approval_flow(client, hdr):
    r = client.post(
        "/api/exports/request",
        json={"sql": "SELECT customer_id, phone FROM customers", "reason": "support callback list"},
        headers=hdr["analyst"],
    )
    exp = r.json()
    assert exp["status"] == "pending_approval"
    assert client.post(f"/api/exports/{exp['id']}/approve", headers=hdr["analyst"]).status_code == 403
    r = client.post(f"/api/exports/{exp['id']}/approve", json={"note": "ok"}, headers=hdr["admin"])
    assert r.json()["status"] == "approved"
    dl = client.get(f"/api/exports/{exp['id']}/download", headers=hdr["analyst"])
    assert dl.status_code == 200 and "***" in dl.text
    assert (
        client.post(
            "/api/exports/request",
            json={"sql": "SELECT * FROM products", "reason": "x" * 10},
            headers=hdr["viewer"],
        ).status_code
        == 403
    )


def test_audit_visibility(client, hdr):
    admin_events = client.get("/api/audit/logs", headers=hdr["admin"]).json()
    viewer_events = client.get("/api/audit/logs", headers=hdr["viewer"]).json()
    assert len(admin_events) >= len(viewer_events)
    assert all(e["user_id"] == "victor.viewer" for e in viewer_events)


def test_settings(client, hdr):
    s = client.get("/api/settings", headers=hdr["viewer"]).json()
    assert s["llm_mode"] == "mock" and "anthropic_api_key" not in json.dumps(s).replace(
        "anthropic_key_configured", ""
    )
    assert client.put("/api/settings", json={"max_corrections": 2}, headers=hdr["analyst"]).status_code == 403
    r = client.put("/api/settings", json={"max_corrections": 1}, headers=hdr["admin"])
    assert r.status_code == 200 and r.json()["max_corrections"] == 1


def test_evaluations_permissions(client, hdr):
    assert (
        client.post("/api/evaluations/run", json={"suite": "shadow"}, headers=hdr["viewer"]).status_code
        == 403
    )
    r = client.get("/api/evaluations/results", headers=hdr["viewer"])
    assert r.status_code == 200 and "status" in r.json()


def test_metrics_summary(client, hdr):
    m = client.get("/api/metrics/summary", headers=hdr["admin"]).json()
    assert m["runs"] >= 1 and "execute_sql" in m["tools"]
