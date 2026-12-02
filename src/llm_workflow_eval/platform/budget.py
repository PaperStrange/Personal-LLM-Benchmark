"""Atomic application budget ledger. Ambiguous requests retain their reservation."""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from pathlib import Path
from typing import Any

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
    if profile.kind == "mock":
        return 0.0
    if profile.kind == "local" and profile.input_price_per_million is None and profile.output_price_per_million is None:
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


class BudgetLedger:
    def __init__(self, store: Store | str | Path):
        self.store = store if isinstance(store, Store) else Store(store)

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
                metadata: dict[str, Any] | None = None) -> str:
        amount = usd_to_nanos(amount_usd)
        reservation_id, now = new_id(), utc_now()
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
        return reservation_id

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

    def settle(self, reservation_id: str, actual_usd: float) -> None:
        actual = usd_to_nanos(actual_usd)
        over_bound = False
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] not in {"reserved", "dispatched", "uncertain"}:
                raise ValueError("reservation already settled or released")
            over_bound = actual > row["amount_nanos"]
            conn.execute("UPDATE reservations SET actual_nanos=?,status='settled',updated_at=?,error=? WHERE id=?",
                         (actual, utc_now(), "Provider exceeded declared cost bound" if over_bound else None, reservation_id))
        if over_bound:
            raise BudgetExceeded("provider exceeded reserved cost bound; actual charge recorded")

    def mark_uncertain(self, reservation_id: str, error: str | None = None) -> None:
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] not in {"reserved", "dispatched", "uncertain"}:
                raise ValueError("settled or released request cannot become uncertain")
            conn.execute("UPDATE reservations SET status='uncertain',updated_at=?,error=? WHERE id=?", (utc_now(), error, reservation_id))

    def release(self, reservation_id: str) -> None:
        """Only a request proven undispatched can release its reservation."""
        with self.store.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = self._record(conn, reservation_id)
            if row["status"] != "reserved":
                raise ValueError("dispatched or ambiguous requests cannot release budget")
            conn.execute("UPDATE reservations SET status='released',updated_at=? WHERE id=?", (utc_now(), reservation_id))
