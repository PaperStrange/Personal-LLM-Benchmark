import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest

from llm_workflow_eval.platform.budget import IterationLedger
from llm_workflow_eval.platform.service import BenchmarkService, BusyError
from llm_workflow_eval.platform.verifier import ASSETS, fixture_digest
from tests.conftest import (GATE_FAILURE_PACK, TEST_PACK, ServerHold, local_judge, local_profile, responses_judge, run_request,
                            start_model_server, stop_model_server)

# 生命周期集成：与浏览器、CLI 相同的 service，候选模型与 judge 是本地测试模型（llama-cpp-python server）


def local_service(root: Path, base_url: str, *, judge=None, iteration: IterationLedger | None = None) -> BenchmarkService:
    profiles = [local_profile(base_url).model_dump(mode="json")] + ([judge.model_dump(mode="json")] if judge else [])
    service = BenchmarkService(root, profiles=profiles, iteration=iteration)
    service.prepare(manifest=TEST_PACK)
    service.prepare(manifest=GATE_FAILURE_PACK)
    return service


def iteration_ledger(root: Path) -> IterationLedger:
    ledger = IterationLedger(root / "iteration-ledger.sqlite")
    ledger.initialize(11.0, 0.5)
    return ledger


def priced_judge(base_url: str):
    return local_judge(base_url, id="priced-judge", input_price_per_million=1.0, output_price_per_million=1.0,
                       metadata={**local_judge(base_url).metadata, "bounded_request": True})


def reservation_count(service, kind: str) -> int:
    with service.store.connection() as conn:
        return conn.execute("SELECT COUNT(*) FROM reservations WHERE kind=?", (kind,)).fetchone()[0]


def test_resume_keeps_completed_work_and_retry_identity(tmp_path):
    # 第一个 rollout 完成后终止 server：下一个 rollout 失去连接，run 以 infrastructure_failure 停止；在同一端口重启后显式 resume
    log = tmp_path / "server.log"
    process, base_url = start_model_server(log)
    service = local_service(tmp_path / "data", base_url)

    def stop_after_first_rollout():
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            runs = service.store.list_runs()
            if runs and any(attempt.status == "completed" for attempt in service.store.list_attempts(runs[0]["id"])):
                process.kill()
                return
            time.sleep(0.02)

    watcher = threading.Thread(target=stop_after_first_rollout)
    watcher.start()
    try:
        first = service.start(run_request("local-model-check", 3), background=False)
    finally:
        watcher.join()
        stop_model_server(process)
    assert first["status"] == "infrastructure_failure"
    assert first["summary"]["rollouts"] == 2
    process, _ = start_model_server(log, port=urlparse(base_url).port)
    try:
        resumed = service.resume(first["id"], background=False)
        graded = service.grade(first["id"], background=False)
    finally:
        stop_model_server(process)
    assert resumed["status"] == "completed"
    assert [attempt["status"] for attempt in resumed["attempts"]] == ["completed", "infrastructure_failure", "completed", "completed"]
    assert resumed["summary"]["rollouts"] == 3
    assert resumed["attempts"][2]["parent_attempt_id"] == first["attempts"][1]["id"]
    assert resumed["attempts"][2]["rollout_id"] == first["attempts"][1]["rollout_id"]
    assert resumed["attempts"][0] == first["attempts"][0]
    assert graded["summary"]["rollouts"] == 3
    assert graded["campaign_id"] == resumed["campaign_id"]
    assert len(graded["grades"]) == 6


def test_candidate_failure_does_not_abort_remaining_samples(tmp_path, local_model):
    # 8 个输出 token 截断回答：每个 rollout 都是候选失败，run 仍完成全部 rollout
    service = local_service(tmp_path / "data", local_model.base_url)
    run = service.start(run_request("local-model-check", 2, max_tokens=8), background=False)
    assert run["status"] == "completed"
    assert run["summary"]["candidate_failures"] == 2
    assert [attempt["error"] for attempt in run["attempts"]] == ["Output truncated at max_tokens"] * 2
    assert run["grades"] == []


def test_effective_profile_change_blocks_regrading(tmp_path, local_model):
    service = local_service(tmp_path / "data", local_model.base_url)
    run = service.start(run_request("local-model-check", 1), background=False)
    service.profiles["local-smollm2"] = service.profiles["local-smollm2"].model_copy(update={"max_input_tokens": 4096})
    with pytest.raises(ValueError, match="settings changed"):
        service.grade(run["id"], background=False)
    assert len(service.get_run(run["id"])["grades"]) == 1


def test_failed_gate_never_dispatches_judge(tmp_path, local_model):
    # 这个 pack 的回答没有要求的标题：gate 失败，judge 从不发送请求、从不预留
    service = local_service(tmp_path / "data", local_model.base_url, judge=local_judge(local_model.base_url))
    before = local_model.requests()
    run = service.start(run_request("local-model-gate-failure", 1, judge_profile_id="local-judge"), background=False)
    assert run["status"] == "completed"
    assert run["summary"]["deterministic_failed"] == 1
    assert [grade["judge_id"] for grade in run["grades"]] == ["deterministic"]
    assert local_model.requests() == before + 1
    assert reservation_count(service, "judge") == 0


def test_judged_run_grades_each_rollout_with_the_local_judge(tmp_path, local_model):
    service = local_service(tmp_path / "data", local_model.base_url, judge=local_judge(local_model.base_url))
    run = service.start(run_request("local-model-check", 2, judge_profile_id="local-judge"), background=False)
    assert run["status"] == "completed"
    judged = [grade for grade in run["grades"] if grade["judge_id"] == "local-judge"]
    assert len(judged) == 2
    assert all(grade["status"] == "completed" and grade["metadata"]["adapter_revision"] == "2" for grade in judged)
    assert reservation_count(service, "judge") == 2


def test_judged_run_with_a_responses_judge(tmp_path, local_model, llama_server):
    # 候选模型在 llama-cpp-python server 上，judge 经 Responses endpoint 在 llama-server 上；judge profile 进入 run 的 cohort 配置
    judge = responses_judge(llama_server.base_url)
    service = local_service(tmp_path / "data", local_model.base_url, judge=judge)
    run = service.start(run_request("local-model-check", 1, judge_profile_id=judge.id), background=False)
    assert run["status"] == "completed"
    assert run["config"]["provider_config"]["judge"]["metadata"]["endpoint"] == "responses"
    (grade,) = [grade for grade in run["grades"] if grade["judge_id"] == judge.id]
    assert grade["status"] == "completed" and grade["metadata"]["endpoint"] == "responses"
    assert reservation_count(service, "judge") == 1


def test_complimentary_candidate_settles_at_zero_with_its_list_price(tmp_path, local_model):
    # 声明 complimentary 额度的本地候选 profile：金额预留为 0，token 在 iteration ledger 预留并按报告的数量结算
    ledger = iteration_ledger(tmp_path)
    profile = local_profile(local_model.base_url, id="complimentary-smollm2", input_price_per_million=1.0, output_price_per_million=2.0,
                            metadata={"temperature": 0, "seed": 0, "bounded_request": True, "complimentary_quota": "local-sharing",
                                      "complimentary_daily_tokens": 100_000})
    service = BenchmarkService(tmp_path / "data", profiles=[profile.model_dump(mode="json")], iteration=ledger)
    service.prepare(manifest=TEST_PACK)
    run = service.start(run_request("local-model-check", 1, provider_id=profile.id, budget_usd=0.01), background=False)
    assert run["status"] == "completed"
    (attempt,) = run["attempts"]
    usage = attempt["usage"]
    tokens = sum(entry["input_tokens"] + (entry.get("input_tokens_cache_read") or 0) + (entry.get("input_tokens_cache_write") or 0)
                 + entry["output_tokens"] for entry in usage["provider_usage"])
    assert usage["api_cost_usd"] == 0 and usage["list_price_usd"] > 0
    assert usage["cost_basis"] == f"complimentary (data sharing); list price ${usage['list_price_usd']:.6f}"
    (entry,) = ledger.status()["complimentary"]
    assert (entry["quota"], entry["settled_tokens"], entry["held_tokens"]) == ("local-sharing", tokens, 0)
    assert service.ledger.campaign_summary(run["campaign_id"])["spent_usd"] == 0


def test_judge_budget_stop_is_administrative(tmp_path, local_model):
    # 已登记价格的 judge 一个请求的上限为 (8192 + 16) / 1e6 = $0.008208；campaign 预算 $0.005 不足以覆盖，
    # run 在第一个 rollout 后以 budget_stopped 停止
    ledger = iteration_ledger(tmp_path)
    service = local_service(tmp_path / "data", local_model.base_url, judge=priced_judge(local_model.base_url), iteration=ledger)
    run = service.start(run_request("local-model-check", 3, judge_profile_id="priced-judge", budget_usd=0.005), background=False)
    assert run["status"] == "budget_stopped"
    assert len(run["attempts"]) == 1
    assert run["summary"]["candidate_failures"] == 0
    assert reservation_count(service, "judge") == 0
    assert ledger.close(run["campaign_id"])["returned_usd"] == pytest.approx(0.005)


def test_priced_local_judge_settles_its_reported_usage(tmp_path, local_model):
    ledger = iteration_ledger(tmp_path)
    service = local_service(tmp_path / "data", local_model.base_url, judge=priced_judge(local_model.base_url), iteration=ledger)
    run = service.start(run_request("local-model-check", 1, judge_profile_id="priced-judge", budget_usd=0.05), background=False)
    judged = [grade for grade in run["grades"] if grade["judge_id"] == "priced-judge"][0]
    assert judged["status"] == "completed"
    expected = (judged["usage"]["input_tokens"] + judged["usage"]["output_tokens"]) / 1e6
    assert judged["metadata"]["api_cost_usd"] == pytest.approx(expected)
    assert judged["metadata"]["cost_basis"] == "registered local pricing"
    assert run["summary"]["budget"]["uncertain_usd"] == 0
    assert ledger.close(run["campaign_id"])["used_usd"] == pytest.approx(expected)


def test_worker_lock_prevents_duplicate_dispatch_and_false_recovery(tmp_path, local_model):
    first = local_service(tmp_path / "data", local_model.base_url)
    lock = first._acquire()
    try:
        second = BenchmarkService(tmp_path / "data", profiles=[local_profile(local_model.base_url).model_dump(mode="json")])
        before = local_model.requests()
        with pytest.raises(BusyError):
            second.start(run_request("local-model-check", 1))
        assert second.list_runs() == []
        assert local_model.requests() == before
    finally:
        first._release(lock)


def submission(root: Path, control: str) -> dict:
    root.mkdir()
    manifest = {"schema_version": 1, "task_version": "t2-v2", "fixture_digest": fixture_digest(),
                "provenance": {"kind": "agents-export", "source": "packaged verifier control"}, "patch": "nested/patch.diff",
                "plan": "nested/PLAN.md", "review": "nested/REVIEW.md", "trace": "trace.json"}
    (root / "nested").mkdir()
    (root / manifest["patch"]).write_bytes((ASSETS / "controls" / f"{control}.diff").read_bytes())
    for key in ("plan", "review", "trace"):
        (root / manifest[key]).write_text(key + " supplied evidence")
    (root / "manifest.json").write_text(json.dumps(manifest))
    return manifest


def test_t2_unavailable_verifier_is_unscored_and_keeps_nested_evidence(tmp_path):
    # 不存在的 verifier image：verification 是 infrastructure failure，提交的证据仍完整保存
    manifest = submission(tmp_path / "incoming", "good")
    service = BenchmarkService(tmp_path / "data")
    run = service.import_t2(tmp_path / "incoming", image="llm-bench-verifier:missing-test-image")
    assert run["config"]["evidence_class"] == "imported"
    assert run["status"] == "infrastructure_failure"
    assert run["grades"] == []
    assert len(run["attempts"]) == 1
    assert (service.data_dir / "artifacts" / run["id"] / "submission" / manifest["plan"]).is_file()


@pytest.mark.skipif(os.environ.get("LLM_BENCH_DOCKER_TESTS") != "1", reason="requires an explicitly prepared Docker verifier")
@pytest.mark.parametrize("control,score", [("good", 1.0), ("defective", 0.0)])
def test_t2_verified_controls_are_graded_and_keep_nested_evidence(tmp_path, control, score):
    manifest = submission(tmp_path / "incoming", control)
    service = BenchmarkService(tmp_path / "data")
    run = service.import_t2(tmp_path / "incoming")
    assert run["status"] == "completed"
    assert [grade["scores"] for grade in run["grades"]][0]["functionality"] == score
    assert (service.data_dir / "artifacts" / run["id"] / "submission" / manifest["plan"]).is_file()


def test_bundle_roundtrip_preserves_identity_and_rejects_mutation(tmp_path, local_model):
    source = local_service(tmp_path / "source", local_model.base_url)
    run = source.start(run_request("local-model-check", 1), background=False)
    bundle = source.export_bundle(run["id"])
    destination = BenchmarkService(tmp_path / "destination")
    imported = destination.import_bundle(bundle)
    assert imported["read_only"]
    assert imported["attempts"] == run["attempts"]
    assert imported["config"] == run["config"]
    assert imported["budget"]["spent_usd"] == run["budget"]["spent_usd"]
    assert destination.import_bundle(bundle)["id"] == run["id"]
    with pytest.raises(ValueError, match="read-only"):
        destination.grade(run["id"], background=False)


@pytest.mark.parametrize("unsafe", ["logs", "logs/./a", "logs//a", "logs/../../outside", "/tmp/bad", "artifacts/../bad"])
def test_bundle_paths_are_rejected_before_archive_commit(tmp_path, unsafe):
    # 已提交的 live bundle 加上一个路径不安全的 artifact：导入在写入任何记录之前被拒绝
    payload = json.loads((Path(__file__).resolve().parents[1] / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json").read_text())
    data = b"untrusted"
    payload["artifacts"] = payload["artifacts"] + [{"path": unsafe, "sha256": hashlib.sha256(data).hexdigest(), "data": base64.b64encode(data).decode()}]
    path = tmp_path / "bundle.json"
    path.write_text(json.dumps(payload))
    destination = BenchmarkService(tmp_path / "destination")
    with pytest.raises(ValueError):
        destination.import_bundle(path)
    assert destination.list_runs() == []


@pytest.mark.parametrize("finish", ["completed", "cancelled"])
def test_background_regrade_is_active_before_worker_and_preserves_stop(tmp_path, finish):
    process, base_url = start_model_server(tmp_path / "server.log")
    service = local_service(tmp_path / "data", base_url, judge=local_judge(base_url))
    try:
        run = service.start(run_request("local-model-check", 2, judge_profile_id="local-judge"), background=False)
        assert len(run["grades"]) == 4
        hold = ServerHold(base_url)
        active = service.grade(run["id"], background=True)
        assert active["status"] == "running"
        # worker 的第一个 judge 请求已预留并排在占住 server 的生成之后；此时 run 仍处于 running
        deadline = time.monotonic() + 30
        while reservation_count(service, "judge") < 3 and time.monotonic() < deadline:
            time.sleep(0.02)
        assert reservation_count(service, "judge") == 3
        assert service.get_run(run["id"])["status"] == "running"
        if finish == "cancelled":
            service.cancel(run["id"])
        hold.release()
        service._thread.join(60)
        assert not service._thread.is_alive()
        final = service.get_run(run["id"])
        assert final["status"] == finish
        assert final["summary"]["rollouts"] == 2
        assert len(final["grades"]) == (6 if finish == "completed" else 5)
    finally:
        service.close()
        stop_model_server(process)


def test_regrade_after_the_campaign_closed_is_budget_stopped(tmp_path, local_model):
    ledger = iteration_ledger(tmp_path)
    service = local_service(tmp_path / "data", local_model.base_url, judge=priced_judge(local_model.base_url), iteration=ledger)
    run = service.start(run_request("local-model-check", 2, judge_profile_id="priced-judge", budget_usd=0.2), background=False)
    assert run["status"] == "completed"
    ledger.close(run["campaign_id"])
    final = service.grade(run["id"], background=False)
    assert final["status"] == "budget_stopped"
    assert len(final["grades"]) == 4
