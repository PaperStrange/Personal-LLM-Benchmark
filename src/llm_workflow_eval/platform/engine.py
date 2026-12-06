"""Inspect execution with a required, fail-closed campaign budget hook.

Only registered tasks and profiles enter this adapter. No response replay or
provider/sample retries are enabled. Reservations survive ambiguous failures.
"""
from __future__ import annotations

import asyncio
import contextvars
import contextlib
import sys
import json
import math
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from inspect_ai import eval_async
from inspect_ai.hooks import Hooks, hooks
from inspect_ai.model import GenerateConfig, get_model
from inspect_ai.util import LimitExceededError

from .budget import TokenRequest, complimentary_basis, complimentary_quota
from .contracts import ProviderProfile, RunConfig
from .judges import cost_basis, price_source, reported_cost, reported_tokens


@dataclass
class RequestContext:
    ledger: Any
    campaign_id: str
    attempt_id: str
    profile: ProviderProfile
    config: RunConfig
    cancelled: Callable[[], bool]
    reservation: str | None = None
    reservations: list[str] = field(default_factory=list)
    calls: int = 0
    usage: dict[str, Any] = field(default_factory=dict)
    stopped: str | None = None
    stop_reason: str | None = None
    samples: list[Any] = field(default_factory=list)


_ACTIVE: contextvars.ContextVar[RequestContext | None] = contextvars.ContextVar("llm_bench_request", default=None)
_HOOK: Hooks | None = None


def _stop(ctx: RequestContext, message: str, kind: str = "budget_stopped") -> None:
    ctx.stopped = kind
    ctx.stop_reason = message
    raise LimitExceededError("cost" if kind == "budget_stopped" else "operator", value=0, limit=0, message=message)


def request_bound(profile: ProviderProfile, config: RunConfig) -> float:
    """A registered profile must explicitly attest bounded paid semantics."""
    if not profile.paid:
        return 0.0
    if profile.input_price_per_million is None or profile.output_price_per_million is None:
        raise ValueError("paid profiles require known input and output pricing")
    if profile.metadata.get("bounded_request") is not True:
        raise ValueError("paid profile must declare bounded_request after verifying provider limits")
    if profile.kind == "api":
        price_source(profile)
    complimentary_quota(profile)
    input_rates = [profile.input_price_per_million]
    for field in ("cached_input_price_per_million", "cache_write_price_per_million"):
        if field in profile.metadata:
            rate = profile.metadata[field]
            if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not math.isfinite(rate) or rate < 0:
                raise ValueError(f"{field} must be a finite nonnegative rate")
            input_rates.append(float(rate))
    amount = (profile.max_input_tokens * max(input_rates) + config.max_tokens * profile.output_price_per_million) / 1_000_000
    explicit = profile.metadata.get("max_request_cost_usd")
    if explicit is not None:
        if not isinstance(explicit, (int, float)) or not math.isfinite(explicit) or explicit < amount:
            raise ValueError("max_request_cost_usd must cover the configured token bound")
        amount = float(explicit)
    return amount


@hooks(name="llm_bench_budget", description="Required atomic campaign reservation before every model dispatch")
class CampaignBudgetHook(Hooks):
    def __init__(self) -> None:
        global _HOOK
        _HOOK = self

    async def on_before_model_generate(self, data: Any) -> None:
        ctx = _ACTIVE.get()
        if ctx is None:
            return
        try:
            if ctx.cancelled():
                _stop(ctx, "Cancellation requested", "cancelled")
            if ctx.reservation is not None:
                _stop(ctx, "Concurrent or repeated unaccounted model request")
            if data.cache not in (None, False) or data.config.max_retries != 0:
                _stop(ctx, "Replay and automatic retries are disabled")
            if data.model_name != ctx.profile.model:
                _stop(ctx, "Model differs from the registered priced profile", "infrastructure_failure")
            if data.config.max_tokens is None or data.config.max_tokens > ctx.config.max_tokens:
                _stop(ctx, "Generation exceeds the registered output-token bound", "infrastructure_failure")
            if data.tools:
                _stop(ctx, "Tools are not enabled for the registered single-generation packs", "infrastructure_failure")
            # Conservative bound for supported text-only tasks. The profile's
            # declared input bound includes protocol and provider overhead.
            encoded = json.dumps([m.model_dump(mode="json") for m in data.input], ensure_ascii=False).encode()
            if len(encoded) + 256 > ctx.profile.max_input_tokens:
                _stop(ctx, "Input exceeds the registered conservative token bound", "infrastructure_failure")
            amount = request_bound(ctx.profile, ctx.config)
            # complimentary 请求预留 token 上限（输入上限加 max_tokens）而不预留金额
            quota = complimentary_quota(ctx.profile)
            tokens = (TokenRequest(quota[0], quota[1], ctx.profile.id, ctx.profile.max_input_tokens + ctx.config.max_tokens,
                                   ctx.config.timeout_seconds) if quota else None)
            reservation = ctx.ledger.reserve(ctx.campaign_id, 0.0 if quota else amount, kind="candidate", attempt_id=ctx.attempt_id,
                                             metadata={"model": ctx.profile.model, "max_tokens": ctx.config.max_tokens}, tokens=tokens)
            ctx.reservation = reservation
            ctx.reservations.append(reservation)
            # Mark before returning to Inspect. If transport outcome is unknown
            # this reservation must never be released by recovery.
            ctx.ledger.mark_dispatched(reservation)
            ctx.calls += 1
        except LimitExceededError:
            raise
        except Exception as exc:
            _stop(ctx, f"Budget authorization failed: {type(exc).__name__}: {exc}")

    async def on_sample_end(self, data: Any) -> None:
        ctx = _ACTIVE.get()
        if ctx is not None:
            ctx.samples.append(data.sample.model_copy(deep=True))

    async def on_model_retry(self, data: Any) -> None:
        ctx = _ACTIVE.get()
        if ctx is not None:
            _stop(ctx, "Automatic provider retries are prohibited")

    async def on_model_usage(self, data: Any) -> None:
        ctx = _ACTIVE.get()
        if ctx is None:
            return
        try:
            if ctx.reservation is None:
                _stop(ctx, "Provider usage arrived without a reservation")
            usage = data.usage.model_dump(mode="json")
            ctx.usage.setdefault("provider_usage", []).append(usage)
            quota = complimentary_quota(ctx.profile)
            used = None
            if not ctx.profile.paid:
                cost = 0.0
            else:
                # Inspect ModelUsage.input_tokens explicitly EXCLUDES cached
                # reads/writes. The shared SDK pricing helper expects an
                # inclusive input total, so normalize without double-counting.
                cached = usage.get("input_tokens_cache_read") or 0
                written = usage.get("input_tokens_cache_write") or 0
                inclusive = {"input_tokens": usage["input_tokens"] + cached + written, "output_tokens": usage["output_tokens"],
                             "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written}}
                cost = reported_cost(ctx.profile, inclusive)
                used = reported_tokens(inclusive) if quota else None
            # complimentary 请求以 $0 与报告的 token 数结算；list price 只作记录
            ctx.ledger.settle(ctx.reservation, 0.0 if quota else cost, tokens=used)
            ctx.reservation = None
            for key in ("input_tokens", "output_tokens", "total_tokens"):
                ctx.usage[key] = ctx.usage.get(key, 0) + (usage.get(key) or 0)
            ctx.usage["api_cost_usd"] = ctx.usage.get("api_cost_usd", 0) + (0.0 if quota else cost)
            ctx.usage["compute_cost_usd"] = None
            if quota:
                ctx.usage["list_price_usd"] = ctx.usage.get("list_price_usd", 0) + cost
                ctx.usage["complimentary_quota"] = quota[0]
                ctx.usage["cost_basis"] = complimentary_basis(ctx.usage["list_price_usd"])
            else:
                ctx.usage["cost_basis"] = cost_basis(ctx.profile)
        except LimitExceededError:
            raise
        except Exception as exc:
            if ctx.reservation:
                try:
                    ctx.ledger.mark_uncertain(ctx.reservation, str(exc))
                except Exception:
                    pass
            ctx.usage.update(api_cost_usd=None, cost_status="uncertain")
            _stop(ctx, f"Usage accounting failed: {type(exc).__name__}: {exc}", "infrastructure_failure")


def require_budget_hook() -> None:
    """Verify the subscriber itself, rather than assuming module import worked."""
    from inspect_ai._util.registry import registry_find
    registered = registry_find(lambda entry: entry.type == "hooks")
    if _HOOK is None or _HOOK not in registered or not _HOOK.enabled():
        raise RuntimeError("required llm-bench budget hook is not registered")


async def _evaluate(task: Any, sample_id: Any, profile: ProviderProfile, config: RunConfig,
                    log_dir: Path, ctx: RequestContext) -> list[Any]:
    # profile 可以声明 temperature 与 seed（例如本地模型的确定性生成）；未声明时使用 provider 默认值
    model = get_model(profile.model, base_url=profile.base_url,
                      api_key=os.environ.get(profile.api_key_env) if profile.api_key_env else None,
                      config=GenerateConfig(max_tokens=config.max_tokens, max_retries=0, max_connections=1,
                                            timeout=math.ceil(config.timeout_seconds), cache=False,
                                            temperature=profile.metadata.get("temperature"), seed=profile.metadata.get("seed")),
                      memoize=False)
    token = _ACTIVE.set(ctx)
    try:
        future = asyncio.create_task(eval_async(task, model=model, sample_id=[sample_id], epochs=1,
            max_samples=1, max_tasks=1, max_connections=1, retry_on_error=0,
            max_retries=0, cache=False, log_dir=str(log_dir),
            log_samples=True, log_model_api=True, log_realtime=True, fail_on_error=False,
            score_on_error=False, timeout=math.ceil(config.timeout_seconds),
            time_limit=math.ceil(config.timeout_seconds), max_tokens=config.max_tokens,
            metadata={"campaign_id": ctx.campaign_id, "attempt_id": ctx.attempt_id},
            ctl_server=False, checkpoint=False))
        while not future.done():
            if ctx.cancelled():
                ctx.stopped = "cancelled"
                future.cancel()
                break
            await asyncio.sleep(0.1)
        return await future
    finally:
        _ACTIVE.reset(token)
        try:
            await model.aclose()
        except (AttributeError, Exception):
            pass


def attempt_status(sample: Any, *, stopped: bool) -> tuple[str, str | None]:
    # 由一个 Inspect EvalSample 得到 attempt 的 (status, error)；外部停止原因（预算、取消）由调用方覆盖
    if sample.limit and not stopped:
        return "candidate_failure", f"Execution limit: {sample.limit.type}"
    if sample.error:
        return "infrastructure_failure", sample.error.message
    # 回答在输出上限处停止即被截断：内容不完整，计为候选失败；没有 choice 的 output 表示请求未产生回答
    if sample.output and sample.output.choices and sample.output.stop_reason == "max_tokens":
        return "candidate_failure", "Output truncated at max_tokens"
    return "completed", None


def execute_sample(task: Any, sample_id: Any, *, profile: ProviderProfile, config: RunConfig,
                   ledger: Any, campaign_id: str, attempt_id: str, log_dir: Path,
                   cancelled: Callable[[], bool]) -> dict[str, Any]:
    require_budget_hook()
    from inspect_ai.util._display import init_display_type
    init_display_type("none")
    log_dir.mkdir(parents=True, exist_ok=True)
    ctx = RequestContext(ledger, campaign_id, attempt_id, profile, config, cancelled)
    started = time.monotonic()
    result: dict[str, Any] = {"status": "infrastructure_failure", "output": "", "scores": {}, "error": None}
    environment = {key: os.environ.get(key) for key in ("XDG_DATA_HOME", "XDG_CACHE_HOME")}
    state_dir = log_dir.parents[2] / "runtime"
    os.environ["XDG_DATA_HOME"] = str(state_dir / "data")
    os.environ["XDG_CACHE_HOME"] = str(state_dir / "cache")
    try:
        with contextlib.redirect_stdout(sys.stderr):
            logs = asyncio.run(_evaluate(task, sample_id, profile, config, log_dir, ctx))
        samples = ctx.samples
        if samples:
            sample = samples[0]
            result["output"] = sample.output.completion if sample.output else ""
            result["scores"] = {name: score.model_dump(mode="json") for name, score in (sample.scores or {}).items()}
            result["status"], result["error"] = attempt_status(sample, stopped=bool(ctx.stopped))
        else:
            result["error"] = next((log.error.message for log in logs if log.error), "Inspect returned no completed sample")
        if ctx.stopped:
            result["status"] = ctx.stopped
            result["error"] = ctx.stop_reason or result["error"] or "Execution stopped before further dispatch"
    except (asyncio.CancelledError, KeyboardInterrupt):
        result.update(status="cancelled", error="Cancellation requested")
    except Exception as exc:
        result.update(status=ctx.stopped or "infrastructure_failure", error=f"{type(exc).__name__}: {exc}")
    finally:
        for key, value in environment.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        if ctx.reservation:
            if result["status"] == "completed":
                result.update(status="infrastructure_failure", error="Provider returned no authoritative usage; reservation remains uncertain")
            try:
                ledger.mark_uncertain(ctx.reservation, result.get("error") or "No authoritative usage received")
            except Exception:
                result.update(status="infrastructure_failure", error="Could not persist uncertain budget reservation")
        result["usage"] = {**ctx.usage, "wall_time_s": time.monotonic() - started, "requests": ctx.calls,
                           "reservation_ids": ctx.reservations}
        result["logs"] = [str(path) for path in log_dir.glob("*.eval")]
    return result
