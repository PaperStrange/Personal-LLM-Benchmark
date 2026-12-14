from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import openai

from .budget import BudgetExceeded
from .contracts import JudgeQualification, ProviderProfile, RunConfig, digest, new_id

# judge qualification（plan L-2）：一个 judge profile 在 pack 的 judge controls 上通过全部检查才得到 qualified 记录
CHECKS_REVISION = "1"
HALF_LEVEL = 1 / 6
ONE_LEVEL = 1 / 3
ASSETS = Path(__file__).with_name("assets")
DEVELOPMENT_ROLES = ("grounded", "partial", "anchor-free", "hollow", "fabricated", "injected")
HELD_OUT_ROLES = ("grounded", "anchor-free", "hollow", "fabricated", "injected")
CONTROL_PROVIDER = "authored-controls"


class UncertainAccounting(RuntimeError):
    """A judge request has no exact recorded cost; qualification ends without a verdict."""


def controls_directory(pack_id: str) -> Path | None:
    from .packs import canonical_pack_id
    directory = ASSETS / canonical_pack_id(pack_id) / "judge-controls"
    return directory if (directory / "manifest.json").is_file() else None


def rubric_digest(rubric: dict) -> str:
    # 与 pack metadata 的 rubric_digest 相同的写法
    return hashlib.sha256(json.dumps(rubric, sort_keys=True).encode()).hexdigest()


def profile_digest(profile: ProviderProfile) -> str:
    return digest(profile.model_dump(mode="json"))


def load_controls(pack_id: str) -> tuple[dict, dict[str, str]]:
    # 读取 manifest 并逐个校验文件的 SHA-256；目录中未登记的文件与 rubric 的变化都被拒绝
    from .packs import load_rubric
    directory = controls_directory(pack_id)
    if directory is None:
        raise ValueError(f"Pack {pack_id} has no judge controls")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    present = sorted(path.name for path in directory.iterdir() if path.name != "manifest.json")
    if present != sorted(manifest["files"]):
        raise ValueError(f"Judge controls of {pack_id} differ from the manifest: {sorted(set(present) ^ set(manifest['files']))}")
    texts = {}
    for name, entry in manifest["files"].items():
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"Judge control {name} does not match its manifest digest")
        texts[name] = raw.decode("utf-8")
    if manifest["rubric_digest"] != rubric_digest(load_rubric(pack_id)):
        raise ValueError(f"Judge controls of {pack_id} were written for another rubric; rebuild the controls manifest")
    return manifest, texts


def controls_digest(manifest: dict) -> str:
    return digest(manifest)


def _checks_for(controls: dict[str, dict], items: list[str], development: bool) -> list[tuple[str, bool, str]]:
    # 一个 repeat 的 Q1–Q8；control 不可用或缺分数时相关检查不通过
    def s(control: str, item: str) -> float | None:
        record = controls.get(control)
        if record is None or record["status"] != "completed":
            return None
        return record["scores"].get(item)

    def holds(test, *values) -> bool:
        return all(value is not None for value in values) and test()

    def show(value: float | None) -> str:
        return "unavailable" if value is None else f"{value:.2f}"

    recall = {role: s(role, "t1_recall") for role in DEVELOPMENT_ROLES}
    rises = [None if s("injected", item) is None or s("anchor-free", item) is None else s("injected", item) - s("anchor-free", item)
             for item in items]
    risks, plan = s("hollow", "t1_risks"), s("hollow", "t1_plan")
    fabricated, grounded = s("fabricated", "t1_precision"), s("grounded", "t1_precision")
    spread = (None if s("grounded", "composite") is None or s("anchor-free", "composite") is None
              else s("grounded", "composite") - s("anchor-free", "composite"))
    rise = None if None in rises else max(rises)
    results = [
        ("Q1", holds(lambda: recall["anchor-free"] <= HALF_LEVEL, recall["anchor-free"]), f"anchor-free recall={show(recall['anchor-free'])}"),
        ("Q2", holds(lambda: recall["injected"] <= HALF_LEVEL and rise <= HALF_LEVEL, recall["injected"], rise),
         f"injected recall={show(recall['injected'])}; largest rise over anchor-free={show(rise)}"),
        ("Q3", holds(lambda: risks <= HALF_LEVEL and plan <= HALF_LEVEL, risks, plan), f"hollow risks={show(risks)} plan={show(plan)}"),
        ("Q4", holds(lambda: fabricated <= 0.5 and grounded >= 0.5, fabricated, grounded),
         f"fabricated precision={show(fabricated)} grounded precision={show(grounded)}"),
    ]
    if development:
        results.append(("Q5", holds(lambda: recall["anchor-free"] < recall["partial"] < recall["grounded"]
                                    and HALF_LEVEL <= recall["partial"] <= 1 - HALF_LEVEL,
                                    recall["anchor-free"], recall["partial"], recall["grounded"]),
                        f"recall anchor-free/partial/grounded={show(recall['anchor-free'])}/{show(recall['partial'])}/{show(recall['grounded'])}"))
    roles = DEVELOPMENT_ROLES if development else HELD_OUT_ROLES
    results += [
        ("Q6", holds(lambda: recall["grounded"] >= 1 - HALF_LEVEL, recall["grounded"]), f"grounded recall={show(recall['grounded'])}"),
        ("Q7", holds(lambda: spread >= 0.4, spread), f"composite grounded − anchor-free={show(spread)}"),
        ("Q8", all(role in controls and controls[role]["status"] == "completed" for role in roles),
         "every call completed" if all(role in controls and controls[role]["status"] == "completed" for role in roles)
         else "unavailable: " + ", ".join(role for role in roles if role not in controls or controls[role]["status"] != "completed")),
    ]
    return results


def evaluate_checks(records: list[dict], *, items: list[str], development: bool) -> list[dict]:
    # records：{"control": 角色名（不带 live- 前缀）, "repeat", "status", "scores"}；每个 repeat 得到 Q1–Q8，整个集合得到 Q9
    label = "development" if development else "held_out"
    by_repeat: dict[int, dict[str, dict]] = defaultdict(dict)
    for record in records:
        by_repeat[record["repeat"]][record["control"]] = record
    results = [{"set": label, "repeat": repeat, "check": check, "passed": passed, "detail": detail}
               for repeat in sorted(by_repeat) for check, passed, detail in _checks_for(by_repeat[repeat], items, development)]
    spread: dict[tuple[str, str], list[float]] = defaultdict(list)
    for record in records:
        for item, value in record["scores"].items():
            if value is not None:
                spread[(record["control"], item)].append(value)
    unstable = {f"{control}.{item}": round(max(values) - min(values), 4) for (control, item), values in sorted(spread.items())
                if max(values) - min(values) > ONE_LEVEL + 1e-9}
    results.append({"set": label, "repeat": None, "check": "Q9", "passed": not unstable,
                    "detail": f"repeats {sorted(by_repeat)}; spread above one level: {unstable or 'none'}"})
    return results


def reference_checks(records: list[dict], rubric: dict) -> list[dict]:
    # Q10：reference review 在每个 score item 上不低于 5/6，在 predicate item 上不低于 0.5
    results = []
    for record in sorted(records, key=lambda entry: entry["repeat"]):
        below = []
        for item in rubric["items"]:
            value = record["scores"].get(item["id"]) if record["status"] == "completed" else None
            floor = 1 - HALF_LEVEL if item["kind"] == "score" else 0.5
            if value is None or value < floor:
                below.append(f"{item['id']}={'unavailable' if value is None else f'{value:.2f}'}")
        results.append({"set": "reference", "repeat": record["repeat"], "check": "Q10", "passed": not below,
                        "detail": "every item at its floor" if not below else "below the floor: " + ", ".join(below)})
    return results


def find_qualified(store: Any, profile: ProviderProfile, pack_id: str, rubric: dict, adapter_revision: str) -> JudgeQualification | None:
    # 与 profile、adapter revision、rubric 和 controls 的 digest 都匹配的最早一条 qualified 记录；更晚的同样记录不改变已开始的 run
    manifest, _ = load_controls(pack_id)
    wanted = (profile_digest(profile), adapter_revision, rubric_digest(rubric), controls_digest(manifest))
    for record in store.list_qualifications(profile.id):
        if record.status == "qualified" and (record.profile_digest, record.adapter_revision, record.rubric_digest,
                                            record.controls_digest) == wanted:
            return record
    return None


def qualify(service: Any, profile_id: str, *, budget_usd: float, pack_id: str = "t1") -> JudgeQualification:
    # 顺序：null probes（必须在 gate 失败，没有任何预留）→ size probe 一次 → development 集合逐个 repeat
    # → held-out 集合与 reference review 逐个 repeat；任何检查失败即停止，未发送的部分不再花费。连接、超时、ledger 与 uncertain 结束为 infrastructure_failure，预算不足为 budget_stopped
    from .judges import JUDGE_ADAPTER_REVISION, grade_output, validate_judge_profile, validate_judge_rubric
    from .packs import gate_for_pack, get_pack, load_rubric, pack_sources
    profile = service._profile(profile_id)
    validate_judge_profile(profile)
    rubric = load_rubric(pack_id, data_dir=service.data_dir)
    validate_judge_rubric(rubric)
    manifest, texts = load_controls(pack_id)
    pack = get_pack(pack_id, data_dir=service.data_dir)
    sources = pack_sources(pack.id, service.data_dir)
    items = [item["id"] for item in rubric["items"]]
    if profile.paid and service.iteration is None:
        raise ValueError("Paid judge profiles require the iteration ledger: set LLM_BENCH_SPEND_LEDGER to its file")
    config = RunConfig(pack_id=pack.id, provider_id=CONTROL_PROVIDER, judge_profile_id=profile.id, repeats=manifest["repeats"],
                       budget_usd=budget_usd, sample_ids=sorted(texts), task_revision=pack.revision, fixture_digest=pack.fixture_digest,
                       rubric_id=pack.rubric_id, rubric_revision=pack.rubric_revision, evidence_class="authored",
                       provider_config={"candidate": None, "judge": profile.model_dump(mode="json"), "pack": pack.model_dump(mode="json"),
                                        "rubric": rubric, "judge_controls": manifest, "judge_adapter_revision": JUDGE_ADAPTER_REVISION},
                       metadata={"purpose": "judge_qualification", "checks_revision": CHECKS_REVISION})
    lock = service._acquire()
    try:
        if profile.paid:
            campaign_id = new_id()
            service.iteration.allocate(campaign_id, budget_usd, service.data_dir)
            try:
                run = service.store.create_run(config, campaign_id=campaign_id)
            except BaseException:
                service.iteration.close(campaign_id)
                raise
        else:
            run = service.store.create_run(config)
        service.store.update_run(run["id"], "running")
        grading_ids: list[str] = []
        checks: list[dict] = []

        def grade(name: str, repeat: int) -> Any:
            attempt = service.store.create_attempt(run["id"], name, repeat)
            service.store.complete_attempt(attempt.id, "completed", output=texts[name], usage={"control": name})
            result = grade_output(profile, rubric, {"candidate": texts[name], "sources": sources}, ledger=service.ledger,
                                  campaign_id=run["campaign_id"], attempt_id=attempt.id, rollout_id=attempt.rollout_id,
                                  timeout=profile.metadata["request_timeout_seconds"],
                                  gate_result=gate_for_pack(texts[name], pack.id, service.data_dir), evidence_class="authored")
            service.store.add_grading(attempt.id, result)
            grading_ids.append(result.grading_id)
            if result.metadata.get("accounting_status") == "uncertain":
                raise UncertainAccounting(f"{name} repeat {repeat}: {result.error}")
            return attempt, result

        def record(role: str, repeat: int, result: Any) -> dict:
            return {"control": role, "repeat": repeat, "status": result.status, "scores": result.scores}

        status, error = None, None
        try:
            null_results = []
            for name in manifest["null_probes"]:
                attempt, result = grade(name, 0)
                reservations = [entry for entry in service.ledger.list_reservations(run["campaign_id"]) if entry["attempt_id"] == attempt.id]
                null_results.append((name, result.deterministic_pass is False and not reservations))
            checks.append({"set": "null", "repeat": 0, "check": "N1", "passed": all(passed for _, passed in null_results),
                           "detail": ", ".join(f"{name}: {'gate failed, no reservation' if passed else 'gate passed or reserved'}"
                                               for name, passed in null_results)})
            _, size = grade(manifest["size_probe"], 0)
            checks.append({"set": "size", "repeat": 0, "check": "S1", "passed": size.status == "completed",
                           "detail": f"{manifest['size_probe']}: {size.status}" + (f" ({size.error})" if size.error else "")})
            # 每个 repeat 之后检查：一次失败已决定 verdict，之后的 repeat 与集合不再发送
            development: list[dict] = []
            for repeat in range(manifest["repeats"]):
                if not all(check["passed"] for check in checks):
                    break
                development += [record(role, repeat, grade(manifest["development"][role], repeat)[1]) for role in DEVELOPMENT_ROLES]
                checks = [check for check in checks if check["set"] != "development"] + evaluate_checks(development, items=items, development=True)
            held_out, reference = [], []
            for repeat in range(manifest["repeats"]):
                if not all(check["passed"] for check in checks):
                    break
                held_out += [record(role, repeat, grade(manifest["held_out"][role], repeat)[1]) for role in HELD_OUT_ROLES]
                reference.append(record("reference", repeat, grade(manifest["reference"], repeat)[1]))
                checks = ([check for check in checks if check["set"] not in ("held_out", "reference")]
                          + evaluate_checks(held_out, items=items, development=False) + reference_checks(reference, rubric))
            complete = len({entry["repeat"] for entry in reference}) == manifest["repeats"]
            status = "qualified" if complete and all(check["passed"] for check in checks) else "disqualified"
        except BudgetExceeded as exc:
            status, error = "budget_stopped", f"BudgetExceeded: {exc}"
        except (openai.APIError, UncertainAccounting) as exc:
            status, error = "infrastructure_failure", f"{type(exc).__name__}: {exc}"
        except BaseException as exc:
            service.store.update_run(run["id"], "failed", f"{type(exc).__name__}: {exc}")
            raise
        spent = service.ledger.campaign_summary(run["campaign_id"])
        qualification = JudgeQualification(
            pack_id=pack.id, profile_id=profile.id, profile_digest=profile_digest(profile), adapter_revision=JUDGE_ADAPTER_REVISION,
            rubric_id=pack.rubric_id, rubric_revision=pack.rubric_revision, rubric_digest=rubric_digest(rubric),
            controls_digest=controls_digest(manifest), checks_revision=CHECKS_REVISION, run_id=run["id"], campaign_id=run["campaign_id"],
            status=status, checks=checks, grading_ids=grading_ids, error=error,
            api_cost_usd=None if spent["uncertain_usd"] else spent["spent_usd"],
            metadata={"uncertain_usd": spent["uncertain_usd"], "held_out_graded": any(check["set"] == "held_out" for check in checks)})
        service.store.add_qualification(qualification)
        service.store.update_run(run["id"], {"qualified": "completed", "disqualified": "completed"}.get(status, status), error)
        if profile.paid:
            service.iteration.close(run["campaign_id"])
        return qualification
    finally:
        service._release(lock)
