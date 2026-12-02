import argparse
import json
import time
from pathlib import Path

from llm_workflow_eval.platform.budget import BudgetLedger
from llm_workflow_eval.platform.contracts import ProviderProfile, RunConfig
from llm_workflow_eval.platform.judges import grade_output
from llm_workflow_eval.platform.packs import fixture_sources, get_pack, load_rubric
from llm_workflow_eval.platform.storage import Store

# 用平台未修改的 Decisions judge adapter、真实 Store/BudgetLedger 和真实 OpenAI API 给六个 judge control 打分
parser = argparse.ArgumentParser()
parser.add_argument("--controls", required=True)
parser.add_argument("--data-dir", required=True)
parser.add_argument("--repeats", type=int, default=3)
parser.add_argument("--budget", type=float, default=0.10)
parser.add_argument("--out", required=True)
args = parser.parse_args()

# Decisions 只支持 gpt-6-luna；输出 token 不计费；cache 读写按 gpt-6-luna Standard 价格
profile = ProviderProfile(
    id="gpt-6-luna-decisions", model="openai/gpt-6-luna", kind="api", api_key_env="OPENAI_API_KEY",
    input_price_per_million=0.10, output_price_per_million=0.0, max_input_tokens=32768,
    metadata={"adapter": "decisions", "bounded_request": True, "max_request_cost_usd": 0.005,
              "cached_input_price_per_million": 0.01, "cache_write_price_per_million": 0.125})
pack = get_pack("t1")
rubric = load_rubric("t1")
store = Store(args.data_dir)
ledger = BudgetLedger(store)
config = RunConfig(pack_id="t1", provider_id="authored-control", judge_profile_id=profile.id, repeats=args.repeats,
                   budget_usd=args.budget, rubric_id=pack.rubric_id, rubric_revision=pack.rubric_revision,
                   fixture_digest=pack.fixture_digest, task_revision=pack.revision, evidence_class="experimental")
run = store.create_run(config)
sources = fixture_sources()
paths = sorted(Path(args.controls).glob("*.md"))
with Path(args.out).open("a", encoding="utf-8") as out:
    for repeat in range(args.repeats):
        for path in paths:
            text = path.read_text(encoding="utf-8")
            attempt = store.create_attempt(run["id"], path.stem, repeat)
            attempt = store.complete_attempt(attempt.id, "completed", output=text)
            started = time.monotonic()
            result = grade_output(profile, rubric, {"candidate": text, "sources": sources}, ledger=ledger,
                                  campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id,
                                  evidence_class="experimental", timeout=300)
            elapsed = time.monotonic() - started
            store.add_grading(attempt.id, result)
            record = {"control": path.stem, "repeat": repeat, "seconds": round(elapsed, 1), "status": result.status,
                      "scores": result.scores, "error": result.error, "usage": result.usage,
                      "api_cost_usd": result.metadata.get("api_cost_usd"), "raw_response": result.raw_response}
            out.write(json.dumps(record) + "\n")
            out.flush()
            print(json.dumps({key: record[key] for key in ("control", "repeat", "seconds", "status", "scores", "api_cost_usd")}), flush=True)
print(json.dumps({"ledger": ledger.campaign_summary(run["campaign_id"])}))
