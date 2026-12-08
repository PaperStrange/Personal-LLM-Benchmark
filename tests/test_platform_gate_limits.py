import base64
import hashlib
import json
from pathlib import Path

import pytest
from inspect_ai.log import read_eval_log

from llm_workflow_eval.platform.contracts import RunConfig
from llm_workflow_eval.platform.engine import attempt_status
from llm_workflow_eval.platform.packs import fixture_sources, get_pack, register_pack, resolve_citations, t1_gate
from llm_workflow_eval.platform.preparation import preflight

ROOT = Path(__file__).resolve().parents[1]
LIVE_BUNDLE = ROOT / "results" / "live-probes-2026-12-02" / "t1-gpt-6-luna-run.bundle.json"
PREFIXED_BUNDLE = ROOT / "results" / "live-probes-2026-12-03" / "t1-gpt-6-luna-prefixed-citations.bundle.json"
COMPLETE_BUNDLE = ROOT / "results" / "live-probes-2026-12-03" / "t1-gpt-6-luna-16k-run.bundle.json"
DRYRUN_REVIEW = ROOT / "results" / "dryrun" / "T1-candidate-simulated.md"
GOOD = "## Architecture map\nModules use config.py:5.\n## Tech-debt inventory\nconfig.py:5 hardcodes a secret.\n## Risk register\nSecret leaks.\n## 30/60/90-day modernization plan\nRotate the secret."


def recorded_sample(tmp_path: Path, bundle_path: Path = LIVE_BUNDLE):
    # 从已提交的真实 live bundle 中取出 .eval 日志，校验摘要后读取唯一的 sample
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    artifact = bundle["artifacts"][0]
    raw = base64.b64decode(artifact["data"], validate=True)
    assert hashlib.sha256(raw).hexdigest() == artifact["sha256"]
    path = tmp_path / (bundle_path.stem + ".eval")
    path.write_bytes(raw)
    samples = read_eval_log(str(path)).samples
    assert len(samples) == 1
    return samples[0]


def test_recorded_truncated_output_is_a_candidate_failure(tmp_path):
    sample = recorded_sample(tmp_path)
    assert sample.output.stop_reason == "max_tokens"
    assert attempt_status(sample, stopped=False) == ("candidate_failure", "Output truncated at max_tokens")


def test_recorded_complete_output_is_completed_and_passes_the_gate(tmp_path):
    sample = recorded_sample(tmp_path, COMPLETE_BUNDLE)
    assert sample.output.stop_reason == "stop"
    assert attempt_status(sample, stopped=False) == ("completed", None)
    assert t1_gate(sample.output.completion)["passed"]


def test_recorded_review_citing_the_prompt_root_passes_the_gate():
    # 真实 live 回答按 T1 prompt 给出的目录写成 fixture/legacy-billing/billing.py:N
    bundle = json.loads(PREFIXED_BUNDLE.read_text(encoding="utf-8"))
    review = bundle["records"]["attempts"][0]["output"]
    assert "fixture/legacy-billing/billing.py:" in review
    result = t1_gate(review)
    assert result["checks"]["citations_valid"], result["invalid_citations"][:5]
    assert result["citation_coverage"]["hits"] > 0
    invented = review.replace("fixture/legacy-billing/", "service/legacy/")
    assert not t1_gate(invented)["checks"]["citations_valid"]


def test_host_and_port_text_is_not_a_citation():
    review = DRYRUN_REVIEW.read_text(encoding="utf-8")
    assert "smtp.internal.example.com:587" in review
    resolved, invalid = resolve_citations(review, fixture_sources())
    assert not [message for message in invalid if "example.com" in message]
    assert t1_gate(review)["checks"]["citations_valid"]


def test_unique_path_suffix_resolves_and_ambiguous_suffix_is_invalid():
    sources = {"packages/a/src/index.ts": "x\n" * 40, "packages/b/src/index.ts": "y\n" * 40, "packages/a/src/ledger.ts": "z\n" * 40}
    resolved, invalid = resolve_citations("ledger.ts:12 and src/ledger.ts:3 and a/src/index.ts:7", sources)
    assert resolved == {("packages/a/src/ledger.ts", 12, 12), ("packages/a/src/ledger.ts", 3, 3), ("packages/a/src/index.ts", 7, 7)}
    assert invalid == []
    resolved, invalid = resolve_citations("index.ts:7", sources)
    assert resolved == set()
    assert invalid == ["index.ts:7: ambiguous path matches 2 manifest files"]
    resolved, invalid = resolve_citations("ledger.ts:41", sources)
    assert invalid == ["ledger.ts:41-41: invalid line bounds"]


def test_suffix_citations_count_towards_anchor_coverage():
    manifest = {"sections": {"findings": "findings"}, "anchors": ["packages/a/src/ledger.ts:12"]}
    sources = {"packages/a/src/ledger.ts": "z\n" * 40}
    result = t1_gate("## Findings\nledger.ts:12 drops a write.", sources=sources, manifest=manifest)
    assert result["passed"]
    assert result["citation_coverage"]["hits"] == 1


@pytest.mark.parametrize("required, passed", [(True, False), (False, True)])
def test_require_citations_controls_reviews_without_findings(required, passed):
    manifest = {"sections": {"verdict": "verdict"}, "anchors": [], "require_citations": required}
    result = t1_gate("## Verdict\napprove: no findings in the supplied code.", sources={"a.ts": "x\n"}, manifest=manifest)
    assert result["passed"] is passed
    invalid = t1_gate("## Verdict\nrequest-changes: b.ts:3 breaks.", sources={"a.ts": "x\n"}, manifest=manifest)
    assert not invalid["checks"]["citations_valid"]


def test_t1_declares_generation_minimums():
    pack = get_pack("t1")
    assert pack.revision == "4"
    assert not t1_gate(GOOD + "\n" + "x" * 73_729)["checks"]["evidence_size"]


# 每个必需 section 至少 200 字节内容（T1 manifest 的 min_section_bytes，prompt 写明）
BODY = ("The billing module computes totals and tax in one place, and the shared secret in config.py:5 ships with every "
        "deployment, so anyone with a copy of the repository can sign sessions. Rotating it needs a vault and a restart "
        "of every worker. ")


def t1_review(*headings: str, body: str = BODY) -> str:
    return "\n\n".join(f"{heading}\n\n{body}" for heading in headings)


STANDARD = ("## Architecture map", "## Tech-debt inventory", "## Risk register", "## 30/60/90-day modernization plan")


@pytest.mark.parametrize("headings", [
    STANDARD,
    ("## Architecture", "## Debts", "## Risks", "## Modernisation plan"),
    ("Architecture map\n================", "Debt inventory\n--------------", "Risk register\n-------------", "30—60—90 plan\n-------------"),
])
def test_t1_headings_accept_plural_british_and_setext_forms(headings):
    result = t1_gate(t1_review(*headings))
    assert result["passed"], result
    assert result["short_sections"] == []


def test_a_short_matching_subheading_does_not_fail_a_full_section():
    review = t1_review(*STANDARD).replace("## Risk register\n\n", "## Risk register\n\n### Security risks\n\nSee below.\n\n")
    assert t1_gate(review)["passed"]


def test_one_heading_cannot_stand_for_several_sections():
    result = t1_gate(t1_review("## Architecture, debt, risk and modernization review"))
    assert sorted(result["missing_sections"]) == ["30/60/90-day modernization plan", "debt inventory", "risk register"]
    assert not result["passed"]


def test_bold_lines_are_not_headings():
    result = t1_gate(t1_review("## Architecture map", "## Tech-debt inventory", "**Risk register**", "## 30/60/90-day modernization plan"))
    assert result["missing_sections"] == ["risk register"] and not result["passed"]


def test_short_sections_fail_the_t1_gate():
    stub = t1_gate(GOOD)
    assert not stub["passed"] and not stub["checks"]["section_content"]
    assert stub["short_sections"] == ["architecture map", "debt inventory", "risk register", "30/60/90-day modernization plan"]
    review = t1_review(*STANDARD).replace(f"## Risk register\n\n{BODY}", "## Risk register\n\nTo be completed.")
    assert t1_gate(review)["short_sections"] == ["risk register"]


def test_fixture_prefixed_citation_resolves():
    result = t1_gate(t1_review(*STANDARD, body=BODY + "Money is summed in floats at fixture/billing.py:19. "))
    assert result["passed"] and result["invalid_citations"] == []
    assert result["citation_coverage"]["hits"] == 2


def test_answer_key_anchors_match_the_manifest_and_the_fixture():
    from llm_workflow_eval.platform.packs import t1_manifest
    from tests.test_anchors import assert_anchor_content, parse_inventory
    assets = ROOT / "src/llm_workflow_eval/platform/assets/t1"
    entries = parse_inventory(str(assets / "judge-answer-key.md"))
    assert [anchor for anchor, _, _ in entries] == t1_manifest()["anchors"]
    for anchor, expect, context in entries:
        assert_anchor_content(anchor, expect, context, fixture_dir=str(assets / "fixture"))


@pytest.mark.parametrize("field, value", [("max_tokens", 8192), ("timeout_seconds", 120)])
def test_preflight_refuses_t1_runs_below_minimums(tmp_path, field, value):
    data = {"pack_id": "t1", "provider_id": "any", "max_tokens": 16384, "timeout_seconds": 1800, field: value}
    result = preflight(RunConfig(**data), tmp_path)
    assert not result["ok"]
    assert "requires at least" in result["errors"][0]


def test_preflight_accepts_t1_at_minimums(tmp_path):
    result = preflight(RunConfig(pack_id="t1", provider_id="any", max_tokens=16384, timeout_seconds=1800), tmp_path)
    assert result["ok"], result["errors"]


def write_pack(directory: Path, **extra) -> Path:
    directory.mkdir()
    (directory / "a.ts").write_text("const a = 1;\n", encoding="utf-8")
    (directory / "prompt.md").write_text("## Candidate prompt\nReview a.ts.\n", encoding="utf-8")
    (directory / "rubric.json").write_text(json.dumps({"id": "r", "revision": "1", "items": [{"id": "q", "kind": "noul", "instructions": "Grounded?"}]}), encoding="utf-8")
    manifest = {"schema_version": 1, "id": directory.name, "name": "n", "revision": "1", "files": ["a.ts"],
                "prompt_file": "prompt.md", "rubric_file": "rubric.json", **extra}
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return directory / "manifest.json"


def test_registration_accepts_limits_and_optional_citations(tmp_path):
    path = write_pack(tmp_path / "limits-pack", require_citations=False, min_max_tokens=4096, min_timeout_seconds=600)
    register_pack(path, tmp_path / "data")
    stored = json.loads((tmp_path / "data" / "packs" / "limits-pack" / "manifest.json").read_text(encoding="utf-8"))
    assert (stored["require_citations"], stored["min_max_tokens"], stored["min_timeout_seconds"]) == (False, 4096, 600)


@pytest.mark.parametrize("extra", [{"require_citations": "no"}, {"min_max_tokens": 0}, {"min_timeout_seconds": True},
                                   {"citation_prefixes": ["../outside/"]}, {"citation_prefixes": ["/abs/"]}, {"citation_prefixes": ["no-slash"]}])
def test_registration_rejects_invalid_limits(tmp_path, extra):
    with pytest.raises(ValueError):
        register_pack(write_pack(tmp_path / "bad-pack", **extra), tmp_path / "data")
