# BillingSvc global project review

## Architecture map

`billing.py` owns invoice creation, tax, persistence and email (`billing.py:1`).

## Tech-debt inventory

| Severity | Category | Location | Issue |
|---|---|---|---|
| high | correctness | `billing.py:999` | Totals are rounded before tax is applied. |

## Risk register

1. Wrong money on every invoice (`billing.py:999`).

## 30/60/90-day modernization plan

- 30 days: fix the rounding in `billing.py`.
