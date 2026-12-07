"""The shared local application service used by the browser and installed CLI."""
from __future__ import annotations

import fcntl
import json
import os
import socket
import threading
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from .budget import BudgetLedger, BudgetExceeded, IterationLedger
from .contracts import JudgeResult, ProviderProfile, RunConfig, digest, new_id
from .storage import Store


class BusyError(RuntimeError):
    pass


def default_data_dir() -> Path:
    return Path(os.environ.get("LLM_BENCH_DATA_DIR", "~/.local/share/llm-bench")).expanduser()


class BenchmarkService:
    def __init__(self, data_dir: str | Path | None = None, profiles: Any = None, iteration: IterationLedger | None = None):
        self.store = Store(data_dir or default_data_dir())
        self.data_dir = self.store.root
        # 有费用的 campaign 从 iteration ledger 分配；未指定时读取 LLM_BENCH_SPEND_LEDGER
        self.iteration = iteration or IterationLedger.from_environment()
        self.ledger = BudgetLedger(self.store, iteration=self.iteration)
        self._thread: threading.Thread | None = None
        self._active_run: str | None = None
        self._viewer: subprocess.Popen | None = None
        self._viewer_log = None
        self.viewer_url: str | None = None
        if profiles is None:
            file = self.data_dir / "profiles.json"
            profiles = json.loads(file.read_text()) if file.exists() else []
            if isinstance(profiles, dict):
                profiles = profiles.get("profiles", [])
        if isinstance(profiles, dict):
            profiles = list(profiles.values())
        self.profiles = {profile.id: profile for profile in (ProviderProfile.model_validate(p) for p in profiles)}
        self.profiles.setdefault("ollama", ProviderProfile(id="ollama", model="ollama/llama3.2", kind="local",
            base_url="http://127.0.0.1:11434/v1", offline=True))
        # A second browser/CLI process must never mark a live worker interrupted.
        try:
            lock = self._acquire()
        except BusyError:
            pass
        else:
            try:
                self.store.recover_interrupted()
            finally:
                self._release(lock)

    def _acquire(self):
        handle = (self.data_dir / "worker.lock").open("a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            raise BusyError("Another benchmark job is active; one job runs at a time") from None
        return handle

    @staticmethod
    def _release(handle) -> None:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()

    def start_viewer(self, port: int = 8766) -> str:
        """Start the pinned Inspect viewer on loopback, without opening a browser."""
        if self._viewer and self._viewer.poll() is None:
            return self.viewer_url
        if not 1024 <= port <= 65535:
            raise ValueError("Viewer port must be between 1024 and 65535")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", port))
        log_dir = self.data_dir / "logs"
        log_dir.mkdir(exist_ok=True)
        environment = os.environ.copy()
        environment.update(XDG_DATA_HOME=str(self.data_dir / "runtime" / "data"),
                           XDG_CACHE_HOME=str(self.data_dir / "runtime" / "cache"))
        self._viewer_log = (self.data_dir / "viewer.log").open("ab")
        self._viewer = subprocess.Popen([sys.executable, "-m", "inspect_ai", "view",
            "--host", "127.0.0.1", "--port", str(port), "--recursive", "--log-dir", str(log_dir),
            "--no-trust-content"], env=environment, stdout=self._viewer_log, stderr=subprocess.STDOUT)
        from urllib.request import urlopen
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and self._viewer.poll() is None:
            try:
                with urlopen(url, timeout=0.5) as response:
                    if response.status == 200:
                        self.viewer_url = url
                        return url
            except OSError:
                time.sleep(0.1)
        self._viewer.terminate()
        self._viewer.wait(timeout=5)
        raise RuntimeError("Inspect viewer failed to start; inspect viewer.log")

    def close(self) -> None:
        """Cancel owned work and wait for its completion records before shutdown."""
        if self._active_run and self._thread and self._thread.is_alive():
            self.store.request_cancel(self._active_run)
            self._thread.join(timeout=10)
        if self._viewer and self._viewer.poll() is None:
            self._viewer.terminate()
            try:
                self._viewer.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._viewer.kill()
                self._viewer.wait(timeout=5)
        if self._viewer_log:
            self._viewer_log.close()
        self.viewer_url = None

    shutdown = close

    def list_packs(self) -> list[dict[str, Any]]:
        from .packs import list_packs
        return [pack.model_dump(mode="json") for pack in list_packs(data_dir=self.data_dir)]

    def list_profiles(self) -> list[dict[str, Any]]:
        # Credential references are public settings; values are never serialized.
        return [profile.model_dump(mode="json") for profile in self.profiles.values()]

    def _profile(self, profile_id: str) -> ProviderProfile:
        if profile_id not in self.profiles:
            raise ValueError(f"Unknown registered provider profile: {profile_id}")
        return self.profiles[profile_id]

    def _config(self, config: RunConfig | dict[str, Any]) -> RunConfig:
        from .packs import get_pack, load_rubric, pack_manifest
        if isinstance(config, RunConfig):
            data = config.model_dump(mode="json")
        else:
            data = dict(config)
            if "repeats" not in data:
                data["repeats"] = 3 if data.get("pack_id") in {"t1", "T1", "t1-legacy-review"} else 1
            # 请求未给出生成上限时，采用 pack 声明的下限作为默认值；pack 未声明时使用 RunConfig 默认值
            requested = get_pack(data["pack_id"], data_dir=self.data_dir)
            manifest = pack_manifest(requested.id, self.data_dir) if requested.kind == "t1" else {}
            for key, field in (("max_tokens", "min_max_tokens"), ("timeout_seconds", "min_timeout_seconds")):
                if data.get(key) is None and field in manifest:
                    data[key] = manifest[field]
                elif data.get(key) is None:
                    data.pop(key, None)
        base = RunConfig.model_validate(data)
        pack = get_pack(base.pack_id, data_dir=self.data_dir)
        provider = self._profile(base.provider_id)
        judge = self._profile(base.judge_profile_id) if base.judge_profile_id else None
        # Persist effective settings, not a mutable profile ID. This also fixes
        # cohort identity when an administrator updates a registered profile.
        data.update(pack_id=pack.id, task_revision=pack.revision, fixture_digest=pack.fixture_digest,
            rubric_id=pack.rubric_id, rubric_revision=pack.rubric_revision,
            evidence_class="real",
            provider_config={"candidate": provider.model_dump(mode="json"),
                             "judge": judge.model_dump(mode="json") if judge else None,
                             "pack": pack.model_dump(mode="json"),
                             "rubric": load_rubric(pack.id, data_dir=self.data_dir) if pack.kind == "t1" else None,
                             "full_dataset": bool(base.metadata.get("full_dataset", False))})
        if judge:
            # judge adapter 的输入布局与请求格式属于 cohort：不同 adapter revision 的 grade 不可比较
            from .judges import JUDGE_ADAPTER_REVISION
            from .qualification import controls_directory, find_qualified
            data["provider_config"]["judge_adapter_revision"] = JUDGE_ADAPTER_REVISION
            # 有 judge controls 的 pack：judge 依据的 qualification 记录进入 cohort；没有匹配的记录时为 None，preflight 拒绝
            if controls_directory(pack.id) is not None:
                record = find_qualified(self.store, judge, pack.id, data["provider_config"]["rubric"], JUDGE_ADAPTER_REVISION)
                data["provider_config"]["judge_qualification"] = record.id if record else None
        return RunConfig.model_validate(data)

    def qualify(self, profile_id: str, budget_usd: float, pack_id: str = "t1") -> dict[str, Any]:
        from .qualification import qualify
        return qualify(self, profile_id, budget_usd=budget_usd, pack_id=pack_id).model_dump(mode="json")

    def list_qualifications(self, profile_id: str | None = None) -> list[dict[str, Any]]:
        return [record.model_dump(mode="json") for record in self.store.list_qualifications(profile_id)]

    def preflight(self, config: RunConfig | dict[str, Any]) -> dict[str, Any]:
        errors: list[str] = []
        warnings: list[str] = []
        try:
            from .engine import request_bound, require_budget_hook
            from .packs import get_pack
            from .preparation import preflight
            config = self._config(config)
            pack = get_pack(config.pack_id, data_dir=self.data_dir)
            if pack.kind in {"t2", "archive"}:
                raise ValueError("This pack accepts imported evidence only")
            if config.judge_profile_id and pack.kind != "t1":
                raise ValueError("Subjective judge profiles are supported only for workflow review packs")
            require_budget_hook()
            candidate = self._profile(config.provider_id)
            profiles = [candidate] + ([self._profile(config.judge_profile_id)] if config.judge_profile_id else [])
            if any(profile.paid for profile in profiles) and self.iteration is None:
                errors.append("Paid profiles require the iteration ledger: set LLM_BENCH_SPEND_LEDGER to its file (llm-bench ledger init)")
            for profile in profiles:
                if profile.kind == "api" and not profile.api_key_env:
                    errors.append(f"Paid profile {profile.id} requires a credential environment reference")
                if profile.api_key_env and not os.environ.get(profile.api_key_env):
                    errors.append(f"Missing credential environment reference: {profile.api_key_env}")
                if profile.id == config.judge_profile_id:
                    from .judges import validate_judge_profile, validate_judge_rubric
                    validate_judge_profile(profile)
                    validate_judge_rubric(config.provider_config["rubric"])
                    if "judge_qualification" in config.provider_config and config.provider_config["judge_qualification"] is None:
                        latest = self.store.list_qualifications(profile.id)
                        errors.append(f"Judge {profile.id} has no qualified record on pack {config.pack_id} for this profile, adapter "
                                      f"revision, rubric and controls (latest record: {latest[-1].status if latest else 'none'}); "
                                      f"run llm-bench qualify --judge {profile.id}")
                else:
                    request_bound(profile, config)
                if config.mode == "offline" and (profile.kind == "api" or not profile.offline):
                    errors.append(f"Profile {profile.id} is not available offline")
                if profile.kind == "local":
                    endpoint = profile.local_endpoint()
                    try:
                        with socket.create_connection((endpoint.hostname, endpoint.port or (443 if endpoint.scheme == "https" else 80)), timeout=1):
                            pass
                    except OSError:
                        errors.append(f"Local model endpoint is unreachable: {profile.id}")
            result = preflight(config, self.data_dir)
            errors.extend(result.get("errors", []))
            warnings.extend(result.get("warnings", []))
            if not config.judge_profile_id and pack.kind == "t1":
                warnings.append("Deterministic checks only; subjective quality remains unavailable")
            return {"ok": not errors, "errors": errors, "warnings": warnings, "config": config.model_dump(mode="json")}
        except Exception as exc:
            errors.append(str(exc))
            return {"ok": False, "errors": errors, "warnings": warnings}

    def start(self, config: RunConfig | dict[str, Any], background: bool = True) -> dict[str, Any]:
        from .packs import build_task
        lock = self._acquire()
        try:
            check = self.preflight(config)
            if not check["ok"]:
                raise ValueError("; ".join(check["errors"]))
            config = RunConfig.model_validate(check["config"])
            task = build_task(config, data_dir=self.data_dir)
            # Record actual selected IDs before any provider request.
            data = config.model_dump(mode="json")
            data["sample_ids"] = [str(sample.id) for sample in task.dataset]
            data["metadata"] = {**data["metadata"], "task_metadata": task.metadata or {}}
            config = RunConfig.model_validate(data)
            profiles = [config.provider_config[role] for role in ("candidate", "judge") if config.provider_config[role]]
            if any(ProviderProfile.model_validate(profile).paid for profile in profiles):
                # campaign 创建前从 iteration ledger 分配其全部预算；创建失败时关闭分配，额度全部归还
                campaign_id = new_id()
                self.iteration.allocate(campaign_id, config.budget_usd, self.data_dir)
                try:
                    run = self.store.create_run(config, campaign_id=campaign_id)
                except BaseException:
                    self.iteration.close(campaign_id)
                    raise
            else:
                run = self.store.create_run(config)
        except BaseException:
            self._release(lock)
            raise
        self._launch(run["id"], task, lock, background)
        return self.get_run(run["id"])

    def _launch(self, run_id: str, task: Any, lock: Any, background: bool, grade_only: bool = False,
                previous_status: str | None = None) -> None:
        self._active_run = run_id
        def work():
            self._active_run = run_id
            try:
                if grade_only:
                    self._grade_run(run_id, previous_status=previous_status)
                else:
                    self._execute(run_id, task)
            except BudgetExceeded as exc:
                self.store.update_run(run_id, "budget_stopped", error=str(exc))
            except BaseException as exc:
                self.store.update_run(run_id, "failed", error=f"{type(exc).__name__}: {exc}")
            finally:
                self._active_run = None
                self._release(lock)
        if background:
            self._thread = threading.Thread(target=work, daemon=True, name=f"llm-bench-{run_id}")
            self._thread.start()
        else:
            work()

    def _execute(self, run_id: str, task: Any) -> None:
        from .engine import execute_sample
        run = self.store.get_run(run_id)
        config = RunConfig.model_validate(run["config"])
        profile = ProviderProfile.model_validate(config.provider_config["candidate"])
        self.store.update_run(run_id, "running")
        latest = {(attempt.sample_id, attempt.repeat_index): attempt for attempt in self.store.list_attempts(run_id)}
        for repeat in range(config.repeats):
            for sample in task.dataset:
                if self.store.cancel_requested(run_id):
                    self.store.update_run(run_id, "cancelled")
                    return
                previous = latest.get((str(sample.id), repeat))
                # Candidate outputs (including wrong answers) are completed work.
                if previous and previous.status in {"completed", "candidate_failure"}:
                    continue
                attempt = self.store.create_attempt(run_id, str(sample.id), repeat,
                    rollout_id=previous.rollout_id if previous else None,
                    parent_attempt_id=previous.id if previous else None,
                    artifact_digests={"sample": digest(sample.model_dump(mode="json")), "pack": digest(config.provider_config["pack"]),
                                      "candidate_profile": digest(config.provider_config["candidate"]), "fixture": config.fixture_digest})
                result = execute_sample(task, sample.id, profile=profile, config=config, ledger=self.ledger,
                    campaign_id=run["campaign_id"], attempt_id=attempt.id,
                    log_dir=self.data_dir / "logs" / run_id / attempt.id,
                    cancelled=lambda: self.store.cancel_requested(run_id))
                # The complete output is stored; evidence-size failures are scored explicitly.
                status = result["status"]
                attempt = self.store.complete_attempt(attempt.id, status, output=result["output"], error=result["error"],
                    usage={**result["usage"], "native_scores": result["scores"], "inspect_logs": result["logs"]})
                if status == "completed":
                    self._save_native_grade(attempt, config, result["scores"])
                    if config.judge_profile_id and status == "completed":
                        self._judge_attempt(attempt, config)
                if status in {"budget_stopped", "cancelled", "infrastructure_failure"}:
                    self.store.update_run(run_id, status, error=result["error"])
                    return
        self.store.update_run(run_id, "completed")

    def _save_native_grade(self, attempt: Any, config: RunConfig, scores: dict[str, Any]) -> None:
        values: dict[str, float | None] = {}
        details = {}
        for name, score in scores.items():
            value = score.get("value")
            if isinstance(value, (float, int)):
                values[name] = float(value)
            elif isinstance(value, str) and value in {"C", "I"}:
                values[name] = 1.0 if value == "C" else 0.0
            else:
                values[name] = None
            details[name] = score
        passed = all(value == 1 for value in values.values()) if values else (False if attempt.status == "candidate_failure" else None)
        self.store.add_grading(attempt.id, JudgeResult(judge_id="deterministic", rubric_id=config.rubric_id,
            rubric_revision=config.rubric_revision, scores=values, passed=passed, deterministic_pass=passed,
            status="completed" if values or passed is False else "unavailable", evidence_class=config.evidence_class,
            metadata={"native_scores": details, "subjective_score": None, "metric_scope": "benchmark-native; no overall ranking"}))

    def _judge_attempt(self, attempt: Any, config: RunConfig) -> None:
        from .judges import grade_output
        from .packs import gate_for_pack, load_rubric, pack_sources
        if self._config(config).provider_config != config.provider_config:
            raise ValueError("Registered task/provider evidence changed before judging")
        gate = gate_for_pack(attempt.output, config.pack_id, self.data_dir)
        if not gate["passed"]:
            return  # Never spend judge budget on failed deterministic gates.
        profile = ProviderProfile.model_validate(config.provider_config["judge"])
        try:
            grade = grade_output(profile, config.provider_config["rubric"], {"candidate": attempt.output, "sources": pack_sources(config.pack_id, self.data_dir)},
                ledger=self.ledger, campaign_id=attempt.campaign_id, attempt_id=attempt.id, rollout_id=attempt.rollout_id, gate_result=gate,
                evidence_class=config.evidence_class, timeout=profile.metadata["request_timeout_seconds"])
            grade = grade.model_copy(update={"evidence_class": config.evidence_class, "deterministic_pass": True})
        except BudgetExceeded:
            raise
        except Exception as exc:
            # judge 请求没有得到回答（连接、超时、provider 拒绝请求字段）不是 candidate 的失败；记录错误，花费已在 ledger 中
            grade = JudgeResult(judge_id=profile.id, rubric_id=config.rubric_id, rubric_revision=config.rubric_revision,
                status="infrastructure_failure", deterministic_pass=True, error=f"{type(exc).__name__}: {exc}", evidence_class=config.evidence_class,
                metadata={"adapter_revision": config.provider_config["judge_adapter_revision"]})
        self.store.add_grading(attempt.id, grade)

    def list_runs(self) -> list[dict[str, Any]]:
        return [{**run, "summary": self.store.summary(run["id"])} for run in self.store.list_runs()]

    def get_run(self, run_id: str) -> dict[str, Any]:
        run = self.store.get_run(run_id)
        return {**run, "summary": self.store.summary(run_id),
            "attempts": [a.model_dump(mode="json") for a in self.store.list_attempts(run_id)],
            "grades": [g.model_dump(mode="json") for g in self.store.list_grades(run_id)],
            "budget": self.ledger.campaign_summary(run["campaign_id"]),
            "logs": [str(path) for path in (self.data_dir / "logs" / run_id).rglob("*.eval")],
            "viewer_url": self.viewer_url, "viewer_command": f"inspect view --log-dir {self.data_dir / 'logs' / run_id}"}

    def cancel(self, run_id: str) -> dict[str, Any]:
        self.store.request_cancel(run_id)
        return self.get_run(run_id)

    def resume(self, run_id: str, background: bool = True) -> dict[str, Any]:
        from .packs import build_task
        lock = self._acquire()
        try:
            run = self.store.get_run(run_id)
            if run["read_only"] or run["status"] in {"running", "pending", "completed"}:
                raise ValueError("Only interrupted, failed, cancelled or budget-stopped mutable runs can resume")
            config = RunConfig.model_validate(run["config"])
            current = self._config(config)
            if current.provider_config != config.provider_config:
                raise ValueError("Registered task/provider settings changed; restore them or start a new run")
            check = self.preflight(config)
            if not check["ok"]:
                raise ValueError("; ".join(check["errors"]))
            task = build_task(config.model_copy(update={"metadata": {**config.metadata, "full_dataset": False}}), data_dir=self.data_dir)
            self.store.update_run(run_id, "pending")
        except BaseException:
            self._release(lock)
            raise
        self._launch(run_id, task, lock, background)
        return self.get_run(run_id)

    def grade(self, run_id: str, judge_profile: str | None = None, background: bool = True) -> dict[str, Any]:
        lock = self._acquire()
        try:
            run = self.store.get_run(run_id)
            if run["read_only"] or run["status"] in {"running", "pending"}:
                raise ValueError("Cannot regrade active or imported read-only runs")
            config = RunConfig.model_validate(run["config"])
            if self._config(config).provider_config != config.provider_config:
                raise ValueError("Registered task/provider settings changed; restore them before regrading")
            if judge_profile and judge_profile != config.judge_profile_id:
                raise ValueError("Regrading retains the saved judge profile; create a separate comparison for a different judge")
            previous_status = run["status"]
            # Persist an active state before returning control to the browser.
            # A background thread may not be scheduled before get_run returns.
            self.store.update_run(run_id, "running")
        except BaseException:
            self._release(lock)
            raise
        self._launch(run_id, None, lock, background, grade_only=True, previous_status=previous_status)
        return self.get_run(run_id)

    def _grade_run(self, run_id: str, previous_status: str | None = None) -> None:
        run = self.store.get_run(run_id)
        config = RunConfig.model_validate(run["config"])
        previous_status = previous_status or run["status"]
        # grade() has already set running. Do not repeat that transition here:
        # it would clear cancellation requested before the worker started.
        if run["status"] != "running":
            self.store.update_run(run_id, "running")
        latest = {a.rollout_id: a for a in self.store.list_attempts(run_id)}
        for attempt in latest.values():
            if self.store.cancel_requested(run_id):
                self.store.update_run(run_id, "cancelled")
                return
            if attempt.status == "completed":
                if config.judge_profile_id:
                    self._judge_attempt(attempt, config)
                else:
                    self._save_native_grade(attempt, config, attempt.usage.get("native_scores", {}))
        self.store.update_run(run_id, "cancelled" if self.store.cancel_requested(run_id) else previous_status)

    def prepare(self, pack_ids: list[str] | None = None, *, manifest: str | Path | None = None, verifier: bool = False) -> dict[str, Any]:
        lock = self._acquire()
        try:
            from .preparation import prepare_assets
            result: dict[str, Any] = {}
            if manifest:
                from .packs import register_pack
                pack = register_pack(Path(manifest), self.data_dir)
                result["registered_pack"] = pack.model_dump(mode="json")
            result["assets"] = prepare_assets(pack_ids or ["t1"], self.data_dir)
            if verifier:
                from .verifier import build_verifier_image
                result["verifier"] = build_verifier_image()
                destination = self.data_dir / "prepared-verifier.json"
                destination.write_text(json.dumps(result["verifier"], indent=2))
            return result
        finally:
            self._release(lock)

    def export_bundle(self, run_id: str, path: str | Path | None = None) -> Path:
        from .bundles import export_bundle
        return export_bundle(self.store, run_id, path)

    def import_bundle(self, path: str | Path) -> dict[str, Any]:
        from .bundles import import_bundle
        return self.get_run(import_bundle(self.store, path)["id"])

    def import_t2(self, path: str | Path, **kwargs: Any) -> dict[str, Any]:
        from .verifier import load_submission, verify_submission
        lock = self._acquire()
        run = None
        attempt = None
        try:
            submission = load_submission(path)
            manifest = submission.manifest
            evidence_class = "simulation" if manifest["provenance"]["kind"] == "simulation" else "imported"
            config = RunConfig(pack_id="t2", provider_id="imported", judge_profile_id="trusted-tests", repeats=1,
                sample_ids=["t2-import"], task_revision="2", evidence_class=evidence_class,
                fixture_digest=manifest["fixture_digest"], rubric_id="t2-trusted-tests-v2",
                metadata={"provenance": manifest["provenance"]})
            run = self.store.create_run(config)
            self.store.update_run(run["id"], "running")
            attempt = self.store.create_attempt(run["id"], "t2-import",
                artifact_digests={**submission.digests, "fixture": manifest["fixture_digest"]})
            artifact_dir = self.data_dir / "artifacts" / run["id"] / "submission"
            artifact_dir.mkdir(parents=True)
            # Verify the exact immutable bytes saved with the attempt. Nested
            # declared evidence is preserved, including optional Agents traces.
            raw_manifest = (Path(path) / "manifest.json").read_bytes()
            import hashlib
            if hashlib.sha256(raw_manifest).hexdigest() != submission.digests["manifest"]:
                raise ValueError("Submission manifest changed during import")
            (artifact_dir / "manifest.json").write_bytes(raw_manifest)
            for role in ("patch", "plan", "review", "trace"):
                raw = getattr(submission, role)
                if raw is not None:
                    destination = artifact_dir / manifest[role]
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(raw)
            result = verify_submission(artifact_dir, **kwargs).to_dict()
            status = "infrastructure_failure" if result["status"] == "infrastructure_failure" else "completed"
            attempt = self.store.complete_attempt(attempt.id, status, output=json.dumps(result), error=result.get("error"))
            if status == "completed":
                self.store.add_grading(attempt.id, JudgeResult(judge_id="trusted-tests", rubric_id="t2-trusted-tests-v2",
                    scores={"functionality": result["functional_score"]}, passed=result["status"] == "passed",
                    deterministic_pass=result["status"] == "passed", evidence_class=evidence_class, metadata=result))
            self.store.update_run(run["id"], status, error=result.get("error"))
            return self.get_run(run["id"])
        except Exception as exc:
            if attempt and self.store.get_attempt(attempt.id).completed_at is None:
                self.store.complete_attempt(attempt.id, "infrastructure_failure", error=str(exc))
            if run:
                self.store.update_run(run["id"], "infrastructure_failure", error=str(exc))
            raise
        finally:
            self._release(lock)
