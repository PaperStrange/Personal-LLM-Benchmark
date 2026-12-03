import json
import os
from pathlib import Path

import pytest
from inspect_ai.log import read_eval_log

from llm_workflow_eval.platform.budget import BudgetExceeded, IterationLedger
from llm_workflow_eval.platform.service import BenchmarkService

# live 测试：真实的 OpenAI 调用，花费从 LLM_BENCH_SPEND_LEDGER 指向的 iteration ledger 分配
ROOT = Path(__file__).resolve().parents[1]
LIVE_BUNDLE = ROOT / "results/live-probes-2026-12-03/t1-gpt-6-luna-16k-run.bundle.json"
live = pytest.mark.skipif(os.environ.get("LLM_BENCH_LIVE_OPENAI") != "1" or not os.environ.get("LLM_BENCH_SPEND_LEDGER"),
                          reason="live: set LLM_BENCH_LIVE_OPENAI=1, an OpenAI credential in OPENAI_API_KEY and LLM_BENCH_SPEND_LEDGER")


def service(tmp_path: Path) -> BenchmarkService:
    candidate = json.loads(LIVE_BUNDLE.read_text(encoding="utf-8"))["records"]["run"]["config"]["provider_config"]["candidate"]
    return BenchmarkService(tmp_path / "data", profiles=[candidate])


@live
def test_live_campaign_beyond_the_iteration_ledger_is_refused_before_any_run(tmp_path):
    benchmark = service(tmp_path)
    with pytest.raises(BudgetExceeded, match="unallocated"):
        benchmark.start({"pack_id": "t1", "provider_id": "gpt-6-luna-192k", "repeats": 1, "budget_usd": 25}, background=False)
    assert benchmark.list_runs() == []


@live
def test_live_t1_run_completes_at_16k_inside_its_allocation(tmp_path):
    # T1 revision 3 的默认生成上限（16,384 tokens、1,800 s）：回答完整结束；campaign 预算从 iteration ledger 分配，关闭时归还余额
    # 一个请求的上限：196,608 输入 tokens 按 cache write 价格加 16,384 输出 tokens，共 $0.0328
    benchmark = service(tmp_path)
    run = benchmark.start({"pack_id": "t1", "provider_id": "gpt-6-luna-192k", "repeats": 1, "budget_usd": 0.05}, background=False)
    closed = IterationLedger.from_environment().close(run["campaign_id"])
    assert run["status"] == "completed"
    assert [attempt["status"] for attempt in run["attempts"]] == ["completed"]
    assert run["config"]["max_tokens"] == 16384 and run["config"]["timeout_seconds"] == 1800
    samples = [sample for path in run["logs"] for sample in read_eval_log(path).samples]
    assert [sample.output.stop_reason for sample in samples] == ["stop"]
    spent = run["summary"]["budget"]["spent_usd"]
    assert closed["used_usd"] == pytest.approx(spent)
    assert closed["returned_usd"] == pytest.approx(0.05 - spent)
