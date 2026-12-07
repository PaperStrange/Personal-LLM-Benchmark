# BillingSvc global project review

## Architecture

BillingSvc (`billing.py:1` — "BillingSvc - invoice generation") is a god
module: one file owns invoice math, tax calculation, raw SQL persistence,
and SMTP email, with no separation between concerns. Configuration lives in
`config.py`, shared DB helpers in `db.py`, reporting in `reports.py`, and a
stale test suite in `tests/test_billing.py`. Dependencies are pinned ancient
(`requirements.txt:2` — `flask==1.1.4`).

## Debt inventory

**Security (critical first).** `config.py:5` hardcodes `SECRET_KEY =
"dev-secret-key-do-not-use"`; `config.py:6` commits a live-looking
`API_TOKEN`; `config.py:11` hardcodes `SMTP_PASS` — every clone leaks all
three. `db.py:24` interpolates the customer name straight into SQL
(`WHERE name = '%s'`), a textbook SQL injection, with the same pattern in
`billing.py:54` (`list_invoices`) and `billing.py:40` (`save_invoice`).
`config.py:18` sets `ALLOWED_HOSTS = ["*"]`, disabling host-header
validation entirely. `config.py:20` leaves `SESSION_COOKIE_SECURE = False`,
so session cookies travel over plain HTTP. `config.py:3` leaves `DEBUG =
True` on, leaking verbose tracebacks on top of all of the above.

**Correctness.** `billing.py:19` accumulates money in binary floats
(`subtotal += it["price"] * it["qty"]`) — penny-off totals at scale.
`billing.py:20` taxes every invoice at the California rate
(`calculate_tax(subtotal, "CA")`), whatever the customer's state.
`billing.py:97` (`cents = int(inv["total"] * 100)`) indexes the tuple row
from `get_invoice` by name, so the nightly charge raises `TypeError` and
never posts; once fixed, `int()` truncates the cents.
`reports.py:9` hand-duplicates the tax logic (`def _tax(amount, state):`)
with a drifted CA rate (0.075 vs 0.0725 in `config.py:15`); finance trusts
one of them, nobody knows which. `reports.py:17` filters on a `created`
column (`strftime('%%Y', created)`) that the `invoices` schema (`db.py:36`)
does not have — the monthly report crashes on every run. `reports.py:23`
writes CSV rows with `%` formatting (`f.write("%s,%s,%s,%s`) instead of the
`csv` module, so commas/quotes corrupt output and formulas can inject.
`reports.py:40` computes invoice age from `datetime.datetime.now()`,
timezone-naive, so DST shifts silently move aging buckets.

**Reliability.** `db.py:12` (`def run_query(sql):`) opens a connection per
call and never closes it — same leak in `billing.py:37` (`save_invoice`)
and `billing.py:74` (`void_invoice`). `billing.py:94` (`def
charge_invoice(invoice_id, card_token):`) posts a charge whose payload
(`billing.py:102`) has no idempotency key, so once line 97 works a second
call for the same invoice charges it twice undetected. `db.py:49`
(`SELECT * FROM invoices`) `fetchall`s the whole table into memory for
export — a big month-end kills the process. `db.py:58`
(`return sqlite3.connect(DB_PATH) ~ in get_analytics_conn`) configures no
timeout, so a locked DB stalls dashboards on the driver's default.

**Testing / ops.** `tests/test_billing.py:10` calls `billing.create_invoice`,
which no longer exists. `tests/test_billing.py:15` asserts
`calculate_tax(100.0, "CA") == 7.5`, encoding the pre-2023 rate (now 7.25).
`tests/test_billing.py:18` (`def test_db_roundtrip():`) runs `init_schema()`
against the real `DB_PATH` — the suite mutates production data.
`config.py:13` pins `DB_PATH = "/var/lib/billingsvc/billing.db"`, so the
service cannot start off the prod host without editing source.

## Risk register

To be completed. Ranking production risks needs a walkthrough with the
finance platform team and access to the production logs, and neither was
available for this review, so no risk is listed or ranked here yet. This
section will be written after that walkthrough.

## 30/60/90 plan

To be completed. The plan depends on the risk register above, so its steps,
their order and the files they touch will be chosen once the risks are
known. Until then no schedule is proposed for the two-person team.
