"""Explicit asset preparation and fail-closed offline task construction."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.metadata
import json
import os
import threading
from pathlib import Path
from typing import Any, Iterator

_CACHE_LOCK = threading.RLock()
VERSIONS = {"inspect-ai": "0.3.294", "inspect-evals": "0.30.0", "openai": "3.26.0"}


def installed_versions() -> dict[str, str]:
    return {package: importlib.metadata.version(package) for package in VERSIONS}


@contextlib.contextmanager
def academic_cache(data_dir: Path, *, offline: bool) -> Iterator[Path]:
    """Switch the upstream caches together; restore globals on exit.

    Hugging Face libraries read environment variables at import time, so updating
    os.environ alone is insufficient in a browser process that prepared earlier.
    """
    root = (data_dir / "cache" / "huggingface").resolve()
    root.mkdir(parents=True, exist_ok=True)
    env = {"XDG_CACHE_HOME": str(data_dir.resolve() / "cache"), "HF_HOME": str(root), "HF_HUB_CACHE": str(root / "hub"), "HUGGINGFACE_HUB_CACHE": str(root / "hub"), "HF_DATASETS_CACHE": str(root / "datasets"), "HF_HUB_OFFLINE": "1" if offline else "0", "HF_DATASETS_OFFLINE": "1" if offline else "0", "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_DATASETS_DISABLE_PROGRESS_BARS": "1"}
    with _CACHE_LOCK:
        previous_env = {key: os.environ.get(key) for key in env}
        os.environ.update(env)
        import datasets.config
        import huggingface_hub.constants
        constants = huggingface_hub.constants
        dconfig = datasets.config
        changes = [(constants, "HF_HOME", str(root)), (constants, "HF_HUB_CACHE", str(root / "hub")), (constants, "HUGGINGFACE_HUB_CACHE", str(root / "hub")), (constants, "HF_HUB_OFFLINE", offline), (dconfig, "HF_CACHE_HOME", str(root)), (dconfig, "HF_DATASETS_CACHE", root / "datasets"), (dconfig, "DOWNLOADED_DATASETS_PATH", root / "datasets" / "downloads"), (dconfig, "HF_DATASETS_OFFLINE", offline)]
        previous = [(module, key, getattr(module, key, None)) for module, key, _ in changes]
        for module, key, value in changes:
            setattr(module, key, value)
        # datasets 5.x cannot reopen some data_dir-based configs offline. Preserve
        # the complete native HF cache AND exact-revision native Dataset snapshots.
        # The upstream factories still own conversion, fewshots, solvers and scorers.
        import datasets
        original_loader = datasets.load_dataset
        snapshots = data_dir.resolve() / "cache" / "pinned_datasets"
        snapshots.mkdir(parents=True, exist_ok=True)
        def pinned_loader(*args, **kwargs):
            path = kwargs.get("path", args[0] if args else None)
            from .packs import ACADEMIC_REVISIONS
            allowed = {"TIGER-Lab/MMLU-Pro": "mmlu_pro", "openai/gsm8k": "gsm8k"}
            name = allowed.get(path)
            if name is None or kwargs.get("revision") != ACADEMIC_REVISIONS[name]:
                if offline:
                    raise ValueError("Offline dataset request is not a prepared pinned factory request")
                return original_loader(*args, **kwargs)
            request = {"path": path, **{key: kwargs.get(key) for key in ("name", "data_dir", "split", "revision", "trust_remote_code")}}
            key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
            snapshot = snapshots / key
            record = snapshots / (key + ".json")
            if offline:
                if not record.is_file() or not snapshot.is_dir() or json.loads(record.read_text()) != request:
                    raise ValueError("Exact pinned dataset snapshot is missing; prepare assets online")
                return datasets.load_from_disk(str(snapshot))
            result = original_loader(*args, **kwargs)
            result.save_to_disk(str(snapshot))
            record.write_text(json.dumps(request, sort_keys=True))
            return result
        datasets.load_dataset = pinned_loader
        try:
            yield root
        finally:
            datasets.load_dataset = original_loader
            for module, key, value in previous:
                setattr(module, key, value)
            for key, value in previous_env.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


def cache_inventory(root: Path) -> dict[str, str]:
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(root.rglob("*")) if path.is_file() and not path.name.endswith((".lock", ".incomplete", ".refs")) and "xet" not in path.parts and "inspect_ai" not in path.parts}


def prepare_assets(pack_ids: list[str], data_dir: Path | str, **_: Any) -> dict[str, Any]:
    from .packs import ACADEMIC_REVISIONS, canonical_pack_id, get_pack, smoke_ids, upstream_task
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    versions = installed_versions()
    if versions != VERSIONS:
        raise RuntimeError(f"Installed versions do not match pinned preparation contract: {versions}")
    manifest_path = data_dir / "prepared.json"
    prepared = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"schema_version": 1, "packages": versions, "packs": {}}
    for requested in pack_ids:
        name = canonical_pack_id(requested)
        pack = get_pack(name, data_dir=data_dir)
        if name in ACADEMIC_REVISIONS:
            with academic_cache(data_dir, offline=False):
                task = upstream_task(name)
            available = {str(sample.id) for sample in task.dataset}
            selected = smoke_ids(name)
            if not selected or not set(selected) <= available:
                raise RuntimeError(f"Frozen {name} smoke IDs are missing from the pinned split")
            # Exercise a genuinely offline factory construction before marking ready.
            with academic_cache(data_dir, offline=True):
                offline_task = upstream_task(name)
                if {str(sample.id) for sample in offline_task.dataset} != available:
                    raise RuntimeError("Offline dataset differs from the prepared online split")
            prepared["packs"][name] = {"revision": ACADEMIC_REVISIONS[name], "sample_ids": selected, "full_sample_count": len(available)}
        else:
            prepared["packs"][name] = {"revision": pack.revision, "fixture_digest": pack.fixture_digest}
    prepared["packages"] = versions
    prepared["cache_files"] = cache_inventory(data_dir / "cache")
    temporary = manifest_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(prepared, indent=2) + "\n")
    temporary.replace(manifest_path)
    return prepared


def verify_prepared(pack_id: str, data_dir: Path) -> dict[str, Any]:
    from .packs import ACADEMIC_REVISIONS
    path = data_dir / "prepared.json"
    if not path.is_file():
        raise ValueError("Assets are not prepared; run llm-bench prepare while online")
    manifest = json.loads(path.read_text())
    item = manifest.get("packs", {}).get(pack_id)
    if not item or item.get("revision") != ACADEMIC_REVISIONS[pack_id] or manifest.get("packages") != VERSIONS:
        raise ValueError("Prepared assets do not match the pinned pack and dependency versions")
    cache = data_dir / "cache"
    cache_files = manifest.get("cache_files", {})
    if not cache_files:
        raise ValueError("Prepared Hugging Face cache is empty")
    for relative, expected in cache_files.items():
        path = (cache / relative).resolve()
        if not path.is_relative_to(cache.resolve()) or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Prepared cache file is missing or changed: {relative}")
    return item


def preflight(config: Any, data_dir: Path | str) -> dict[str, Any]:
    """No model calls: validate installed assets and construct the selected task."""
    from .packs import build_task, get_pack, pack_manifest
    try:
        pack = get_pack(config.pack_id, data_dir=data_dir)
        if pack.kind in ("t2", "archive"):
            return {"ok": False, "errors": ["This pack accepts imported evidence only"], "warnings": []}
        if pack.kind == "t1":
            # pack 声明的生成上限下限：低于下限的 run 会被截断或超时，结果不能作为候选失败计入
            manifest = pack_manifest(pack.id, data_dir)
            for field, value, unit in (("min_max_tokens", config.max_tokens, "output tokens"),
                                       ("min_timeout_seconds", config.timeout_seconds, "seconds")):
                minimum = manifest.get(field)
                if minimum is not None and value < minimum:
                    raise ValueError(f"{pack.id} requires at least {minimum} {unit} ({field}); the run sets {value:g}")
        task = build_task(config, data_dir=data_dir)
        return {"ok": True, "errors": [], "warnings": ["Smoke subsets and three T1 repeats do not establish reliability or superiority."], "sample_ids": [str(sample.id) for sample in task.dataset], "sample_count": len(task.dataset), "fixture_digest": pack.fixture_digest, "task_revision": pack.revision, "parameters": (task.metadata or {}).get("upstream_parameters", {})}
    except (ValueError, RuntimeError, OSError, ImportError) as exc:
        return {"ok": False, "errors": [str(exc)], "warnings": []}
