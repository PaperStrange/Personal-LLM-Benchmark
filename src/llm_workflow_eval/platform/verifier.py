"""Import and verify T2 v2 evidence without executing submitted code on the host.

The Docker boundary, trusted test revision and image identity are part of the
evidence. If Docker is unavailable, correctness remains unavailable.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import subprocess
import tempfile
import time
from typing import Any
import uuid

ASSETS = Path(__file__).with_name("verifier_assets")
DEFAULT_FIXTURE = ASSETS / "fixture"
DEFAULT_IMAGE = "llm-bench-verifier:t2-v2"
DOCKER_HOST = "unix:///var/run/docker.sock"
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024


def _files(root: Path):
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Expected an ordinary directory")
    paths = []
    total = 0
    for path in sorted(root.rglob("*")):
        if "__pycache__" in path.relative_to(root).parts or path.suffix in {".pyc", ".pyo"}:
            continue
        if path.is_symlink():
            raise ValueError("Symbolic links are not permitted in fixture or evidence")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ValueError("Only regular fixture files are supported")
        size = path.stat().st_size
        total += size
        if size > MAX_FILE_BYTES or total > 16 * MAX_FILE_BYTES or len(paths) >= 512:
            raise ValueError("Fixture or evidence exceeds the import size limit")
        paths.append(path)
    return paths


def fixture_digest(path: str | Path = DEFAULT_FIXTURE) -> str:
    """Canonical SHA-256 of relative paths and complete file contents."""
    root = Path(path)
    digest = hashlib.sha256()
    for source in _files(root):
        digest.update(source.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(source.read_bytes()).digest())
    return digest.hexdigest()


def verifier_digest() -> str:
    digest = hashlib.sha256()
    for name in ("Dockerfile", "runner.py", "test_contract.py", "candidate_worker.py"):
        digest.update(name.encode())
        digest.update((ASSETS / name).read_bytes())
    return digest.hexdigest()


def _read_evidence(root: Path, relative: str) -> bytes:
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError("Evidence filenames must be relative paths")
    name = Path(relative)
    if name.is_absolute() or any(part in ("..", ".") for part in name.parts):
        raise ValueError("Evidence paths cannot escape the submission directory")
    path = root / name
    for parent in (path, *path.parents):
        if parent == root.parent:
            break
        if parent.is_symlink():
            raise ValueError("Evidence paths cannot contain symbolic links")
    if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"Missing or oversized evidence: {relative}")
    return path.read_bytes()


@dataclass(frozen=True)
class T2Submission:
    manifest: dict[str, Any]
    patch: bytes
    plan: bytes
    review: bytes
    trace: bytes | None
    digests: dict[str, str]


def load_submission(path: str | Path) -> T2Submission:
    root = Path(path).absolute()
    _files(root)
    raw = _read_evidence(root, "manifest.json")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise ValueError("Unsupported T2 manifest schema_version; expected 1")
    if manifest.get("task_version") != "t2-v2":
        raise ValueError("Only t2-v2 can receive verified correctness; historical evidence stays archived")
    if not re.fullmatch(r"[a-f0-9]{64}", str(manifest.get("fixture_digest", ""))):
        raise ValueError("The manifest requires a SHA-256 fixture_digest")
    provenance = manifest.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("kind") not in ("imported", "agents-export", "simulation"):
        raise ValueError("Provide typed provenance with kind imported, agents-export, or simulation")
    values = {key: _read_evidence(root, manifest.get(key, "")) for key in ("patch", "plan", "review")}
    if any(not value.strip() for value in values.values()):
        raise ValueError("Patch, plan, and review must be present and nonempty")
    trace = _read_evidence(root, manifest["trace"]) if manifest.get("trace") else None
    digests = {key: hashlib.sha256(value).hexdigest() for key, value in values.items()}
    digests["manifest"] = hashlib.sha256(raw).hexdigest()
    if trace is not None:
        digests["trace"] = hashlib.sha256(trace).hexdigest()
    return T2Submission(manifest, values["patch"], values["plan"], values["review"], trace, digests)


@dataclass(frozen=True)
class VerificationResult:
    status: str
    functional_score: float | None
    checks: dict[str, bool] = field(default_factory=dict)
    stdout: str = ""
    stderr: str = ""
    fixture_digest: str = ""
    task_version: str = "t2-v2"
    provenance: dict[str, Any] = field(default_factory=dict)
    image_id: str | None = None
    verifier_digest: str = ""
    evidence_digests: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _docker_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        env.pop(key, None)
    return env


def _check_image_name(image: str):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:@-]{0,255}", image):
        raise ValueError("Invalid Docker image reference")


def _docker_prefix(config: Path | None = None) -> list[str]:
    prefix = ["docker", f"--host={DOCKER_HOST}"]
    if config is not None:
        prefix += ["--config", str(config)]
    return prefix


def inspect_verifier_image(image: str = DEFAULT_IMAGE, *, config: Path | None = None) -> str:
    _check_image_name(image)
    result = subprocess.run(_docker_prefix(config) + ["image", "inspect", image], capture_output=True, text=True, timeout=15, env=_docker_env())
    if result.returncode:
        raise RuntimeError("Verifier image unavailable; run online preparation first. " + result.stderr[:1000])
    record = json.loads(result.stdout)[0]
    labels = record.get("Config", {}).get("Labels", {}) or {}
    if labels.get("org.llmbench.verifier-sha256") != verifier_digest():
        raise RuntimeError("Verifier image does not match the installed trusted test revision; prepare it again")
    image_id = record["Id"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise RuntimeError("Docker returned an invalid immutable image identity")
    return image_id


def build_verifier_image(image: str = DEFAULT_IMAGE) -> dict[str, str]:
    """Explicit online preparation, never called implicitly during verification."""
    _check_image_name(image)
    subprocess.run(
        _docker_prefix() + ["build", "--label", f"org.llmbench.verifier-sha256={verifier_digest()}", "--label", "org.llmbench.task=t2-v2", "-t", image, str(ASSETS)],
        check=True, timeout=600, env=_docker_env(),
    )
    return {"image": image, "image_id": inspect_verifier_image(image), "task_version": "t2-v2", "fixture_digest": fixture_digest(), "verifier_digest": verifier_digest()}


def docker_command(input_path: Path, image_id: str, name: str, config: Path, timeout_seconds: int = 60) -> list[str]:
    command = _docker_prefix(config) + [
        "run", "--rm", "--pull", "never", "--name", name,
        "--network", "none", "--ipc", "none", "--read-only", "--user", "65532:65532",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--cpus", "1", "--memory", "512m", "--memory-swap", "512m", "--pids-limit", "64",
        "--ulimit", "nofile=256:256", "--ulimit", "fsize=2097152:2097152", "--log-driver", "none",
        "--mount", f"type=bind,source={input_path},target=/input,readonly",
        "--tmpfs", "/work:rw,noexec,nosuid,nodev,size=64m,uid=65532,gid=65532,mode=700",
        "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=64m,uid=65532,gid=65532,mode=700",
    ]
    # Docker can inject configured proxy variables. A fresh empty Docker config
    # and explicit empty values prevent host proxy credentials entering the job.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        command += ["--env", f"{key}="]
    return command + [image_id]


def _bounded_run(command: list[str], timeout: int) -> tuple[int, str, str]:
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_docker_env())
    output = {"stdout": bytearray(), "stderr": bytearray()}
    selector = selectors.DefaultSelector()
    selector.register(process.stdout, selectors.EVENT_READ, "stdout")
    selector.register(process.stderr, selectors.EVENT_READ, "stderr")
    deadline = time.monotonic() + timeout
    try:
        while selector.get_map():
            if time.monotonic() >= deadline:
                raise TimeoutError("Verifier exceeded its execution time limit")
            for key, _ in selector.select(timeout=min(0.1, max(0, deadline - time.monotonic()))):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                output[key.data].extend(chunk)
                if sum(map(len, output.values())) > MAX_OUTPUT_BYTES:
                    raise RuntimeError("Verifier output exceeded its evidence limit")
        return process.wait(timeout=max(0.1, deadline - time.monotonic())), output["stdout"].decode("utf-8", "replace"), output["stderr"].decode("utf-8", "replace")
    finally:
        selector.close()
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()


def interpret_completion(code: int, stdout: str, stderr: str, **base: Any) -> VerificationResult:
    # 容器退出码与 stdout 只有在可信测试运行器的完整格式下才算完成；其他输出都是 infrastructure failure，不计分
    if code not in (0, 1):
        return VerificationResult("infrastructure_failure", None, stdout=stdout, stderr=stderr, error="Docker verifier did not complete normally", **base)
    try:
        evidence = json.loads(stdout)
        expected_status = "passed" if code == 0 else "failed"
        if evidence["status"] != expected_status or not isinstance(evidence["checks"], dict):
            raise ValueError("Invalid result")
        if code == 0 and evidence["checks"] != {"patch_applies": True, "trusted_contract": True}:
            raise ValueError("Missing trusted checks")
    except (ValueError, KeyError, TypeError):
        return VerificationResult("infrastructure_failure", None, stdout=stdout, stderr=stderr, error="Verifier returned invalid completion evidence", **base)
    return VerificationResult(expected_status, 1.0 if code == 0 else 0.0, checks=evidence["checks"], stdout=stdout, stderr=stderr, error=evidence.get("error"), **base)


def verify_submission(submission_path: str | Path, fixture_path: str | Path | None = None, image: str = DEFAULT_IMAGE, timeout_seconds: int = 60) -> VerificationResult:
    """Validate provenance, then apply and test the patch only in Docker."""
    if not 1 <= timeout_seconds <= 300:
        raise ValueError("Verifier timeout must be between 1 and 300 seconds")
    submission = load_submission(submission_path)
    fixture = Path(fixture_path) if fixture_path is not None else DEFAULT_FIXTURE
    identity = fixture_digest(fixture)
    if identity != submission.manifest["fixture_digest"]:
        raise ValueError("Submitted fixture digest does not match the verifier fixture")
    base = {"fixture_digest": identity, "provenance": submission.manifest["provenance"], "verifier_digest": verifier_digest(), "evidence_digests": submission.digests}
    name = "llm-bench-verify-" + uuid.uuid4().hex
    image_id = None
    with tempfile.TemporaryDirectory(prefix="llm-bench-verifier-") as temp:
        temporary = Path(temp)
        config = temporary / "docker-config"
        config.mkdir()
        (config / "config.json").write_text("{}")
        inputs = temporary / "input"
        inputs.mkdir(mode=0o755)
        shutil.copytree(fixture, inputs / "fixture", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
        (inputs / "patch.diff").write_bytes(submission.patch)
        for path in (inputs, *inputs.rglob("*")):
            path.chmod(0o755 if path.is_dir() else 0o644)
        try:
            image_id = inspect_verifier_image(image, config=config)
            command = docker_command(inputs, image_id, name, config, timeout_seconds)
            code, stdout, stderr = _bounded_run(command, timeout_seconds)
            return interpret_completion(code, stdout, stderr, image_id=image_id, **base)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, TimeoutError) as exc:
            return VerificationResult("infrastructure_failure", None, image_id=image_id, error=str(exc), **base)
        finally:
            if image_id is not None:
                # Terminating the Docker client alone does not stop its container.
                try:
                    subprocess.run(_docker_prefix(config) + ["rm", "--force", name], capture_output=True, timeout=10, env=_docker_env())
                except (OSError, subprocess.SubprocessError):
                    pass
