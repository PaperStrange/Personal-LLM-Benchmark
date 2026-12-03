import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from llm_workflow_eval.platform.contracts import RunConfig
from llm_workflow_eval.platform.service import BenchmarkService
from llm_workflow_eval.platform.web import create_app

# 浏览器路由与本地 mutation 边界：真实 BenchmarkService，数据来自已提交的 live run bundle，不调用模型
ROOT = Path(__file__).resolve().parents[1]
LIVE_BUNDLE = ROOT / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json"
KEY_ENV = "LLM_BENCH_WEB_TEST_KEY"


@pytest.fixture
def app_client(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    candidate = json.loads(LIVE_BUNDLE.read_text(encoding="utf-8"))["records"]["run"]["config"]["provider_config"]["candidate"]
    (data / "profiles.json").write_text(json.dumps([{**candidate, "api_key_env": KEY_ENV}]), encoding="utf-8")
    service = BenchmarkService(data)
    run = service.import_bundle(LIVE_BUNDLE)
    with TestClient(create_app(service), base_url="http://127.0.0.1") as client:
        yield client, service, run, candidate["id"]


def headers(client):
    token = re.search(r'name="csrf-token" content="([^"]+)"', client.get("/new").text).group(1)
    return {"X-CSRF-Token": token, "Origin": "http://127.0.0.1"}


def test_three_screens_show_saved_evidence_and_local_assets(app_client):
    client, _, run, _ = app_client
    index = client.get("/")
    assert index.status_code == 200 and run["id"] in index.text and "1 / 1" in index.text
    new = client.get("/new")
    assert 'id="start-run" disabled' in new.text
    assert KEY_ENV not in new.text
    detail = client.get(f"/runs/{run['id']}")
    assert detail.status_code == 200 and 'data-testid="run-status"' in detail.text
    assert client.get("/runs/" + "0" * 32).status_code == 404
    for asset in ["/static/app.js", "/static/app.css"]:
        assert client.get(asset).status_code == 200
    assert "frame-ancestors 'none'" in detail.headers["content-security-policy"]


def test_mutations_require_token_and_same_origin(app_client):
    client, service, _, profile = app_client
    value = {"pack_id": "t1", "provider_id": profile}
    assert client.post("/api/runs", json=value).status_code == 403
    valid = headers(client)
    assert client.post("/api/runs", json=value, headers={**valid, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/runs", json=value, headers={**valid, "X-CSRF-Token": "wrong"}).status_code == 403
    # 带有效 token 的请求到达 service：preflight 报告未设置的 credential，启动被 service 拒绝，没有创建 run
    preflight = client.post("/api/preflight", json=value, headers=valid)
    assert preflight.status_code == 200
    assert preflight.json()["errors"] == [f"Missing credential environment reference: {KEY_ENV}"]
    started = client.post("/api/runs", json=value, headers=valid)
    assert started.status_code == 400 and KEY_ENV in started.json()["detail"]
    assert len(service.list_runs()) == 1


def test_host_validation_blocks_rebinding_and_malformed_host(app_client):
    client = app_client[0]
    for host in ["evil.example", "localhost.evil.example", "localhost/path", "localhost:invalid", "user@localhost"]:
        assert client.get("/", headers={"host": host}).status_code == 400
    assert client.get("/", headers={"host": "localhost:3000"}).status_code == 200
    assert client.get("/", headers={"host": "[::1]:3000"}).status_code == 200


def test_browser_can_only_select_registered_components(app_client):
    client, service, _, profile = app_client
    valid = headers(client)
    value = {"pack_id": "t1", "provider_id": profile}
    for extra in [{"provider_id": "unknown"}, {"provider_config": {"base_url": "https://evil.example"}}, {"metadata": {"command": "arbitrary"}}, {"repeats": -2}, {"judge_profile_id": "unregistered"}]:
        assert client.post("/api/runs", json={**value, **extra}, headers=valid).status_code == 400
    assert len(service.list_runs()) == 1


def test_imported_run_is_read_only_and_bundle_round_trips(app_client):
    client, service, run, _ = app_client
    valid = headers(client)
    refusals = {"cancel": "imported archive is read-only", "resume": "can resume", "grade": "imported read-only"}
    for action, message in refusals.items():
        response = client.post(f"/api/runs/{run['id']}/{action}", json={}, headers=valid)
        assert response.status_code == 400 and message in response.json()["detail"]
    exported = client.get(f"/api/runs/{run['id']}/export")
    assert exported.status_code == 200 and exported.json()["records"]["run"]["id"] == run["id"]
    imported = client.post("/api/import", content=exported.content, headers=valid)
    assert imported.status_code == 201 and imported.json()["id"] == run["id"]
    # 导入、导出的临时目录位于 DATA_DIR/tmp/，请求结束后被删除
    assert list((service.data_dir / "tmp").iterdir()) == []


def test_grade_rejects_unknown_profile_and_extra_parameters(app_client):
    client, _, run, _ = app_client
    valid = headers(client)
    assert client.post(f"/api/runs/{run['id']}/grade", json={"judge_profile": "arbitrary"}, headers=valid).status_code == 400
    assert client.post(f"/api/runs/{run['id']}/grade", json={"command": "arbitrary"}, headers=valid).status_code == 400


def test_untrusted_data_is_escaped_and_json_not_embedded_as_code(app_client):
    client, service, _, profile = app_client
    # 存储中的 run 记录可能来自不可信的 bundle；这里写入带 HTML 的配置与输出，检查页面转义
    run = service.store.create_run(RunConfig(pack_id='<img src=x onerror="alert(1)">', provider_id=profile, repeats=1))
    attempt = service.store.create_attempt(run["id"], "sample")
    service.store.complete_attempt(attempt.id, "completed", output="<script>untrusted</script>")
    response = client.get(f"/runs/{run['id']}")
    assert "<img src=x" not in response.text
    assert "&lt;img" in response.text
    assert "<script>untrusted</script>" not in response.text
    assert client.get(f"/api/runs/{run['id']}").json()["attempts"][0]["output"] == "<script>untrusted</script>"
