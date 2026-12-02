"""Browser routing and local mutation boundary tests, without model calls."""
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from llm_workflow_eval.platform.web import create_app


class Service:
    def __init__(self):
        self.calls = []
        self.run = {"id": "run-1", "status": "completed", "created_at": "2026-12-02", "config": {
            "pack_id": "t1-review", "provider_id": "mock", "evidence_class": "simulation"},
            "summary": {"completed": 1, "total": 1, "successes": 1, "coverage": 1},
            "attempts": [{"id": "attempt-1", "sample_id": "s1", "repeat_index": 0,
                          "status": "completed", "output": "<script>untrusted</script>"}], "grades": []}

    def list_runs(self): return [self.run]
    def get_run(self, run_id):
        if run_id != self.run["id"]: raise KeyError(run_id)
        return self.run
    def list_packs(self): return [{"id": "t1-review", "name": "T1 source review"}]
    def list_profiles(self): return [{"id": "mock", "model": "mockllm/model", "kind": "mock", "api_key_env": "SECRET_REF", "api_key": "secret-value"}]
    def preflight(self, config): self.calls.append(("preflight", config)); return {"ok": True, "warnings": [], "errors": []}
    def start(self, config, background=True): self.calls.append(("start", config)); return self.run
    def cancel(self, run_id): self.calls.append(("cancel", run_id)); return self.run
    def resume(self, run_id, background=True): self.calls.append(("resume", run_id)); return self.run
    def grade(self, run_id, judge_profile=None, background=True): self.calls.append(("grade", judge_profile)); return self.run
    def import_bundle(self, path): self.calls.append(("import", json.loads(Path(path).read_text()))); return self.run
    def export_bundle(self, run_id, path): Path(path).write_text(json.dumps(self.run)); return path


@pytest.fixture
def app_client():
    service = Service()
    with TestClient(create_app(service), base_url="http://127.0.0.1") as client:
        yield client, service


def token(client):
    response = client.get("/new")
    return re.search(r'name="csrf-token" content="([^"]+)"', response.text).group(1)


def headers(client):
    return {"X-CSRF-Token": token(client), "Origin": "http://127.0.0.1"}


def test_three_screens_show_saved_evidence_and_local_assets(app_client):
    client, _ = app_client
    index = client.get("/")
    assert index.status_code == 200 and "t1-review" in index.text and "1 / 1" in index.text
    new = client.get("/new")
    assert "T1 source review" in new.text and 'id="start-run" disabled' in new.text
    assert "secret-value" not in new.text and "SECRET_REF" not in new.text
    detail = client.get("/runs/run-1")
    assert detail.status_code == 200 and 'data-testid="run-status"' in detail.text
    assert client.get("/runs/missing").status_code == 404
    for asset in ["/static/app.js", "/static/app.css"]:
        assert client.get(asset).status_code == 200
    assert "frame-ancestors 'none'" in detail.headers["content-security-policy"]


def test_mutations_require_token_and_same_origin(app_client):
    client, service = app_client
    value = {"pack_id": "t1-review", "provider_id": "mock"}
    assert client.post("/api/runs", json=value).status_code == 403
    valid = headers(client)
    assert client.post("/api/runs", json=value, headers={**valid, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/runs", json=value, headers={**valid, "X-CSRF-Token": "wrong"}).status_code == 403
    assert not service.calls
    assert client.post("/api/preflight", json=value, headers=valid).json()["ok"]
    assert client.post("/api/runs", json=value, headers=valid).status_code == 201


def test_host_validation_blocks_rebinding_and_malformed_host(app_client):
    client, _ = app_client
    for host in ["evil.example", "localhost.evil.example", "localhost/path", "localhost:invalid", "user@localhost"]:
        assert client.get("/", headers={"host": host}).status_code == 400
    assert client.get("/", headers={"host": "localhost:3000"}).status_code == 200
    assert client.get("/", headers={"host": "[::1]:3000"}).status_code == 200


def test_browser_can_only_select_registered_components(app_client):
    client, service = app_client
    valid = headers(client)
    value = {"pack_id": "t1-review", "provider_id": "mock"}
    for extra in [{"provider_id": "unknown"}, {"provider_config": {"base_url": "https://evil.example"}}, {"metadata": {"command": "arbitrary"}}, {"repeats": -2}, {"judge_profile_id": "unregistered"}]:
        assert client.post("/api/runs", json={**value, **extra}, headers=valid).status_code == 400
    assert not service.calls


def test_actions_and_bundle_round_trip_use_shared_service(app_client):
    client, service = app_client
    valid = headers(client)
    for action in ["cancel", "resume", "grade"]:
        response = client.post(f"/api/runs/run-1/{action}", json={}, headers=valid)
        assert response.status_code == 200
    exported = client.get("/api/runs/run-1/export")
    assert exported.status_code == 200 and exported.json()["id"] == "run-1"
    imported = client.post("/api/import", content=exported.content, headers=valid)
    assert imported.status_code == 201
    assert [call[0] for call in service.calls] == ["cancel", "resume", "grade", "import"]


def test_grade_rejects_unknown_profile_and_extra_parameters(app_client):
    client, _ = app_client
    valid = headers(client)
    assert client.post("/api/runs/run-1/grade", json={"judge_profile": "arbitrary"}, headers=valid).status_code == 400
    assert client.post("/api/runs/run-1/grade", json={"command": "arbitrary"}, headers=valid).status_code == 400


def test_untrusted_data_is_escaped_and_json_not_embedded_as_code(app_client):
    client, service = app_client
    service.run["config"]["pack_id"] = '<img src=x onerror="alert(1)">'
    response = client.get("/runs/run-1")
    assert "<img src=x" not in response.text
    assert "&lt;img" in response.text
    assert "<script>untrusted</script>" not in response.text
    assert client.get("/api/runs/run-1").json()["attempts"][0]["output"] == "<script>untrusted</script>"
