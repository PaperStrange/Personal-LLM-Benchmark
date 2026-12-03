import argparse
import json
import time
from pathlib import Path

from llm_workflow_eval.platform.budget import BudgetLedger
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.judges import JUDGE_ADAPTER_REVISION, grade_output
from llm_workflow_eval.platform.packs import fixture_sources, get_pack, load_rubric, t1_gate
from llm_workflow_eval.platform.storage import Store

# 通过平台的 grade_output（judge adapter revision 2）给 T1 judge controls 评分；输出与 evaluate_checks.py 兼容的 JSONL
parser = argparse.ArgumentParser()
parser.add_argument("--profile", required=True, help="ProviderProfile JSON file")
parser.add_argument("--controls", required=True)
parser.add_argument("--data-dir", required=True)
parser.add_argument("--repeats", type=int, default=1)
parser.add_argument("--budget", type=float, default=0.10)
parser.add_argument("--out", required=True)
args = parser.parse_args()

profile = ProviderProfile.model_validate_json(Path(args.profile).read_text(encoding="utf-8"))
pack = get_pack("t1")
rubric = load_rubric("t1")
store = Store(args.data_dir)
ledger = BudgetLedger(store)
config = RunConfig(pack_id="t1", provider_id="authored-control", judge_profile_id=profile.id, repeats=args.repeats,
                   budget_usd=args.budget, rubric_id=pack.rubric_id, rubric_revision=pack.rubric_revision,
                   fixture_digest=pack.fixture_digest, task_revision=pack.revision, evidence_class="experimental",
                   metadata={"judge_adapter_revision": JUDGE_ADAPTER_REVISION})
run = store.create_run(config)
paths = sorted(Path(args.controls).glob("*.md"))
with Path(args.out).open("a", encoding="utf-8") as out:
    for repeat in range(args.repeats):
        for path in paths:
            text = path.read_text(encoding="utf-8")
            attempt = store.create_attempt(run["id"], path.stem, repeat)
            attempt = store.complete_attempt(attempt.id, "completed", output=text)
            started = time.monotonic()
            result = grade_output(profile, rubric, {"candidate": text, "sources": fixture_sources()}, ledger=ledger,
                                  campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id,
                                  timeout=profile.metadata["request_timeout_seconds"], gate_result=t1_gate(text),
                                  evidence_class="experimental")
            elapsed = time.monotonic() - started
            store.add_grading(attempt.id, result)
            record = {"control": path.stem, "repeat": repeat, "seconds": round(elapsed, 1), "status": result.status,
                      "scores": result.scores, "error": result.error, "usage": result.usage,
                      "api_cost_usd": result.metadata.get("api_cost_usd"), "metadata": result.metadata,
                      "raw_response": result.raw_response}
            out.write(json.dumps(record) + "\n")
            out.flush()
            print(json.dumps({key: record[key] for key in ("control", "repeat", "seconds", "status", "scores", "api_cost_usd")}), flush=True)
print(json.dumps({"ledger": ledger.campaign_summary(run["campaign_id"])}))
