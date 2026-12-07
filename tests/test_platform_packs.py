import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from llm_workflow_eval.platform.contracts import RunConfig
from llm_workflow_eval.platform.packs import (
    build_task, fixture_sources, gate_for_pack, get_pack, list_packs,
    load_rubric, pack_sources, parse_citations, register_pack, smoke_ids, t1_gate, t1_manifest,
)
from llm_workflow_eval.platform.preparation import preflight, verify_prepared

GOOD = "## Architecture map\nModules use config.py:5.\n## Tech-debt inventory\nconfig.py:5 hardcodes a secret.\n## Risk register\nSecret leaks.\n## 30/60/90-day modernization plan\nRotate the secret."


def test_exact_citation_boundaries_and_general_files():
    assert ("config.py", 50, 50) in parse_citations("config.py:50")
    assert ("config.py", 5, 5) not in parse_citations("config.py:50")
    sources = {"another/module.py": "a\nb\n", "requirements.txt": "one\ntwo\n"}
    manifest = {"sections": {"architecture": "architecture"}, "anchors": ["another/module.py:1"]}
    result = t1_gate("## Architecture\nanother/module.py:2 requirements.txt:2", sources=sources, manifest=manifest)
    assert result["passed"]
    assert result["citation_coverage"]["hits"] == 0
    assert not t1_gate("## Architecture\nunknown.py:2", sources=sources, manifest=manifest)["passed"]


@pytest.mark.parametrize("replacement", ["config.py:0", "config.py:99999", "config.py:5-1", "invented.py:5"])
def test_invalid_citations_block(replacement):
    assert not t1_gate(GOOD.replace("config.py:5", replacement))["checks"]["citations_valid"]


def test_sections_must_be_headings_and_oversized_not_truncated():
    # T1 的每个必需 section 至少 200 字节（min_section_bytes）；GOOD 的 section 很短，故用不设下限的 manifest 检查标题规则
    manifest = {key: value for key, value in t1_manifest().items() if key != "min_section_bytes"}
    assert t1_gate(GOOD, manifest=manifest)["passed"]
    assert not t1_gate(GOOD.replace("## ", ""), manifest=manifest)["passed"]
    manifest = {"sections": {"architecture": "architect"}, "max_evidence_bytes": 10}
    assert not t1_gate(GOOD, manifest=manifest)["checks"]["evidence_size"]


def test_t1_candidate_only_receives_manifest_sources(tmp_path):
    task = build_task(RunConfig(pack_id="t1", provider_id="candidate"), data_dir=tmp_path)
    prompt = task.dataset[0].input
    assert "HIDDEN ANSWER KEY" not in prompt
    assert "SOURCE DEBT-INVENTORY.md" not in prompt
    assert all(f"SOURCE {name}" in prompt for name in fixture_sources())
    assert task.dataset[0].id == "legacy-billing-review"


def test_frozen_smoke_sizes_and_revisions():
    assert len(smoke_ids("mmlu_pro")) == 28
    assert len(smoke_ids("gsm8k")) == 20
    assert len(set(smoke_ids("mmlu_pro"))) == 28
    assert len(get_pack("gsm8k").revision) == 40
    assert get_pack("gsm8k").metadata["parameters"]["fewshot"] == 10


def test_missing_offline_assets_fail_before_calls(tmp_path):
    config = RunConfig(pack_id="gsm8k", provider_id="candidate", mode="offline")
    result = preflight(config, tmp_path)
    assert not result["ok"]
    assert "not prepared" in result["errors"][0]


def make_custom(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "different.py").write_text("x = 1\n")
    (source / "prompt.md").write_text("Review this code with headings and exact citations.")
    (source / "rubric.json").write_text(json.dumps({"id": "custom-rubric", "revision": "7", "items": [{"id": "valid", "kind": "predicate", "instructions": "Is this grounded?"}]}))
    manifest = {"schema_version": 1, "id": "custom-pack", "name": "My review", "revision": "3", "files": ["different.py"], "prompt_file": "prompt.md", "rubric_file": "rubric.json", "sections": {"review": "review"}, "anchors": ["different.py:1"]}
    (source / "manifest.json").write_text(json.dumps(manifest))
    return source / "manifest.json"


def test_custom_manifest_registered_snapshotted_and_loaded(tmp_path):
    manifest = make_custom(tmp_path)
    data = tmp_path / "data"
    pack = register_pack(manifest, data)
    assert pack.id == "custom-pack"
    assert pack.rubric_revision == "7"
    assert "custom-pack" in [item.id for item in list_packs(data)]
    assert gate_for_pack("## Review\ndifferent.py:1", pack.id, data)["passed"]
    assert load_rubric(pack.id, data_dir=data)["id"] == "custom-rubric"
    task = build_task(RunConfig(pack_id=pack.id, provider_id="candidate"), data_dir=data)
    assert "different.py" in task.dataset[0].input
    assert "billing.py" not in task.dataset[0].input
    (manifest.parent / "different.py").write_text("changed original")
    assert pack_sources(pack.id, data)["different.py"] == "x = 1\n"
    with pytest.raises(ValueError, match="immutable"):
        register_pack(manifest, data)
    (data / "packs/custom-pack/fixture/different.py").write_text("tampered")
    with pytest.raises(ValueError, match="changed"):
        get_pack(pack.id, data_dir=data)


def test_custom_manifest_rejects_traversal_and_python(tmp_path):
    path = make_custom(tmp_path)
    manifest = json.loads(path.read_text())
    manifest["scorer_id"] = "os.system"
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="registered"):
        register_pack(path, tmp_path / "data")
    manifest["scorer_id"] = "t1_gates"
    manifest["files"] = ["../outside.py"]
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="regular file"):
        register_pack(path, tmp_path / "data")


OFFLINE_RESTORE = """
import json
import sys
from pathlib import Path

import datasets

from llm_workflow_eval.platform.preparation import academic_cache

# 离线恢复：只能读取准备阶段保存的固定快照；其他请求被拒绝
data_dir, request = Path(sys.argv[1]), json.loads(sys.argv[2])
outcome = {}
with academic_cache(data_dir, offline=True):
    outcome["rows"] = len(datasets.load_dataset(**request))
    for name, changed in (("other_split", {"split": "train"}), ("unpinned", {"revision": "main"})):
        try:
            datasets.load_dataset(**{**request, **changed})
        except ValueError as exc:
            outcome[name] = str(exc)
print(json.dumps(outcome))
"""


@pytest.mark.skipif(os.environ.get("LLM_BENCH_NETWORK_TESTS") != "1",
                    reason="network: set LLM_BENCH_NETWORK_TESTS=1 to download the pinned GSM8K test split from Hugging Face")
def test_offline_factory_loader_requires_exact_prepared_request(tmp_path):
    import datasets
    from llm_workflow_eval.platform.preparation import academic_cache
    from llm_workflow_eval.platform.packs import ACADEMIC_REVISIONS
    request = {"path": "openai/gsm8k", "data_dir": "main", "split": "test", "revision": ACADEMIC_REVISIONS["gsm8k"], "trust_remote_code": False}
    with academic_cache(tmp_path, offline=False):
        prepared = datasets.load_dataset(**request)
    # 恢复在独立进程中进行，代理指向关闭的端口：任何网络请求都会失败
    script = tmp_path / "offline_restore.py"
    script.write_text(OFFLINE_RESTORE)
    blocked = {**os.environ, "HTTPS_PROXY": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9", "NO_PROXY": ""}
    completed = subprocess.run([sys.executable, str(script), str(tmp_path), json.dumps(request)], env=blocked,
                               capture_output=True, text=True, timeout=300, check=True)
    outcome = json.loads(completed.stdout.strip().splitlines()[-1])
    assert outcome["rows"] == len(prepared) == 1319
    assert "missing" in outcome["other_split"]
    assert "pinned" in outcome["unpinned"]
