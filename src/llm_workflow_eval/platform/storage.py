"""Durable run state with explicit attempts, grading identities and archival imports."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .contracts import AttemptRecord, JudgeQualification, JudgeResult, RunConfig, digest, new_id, utc_now, validate_id

TERMINAL = {"completed", "failed", "cancelled", "interrupted", "candidate_failure", "infrastructure_failure", "budget_stopped"}
RUN_STATUSES = TERMINAL | {"pending", "running"}


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class Store:
    def __init__(self, root: str | Path):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / "benchmark.sqlite3"
        with self.connection() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY, budget_nanos INTEGER NOT NULL CHECK(budget_nanos>=0),
                    created_at TEXT NOT NULL, read_only INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES campaigns(id),
                    config TEXT NOT NULL, config_digest TEXT NOT NULL, status TEXT NOT NULL,
                    cancel_requested INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL, error TEXT, read_only INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS attempts (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                    rollout_id TEXT NOT NULL, sample_id TEXT NOT NULL, repeat_index INTEGER NOT NULL,
                    record TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS attempts_run ON attempts(run_id);
                CREATE TABLE IF NOT EXISTS grades (
                    id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                    attempt_id TEXT NOT NULL REFERENCES attempts(id), rollout_id TEXT NOT NULL,
                    record TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS grades_run ON grades(run_id);
                CREATE TABLE IF NOT EXISTS reservations (
                    id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL REFERENCES campaigns(id),
                    amount_nanos INTEGER NOT NULL CHECK(amount_nanos>=0), actual_nanos INTEGER,
                    status TEXT NOT NULL, kind TEXT NOT NULL, attempt_id TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL,
                    error TEXT);
                CREATE INDEX IF NOT EXISTS reservations_campaign ON reservations(campaign_id);
                CREATE TABLE IF NOT EXISTS judge_qualifications (
                    id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, pack_id TEXT NOT NULL, run_id TEXT NOT NULL,
                    status TEXT NOT NULL, created_at TEXT NOT NULL, record TEXT NOT NULL);
            """)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _run(row: sqlite3.Row | None) -> dict[str, Any]:
        if row is None:
            raise KeyError("run not found")
        result = dict(row)
        result["config"] = json.loads(result["config"])
        result["cancel_requested"] = bool(result["cancel_requested"])
        result["read_only"] = bool(result["read_only"])
        return result

    @staticmethod
    def _mutable(conn: sqlite3.Connection, run_id: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        if row["read_only"]:
            raise ValueError("imported archive is read-only")
        return row

    def _write_once(self, path: Path, value: Any) -> None:
        import os
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.parent / f".{path.name}.{new_id()}.tmp"
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                stream.write(_json(value))
                stream.flush()
                os.fsync(stream.fileno())
            # A hard-link publishes a fully fsynced file atomically and fails if
            # the immutable destination already exists (unlike os.replace).
            os.link(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            temporary.unlink(missing_ok=True)

    def create_run(self, config: RunConfig | dict[str, Any], campaign_id: str | None = None) -> dict[str, Any]:
        from .budget import usd_to_nanos
        config = RunConfig.model_validate(config)
        run_id, now = new_id(), utc_now()
        campaign_id = validate_id(campaign_id) if campaign_id else new_id()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            campaign = conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if campaign is None:
                conn.execute("INSERT INTO campaigns VALUES (?,?,?,0)",
                             (campaign_id, usd_to_nanos(config.budget_usd), now))
            elif campaign["read_only"] or campaign["budget_nanos"] != usd_to_nanos(config.budget_usd):
                raise ValueError("campaign budget is immutable; imported campaigns cannot execute")
            conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,0,?,?,NULL,0)",
                         (run_id, campaign_id, _json(config.model_dump(mode="json")), digest(config), "pending", now, now))
            self._write_once(self.root / "runs" / run_id / "config.json", config.model_dump(mode="json"))
        return self.get_run(run_id)

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self.connection() as conn:
            return self._run(conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())

    def list_runs(self) -> list[dict[str, Any]]:
        with self.connection() as conn:
            return [self._run(row) for row in conn.execute("SELECT * FROM runs ORDER BY created_at DESC")]

    def update_run(self, run_id: str, status: str, error: str | None = None) -> dict[str, Any]:
        if status not in RUN_STATUSES:
            raise ValueError("unknown run status")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._mutable(conn, run_id)
            if row["status"] == "completed" and status not in {"completed", "running"}:
                raise ValueError("completed runs cannot be rewritten as failures")
            conn.execute("UPDATE runs SET status=?,error=?,updated_at=?,cancel_requested=CASE WHEN ?='running' THEN 0 ELSE cancel_requested END WHERE id=?",
                         (status, error, utc_now(), status, run_id))
        return self.get_run(run_id)

    def request_cancel(self, run_id: str) -> dict[str, Any]:
        with self.connection() as conn:
            self._mutable(conn, run_id)
            conn.execute("UPDATE runs SET cancel_requested=1,updated_at=? WHERE id=?", (utc_now(), run_id))
        return self.get_run(run_id)

    def cancel_requested(self, run_id: str) -> bool:
        return bool(self.get_run(run_id)["cancel_requested"])

    def create_attempt(self, run_id: str, sample_id: str, repeat_index: int = 0,
                       rollout_id: str | None = None, parent_attempt_id: str | None = None,
                       artifact_digests: dict[str, str] | None = None) -> AttemptRecord:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            run = self._mutable(conn, run_id)
            previous = conn.execute("SELECT record FROM attempts WHERE run_id=? AND sample_id=? AND repeat_index=? ORDER BY rowid DESC LIMIT 1",
                                    (run_id, sample_id, repeat_index)).fetchone()
            if previous:
                parent = AttemptRecord.model_validate_json(previous["record"])
                if parent_attempt_id != parent.id or (rollout_id and rollout_id != parent.rollout_id):
                    raise ValueError("retry must link the latest attempt and preserve rollout identity")
                if parent.status not in TERMINAL or parent.status == "completed":
                    raise ValueError("cannot retry an active or completed rollout")
                rollout_id = parent.rollout_id
            elif parent_attempt_id:
                raise ValueError("retry parent does not match sample and repeat")
            if rollout_id:
                other = conn.execute("SELECT run_id,sample_id,repeat_index FROM attempts WHERE rollout_id=? LIMIT 1", (rollout_id,)).fetchone()
                if other and (other["run_id"], other["sample_id"], other["repeat_index"]) != (run_id, sample_id, repeat_index):
                    raise ValueError("rollout identity already belongs to another execution")
            record = AttemptRecord(run_id=run_id, campaign_id=run["campaign_id"], rollout_id=rollout_id or new_id(),
                                   parent_attempt_id=parent_attempt_id, sample_id=sample_id, repeat_index=repeat_index,
                                   artifact_digests=artifact_digests or {}, config_digest=run["config_digest"])
            self._write_once(self.root / "runs" / run_id / "attempts" / record.id / "attempt.json", record.model_dump(mode="json"))
            conn.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?)", (record.id, run_id, record.rollout_id, sample_id, repeat_index, record.model_dump_json()))
        return record

    def get_attempt(self, attempt_id: str) -> AttemptRecord:
        with self.connection() as conn:
            row = conn.execute("SELECT record FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if row is None:
                raise KeyError(attempt_id)
            return AttemptRecord.model_validate_json(row["record"])

    def list_attempts(self, run_id: str) -> list[AttemptRecord]:
        self.get_run(run_id)
        with self.connection() as conn:
            return [AttemptRecord.model_validate_json(row["record"]) for row in
                    conn.execute("SELECT record FROM attempts WHERE run_id=? ORDER BY rowid", (run_id,))]

    def complete_attempt(self, attempt_id: str, status: str, output: str = "", error: str | None = None,
                         usage: dict[str, Any] | None = None) -> AttemptRecord:
        if status not in TERMINAL:
            raise ValueError("completion requires a terminal attempt status")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT record FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if row is None:
                raise KeyError(attempt_id)
            prior = AttemptRecord.model_validate_json(row["record"])
            self._mutable(conn, prior.run_id)
            if prior.completed_at is not None:
                raise ValueError("attempt completion is immutable")
            completion_path = self.root / "runs" / prior.run_id / "attempts" / prior.id / "completion.json"
            if completion_path.exists():
                # A crash may happen after fsync but before SQLite commit. The immutable,
                # complete disk record is authoritative after validating its source identity.
                record = AttemptRecord.model_validate_json(completion_path.read_text(encoding="utf-8"))
                identity_fields = ("id", "run_id", "campaign_id", "rollout_id", "parent_attempt_id",
                                   "sample_id", "repeat_index", "created_at", "artifact_digests", "config_digest")
                if (any(getattr(record, key) != getattr(prior, key) for key in identity_fields)
                        or record.status not in TERMINAL or record.completed_at is None):
                    raise ValueError("orphan completion has invalid source identity")
            else:
                record = AttemptRecord.model_validate({**prior.model_dump(), "status": status, "output": output,
                                                       "error": error, "usage": usage or {}, "completed_at": utc_now()})
                self._write_once(completion_path, record.model_dump(mode="json"))
            conn.execute("UPDATE attempts SET record=? WHERE id=?", (record.model_dump_json(), attempt_id))
        return record

    def add_grading(self, attempt_id: str, result: JudgeResult | dict[str, Any]) -> JudgeResult:
        result = JudgeResult.model_validate(result)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT record FROM attempts WHERE id=?", (attempt_id,)).fetchone()
            if row is None:
                raise KeyError(attempt_id)
            attempt = AttemptRecord.model_validate_json(row["record"])
            run = self._mutable(conn, attempt.run_id)
            if attempt.status != "completed":
                raise ValueError("only completed candidate evidence can be graded")
            if result.attempt_id and result.attempt_id != attempt.id or result.rollout_id and result.rollout_id != attempt.rollout_id:
                raise ValueError("grading identity does not match source evidence")
            config = RunConfig.model_validate_json(run["config"])
            if result.evidence_class != config.evidence_class:
                raise ValueError("grading evidence class must match run provenance")
            if (result.rubric_id, result.rubric_revision) != (config.rubric_id, config.rubric_revision):
                raise ValueError("grading rubric must match the pinned run cohort")
            if result.judge_id not in {"deterministic", config.judge_profile_id}:
                raise ValueError("grading judge must match the pinned run cohort")
            result = JudgeResult.model_validate({**result.model_dump(), "attempt_id": attempt.id, "rollout_id": attempt.rollout_id})
            prior_grade = conn.execute("SELECT record FROM grades WHERE id=?", (result.grading_id,)).fetchone()
            if prior_grade:
                if JudgeResult.model_validate_json(prior_grade["record"]) != result:
                    raise ValueError("grading identity already contains different evidence")
                return result
            grade_path = self.root / "runs" / attempt.run_id / "gradings" / f"{result.grading_id}.json"
            if grade_path.exists():
                if JudgeResult.model_validate_json(grade_path.read_text(encoding="utf-8")) != result:
                    raise ValueError("orphan grading contains different evidence")
            else:
                self._write_once(grade_path, result.model_dump(mode="json"))
            conn.execute("INSERT INTO grades VALUES (?,?,?,?,?)", (result.grading_id, attempt.run_id, attempt.id, attempt.rollout_id, result.model_dump_json()))
        return result

    save_grade = add_grading

    def list_grades(self, run_id: str) -> list[JudgeResult]:
        self.get_run(run_id)
        with self.connection() as conn:
            return [JudgeResult.model_validate_json(row["record"]) for row in
                    conn.execute("SELECT record FROM grades WHERE run_id=? ORDER BY rowid", (run_id,))]

    def recover_interrupted(self) -> int:
        """Call only after acquiring the application worker lock."""
        count = 0
        for run in self.list_runs():
            if run["read_only"] or run["status"] not in {"running", "pending"}:
                continue
            for attempt in self.list_attempts(run["id"]):
                if attempt.status in {"running", "pending"}:
                    self.complete_attempt(attempt.id, "interrupted", error="Application stopped before completion; explicit resume required")
            for grade_path in sorted((self.root / "runs" / run["id"] / "gradings").glob("*.json")):
                grade = JudgeResult.model_validate_json(grade_path.read_text(encoding="utf-8"))
                if grade_path.stem != grade.grading_id:
                    raise ValueError("orphan grading filename does not match identity")
                self.add_grading(grade.attempt_id, grade)
            self.update_run(run["id"], "interrupted", "Application stopped; explicit resume required")
            count += 1
        # Any request marked dispatched could have incurred a charge before the crash.
        with self.connection() as conn:
            conn.execute("UPDATE reservations SET status='uncertain',updated_at=?,error='Application interrupted during request' WHERE status='dispatched' AND campaign_id IN (SELECT id FROM campaigns WHERE read_only=0)",
                         (utc_now(),))
        return count

    def summary(self, run_id: str) -> dict[str, Any]:
        from .budget import BudgetLedger
        run = self.get_run(run_id)
        config = RunConfig.model_validate(run["config"])
        attempts = self.list_attempts(run_id)
        latest = {attempt.rollout_id: attempt for attempt in attempts}
        valid_grades = [grade for grade in self.list_grades(run_id)
                        if grade.rollout_id in latest and grade.attempt_id == latest[grade.rollout_id].id]
        native = {grade.rollout_id: grade for grade in valid_grades if grade.judge_id in {"deterministic", "trusted-tests"}}
        subjective = {grade.rollout_id: grade for grade in valid_grades if grade.judge_id not in {"deterministic", "trusted-tests"}}
        final_grades = {grade.rollout_id: grade for grade in valid_grades}
        is_t1 = config.provider_config.get("pack", {}).get("kind") == "t1" or config.pack_id in {"t1", "T1", "t1-legacy-review"}
        gates = {rid: (native.get(rid) or grade).deterministic_pass for rid, grade in final_grades.items()}
        outcomes = {}
        for rid, grade in native.items():
            outcomes[rid] = grade.passed if grade.status == "completed" else None
        if is_t1:
            # Subjective scores have no calibrated pass threshold. A judge failure must
            # not erase the independently observed structure/citation gate result.
            outcomes.update({rid: gate for rid, gate in gates.items() if gate is not None})
        completed = sum(a.status == "completed" for a in latest.values())
        failed = sum(a.status in {"failed", "candidate_failure"} for a in latest.values())
        infra = sum(a.status in {"infrastructure_failure", "interrupted"} for a in latest.values())
        scored = sum(outcome is not None for outcome in outcomes.values())
        successes = sum(outcome is True for outcome in outcomes.values())
        failures = failed + sum(outcome is False for outcome in outcomes.values())
        total = len(config.sample_ids) * config.repeats if config.sample_ids else len(latest)

        def means(records: dict[str, JudgeResult]) -> dict[str, float]:
            values: dict[str, list[float]] = {}
            for grade in records.values():
                if grade.status != "completed":
                    continue
                for name, score in grade.scores.items():
                    if score is not None:
                        values.setdefault(name, []).append(score)
            return {name: sum(scores) / len(scores) for name, scores in values.items()}

        return {"run_id": run_id, "status": run["status"], "total": total, "rollouts": len(latest),
                "attempts": len(attempts), "completed": completed, "successes": successes, "failures": failures,
                "candidate_failures": failed, "infrastructure_failures": infra,
                "judge_failures": sum(g.status in {"failed", "unavailable", "infrastructure_failure"} for g in subjective.values()),
                "budget_stopped": sum(a.status == "budget_stopped" for a in latest.values()),
                "unscored": max(0, total - scored - failed), "scored": scored,
                "coverage": (scored + failed) / total if total else 0,
                "success_rate": successes / (scored + failed) if scored + failed else None,
                "deterministic_passed": sum(gate is True for gate in gates.values()),
                "deterministic_failed": sum(gate is False for gate in gates.values()),
                "subjective_scored": sum(g.status == "completed" and any(score is not None for score in g.scores.values()) for g in subjective.values()),
                "subjective_means": means(subjective), "metrics": means(native),
                "metric_kind": "deterministic_gate" if is_t1 else "native_accuracy",
                "budget": BudgetLedger(self).campaign_summary(run["campaign_id"]),
                "evidence_class": config.evidence_class}

    def add_qualification(self, record: JudgeQualification) -> JudgeQualification:
        # 写入一次：数据库一行与 DATA_DIR/judges/<profile_id>/<id>.json；同一 ID 的不同内容被拒绝
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute("SELECT record FROM judge_qualifications WHERE id=?", (record.id,)).fetchone()
            if prior:
                if JudgeQualification.model_validate_json(prior["record"]) != record:
                    raise ValueError("qualification identity already contains a different record")
                return record
            path = self.root / "judges" / record.profile_id / f"{record.id}.json"
            if path.exists():
                if JudgeQualification.model_validate_json(path.read_text(encoding="utf-8")) != record:
                    raise ValueError("existing qualification file contains a different record")
            else:
                self._write_once(path, record.model_dump(mode="json"))
            conn.execute("INSERT INTO judge_qualifications VALUES (?,?,?,?,?,?,?)", (record.id, record.profile_id, record.pack_id,
                         record.run_id, record.status, record.created_at, record.model_dump_json()))
        return record

    def get_qualification(self, qualification_id: str) -> JudgeQualification:
        with self.connection() as conn:
            row = conn.execute("SELECT record FROM judge_qualifications WHERE id=?", (qualification_id,)).fetchone()
        if row is None:
            raise KeyError(qualification_id)
        return JudgeQualification.model_validate_json(row["record"])

    def list_qualifications(self, profile_id: str | None = None) -> list[JudgeQualification]:
        with self.connection() as conn:
            rows = conn.execute("SELECT record FROM judge_qualifications WHERE ? IS NULL OR profile_id=? ORDER BY created_at, id",
                                (profile_id, profile_id)).fetchall()
        return [JudgeQualification.model_validate_json(row["record"]) for row in rows]

    def _run_qualifications(self, run: dict[str, Any]) -> list[JudgeQualification]:
        # 一个 run 携带的 qualification：qualification run 自己的记录，以及其 judge 依据的记录
        referenced = run["config"].get("provider_config", {}).get("judge_qualification")
        with self.connection() as conn:
            rows = conn.execute("SELECT record FROM judge_qualifications WHERE run_id=? OR id=? ORDER BY created_at, id",
                                (run["id"], referenced)).fetchall()
        return [JudgeQualification.model_validate_json(row["record"]) for row in rows]

    def export_run(self, run_id: str) -> dict[str, Any]:
        run = self.get_run(run_id)
        run.pop("read_only", None)
        with self.connection() as conn:
            campaign = dict(conn.execute("SELECT * FROM campaigns WHERE id=?", (run["campaign_id"],)).fetchone())
            campaign.pop("read_only", None)
            ledger = [dict(row) for row in conn.execute("SELECT * FROM reservations WHERE campaign_id=? ORDER BY rowid", (run["campaign_id"],))]
        payload = {"schema_version": 1, "run": run, "campaign": campaign,
                   "attempts": [a.model_dump(mode="json") for a in self.list_attempts(run_id)],
                   "grades": [g.model_dump(mode="json") for g in self.list_grades(run_id)], "ledger": ledger}
        # 只有带 qualification 的 run 写出这个键，此前导出的 bundle 再导出时保持逐字节相同
        qualifications = self._run_qualifications(run)
        if qualifications:
            payload["qualifications"] = [record.model_dump(mode="json") for record in qualifications]
        return payload

    def import_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Import provenance-preserving, non-executable evidence. No file paths are trusted."""
        if payload.get("schema_version") != 1:
            raise ValueError("unsupported bundle version")
        run = dict(payload["run"])
        validate_id(run["id"])
        validate_id(run["campaign_id"])
        config = RunConfig.model_validate(run["config"])
        if digest(config) != run["config_digest"]:
            raise ValueError("configuration digest mismatch")
        campaign = dict(payload["campaign"])
        validate_id(campaign["id"])
        from .budget import usd_to_nanos
        if (type(campaign["budget_nanos"]) is not int or campaign["budget_nanos"] < 0
                or campaign["budget_nanos"] != usd_to_nanos(config.budget_usd)):
            raise ValueError("campaign budget does not match original configuration")
        if campaign["id"] != run["campaign_id"] or run["status"] not in RUN_STATUSES:
            raise ValueError("invalid campaign/run association")
        attempts = [AttemptRecord.model_validate(item) for item in payload["attempts"]]
        grades = [JudgeResult.model_validate(item) for item in payload["grades"]]
        by_id = {a.id: a for a in attempts}
        if len(by_id) != len(attempts) or len({g.grading_id for g in grades}) != len(grades):
            raise ValueError("duplicate evidence IDs")
        execution_rollouts: dict[tuple[str, int], str] = {}
        rollout_executions: dict[str, tuple[str, int]] = {}
        prior_attempts: dict[str, AttemptRecord] = {}
        for attempt in attempts:
            execution = (attempt.sample_id, attempt.repeat_index)
            if execution in execution_rollouts and execution_rollouts[execution] != attempt.rollout_id:
                raise ValueError("one sample/repeat cannot have multiple rollout identities")
            if attempt.rollout_id in rollout_executions and rollout_executions[attempt.rollout_id] != execution:
                raise ValueError("rollout identity belongs to multiple samples/repeats")
            previous = prior_attempts.get(attempt.rollout_id)
            if previous:
                if attempt.parent_attempt_id != previous.id or previous.status not in TERMINAL or previous.status == "completed":
                    raise ValueError("invalid retry chain in imported evidence")
            elif attempt.parent_attempt_id:
                raise ValueError("attempt parent must precede its retry; cycles are invalid")
            execution_rollouts[execution] = attempt.rollout_id
            rollout_executions[attempt.rollout_id] = execution
            prior_attempts[attempt.rollout_id] = attempt
            if (attempt.completed_at is None) != (attempt.status in {"pending", "running"}):
                raise ValueError("attempt completion timestamp contradicts status")
            if (attempt.run_id != run["id"] or attempt.campaign_id != campaign["id"] or attempt.config_digest != run["config_digest"]):
                raise ValueError("attempt provenance mismatch")
            if attempt.parent_attempt_id and (attempt.parent_attempt_id not in by_id or by_id[attempt.parent_attempt_id].rollout_id != attempt.rollout_id):
                raise ValueError("invalid attempt parent")
        for grade in grades:
            attempt = by_id.get(grade.attempt_id)
            if (not attempt or attempt.status != "completed" or attempt.rollout_id != grade.rollout_id
                    or grade.evidence_class != config.evidence_class
                    or (grade.rubric_id, grade.rubric_revision) != (config.rubric_id, config.rubric_revision)
                    or grade.judge_id not in {"deterministic", config.judge_profile_id}):
                raise ValueError("grading provenance mismatch")
        # bundle 携带的 qualification 必须属于这个 run，或是其配置引用的记录
        qualifications = [JudgeQualification.model_validate(item) for item in payload.get("qualifications", [])]
        referenced = config.provider_config.get("judge_qualification")
        if any(record.run_id != run["id"] and record.id != referenced for record in qualifications):
            raise ValueError("qualification provenance mismatch")
        if len({item["id"] for item in payload["ledger"]}) != len(payload["ledger"]):
            raise ValueError("duplicate reservation IDs")
        for item in payload["ledger"]:
            validate_id(item["id"])
            validate_id(item["campaign_id"])
            if item["attempt_id"] is not None:
                validate_id(item["attempt_id"])
            if (item["status"] == "settled") != (item["actual_nanos"] is not None):
                raise ValueError("ledger settlement contradicts recorded charge")
            if not isinstance(json.loads(item["metadata"]), dict):
                raise ValueError("ledger metadata must be an object")
            if item["campaign_id"] != campaign["id"] or item["status"] not in {"reserved", "dispatched", "settled", "uncertain", "released"}:
                raise ValueError("ledger provenance mismatch")
            if not isinstance(item["amount_nanos"], int) or item["amount_nanos"] < 0 or (item["actual_nanos"] is not None and (not isinstance(item["actual_nanos"], int) or item["actual_nanos"] < 0)):
                raise ValueError("invalid ledger amounts")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT id FROM runs WHERE id=?", (run["id"],)).fetchone()
            if existing:
                if digest(self.export_run(run["id"])) != digest(payload):
                    raise ValueError("existing run ID conflicts with imported evidence")
                return self.get_run(run["id"])
            if conn.execute("SELECT id FROM campaigns WHERE id=?", (campaign["id"],)).fetchone():
                raise ValueError("campaign ID already exists; refuse ambiguous ledger merge")
            conn.execute("INSERT INTO campaigns VALUES (?,?,?,1)", (campaign["id"], campaign["budget_nanos"], campaign["created_at"]))
            conn.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,1)",
                         (run["id"], campaign["id"], _json(config.model_dump(mode="json")), run["config_digest"], run["status"],
                          int(run["cancel_requested"]), run["created_at"], run["updated_at"], run["error"]))
            for attempt in attempts:
                conn.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?)", (attempt.id, run["id"], attempt.rollout_id, attempt.sample_id, attempt.repeat_index, attempt.model_dump_json()))
            for grade in grades:
                conn.execute("INSERT INTO grades VALUES (?,?,?,?,?)", (grade.grading_id, run["id"], grade.attempt_id, grade.rollout_id, grade.model_dump_json()))
            for item in payload["ledger"]:
                conn.execute("INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?,?,?,?)", tuple(item[key] for key in (
                    "id", "campaign_id", "amount_nanos", "actual_nanos", "status", "kind", "attempt_id", "created_at", "updated_at", "metadata", "error")))
        for record in qualifications:
            self.add_qualification(record)
        return self.get_run(run["id"])
