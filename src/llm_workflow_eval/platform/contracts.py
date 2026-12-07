"""Versioned data contracts shared by the CLI, browser and execution adapters."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return uuid4().hex


def validate_id(value: str) -> str:
    import re
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("IDs must be canonical 32-character hexadecimal safe opaque identifiers")
    return value


def digest(value: Any) -> str:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    if isinstance(value, bytes):
        encoded = value
    else:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    schema_version: Literal[1] = 1


class TaskPack(Contract):
    id: str = Field(min_length=1)
    name: str
    revision: str
    kind: Literal["t1", "t2", "academic", "archive"]
    description: str = ""
    prompt: str = ""
    fixture_files: list[str] = Field(default_factory=list)
    fixture_digest: str = ""
    sample_ids: list[str] = Field(default_factory=list)
    scorer_id: str = "deterministic"
    rubric_id: str = "none"
    rubric_revision: str = "1"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("fixture_files")
    @classmethod
    def relative_files(cls, files: list[str]) -> list[str]:
        from pathlib import PurePosixPath
        for name in files:
            path = PurePosixPath(name)
            if not name or path.is_absolute() or ".." in path.parts or "\\" in name:
                raise ValueError("fixture files must be relative paths without traversal")
        if len(files) != len(set(files)):
            raise ValueError("fixture files must be unique")
        return files


class ProviderProfile(Contract):
    id: str = Field(min_length=1)
    model: str = Field(min_length=1)
    kind: Literal["local", "api"] = "local"
    base_url: str | None = None
    api_key_env: str | None = None
    input_price_per_million: float | None = Field(default=None, ge=0)
    output_price_per_million: float | None = Field(default=None, ge=0)
    max_input_tokens: int = Field(default=32768, gt=0)
    offline: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("model")
    @classmethod
    def real_model(cls, model: str) -> str:
        # 只登记真实模型；Inspect 的 mockllm 不是模型
        if model.startswith("mockllm/"):
            raise ValueError("Inspect mockllm models cannot be registered; register a local or API model")
        return model

    @field_validator("api_key_env")
    @classmethod
    def environment_reference(cls, name: str | None) -> str | None:
        import re
        if name is not None and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError("api_key_env must name an environment variable")
        return name

    @property
    def paid(self) -> bool:
        # 有 API 费用的 profile：api 类型，或登记了价格的本地 profile
        return self.kind == "api" or self.input_price_per_million is not None or self.output_price_per_million is not None

    def local_endpoint(self) -> Any:
        # 本地 profile 只允许回环地址上的 OpenAI 兼容端点，路径以 /v1 结尾（例如 http://127.0.0.1:11434/v1）
        from urllib.parse import urlparse
        endpoint = urlparse(self.base_url or "")
        if endpoint.scheme not in ("http", "https") or endpoint.hostname not in ("localhost", "127.0.0.1", "::1") \
                or not endpoint.path.endswith("/v1"):
            raise ValueError(f"Local profile {self.id} requires an explicit loopback HTTP endpoint ending in /v1")
        return endpoint


# authored：人工写作的 control 文本（judge qualification 的输入），不是 candidate 的输出
EvidenceClass = Literal["real", "simulation", "imported", "historical", "experimental", "authored"]


class RunConfig(Contract):
    pack_id: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    judge_profile_id: str | None = None
    mode: Literal["online", "offline"] = "online"
    sample_ids: list[str] = Field(default_factory=list)
    repeats: int = Field(default=3, ge=1, le=100)
    max_tokens: int = Field(default=2048, ge=1, le=1000000)
    timeout_seconds: float = Field(default=120, gt=0, le=86400)
    budget_usd: float = Field(default=25, ge=0)
    seed: int = 0
    task_revision: str = "1"
    fixture_digest: str = ""
    harness_revision: str = "inspect-v1"
    rubric_id: str = "none"
    rubric_revision: str = "1"
    evidence_class: EvidenceClass = "real"
    provider_config: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("sample_ids")
    @classmethod
    def unique_samples(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("sample IDs must be unique")
        return value

    @property
    def cohort_digest(self) -> str:
        """Every dimension affecting interpretation participates in comparisons."""
        return digest({key: value for key, value in self.model_dump(mode="json").items()
                       if key not in {"budget_usd", "repeats", "metadata"}})


AttemptStatus = Literal["pending", "running", "completed", "failed", "cancelled", "interrupted",
                        "candidate_failure", "infrastructure_failure", "budget_stopped"]


class AttemptRecord(Contract):
    id: str = Field(default_factory=new_id)
    run_id: str
    campaign_id: str
    rollout_id: str
    parent_attempt_id: str | None = None
    sample_id: str
    repeat_index: int = Field(default=0, ge=0)
    status: AttemptStatus = "running"
    created_at: str = Field(default_factory=utc_now)
    completed_at: str | None = None
    artifact_digests: dict[str, str] = Field(default_factory=dict)
    config_digest: str
    output: str = ""
    error: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id", "run_id", "campaign_id", "rollout_id")
    @classmethod
    def safe_identity(cls, value: str) -> str:
        return validate_id(value)

    @field_validator("parent_attempt_id")
    @classmethod
    def safe_parent(cls, value: str | None) -> str | None:
        return validate_id(value) if value is not None else None


class JudgeResult(Contract):
    grading_id: str = Field(default_factory=new_id)
    attempt_id: str = ""
    rollout_id: str = ""
    created_at: str = Field(default_factory=utc_now)
    judge_id: str = "deterministic"
    rubric_id: str = "none"
    rubric_revision: str = "1"
    # infrastructure_failure：judge 请求未得到可解析的回答（连接、超时、provider 拒绝请求字段）；failed 保留给此前写入的记录
    status: Literal["completed", "unavailable", "failed", "infrastructure_failure"] = "completed"
    scores: dict[str, float | None] = Field(default_factory=dict)
    passed: bool | None = None
    deterministic_pass: bool | None = None
    raw_response: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    evidence_class: EvidenceClass = "real"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("grading_id")
    @classmethod
    def safe_grading_id(cls, value: str) -> str:
        return validate_id(value)

    @field_validator("attempt_id", "rollout_id")
    @classmethod
    def safe_source_id(cls, value: str) -> str:
        return validate_id(value) if value else value

    @model_validator(mode="after")
    def failed_gate_cannot_pass(self) -> "JudgeResult":
        if self.deterministic_pass is False and self.passed is True:
            raise ValueError("a failed deterministic gate cannot produce a passing result")
        if self.status != "completed" and self.passed is True:
            raise ValueError("an unavailable or failed grade cannot pass")
        return self


class JudgeQualification(Contract):
    # 一个 judge profile 在一个 pack 的 controls 上的 qualification 结果；写入一次，preflight 按四个 digest 匹配
    id: str = Field(default_factory=new_id)
    pack_id: str
    profile_id: str
    profile_digest: str
    adapter_revision: str
    rubric_id: str
    rubric_revision: str
    rubric_digest: str
    controls_digest: str
    checks_revision: str
    run_id: str
    campaign_id: str
    # qualified / disqualified 是 verdict；infrastructure_failure 与 budget_stopped 没有 verdict
    status: Literal["qualified", "disqualified", "infrastructure_failure", "budget_stopped"]
    checks: list[dict[str, Any]] = Field(default_factory=list)
    grading_ids: list[str] = Field(default_factory=list)
    error: str | None = None
    api_cost_usd: float | None = None
    created_at: str = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("id", "run_id", "campaign_id")
    @classmethod
    def safe_identity(cls, value: str) -> str:
        return validate_id(value)


def require_compatible(configs: list[RunConfig]) -> str:
    if not configs:
        raise ValueError("at least one comparison configuration is required")
    cohorts = {config.cohort_digest for config in configs}
    if len(cohorts) != 1:
        raise ValueError("incompatible comparison groups: task, fixture, model, harness, rubric, judge and evidence must match")
    return next(iter(cohorts))
