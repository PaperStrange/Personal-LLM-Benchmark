"""Portable, bounded JSON evidence bundles. Imports are read-only archives."""
from __future__ import annotations

import base64
import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from typing import Any

MAX_BUNDLE_BYTES = 64 * 1024 * 1024
MAX_ARTIFACT_BYTES = 32 * 1024 * 1024


def _safe_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    if not name or len(path.parts) < 2 or path.as_posix() != name or path.is_absolute() or ".." in path.parts or "\\" in name or path.parts[0] not in {"logs", "artifacts"}:
        raise ValueError("invalid bundle artifact path")
    return path


def export_bundle(store: Any, run_id: str, path: str | Path | None = None) -> Path:
    payload = store.export_run(run_id)
    artifacts = []
    for category in ("logs", "artifacts"):
        root = store.root / category / run_id
        if root.exists():
            for source in sorted(root.rglob("*")):
                if source.is_symlink():
                    raise ValueError("symlink artifacts cannot be exported")
                if source.is_file():
                    raw = source.read_bytes()
                    if len(raw) > MAX_ARTIFACT_BYTES:
                        raise ValueError("artifact exceeds export size limit")
                    name = f"{category}/{source.relative_to(root).as_posix()}"
                    artifacts.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest(),
                                      "data": base64.b64encode(raw).decode("ascii")})
    bundle = {"format": "llm-bench-evidence", "schema_version": 1, "records": payload, "artifacts": artifacts}
    encoded = json.dumps(bundle, indent=2, allow_nan=False).encode()
    if len(encoded) > MAX_BUNDLE_BYTES:
        raise ValueError("bundle exceeds export size limit")
    destination = Path(path) if path else store.root / "exports" / f"{run_id}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(encoded)
    return destination


def import_bundle(store: Any, path: str | Path) -> dict[str, Any]:
    source = Path(path)
    if source.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError("bundle exceeds import size limit")
    bundle = json.loads(source.read_text(), parse_constant=lambda value: (_ for _ in ()).throw(ValueError("non-finite JSON")))
    if bundle.get("format") != "llm-bench-evidence" or bundle.get("schema_version") != 1:
        raise ValueError("unsupported evidence bundle")
    verified: list[tuple[PurePosixPath, bytes]] = []
    names: set[str] = set()
    for artifact in bundle.get("artifacts", []):
        name = artifact["path"]
        relative = _safe_path(name)
        if name in names:
            raise ValueError("duplicate artifact path")
        names.add(name)
        raw = base64.b64decode(artifact["data"], validate=True)
        if len(raw) > MAX_ARTIFACT_BYTES or hashlib.sha256(raw).hexdigest() != artifact["sha256"]:
            raise ValueError("artifact digest or size mismatch")
        verified.append((relative, raw))
    run_id = bundle["records"]["run"]["id"]
    if not isinstance(run_id, str) or not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("invalid archive run ID")
    # Check every destination before committing database provenance.
    for relative, raw in verified:
        category_root = (store.root / relative.parts[0]).resolve()
        if not category_root.is_relative_to(store.root.resolve()):
            raise ValueError("artifact category escapes data root")
        destination = store.root / relative.parts[0] / run_id / Path(*relative.parts[1:])
        if not destination.resolve().is_relative_to(category_root / run_id):
            raise ValueError("artifact destination escapes archive")
        if destination.exists() and (not destination.is_file() or destination.read_bytes() != raw):
            raise ValueError("existing immutable artifact differs")
    # Store validates immutable identities, config digests and ledger integrity.
    run = store.import_run(bundle["records"])
    for relative, raw in verified:
        destination = store.root / relative.parts[0] / run["id"] / Path(*relative.parts[1:])
        expected_root = (store.root / relative.parts[0] / run["id"]).resolve()
        if not destination.resolve().is_relative_to(expected_root):
            raise ValueError("artifact destination escapes archive")
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and destination.read_bytes() != raw:
            raise ValueError("existing immutable artifact differs")
        destination.write_bytes(raw)
    return run
