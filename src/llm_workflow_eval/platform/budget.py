"""Atomic application budget ledger. Ambiguous requests retain their reservation."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path
from typing import Any, Iterator

from .contracts import ProviderProfile, new_id, utc_now, validate_id
from .storage import Store

NANOS_PER_USD = Decimal(1000000000)


class BudgetExceeded(RuntimeError):
    """No request may be dispatched after this administrative stop."""


class UnknownCost(ValueError):
    """A paid request lacks a defensible upper cost bound."""


def usd_to_nanos(value: float | Decimal | str) -> int:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError("cost must be a finite nonnegative amount") from None
    if not amount.is_finite() or amount < 0:
        raise ValueError("cost must be a finite nonnegative amount")
    scaled = int((amount * NANOS_PER_USD).to_integral_value(rounding=ROUND_CEILING))
    if scaled > 9223372036854775807:
        raise ValueError("cost exceeds ledger storage range")
    return scaled


def nanos_to_usd(value: int) -> float:
    return float(Decimal(value) / NANOS_PER_USD)


def quote_cost(profile: ProviderProfile, input_tokens: int | None = None, output_tokens: int | None = None) -> float:
    """Reserve the provider's maximum billable input/output, never a prompt guess."""
    if not profile.paid:
        # No API charge is declared for this local profile. Compute cost remains unmeasured.
        return 0.0
    if profile.input_price_per_million is None or profile.output_price_per_million is None:
        raise UnknownCost("paid profiles require input and output pricing")
    if input_tokens is None or output_tokens is None or input_tokens <= 0 or output_tokens <= 0:
        raise UnknownCost("paid requests require positive bounded input and output tokens")
    if input_tokens > profile.max_input_tokens:
        raise UnknownCost("input bound exceeds registered provider limit")
    amount = (Decimal(str(profile.input_price_per_million)) * input_tokens +
              Decimal(str(profile.output_price_per_million)) * output_tokens) / Decimal(1000000)
    return nanos_to_usd(usd_to_nanos(amount))


def complimentary_quota(profile: ProviderProfile) -> tuple[str, int] | None:
    # 数据共享计划的 complimentary tokens：共享同一每日额度的 profile 声明同一个 complimentary_quota 名称与每日 token 数；
    # 请求按 list price 计算的金额只作记录，额度内不计费
    name = profile.metadata.get("complimentary_quota")
    daily = profile.metadata.get("complimentary_daily_tokens")
    if name is None and daily is None:
        return None
    if not isinstance(name, str) or not name.strip():
        raise ValueError(f"Profile {profile.id} requires metadata.complimentary_quota naming its shared daily quota")
    if isinstance(daily, bool) or not isinstance(daily, int) or daily <= 0:
        raise ValueError(f"Profile {profile.id} requires a positive integer metadata.complimentary_daily_tokens")
    if profile.input_price_per_million is None or profile.output_price_per_million is None:
        raise ValueError(f"Complimentary profile {profile.id} requires input and output prices for its list price")
    return name, daily


def complimentary_basis(list_price_usd: float | None) -> str:
    # list price 为 None：usage 无法定价，请求按 token 上限计入额度
    price = "unknown" if list_price_usd is None else f"${list_price_usd:.6f}"
    return f"complimentary (data sharing); list price {price}"


def quota_days(started_at: datetime, window_seconds: float) -> list[str]:
    # provider 可能在请求开始到 timeout 之间的任一时刻计入额度：跨越 00:00 UTC 的请求计入两天
    first = started_at.astimezone(timezone.utc).date()
    last = (started_at + timedelta(seconds=window_seconds)).astimezone(timezone.utc).date()
    return [(first + timedelta(days=offset)).isoformat() for offset in range((last - first).days + 1)]


@dataclass(frozen=True)
class TokenRequest:
    # 一个 complimentary 请求的 token 上限：输入上限加输出上限；window_seconds 是请求的 timeout
    quota: str
    daily_tokens: int
    profile_id: str
    bound_tokens: int
    window_seconds: float


# 每日额度只使用到这个比例：额度之外的请求按 list price 全额计费，余下的 10 % 吸收 guard 看不到的偏差
COMPLIMENTARY_SHARE = (9, 10)

ITERATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS iteration (id INTEGER PRIMARY KEY CHECK (id = 1), cap_nanos INTEGER NOT NULL,
    margin_nanos INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS external_spend (id TEXT PRIMARY KEY, amount_nanos INTEGER NOT NULL, description TEXT NOT NULL,
    evidence TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS allocations (campaign_id TEXT PRIMARY KEY, data_dir TEXT NOT NULL, amount_nanos INTEGER NOT NULL,
    overrun_nanos INTEGER NOT NULL DEFAULT 0, returned_nanos INTEGER, allocated_at TEXT NOT NULL, closed_at TEXT);
CREATE TABLE IF NOT EXISTS cap_changes (id TEXT PRIMARY KEY, previous_nanos INTEGER NOT NULL, cap_nanos INTEGER NOT NULL,
    approval TEXT NOT NULL, recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS token_reservations (reservation_id TEXT PRIMARY KEY, quota TEXT NOT NULL, daily_tokens INTEGER NOT NULL,
    campaign_id TEXT NOT NULL, profile_id TEXT NOT NULL, first_day TEXT NOT NULL, last_day TEXT NOT NULL,
    bound_tokens INTEGER NOT NULL, used_tokens INTEGER, status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
"""

# 一个 token 预留计入额度的数量：结算后为报告的 token 数，释放后为 0，其余（已预留、uncertain）为上限
COUNTED_TOKENS = "CASE WHEN status='settled' THEN used_tokens WHEN status='released' THEN 0 ELSE bound_tokens END"


class IterationLedger:
    # 一次迭代的花费上限：cap、不可分配的 margin、外部花费记录（平台 ledger 之外的 probe）与每个 campaign 的分配
    # 文件路径来自 LLM_BENCH_SPEND_LEDGER；一个文件可以服务多个 data dir
    def __init__(self, path: str | Path):
        self.path = Path(path)
        if not self.path.parent.is_dir():
            raise ValueError(f"Iteration ledger directory does not exist: {self.path.parent}")
        with self.connection() as conn:
            conn.executescript(ITERATION_SCHEMA)

    @classmethod
    def from_environment(cls) -> "IterationLedger | None":
        path = os.environ.get("LLM_BENCH_SPEND_LEDGER")
        return cls(path) if path else None

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self, cap_usd: float, margin_usd: float) -> None:
        cap, margin = usd_to_nanos(cap_usd), usd_to_nanos(margin_usd)
        if not 0 < margin < cap:
            raise ValueError("The margin must be positive and smaller than the cap")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT cap_nanos, margin_nanos FROM iteration WHERE id=1").fetchone()
            if row is not None:
                if (row["cap_nanos"], row["margin_nanos"]) != (cap, margin):
                    raise ValueError("The iteration ledger already holds a different cap or margin")
                return
            conn.execute("INSERT INTO iteration VALUES (1,?,?,?)", (cap, margin, utc_now()))

    def raise_cap(self, cap_usd: float, approval: str) -> None:
        # owner 批准提高迭代上限：只能提高，记录批准说明；margin 不变
        cap = usd_to_nanos(cap_usd)
        if not approval.strip():
            raise ValueError("A cap change requires the owner's approval note")
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            previous = self._totals(conn)["cap"]
            if cap <= previous:
                raise ValueError(f"The new cap ${nanos_to_usd(cap):.2f} must exceed the current cap ${nanos_to_usd(previous):.2f}")
            conn.execute("UPDATE iteration SET cap_nanos=? WHERE id=1", (cap,))
            conn.execute("INSERT INTO cap_changes VALUES (?,?,?,?,?)", (new_id(), previous, cap, approval, utc_now()))

    def _totals(self, conn: sqlite3.Connection) -> dict[str, int]:
        iteration = conn.execute("SELECT cap_nanos, margin_nanos FROM iteration WHERE id=1").fetchone()
        if iteration is None:
            raise ValueError("The iteration ledger is not initialized; run llm-bench ledger init")
        external = conn.execute("SELECT COALESCE(SUM(amount_nanos),0) FROM external_spend").fetchone()[0]
        committed, overrun = conn.execute("""SELECT COALESCE(SUM(amount_nanos - COALESCE(returned_nanos, 0)),0),
            COALESCE(SUM(overrun_nanos),0) FROM allocations""").fetchone()
        return {"cap": iteration["cap_nanos"], "margin": iteration["margin_nanos"], "external": external, "committed": committed,
                "overrun": overrun, "available": iteration["cap_nanos"] - iteration["margin_nanos"] - external - committed,
                "margin_remaining": iteration["margin_nanos"] - overrun}

    def status(self) -> dict[str, Any]:
        with self.connection() as conn:
            totals = self._totals(conn)
            external = [dict(row) for row in conn.execute("SELECT * FROM external_spend ORDER BY recorded_at, id")]
            allocations = [dict(row) for row in conn.execute("SELECT * FROM allocations ORDER BY allocated_at, campaign_id")]
            tokens = [dict(row) for row in conn.execute(f"SELECT quota, daily_tokens, first_day, last_day, status, {COUNTED_TOKENS} AS counted "
                                                        "FROM token_reservations")]
            changes = [{"previous_usd": nanos_to_usd(row["previous_nanos"]), "cap_usd": nanos_to_usd(row["cap_nanos"]),
                        "approval": row["approval"], "recorded_at": row["recorded_at"]}
                       for row in conn.execute("SELECT * FROM cap_changes ORDER BY recorded_at, id")]
        usd = {f"{name}_usd": nanos_to_usd(value) for name, value in totals.items()}
        return {**usd, "margin_exhausted": totals["margin_remaining"] <= 0,
                "external_spend": [{**row, "amount_usd": nanos_to_usd(row.pop("amount_nanos"))} for row in external],
                "allocations": allocations, "complimentary": complimentary_days(tokens), "cap_changes": changes}

    def record_external(self, amount_usd: float, description: str, evidence: str) -> str:
        # 在平台 campaign ledger 之外发生的花费（probe 脚本），带说明与证据路径
        if not description.strip() or not evidence.strip():
            raise ValueError("External spend requires a description and an evidence path")
        record_id = new_id()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._totals(conn)
            conn.execute("INSERT INTO external_spend VALUES (?,?,?,?,?)",
                         (record_id, usd_to_nanos(amount_usd), description, evidence, utc_now()))
        return record_id

    def allocate(self, campaign_id: str, amount_usd: float, data_dir: str | Path) -> None:
        # campaign 创建时预留其全部预算；剩余额度不足或 margin 已用尽时拒绝
        validate_id(campaign_id)
        amount = usd_to_nanos(amount_usd)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            totals = self._totals(conn)
            if conn.execute("SELECT 1 FROM allocations WHERE campaign_id=?", (campaign_id,)).fetchone():
                raise ValueError(f"Campaign {campaign_id} already has an iteration allocation")
            if totals["margin_remaining"] <= 0:
                raise BudgetExceeded("The iteration margin is exhausted; every paid dispatch is refused")
            if amount > totals["available"]:
                raise BudgetExceeded(f"The iteration ledger has ${nanos_to_usd(max(0, totals['available'])):.6f} unallocated; "
                                     f"the campaign budget is ${nanos_to_usd(amount):.6f}")
            conn.execute("INSERT INTO allocations VALUES (?,?,?,0,NULL,?,NULL)",
                         (campaign_id, str(Path(data_dir).resolve()), amount, utc_now()))

    def authorize(self, campaign_id: str) -> None:
        # 每个有费用的请求预留前调用：campaign 必须有未关闭的分配，且 margin 未用尽
        with self.connection() as conn:
            totals = self._totals(conn)
            row = conn.execute("SELECT closed_at FROM allocations WHERE campaign_id=?", (campaign_id,)).fetchone()
        if row is None:
            raise BudgetExceeded(f"Campaign {campaign_id} has no iteration ledger allocation")
        if row["closed_at"] is not None:
            raise BudgetExceeded(f"Campaign {campaign_id} is closed in the iteration ledger")
        if totals["margin_remaining"] <= 0:
            raise BudgetExceeded("The iteration margin is exhausted; every paid dispatch is refused")

    def reserve_tokens(self, reservation_id: str, request: TokenRequest, *, campaign_id: str, started_at: datetime) -> None:
        # 发送前预留请求的 token 上限；任一涉及的 UTC 日的已用与已预留 token 加上限超过每日额度的 90 % 时拒绝
        days = quota_days(started_at, request.window_seconds)
        limit = request.daily_tokens * COMPLIMENTARY_SHARE[0] // COMPLIMENTARY_SHARE[1]
        now = utc_now()
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self._totals(conn)
            for day in days:
                rows = conn.execute(f"SELECT daily_tokens, {COUNTED_TOKENS} AS counted FROM token_reservations "
                                    "WHERE quota=? AND first_day<=? AND last_day>=?", (request.quota, day, day)).fetchall()
                declared = {row["daily_tokens"] for row in rows} - {request.daily_tokens}
                if declared:
                    raise ValueError(f"Profiles of complimentary quota {request.quota} declare different daily tokens on {day}: "
                                     f"{request.daily_tokens} and {', '.join(str(value) for value in sorted(declared))}")
                used = sum(row["counted"] for row in rows)
                if used + request.bound_tokens > limit:
                    raise BudgetExceeded(f"Complimentary quota {request.quota} on {day} UTC holds {used:,} of {limit:,} usable tokens "
                                         f"({100 * COMPLIMENTARY_SHARE[0] // COMPLIMENTARY_SHARE[1]} % of {request.daily_tokens:,}); "
                                         f"the request may use {request.bound_tokens:,}. "
                                         "It waits for the quota reset at 00:00 UTC.")
            conn.execute("INSERT INTO token_reservations VALUES (?,?,?,?,?,?,?,?,NULL,'reserved',?,?)",
                         (reservation_id, request.quota, request.daily_tokens, campaign_id, request.profile_id, days[0], days[-1],
                          request.bound_tokens, now, now))

    def _token_status(self, reservation_id: str, allowed: set[str], update: str, values: tuple) -> sqlite3.Row:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT * FROM token_reservations WHERE reservation_id=?", (reservation_id,)).fetchone()
            if row is None:
                raise KeyError(reservation_id)
            if row["status"] not in allowed:
                raise ValueError(f"Token reservation {reservation_id} is {row['status']}")
            conn.execute(f"UPDATE token_reservations SET {update}, updated_at=? WHERE reservation_id=?", (*values, utc_now(), reservation_id))
        return row

    def settle_tokens(self, reservation_id: str, used_tokens: int) -> None:
        # 记录 provider 报告的 token 数；超过预留上限时实际数照常记录，并停止 campaign
        if isinstance(used_tokens, bool) or not isinstance(used_tokens, int) or used_tokens < 0:
            raise ValueError("Reported tokens must be a nonnegative integer")
        row = self._token_status(reservation_id, {"reserved", "uncertain"}, "status='settled', used_tokens=?", (used_tokens,))
        if used_tokens > row["bound_tokens"]:
            raise BudgetExceeded(f"Provider reported {used_tokens:,} tokens, above the reserved bound of {row['bound_tokens']:,}")

    def mark_tokens_uncertain(self, reservation_id: str) -> None:
        # 用量未知的请求按上限计入额度
        self._token_status(reservation_id, {"reserved", "uncertain"}, "status='uncertain'", ())

    def release_tokens(self, reservation_id: str) -> None:
        self._token_status(reservation_id, {"reserved"}, "status='released'", ())

    def record_overrun(self, campaign_id: str, overrun_nanos: int) -> None:
        # campaign 的实际花费与保留额超出其分配的部分由 margin 承担
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("UPDATE allocations SET overrun_nanos=? WHERE campaign_id=?", (overrun_nanos, campaign_id)).rowcount != 1:
                raise KeyError(campaign_id)

    def close(self, campaign_id: str) -> dict[str, Any]:
        # 关闭 campaign：归还未花费且未保留的额度；uncertain 保留额仍计为已用，超出分配的部分记为 margin 使用
        with self.connection() as conn:
            row = conn.execute("SELECT * FROM allocations WHERE campaign_id=?", (campaign_id,)).fetchone()
        if row is None:
            raise KeyError(campaign_id)
        if row["closed_at"] is not None:
            raise ValueError(f"Campaign {campaign_id} is already closed")
        data_dir = Path(row["data_dir"])
        if not (data_dir / "benchmark.sqlite3").is_file():
            raise ValueError(f"Campaign data directory has no store: {data_dir}")
        with Store(data_dir).connection() as conn:
            totals = conn.execute("""SELECT
                COALESCE(SUM(CASE WHEN status IN ('reserved','dispatched') THEN 1 ELSE 0 END),0) AS in_flight,
                COALESCE(SUM(CASE WHEN status='settled' THEN actual_nanos WHEN status='uncertain' THEN amount_nanos ELSE 0 END),0) AS used
                FROM reservations WHERE campaign_id=?""", (campaign_id,)).fetchone()
        if totals["in_flight"]:
            raise ValueError(f"Campaign {campaign_id} has requests in flight; close it after they settle")
        returned = max(0, row["amount_nanos"] - totals["used"])
        overrun = max(0, totals["used"] - row["amount_nanos"])
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE allocations SET returned_nanos=?, overrun_nanos=?, closed_at=? WHERE campaign_id=? AND closed_at IS NULL",
                         (returned, overrun, utc_now(), campaign_id))
        return {"campaign_id": campaign_id, "allocated_usd": nanos_to_usd(row["amount_nanos"]), "used_usd": nanos_to_usd(totals["used"]),
                "returned_usd": nanos_to_usd(returned), "overrun_usd": nanos_to_usd(overrun)}


def complimentary_days(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    # 每个额度每个 UTC 日的已计入 token；跨日的请求计入它涉及的每一天
    days: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        first, last = datetime.fromisoformat(row["first_day"]).date(), datetime.fromisoformat(row["last_day"]).date()
        for offset in range((last - first).days + 1):
            day = (first + timedelta(days=offset)).isoformat()
            entry = days.setdefault((row["quota"], day), {"quota": row["quota"], "day": day, "daily_tokens": row["daily_tokens"],
                                                          "usable_tokens": row["daily_tokens"] * COMPLIMENTARY_SHARE[0] // COMPLIMENTARY_SHARE[1],
                                                          "settled_tokens": 0, "held_tokens": 0})
            entry["settled_tokens" if row["status"] == "settled" else "held_tokens"] += row["counted"]
    return [days[key] for key in sorted(days)]


class BudgetLedger:
    # 单个 data dir 的 campaign ledger；带 iteration ledger 时，有费用的预留需要 campaign 的迭代分配
    def __init__(self, store: Store | str | Path, iteration: IterationLedger | None = None):
        self.store = store if isinstance(store, Store) else Store(store)
        self.iteration = iteration

    def create_campaign(self, budget_usd: float = 25, campaign_id: str | None = None) -> str:
        campaign_id = validate_id(campaign_id) if campaign_id else new_id()
        with self.store.connection() as conn:
            conn.execute("INSERT INTO campaigns VALUES (?,?,?,0)", (campaign_id, usd_to_nanos(budget_usd), utc_now()))
        return campaign_id

    def campaign_summary(self, campaign_id: str) -> dict[str, Any]:
        with self.store.connection() as conn:
            campaign = conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if campaign is None:
                raise KeyError(campaign_id)
            totals = conn.execute("""SELECT
                COALESCE(SUM(CASE WHEN status='settled' THEN actual_nanos ELSE 0 END),0) AS spent,
                COALESCE(SUM(CASE WHEN status IN ('reserved','dispatched','uncertain') THEN amount_nanos ELSE 0 END),0) AS reserved,
                COALESCE(SUM(CASE WHEN status='uncertain' THEN amount_nanos ELSE 0 END),0) AS uncertain
                FROM reservations WHERE campaign_id=?""", (campaign_id,)).fetchone()
            return {"campaign_id": campaign_id, "budget_usd": nanos_to_usd(campaign["budget_nanos"]),
                    "spent_usd": nanos_to_usd(totals["spent"]), "reserved_usd": nanos_to_usd(totals["reserved"]),
                    "uncertain_usd": nanos_to_usd(totals["uncertain"]),
                    "remaining_usd": nanos_to_usd(max(0, campaign["budget_nanos"] - totals["spent"] - totals["reserved"])),
                    "read_only": bool(campaign["read_only"])}

    get_campaign = campaign_summary

    def list_reservations(self, campaign_id: str) -> list[dict[str, Any]]:
        self.campaign_summary(campaign_id)
        with self.store.connection() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM reservations WHERE campaign_id=? ORDER BY rowid", (campaign_id,))]

    def reserve(self, campaign_id: str, amount_usd: float, kind: str = "candidate", attempt_id: str | None = None,
                metadata: dict[str, Any] | None = None, tokens: TokenRequest | None = None) -> str:
        # tokens：complimentary 请求先在 iteration ledger 预留 token 上限，再预留金额；金额预留失败时释放 token 预留
        amount = usd_to_nanos(amount_usd)
        reservation_id, now = new_id(), utc_now()
        if tokens is not None and self.iteration is None:
            raise BudgetExceeded("Complimentary requests require the iteration ledger: set LLM_BENCH_SPEND_LEDGER")
        if (amount or tokens is not None) and self.iteration is not None:
            self.iteration.authorize(campaign_id)
        if tokens is not None:
            self.iteration.reserve_tokens(reservation_id, tokens, campaign_id=campaign_id, started_at=datetime.now(timezone.utc))
            metadata = {**(metadata or {}), "complimentary_quota": tokens.quota, "bound_tokens": tokens.bound_tokens}
        try:
            self._insert(reservation_id, campaign_id, amount, kind, attempt_id, now, metadata)
        except BaseException:
            if tokens is not None:
                self.iteration.release_tokens(reservation_id)
            raise
        return reservation_id

    def _insert(self, reservation_id: str, campaign_id: str, amount: int, kind: str, attempt_id: str | None, now: str,
                metadata: dict[str, Any] | None) -> None:
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            campaign = conn.execute("SELECT * FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
            if campaign is None:
                raise KeyError(campaign_id)
            if campaign["read_only"]:
                raise ValueError("imported campaign ledger is read-only")
            if conn.execute("SELECT 1 FROM reservations WHERE campaign_id=? AND error='Provider exceeded declared cost bound' LIMIT 1", (campaign_id,)).fetchone():
                raise BudgetExceeded("campaign stopped because a provider exceeded its cost bound")
            used = conn.execute("""SELECT COALESCE(SUM(CASE WHEN status='settled' THEN actual_nanos
                                   WHEN status IN ('reserved','dispatched','uncertain') THEN amount_nanos ELSE 0 END),0)
                                   FROM reservations WHERE campaign_id=?""", (campaign_id,)).fetchone()[0]
            if used + amount > campaign["budget_nanos"]:
                raise BudgetExceeded("campaign budget cannot cover the bounded request")
            if attempt_id:
                attempt = conn.execute("SELECT r.campaign_id FROM attempts a JOIN runs r ON r.id=a.run_id WHERE a.id=?", (attempt_id,)).fetchone()
                if attempt is None or attempt[0] != campaign_id:
                    raise ValueError("reservation attempt does not belong to campaign")
            conn.execute("INSERT INTO reservations VALUES (?,?,?,NULL,'reserved',?,?,?,?,?,NULL)",
                         (reservation_id, campaign_id, amount, kind, attempt_id, now, now,
                          json.dumps(metadata or {}, sort_keys=True, allow_nan=False)))

    def _complimentary(self, row: sqlite3.Row) -> bool:
        return "complimentary_quota" in json.loads(row["metadata"])

    def _record(self, conn, reservation_id: str):
        row = conn.execute("SELECT q.*, c.read_only FROM reservations q JOIN campaigns c ON q.campaign_id=c.id WHERE q.id=?", (reservation_id,)).fetchone()
        if row is None:
            raise KeyError(reservation_id)
        if row["read_only"]:
            raise ValueError("imported campaign ledger is read-only")
        return row

    def mark_dispatched(self, reservation_id: str) -> None:
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] != "reserved":
                raise ValueError("reservation may be dispatched only once")
            conn.execute("UPDATE reservations SET status='dispatched',updated_at=? WHERE id=?", (utc_now(), reservation_id))

    def settle(self, reservation_id: str, actual_usd: float, tokens: int | None = None) -> None:
        # complimentary 预留同时以 provider 报告的 token 数结算；其他预留不带 token 数
        actual = usd_to_nanos(actual_usd)
        over_bound = False
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] not in {"reserved", "dispatched", "uncertain"}:
                raise ValueError("reservation already settled or released")
            complimentary = self._complimentary(row)
            if complimentary != (tokens is not None):
                raise ValueError("Complimentary reservations settle with reported tokens, others without")
            over_bound = actual > row["amount_nanos"]
            conn.execute("UPDATE reservations SET actual_nanos=?,status='settled',updated_at=?,error=? WHERE id=?",
                         (actual, utc_now(), "Provider exceeded declared cost bound" if over_bound else None, reservation_id))
            # campaign 已用（实际花费与仍保留的额度）超过其预算的部分
            excess = conn.execute("""SELECT COALESCE(SUM(CASE WHEN q.status='settled' THEN q.actual_nanos
                WHEN q.status IN ('reserved','dispatched','uncertain') THEN q.amount_nanos ELSE 0 END),0) - c.budget_nanos
                FROM reservations q JOIN campaigns c ON q.campaign_id=c.id WHERE c.id=?""", (row["campaign_id"],)).fetchone()[0]
        if over_bound and excess > 0 and self.iteration is not None:
            self.iteration.record_overrun(row["campaign_id"], excess)
        if complimentary:
            self.iteration.settle_tokens(reservation_id, tokens)
        if over_bound:
            raise BudgetExceeded("provider exceeded reserved cost bound; actual charge recorded")

    def mark_uncertain(self, reservation_id: str, error: str | None = None) -> None:
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] not in {"reserved", "dispatched", "uncertain"}:
                raise ValueError("settled or released request cannot become uncertain")
            conn.execute("UPDATE reservations SET status='uncertain',updated_at=?,error=? WHERE id=?", (utc_now(), error, reservation_id))
        if self._complimentary(row):
            self.iteration.mark_tokens_uncertain(reservation_id)

    def release(self, reservation_id: str) -> None:
        """Only a request proven undispatched can release its reservation."""
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] != "reserved":
                raise ValueError("dispatched or ambiguous requests cannot release budget")
            conn.execute("UPDATE reservations SET status='released',updated_at=? WHERE id=?", (utc_now(), reservation_id))
        if self._complimentary(row):
            self.iteration.release_tokens(reservation_id)
