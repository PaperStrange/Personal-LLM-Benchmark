"""Exercise the real local app in Chromium without external network access.

CI requires Chromium. Developer environments without a browser may skip this
single acceptance module; use LLM_BENCH_REQUIRE_BROWSER=1 to make that an error.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.parse import urlparse

import httpx
import pytest


@pytest.fixture(scope="module")
def chromium():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as runtime:
        executable = os.environ.get("LLM_BENCH_CHROMIUM") or shutil.which("chromium") or shutil.which("chromium-browser")
        try:
            browser = runtime.chromium.launch(headless=True, executable_path=executable)
        except playwright.Error as exc:
            if os.environ.get("LLM_BENCH_REQUIRE_BROWSER") == "1":
                pytest.fail(f"Browser acceptance requires Chromium: {exc}")
            pytest.skip(f"Chromium is not installed: {exc}")
        yield browser
        browser.close()


@pytest.fixture
def running_app(tmp_path, local_model):
    # 候选模型是本地测试模型；两个测试 pack 在应用启动前登记到 data dir
    from llm_workflow_eval.platform.service import BenchmarkService
    from tests.conftest import GATE_FAILURE_PACK, TEST_PACK, local_profile
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "PYTHONPATH": str(root / "src"), "HF_HUB_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1"}
    script = """
import sys
import uvicorn
from llm_workflow_eval.platform.service import BenchmarkService
from llm_workflow_eval.platform.web import create_app
service = BenchmarkService(sys.argv[1])
uvicorn.run(create_app(service=service), host='127.0.0.1', port=int(sys.argv[2]), log_level='warning')
"""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "profiles.json").write_text(json.dumps([local_profile(local_model.base_url).model_dump(mode="json")]))
    registration = BenchmarkService(data_dir)
    registration.prepare(manifest=TEST_PACK)
    registration.prepare(manifest=GATE_FAILURE_PACK)
    registration.close()
    log_path = tmp_path / "server.log"
    base_url = f"http://127.0.0.1:{port}"
    with log_path.open("w+") as log:
        process = None

        def stop():
            if process is None or process.poll() is not None:
                return
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

        def start():
            nonlocal process
            process = subprocess.Popen([sys.executable, "-c", script, str(data_dir), str(port)],
                                       cwd=tmp_path, env=env, stdout=log, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 20
            with httpx.Client(trust_env=False) as client:
                while time.monotonic() < deadline:
                    if process.poll() is not None:
                        pytest.fail(f"Local app failed to start:\n{log_path.read_text()}")
                    try:
                        if client.get(base_url, timeout=0.5).status_code == 200:
                            return
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.05)
            pytest.fail(f"Local app did not become ready:\n{log_path.read_text()}")

        def restart():
            stop()
            start()

        try:
            start()
            yield base_url, data_dir, restart
        finally:
            stop()
            if log_path.stat().st_size:
                print("Application server output:\n" + log_path.read_text())


def test_browser_launch_to_saved_result(chromium, running_app):
    from playwright.sync_api import expect
    base_url, data_dir, restart = running_app
    context = chromium.new_context()
    remote_requests = []
    errors = []

    def local_only(route):
        if urlparse(route.request.url).hostname not in {"127.0.0.1", "localhost"}:
            remote_requests.append(route.request.url)
            route.abort()
        else:
            route.continue_()

    context.route("**/*", local_only)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(base_url)
        page.locator("a[href='/new']").first.click()
        expect(page).to_have_url(base_url + "/new")
        expect(page.locator("select[name=provider_id]")).to_be_visible(timeout=5000)
        page.locator("select[name=pack_id]").select_option("local-model-check")
        page.locator("select[name=provider_id]").select_option("local-smollm2")
        page.get_by_label("Repeats", exact=True).fill("1")
        page.locator("input[name=max_tokens]").fill("256")
        page.get_by_role("button", name="Check readiness", exact=True).click()
        expect(page.get_by_role("button", name="Start run", exact=True)).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Start run", exact=True).click()
        page.wait_for_url("**/runs/*", timeout=15000)
        run_id = page.url.rsplit("/", 1)[-1]
        expect(page.locator("[data-testid='run-status']")).to_have_text(re.compile(r"^(completed|failed|infrastructure_failure|cancelled|budget_stopped)$"), timeout=30000)
        expect(page.locator("[data-testid='run-status']")).to_have_text("completed", timeout=1000)
        page.screenshot(path=str(data_dir.parent / "browser-result.png"), full_page=True)
        page.reload()
        expect(page.locator("[data-testid='run-status']")).to_have_text("completed")
        assert not errors, f"Browser JavaScript errors: {errors}"
        assert not remote_requests, f"UI attempted external assets: {remote_requests}"
        from llm_workflow_eval.platform.storage import Store
        store = Store(data_dir)
        run = store.get_run(run_id)
        attempts = store.list_attempts(run_id)
        assert run["status"] == "completed"
        assert run["config"]["evidence_class"] == "real"
        assert len(attempts) == 1
        assert attempts[0].completed_at
        assert len({attempt.rollout_id for attempt in attempts}) == 1
        with page.expect_download() as download:
            page.get_by_role("link", name="Export bundle", exact=True).click()
        bundle_path = data_dir.parent / "exported-evidence.json"
        download.value.save_as(bundle_path)
        from llm_workflow_eval.platform.service import BenchmarkService
        archive = BenchmarkService(data_dir.parent / "offline-archive")
        imported = archive.import_bundle(bundle_path)
        assert imported["read_only"] is True
        assert imported["config"] == run["config"]
        assert imported["attempts"] == [attempt.model_dump(mode="json") for attempt in attempts]
        assert imported["summary"]["rollouts"] == 1
    finally:
        context.close()


def test_browser_cancel_restart_and_explicit_resume(chromium, running_app, local_model):
    import threading
    from playwright.sync_api import expect
    from llm_workflow_eval.platform.storage import Store
    from tests.conftest import ServerHold

    base_url, data_dir, restart = running_app
    context = chromium.new_context()
    context.route("**/*", lambda route: route.continue_() if urlparse(route.request.url).hostname == "127.0.0.1" else route.abort())
    page = context.new_page()
    holds = []

    def hold_after_first_rollout():
        # 第一个 rollout 完成后占住模型 server：之后的 rollout 排队，run 保持 active，直到测试取消它
        store = Store(data_dir)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            runs = store.list_runs()
            if runs and any(attempt.status == "completed" for attempt in store.list_attempts(runs[0]["id"])):
                holds.append(ServerHold(local_model.base_url))
                return
            time.sleep(0.02)

    watcher = threading.Thread(target=hold_after_first_rollout)
    try:
        page.goto(base_url + "/new")
        page.locator("select[name=pack_id]").select_option("local-model-check")
        page.locator("select[name=provider_id]").select_option("local-smollm2")
        page.get_by_label("Repeats", exact=True).fill("3")
        page.locator("input[name=max_tokens]").fill("256")
        page.get_by_role("button", name="Check readiness", exact=True).click()
        expect(page.get_by_role("button", name="Start run", exact=True)).to_be_enabled(timeout=15000)
        watcher.start()
        page.get_by_role("button", name="Start run", exact=True).click()
        page.wait_for_url("**/runs/*", timeout=15000)
        run_url = page.url
        run_id = run_url.rsplit("/", 1)[-1]
        expect(page.locator("#metric-progress")).to_have_text(re.compile(r"^[12] / 3$"), timeout=30000)
        watcher.join()
        expect(page.locator("#run-status")).to_have_text("running")
        page.get_by_role("button", name="Cancel", exact=True).click()
        expect(page.locator("#run-status")).to_have_text("cancelled", timeout=15000)
        holds.pop().release()
        store = Store(data_dir)
        previous = store.get_run(run_id)
        completed = [attempt for attempt in store.list_attempts(run_id) if attempt.status == "completed"]
        assert completed, "Cancellation must preserve work already completed"
        before_ledger = store.export_run(run_id)["ledger"]
        restart()
        page.goto(run_url)
        expect(page.locator("#run-status")).to_have_text("cancelled")
        page.get_by_role("button", name="Resume", exact=True).click()
        expect(page.locator("#run-status")).to_have_text("completed", timeout=90000)
        after = store.get_run(run_id)
        attempts = store.list_attempts(run_id)
        assert after["campaign_id"] == previous["campaign_id"]
        assert len({attempt.rollout_id for attempt in attempts}) == 3
        assert all(store.get_attempt(attempt.id) == attempt for attempt in completed)
        after_ledger = store.export_run(run_id)["ledger"]
        assert all(item in after_ledger for item in before_ledger)
        assert store.summary(run_id)["completed"] == 3
    finally:
        for hold in holds:
            hold.release()
        context.close()


def test_browser_shows_a_truncated_answer_as_a_candidate_failure(chromium, running_app):
    # 8 个输出 token 截断回答：attempt 显示为 candidate_failure 并给出截断原因，失败计入候选失败
    from playwright.sync_api import expect
    base_url, data_dir, restart = running_app
    context = chromium.new_context()
    context.route("**/*", lambda route: route.continue_() if urlparse(route.request.url).hostname == "127.0.0.1" else route.abort())
    page = context.new_page()
    try:
        page.goto(base_url + "/new")
        page.locator("select[name=pack_id]").select_option("local-model-check")
        page.locator("select[name=provider_id]").select_option("local-smollm2")
        page.get_by_label("Repeats", exact=True).fill("1")
        page.locator("input[name=max_tokens]").fill("8")
        page.get_by_role("button", name="Check readiness", exact=True).click()
        expect(page.get_by_role("button", name="Start run", exact=True)).to_be_enabled(timeout=15000)
        page.get_by_role("button", name="Start run", exact=True).click()
        page.wait_for_url("**/runs/*", timeout=15000)
        expect(page.locator("[data-testid='run-status']")).to_have_text("completed", timeout=30000)
        expect(page.locator("#attempt-rows td").nth(2)).to_have_text("candidate_failure")
        expect(page.locator("#attempt-rows .error").first).to_have_text("Output truncated at max_tokens")
        expect(page.locator("#failure-detail")).to_contain_text("1 candidate")
    finally:
        context.close()
