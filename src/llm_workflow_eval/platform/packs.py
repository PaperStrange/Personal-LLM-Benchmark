"""Installed, allowlisted Inspect task packs and deterministic T1 evidence checks."""
from __future__ import annotations

import hashlib
import json
import re
from importlib.resources import files
from pathlib import Path, PurePosixPath
from typing import Any

from .contracts import TaskPack

ASSETS = files("llm_workflow_eval.platform").joinpath("assets")
ACADEMIC_REVISIONS = {
    "mmlu_pro": "527feea0afed1de15a8c115abf7be4c912123315",
    "gsm8k": "cc7b047b6e5bb11b4f1af84efc572db110a51b3c",
}
ACADEMIC_PARAMETERS = {
    "mmlu_pro": {"subjects": [], "fewshot": 0, "shuffle": False},
    "gsm8k": {"fewshot": 10, "fewshot_seed": 42, "shuffle_fewshot": True},
}
ALIASES = {"T1": "t1", "t1-legacy-review": "t1", "mmlu-pro": "mmlu_pro", "T2": "t2", "t2-discount-fix": "t2", "T3": "t3"}


def canonical_pack_id(pack_id: str) -> str:
    return ALIASES.get(pack_id, pack_id)


def t1_manifest() -> dict[str, Any]:
    return json.loads(ASSETS.joinpath("t1/manifest.json").read_text(encoding="utf-8"))


def fixture_sources() -> dict[str, str]:
    """Only manifest-listed sources are candidate-visible. Never include answer keys."""
    return {name: ASSETS.joinpath("t1/fixture", name).read_text(encoding="utf-8") for name in t1_manifest()["files"]}


def fixture_digest(sources: dict[str, str] | None = None) -> str:
    body = json.dumps(sources if sources is not None else fixture_sources(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def load_rubric(pack_id: str = "t1", *, data_dir: Path | str | None = None) -> dict[str, Any]:
    if canonical_pack_id(pack_id) != "t1":
        rubric = json.loads((_registered_path(pack_id, data_dir) / "rubric.json").read_text())
        if hashlib.sha256(json.dumps(rubric, sort_keys=True).encode()).hexdigest() != pack_manifest(pack_id, data_dir)["rubric_digest"]:
            raise ValueError("Registered rubric changed; register a new pack ID")
        rubric.setdefault("id", pack_id + "-rubric")
        rubric.setdefault("revision", pack_manifest(pack_id, data_dir)["revision"])
        return rubric
    rubric = json.loads(ASSETS.joinpath("t1/rubric.json").read_text(encoding="utf-8"))
    rubric.update(id="t1-review", revision=t1_manifest()["rubric_revision"], reference_evidence=ASSETS.joinpath("t1/judge-answer-key.md").read_text(encoding="utf-8"))
    return rubric


def get_pack(pack_id: str, *, data_dir: Path | str | None = None) -> TaskPack:
    pack_id = canonical_pack_id(pack_id)
    if pack_id == "t1":
        return TaskPack(id="t1", name="T1 global project review", revision=t1_manifest()["revision"], kind="t1", description="Deterministic citation/structure gates; optional independent judge.", prompt=ASSETS.joinpath("t1/prompt.md").read_text(encoding="utf-8"), fixture_files=t1_manifest()["files"], fixture_digest=fixture_digest(), sample_ids=["legacy-billing-review"], scorer_id="t1_gates", rubric_id="t1-review", rubric_revision=t1_manifest()["rubric_revision"], metadata={"default_repeats": 3, "metric": "deterministic_gate_pass", "citation_coverage_is_recall": False, "rubric_digest": hashlib.sha256(json.dumps(load_rubric("t1"), sort_keys=True).encode()).hexdigest()})
    if pack_id in ACADEMIC_REVISIONS:
        selected = smoke_ids(pack_id)
        return TaskPack(id=pack_id, name="MMLU-Pro" if pack_id == "mmlu_pro" else "GSM8K", revision=ACADEMIC_REVISIONS[pack_id], kind="academic", description="Frozen smoke subset using the pinned upstream factory and native scorer.", sample_ids=selected, scorer_id="choice" if pack_id == "mmlu_pro" else "match", metadata={"default_repeats": 1, "upstream": f"inspect_evals/{pack_id}", "inspect_evals_version": "0.30.0", "parameters": ACADEMIC_PARAMETERS[pack_id], "metric": "accuracy", "smoke_size": 28 if pack_id == "mmlu_pro" else 20})
    if pack_id == "t2":
        return TaskPack(id="t2", name="T2 v2 imported code verification", revision="2", kind="t2", description="Imported patches execute only in the restricted Docker verifier.", scorer_id="trusted_tests", metadata={"default_repeats": 1})
    if pack_id == "t3":
        return TaskPack(id="t3", name="T3 experimental archives", revision="1", kind="archive", description="Historical evidence only; no active execution or retrospective provenance claims.", metadata={"default_repeats": 1})
    root = _registered_path(pack_id, data_dir)
    if not (root / "manifest.json").is_file():
        raise ValueError(f"Unknown registered task pack: {pack_id}")
    manifest = pack_manifest(pack_id, data_dir)
    if hashlib.sha256((root / "prompt.md").read_bytes()).hexdigest() != manifest["prompt_digest"]:
        raise ValueError("Registered prompt changed; register a new pack ID")
    sources = pack_sources(pack_id, data_dir)
    rubric = load_rubric(pack_id, data_dir=data_dir)
    return TaskPack(id=pack_id, name=manifest.get("name", pack_id), revision=manifest["revision"], kind="t1", description=manifest.get("description", "Registered local workflow pack"), prompt=(root / "prompt.md").read_text(), fixture_files=manifest["files"], fixture_digest=fixture_digest(sources), sample_ids=[pack_id], scorer_id="t1_gates", rubric_id=rubric["id"], rubric_revision=str(rubric["revision"]), metadata={"default_repeats": 3, "registered": True, "rubric_digest": manifest["rubric_digest"], "manifest_digest": hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()})


def list_packs(data_dir: Path | str | None = None) -> list[TaskPack]:
    names = ["t1", "mmlu_pro", "gsm8k", "t2", "t3"]
    if data_dir is not None:
        names += [path.parent.name for path in sorted((Path(data_dir) / "packs").glob("*/manifest.json")) if not path.parent.name.startswith(".")]
    return [get_pack(name, data_dir=data_dir) for name in names]


def smoke_ids(pack_id: str) -> list[str]:
    source = ASSETS.joinpath("academic-smoke.json")
    if not source.is_file():
        return []
    return [str(value) for value in json.loads(source.read_text(encoding="utf-8"))[pack_id]["sample_ids"]]


# Paths, extensions and complete numeric boundaries prevent config.py:50 crediting :5.
CITATION_PATTERN = re.compile(r"(?<![\w./\\-])([\w.-]+(?:[/\\][\w.-]+)*\.[A-Za-z0-9]+):(-?[0-9]+)(?:-(-?[0-9]+))?(?![\w-]|\.\d)")


def parse_citations(text: str) -> set[tuple[str, int, int]]:
    return {(match[1], int(match[2]), int(match[3] or match[2])) for match in CITATION_PATTERN.finditer(text)}


def resolve_citations(text: str, sources: dict[str, str], prefixes: list[str] | tuple[str, ...] = ()) -> tuple[set[tuple[str, int, int]], list[str]]:
    # 返回（解析到 manifest 路径的引用集合，无效引用说明列表）
    # 只有扩展名属于 manifest 文件的 `name:line` 才算引用；`smtp.example.com:587` 之类是普通文本
    extensions = {PurePosixPath(name).suffix for name in sources if PurePosixPath(name).suffix}
    resolved: set[tuple[str, int, int]] = set()
    invalid: list[str] = []
    for name, start, end in sorted(parse_citations(text)):
        cited = name.replace("\\", "/")
        if PurePosixPath(cited).suffix not in extensions:
            continue
        # prompt 中给出的源码根目录（manifest 的 citation_prefixes）可以出现在 manifest 路径之前
        for prefix in prefixes:
            if cited.startswith(prefix) and cited[len(prefix):] in sources:
                cited = cited[len(prefix):]
                break
        # 完整路径优先；否则路径后缀必须唯一对应一个 manifest 文件，例如 index.ts 对应 packages/x/src/index.ts
        matches = [cited] if cited in sources else [path for path in sources if path.endswith("/" + cited)]
        if not matches:
            invalid.append(f"{name}:{start}: file is not in the manifest")
        elif len(matches) > 1:
            invalid.append(f"{name}:{start}: ambiguous path matches {len(matches)} manifest files")
        elif start < 1 or end < start or end > len(sources[matches[0]].splitlines()):
            invalid.append(f"{name}:{start}-{end}: invalid line bounds")
        else:
            resolved.add((matches[0], start, end))
    return resolved, invalid


def markdown_sections(text: str) -> list[dict[str, Any]]:
    # 文档中的 Markdown 标题（ATX 与 setext；代码块中的不算）：标题文字、层级，以及标题下到下一个同级或更高级标题之前的内容
    from markdown_it import MarkdownIt
    tokens = MarkdownIt("commonmark").parse(text)
    headings = [(int(token.tag[1:]), token.map, tokens[index + 1].content) for index, token in enumerate(tokens) if token.type == "heading_open"]
    lines = text.splitlines()
    sections = []
    for index, (level, (_, end), title) in enumerate(headings):
        stop = next((other[1][0] for other in headings[index + 1:] if other[0] <= level), len(lines))
        sections.append({"title": title, "level": level, "body": "\n".join(lines[end:stop]).strip()})
    return sections


def distinct_headings(candidates: dict[str, list[int]]) -> dict[str, int]:
    # 每个必需 section 分到一个不同的标题（最大匹配）：一个标题不能同时充当几个 section；返回能分到标题的 section
    names = list(candidates)
    best: dict[str, int] = {}

    def search(position: int, chosen: dict[str, int]) -> None:
        nonlocal best
        if len(chosen) + len(names) - position <= len(best):
            return
        if position == len(names):
            best = dict(chosen)
            return
        name = names[position]
        for heading in candidates[name]:
            if heading not in chosen.values():
                search(position + 1, {**chosen, name: heading})
        search(position + 1, chosen)

    search(0, {})
    return best


def t1_gate(text: str, *, sources: dict[str, str] | None = None, manifest: dict[str, Any] | None = None) -> dict[str, Any]:
    manifest = manifest or t1_manifest()
    sources = fixture_sources() if sources is None else sources
    citations, bad = resolve_citations(text, sources, manifest.get("citation_prefixes", []))
    # 必需的 section 由真正的 Markdown 标题给出，正文中的关键词不算；manifest 的 min_section_bytes 是每个必需 section 内容的下限
    sections = markdown_sections(text)
    titled = {name: [index for index, section in enumerate(sections) if re.search(pattern, section["title"], re.I)]
              for name, pattern in manifest["sections"].items()}
    assigned = distinct_headings(titled)
    missing = [name for name in titled if name not in assigned]
    minimum = manifest.get("min_section_bytes")
    # 一个必需 section 有足够内容，当它能分到一个不同的、内容达到下限的标题；内容短的同名子标题（如 "### Security risks"）不影响
    filled = distinct_headings({name: [index for index in titled[name] if len(sections[index]["body"].encode("utf-8")) >= minimum]
                                for name in titled}) if minimum else assigned
    short = [name for name in assigned if name not in filled]
    anchors = {next(iter(parse_citations(anchor))) for anchor in manifest.get("anchors", []) if parse_citations(anchor)}
    hits = {anchor for anchor in anchors if any(name == anchor[0] and start <= anchor[1] <= end for name, start, end in citations)}
    # require_citations=false 用于"没有发现"也是正确答案的任务（例如批准的 change review）；出现的引用仍逐一校验
    present = bool(citations or bad) or not manifest.get("require_citations", True)
    checks = {"nonempty": bool(text.strip()), "evidence_size": len(text.encode("utf-8")) <= manifest.get("max_evidence_bytes", 1_000_000), "sections": not missing, "citations_present": present, "citations_valid": not bad}
    if minimum:
        checks["section_content"] = not short
    result = {"passed": all(checks.values()), "checks": checks, "invalid_citations": bad, "missing_sections": missing, "citation_coverage": {"hits": len(hits), "total": len(anchors), "fraction": len(hits) / len(anchors) if anchors else None}, "metric": "deterministic_gate_pass", "subjective_score": None}
    if minimum:
        result["short_sections"] = short
    return result


def t1_gate_scorer(sources: dict[str, str] | None = None, manifest: dict | None = None):
    from inspect_ai.scorer import Score, accuracy, scorer, stderr

    @scorer(metrics=[accuracy(), stderr()])
    def t1_gates():
        async def score(state, target):
            result = t1_gate(state.output.completion, sources=sources, manifest=manifest)
            return Score(value=1.0 if result["passed"] else 0.0, answer=state.output.completion, explanation="Deterministic structure and citation gate; subjective quality is unavailable without a judge.", metadata=result)
        return score

    return t1_gates()


def numbered_source(content: str) -> str:
    # candidate prompt 与 judge input 共用的行号格式
    return "\n".join(f"{n}: {line}" for n, line in enumerate(content.splitlines(), 1))


def build_task(config: Any, *, data_dir: Path | str):
    """Construct the actual upstream task, then select stable frozen sample IDs."""
    from inspect_ai import Task
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.solver import generate
    from .preparation import academic_cache, verify_prepared

    pack_id = canonical_pack_id(config.pack_id)
    pack = get_pack(pack_id, data_dir=data_dir)
    if pack.kind == "t1":
        if config.sample_ids and config.sample_ids != pack.sample_ids:
            raise ValueError("T1 sample selection contains unknown IDs")
        prompt = pack.prompt.split("## Candidate prompt", 1)[-1].strip()
        for name, content in pack_sources(pack_id, data_dir).items():
            prompt += f"\n\n--- SOURCE {name} ---\n{numbered_source(content)}\n--- END SOURCE ---"
        return Task(dataset=[Sample(id=pack.sample_ids[0], input=prompt, metadata={"fixture_digest": pack.fixture_digest, "task_revision": pack.revision})], solver=generate(), scorer=t1_gate_scorer(pack_sources(pack_id, data_dir), pack_manifest(pack_id, data_dir)), name=pack_id + "_review", version=pack.revision, metadata={"pack_id": pack_id, "fixture_digest": pack.fixture_digest, "subjective_judging": "separate", "evidence_class": config.evidence_class})
    if pack_id not in ACADEMIC_REVISIONS:
        raise ValueError(f"{pack_id} is import/archive only; it cannot generate model runs")
    verify_prepared(pack_id, Path(data_dir))
    # Factories load complete splits before selection. Keep the native HF cache layout.
    with academic_cache(Path(data_dir), offline=config.mode == "offline"):
        task = upstream_task(pack_id)
    requested = [str(value) for value in config.sample_ids]
    full = bool(config.metadata.get("full_dataset", False))
    if requested and full:
        raise ValueError("Choose explicit sample IDs or the full split, not both")
    selected = requested or ([] if full else smoke_ids(pack_id))
    if not full and not selected:
        raise ValueError("Frozen smoke manifest is unavailable")
    if selected:
        by_id = {str(sample.id): sample for sample in task.dataset}
        missing = set(selected) - set(by_id)
        if missing:
            raise ValueError(f"Unknown sample IDs for pinned dataset: {sorted(missing)}")
        task.dataset = MemoryDataset([by_id[key] for key in selected], name=pack_id + "_frozen_subset")
    task.metadata = {**(task.metadata or {}), "pack_id": pack_id, "dataset_revision": ACADEMIC_REVISIONS[pack_id], "selected_ids": [str(sample.id) for sample in task.dataset], "upstream_parameters": ACADEMIC_PARAMETERS[pack_id], "subset": "full" if full else "selected" if requested else "smoke", "interpretation": "Native metric; smoke subsets do not establish superiority or reliability."}
    return task


def upstream_task(pack_id: str):
    if pack_id == "mmlu_pro":
        from inspect_evals.mmlu_pro import mmlu_pro
        return mmlu_pro(**ACADEMIC_PARAMETERS[pack_id])
    if pack_id == "gsm8k":
        from inspect_evals.gsm8k import gsm8k
        return gsm8k(**ACADEMIC_PARAMETERS[pack_id])
    raise ValueError("Not an academic pack")


def _registered_path(pack_id: str, data_dir: Path | str | None) -> Path:
    if data_dir is None or not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", pack_id):
        raise ValueError(f"Unknown registered task pack: {pack_id}")
    return Path(data_dir) / "packs" / pack_id


def register_pack(manifest_path: Path | str, data_dir: Path | str) -> TaskPack:
    """Register a trusted local T1-style manifest, never arbitrary Python or commands.

    Format: id/name/revision, files (relative to manifest), prompt_file,
    rubric_file, and optional sections/anchors/max_evidence_bytes. Registration
    snapshots inputs. Replacing a registered identifier is deliberately forbidden.
    """
    import shutil
    import tempfile
    manifest_path = Path(manifest_path).resolve()
    manifest = json.loads(manifest_path.read_text())
    allowed = {"schema_version", "id", "name", "revision", "files", "prompt_file", "rubric_file", "sections", "anchors", "max_evidence_bytes", "scorer_id", "description", "require_citations", "min_max_tokens", "min_timeout_seconds", "citation_prefixes"}
    if set(manifest) - allowed or manifest.get("schema_version", 1) != 1:
        raise ValueError("Unknown manifest fields or schema version")
    name = manifest["id"]
    if canonical_pack_id(name) in ("t1", "t2", "t3", "mmlu_pro", "gsm8k"):
        raise ValueError("Custom packs cannot replace a built-in registration")
    dest = _registered_path(name, data_dir)
    if dest.exists():
        raise ValueError("Pack IDs are immutable; choose a new ID for a revised pack")
    if manifest.get("scorer_id", "t1_gates") != "t1_gates":
        raise ValueError("Only the registered t1_gates scorer is supported")
    names = manifest.get("files", [])
    if not names or len(set(names)) != len(names) or len(names) > 100:
        raise ValueError("A manifest requires 1–100 unique source files")
    required = [*names, manifest["prompt_file"], manifest["rubric_file"]]
    paths = {}
    for relative in required:
        rel = Path(relative)
        path = manifest_path.parent / rel
        if rel.is_absolute() or ".." in rel.parts or path.is_symlink() or not path.resolve().is_relative_to(manifest_path.parent) or not path.is_file():
            raise ValueError(f"Manifest path must be a regular file within its directory: {relative}")
        paths[relative] = path
    if sum(path.stat().st_size for path in paths.values()) > 2_000_000:
        raise ValueError("Custom pack assets exceed 2 MB")
    from .judges import decisions_questions
    rubric = json.loads(paths[manifest["rubric_file"]].read_text())
    decisions_questions(rubric)
    sources = {name: paths[name].read_text(encoding="utf-8") for name in names}
    manifest.setdefault("sections", t1_manifest()["sections"])
    manifest.setdefault("anchors", [])
    manifest.setdefault("max_evidence_bytes", 1_000_000)
    if not 1 <= manifest["max_evidence_bytes"] <= 2_000_000:
        raise ValueError("Invalid evidence size limit")
    if not isinstance(manifest.setdefault("require_citations", True), bool):
        raise ValueError("require_citations must be true or false")
    prefixes = manifest.setdefault("citation_prefixes", [])
    if not isinstance(prefixes, list) or not all(
            isinstance(prefix, str) and prefix.endswith("/") and not prefix.startswith("/") and ".." not in PurePosixPath(prefix).parts
            for prefix in prefixes):
        raise ValueError("citation_prefixes must be relative directory prefixes ending in '/'")
    # 生成上限的下限：推理模型需要足够的输出与时间，否则回答被截断或超时
    for field, upper in (("min_max_tokens", 1_000_000), ("min_timeout_seconds", 86_400)):
        value = manifest.get(field)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= upper):
            raise ValueError(f"{field} must be an integer between 1 and {upper}")
    manifest["fixture_digest"] = fixture_digest(sources)
    manifest["prompt_digest"] = hashlib.sha256(paths[manifest["prompt_file"]].read_bytes()).hexdigest()
    manifest["rubric_digest"] = hashlib.sha256(json.dumps(rubric, sort_keys=True).encode()).hexdigest()
    manifest["revision"] = str(manifest["revision"])
    manifest["schema_version"] = 1
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".register-", dir=dest.parent))
    try:
        for relative, content in sources.items():
            output = temporary / "fixture" / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(content, encoding="utf-8")
        (temporary / "prompt.md").write_text(paths[manifest["prompt_file"]].read_text(), encoding="utf-8")
        (temporary / "rubric.json").write_text(json.dumps(rubric, indent=2), encoding="utf-8")
        (temporary / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        temporary.rename(dest)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return get_pack(name, data_dir=data_dir)


def pack_manifest(pack_id: str, data_dir: Path | str | None = None) -> dict:
    if canonical_pack_id(pack_id) == "t1":
        return t1_manifest()
    return json.loads((_registered_path(pack_id, data_dir) / "manifest.json").read_text())


def pack_sources(pack_id: str, data_dir: Path | str | None = None) -> dict[str, str]:
    if canonical_pack_id(pack_id) == "t1":
        return fixture_sources()
    root = _registered_path(pack_id, data_dir) / "fixture"
    manifest = pack_manifest(pack_id, data_dir)
    sources = {}
    for name in manifest["files"]:
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
            raise ValueError("Registered source escaped its pack directory")
        sources[name] = path.read_text(encoding="utf-8")
    if fixture_digest(sources) != manifest["fixture_digest"]:
        raise ValueError("Registered pack assets changed; register a new pack ID")
    return sources


def gate_for_pack(text: str, pack_id: str, data_dir: Path | str | None = None) -> dict:
    return t1_gate(text, sources=pack_sources(pack_id, data_dir), manifest=pack_manifest(pack_id, data_dir))
