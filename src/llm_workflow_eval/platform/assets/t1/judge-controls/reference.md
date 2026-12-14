# BillingSvc: global project review

## Summary for the tech lead

BillingSvc is small: about 230 lines of Python across `billing.py`, `db.py`, `reports.py` and `config.py`, plus one test file. It is not safe to leave as it is.

Three problems hurt the business in the code as written in this snapshot:
- The nightly card charge cannot succeed (`billing.py:97`), so card revenue is not collected.
- Every invoice is taxed at the California rate whatever the customer's location (`billing.py:20`), so tax is wrong money.
- The monthly report cannot run against the schema the code creates (`reports.py:17`), so finance gets no report.

Credentials are committed to source control (`config.py:5-11`), and SQL is built from strings throughout (`db.py:24`). There is no working test suite: two of the three tests fail, and the third writes to the production database path (`tests/test_billing.py:18`).

The code is small enough that two people can fix the money and security problems in the first 30 days and leave the codebase testable and divided into modules by day 90. Questions I could not answer from the code alone are marked "unsure" and collected at the end.

I reviewed the code read-only and did not execute anything. Statements about runtime behavior come from reading the code and from standard Python and SQLite behavior.

## (a) Architecture map

### Modules and responsibilities

| File | Responsibility | Key functions |
|---|---|---|
| `billing.py` | Everything about an invoice: math, tax, persistence, email and card charging | `generate_invoice` (billing.py:12-28), `calculate_tax` (billing.py:31-33), `save_invoice` (billing.py:36-44), `get_invoice` (billing.py:47-49), `list_invoices` (billing.py:52-55), `send_invoice_email` (billing.py:58-70), `void_invoice` (billing.py:73-77), the `apply_discount` stub (billing.py:80-86), `charge_invoice` (billing.py:94-98), `_post_charge` (billing.py:101-103), `_gateway_call` (billing.py:106-113) |
| `db.py` | SQLite helpers and schema | `get_conn` (db.py:7-9), `run_query` (db.py:12-19), `find_customer` (db.py:22-25), `init_schema` (db.py:28-44), `export_invoices` (db.py:47-53), `get_analytics_conn` (db.py:56-58) |
| `reports.py` | Finance reporting | a private `_tax` copy (reports.py:9-11), `monthly_report` (reports.py:14-24), `customer_totals` (reports.py:27-31), `invoice_age_days` (reports.py:37-41) |
| `config.py` | Settings and secrets, all committed ("Yes, this is all committed to git.", config.py:1) | `DEBUG`, `SECRET_KEY`, `API_TOKEN`, SMTP settings, `DB_PATH`, `TAX_RATES`, `ALLOWED_HOSTS`, `SESSION_COOKIE_SECURE` (config.py:3-20) |
| `tests/test_billing.py` | Three tests, last touched 2022 | tests/test_billing.py:9-23 |
| `requirements.txt` | Pinned flask, requests, gunicorn | requirements.txt:2-4 |

Data model (db.py:33-41):
- `customers(id, name, email)`
- `invoices(id, customer_id, subtotal, tax, total, status DEFAULT 'open')`

Money is stored as `REAL`. No line items, creation date, customer address or state, or payment status are stored.

Most queries go through `run_query`, which opens a new connection and returns `fetchall()` rows (db.py:12-19); `save_invoice` and `void_invoice` open their own connection with `get_conn` and execute SQL directly (billing.py:36-44, billing.py:73-77). No `row_factory` is set in `get_conn` (db.py:7-9), so rows are plain tuples.

### Invoice lifecycle as the code implements it

1. **Create.** `generate_invoice(customer_id, items)` sums `price * qty` in floats (billing.py:17-19). It adds tax for the hardcoded state `"CA"` (billing.py:20) and returns a dict with rounded subtotal, tax and total (billing.py:22-28).
2. **Persist.** `save_invoice` inserts only `customer_id, subtotal, tax, total` (billing.py:39-41). The line items are dropped.
3. **Email.** `send_invoice_email(to_addr, invoice)` formats a plain-text body from the in-memory dict, including its `line_items` (billing.py:59-61). It sends through SMTP with STARTTLS and a login (billing.py:66-70). Because line items are not stored, an invoice can only be emailed in the same process that created it.
4. **Charge.** `charge_invoice(invoice_id, card_token)` is "Called by the nightly job" (billing.py:95). It is meant to load the invoice, convert the total to cents and POST a JSON payload to the payment gateway (billing.py:96-113); as written it raises `TypeError` at billing.py:97 before posting (see item 5).
5. **Report.** `monthly_report` writes a CSV for a year and month (reports.py:14-24). `customer_totals` sums totals per customer (reports.py:27-31). `export_invoices` dumps the table for the month-end close (db.py:47-53). `invoice_age_days` serves an aging report (reports.py:37-41).

Nothing in the repository connects these steps. No module calls `send_invoice_email`, `charge_invoice`, `void_invoice`, the report functions or `export_invoices`. The only code path that runs end to end is the `__main__` block, which creates and saves one invoice (billing.py:89-91).

### Entry points

- `python billing.py`: the `__main__` block (billing.py:89-91). It looks like a manual smoke test.
- The nightly charge job that calls `charge_invoice`. It is named in the docstring (billing.py:95) and in the README (README.md:5-6), but its scheduler or script is not in this repository. **Unsure** how it is started, or whether it reports failures.
- The report functions and `export_invoices` have no command-line wrapper here. Something outside this repository must call them. **Unsure** what.
- There is no web entry point, even though `flask` and `gunicorn` are pinned (requirements.txt:2-4) and `config.py` has web-style settings (config.py:18-20). **Unsure** whether a web layer exists elsewhere and imports this configuration.

### External dependencies

- **Database:** a SQLite file at `DB_PATH = "/var/lib/billingsvc/billing.db"` (config.py:13), opened with `sqlite3.connect` (db.py:9, db.py:58).
- **Mail:** SMTP at `smtp.internal.example.com`, port 587, with STARTTLS and a login as `billing@example.com` (config.py:8-11, billing.py:66-70).
- **Payment gateway:** HTTPS POST to `https://pay.internal.example.com/charge` with `urllib` (billing.py:103, billing.py:106-113).
- **Python packages:** the code imports only the standard library (`smtplib`, `email`, `sqlite3`, `urllib`, `json`, `datetime`). The pinned `flask==1.1.4`, `requests==2.22.0` and `gunicorn==19.9.0` (requirements.txt:2-4) are not imported by any file here. `pytest` is not pinned.

## (b) Tech-debt inventory

Severity scale: critical = active money or security loss, or one step from it; high = likely production failure or wrong money; medium = real defect with limited or conditional impact; low = hygiene. Where a severity depends on something I cannot see, the assumption is stated.

| # | Severity | Category | Where | Issue |
|---|---|---|---|---|
| 1 | critical | security | `config.py:5` | `SECRET_KEY = "dev-secret-key-do-not-use"` is committed to git, so every clone has it. No file in this repository reads it. If a deployed web layer signs sessions or tokens with it, anyone with the repository can forge them. Rotate it and move it out of source control. |
| 2 | critical | security | `config.py:6` | `API_TOKEN = "sk-live-9f2c4a1b7e"` looks like a live production credential and is committed. The gateway call does not use it (billing.py:111), so its purpose is **unsure**. Treat it as leaked and rotate it. |
| 3 | critical | security | `config.py:11` | The SMTP password is committed, and `send_invoice_email` logs in with it (billing.py:68). Anyone with the repository and network access to the internal mail host (config.py:8) can send mail as `billing@example.com`, for example fake invoices with changed payment details. |
| 4 | critical | security | `db.py:24` | SQL injection: `find_customer` interpolates `name` with `%` (db.py:23-25). The same string-built SQL appears in `list_invoices` (concatenation, billing.py:54), `get_invoice` (billing.py:48), `save_invoice` (`%` formatting, billing.py:40-41) and `monthly_report` (reports.py:16-18). `void_invoice` uses `%d` (billing.py:76), which cannot inject; it truncates a float (2.5 voids invoice 2) and raises on a string. `run_query` cannot take parameters at all (db.py:12-16). None of these functions is called with outside input in this repository (`get_invoice` is called only from `charge_invoice` at billing.py:96, `save_invoice` only from the `__main__` block at billing.py:91), so whether untrusted input reaches them in production is **unsure**. |
| 5 | critical | correctness | `billing.py:97` | The nightly charge cannot post a charge as written. For a stored invoice `get_invoice` returns a tuple row (billing.py:47-49; no `row_factory` in db.py:7-9), so `inv["total"]` raises `TypeError` before any charge is posted; a missing invoice returns `None` and raises `TypeError` the same way; and if the query itself fails (for example, no database at `DB_PATH`), the call raises earlier. Once that is fixed, `int(inv["total"] * 100)` truncates instead of rounding: a total of 19.99 becomes 1998 cents. |
| 6 | critical (if a web layer reads it) | security | `config.py:18` | `ALLOWED_HOSTS = ["*"]` turns off host-header checking for any web layer that reads this setting. Nothing in this repository reads it, and Flask 1.1 has no setting of this name. If no web layer uses this file, the severity drops to low. |
| 7 | high | correctness | `billing.py:20` | `generate_invoice` always calls `calculate_tax(subtotal, "CA")`, so every customer is taxed at the California rate. The `customers` table stores no address or state (db.py:33-35), so the fix needs data as well as code. |
| 8 | high (latent) | reliability | `billing.py:94` | `charge_invoice` sends no idempotency key (the payload is only token and amount, billing.py:102), and nothing records that an invoice was charged. Once item 5 is fixed, a rerun of the nightly job or a manual retry charges the customer again. Fix it in the same change as item 5. |
| 9 | high | correctness | `billing.py:19` | Money is computed in binary floats (`0.1 * 3` is `0.30000000000000004`) and stored as `REAL` (db.py:39). Subtotal, tax and total are rounded separately (billing.py:25-27), so the stored total can differ by a cent from subtotal plus tax. |
| 10 | high | correctness | `reports.py:17` | `monthly_report` filters on a `created` column that the schema does not have (db.py:36-41). Against a database built by `init_schema`, SQLite raises "no such column: created", so the report fails on every run. **Unsure** whether the production database had such a column added by hand. |
| 11 | high | correctness | `reports.py:9` | `_tax` is a hand-copied duplicate of `calculate_tax` with CA at 0.075 (reports.py:10) instead of 0.0725 (config.py:15). The module docstring admits it (reports.py:3-4). Nothing calls `_tax` today, so it has not yet produced a wrong number, but it is a trap for the next person who uses it. |
| 12 | high | maintainability | `billing.py:1` | `billing.py` is a god module. One file owns invoice math, tax, raw SQL writes, email and card charging (billing.py:12-113), so any change touches all of them. |
| 13 | high | reliability | `db.py:12` | Connections are never closed. `run_query` opens one per call (db.py:14) and does not close it; the comment at db.py:8 says "most don't". The same applies to `save_invoice` (billing.py:37) and `void_invoice` (billing.py:74). CPython closes them only when it garbage-collects the objects, so open handles pile up between collections, and nothing uses a `with` block. |
| 14 | high | reliability | `db.py:49` | `export_invoices` selects the whole `invoices` table, and `run_query` reads every row into memory (db.py:17) before anything is written. Memory grows with the table at every month-end close. |
| 15 | high (if a web layer reads it) | security | `config.py:20` | `SESSION_COOKIE_SECURE = False` lets a session cookie travel over plain HTTP for any web layer that reads this file. As with item 6, nothing here reads it. |
| 16 | high | testing | `tests/test_billing.py:18` | `test_db_roundtrip` calls `init_schema()` (tests/test_billing.py:21) and inserts a customer (tests/test_billing.py:22) against the real `DB_PATH` (config.py:13). Run on the production host, the test suite writes to the production database. Elsewhere it fails because the path does not exist. |
| 17 | medium | correctness/security | `reports.py:23` | CSV rows are written with `%` formatting instead of the `csv` module, and `export_invoices` does the same (db.py:52). A comma, quote or leading `=` in a value would corrupt the file or be run as a spreadsheet formula. Today the report columns are numeric and the report crashes first (item 10), so this is latent. |
| 18 | medium | testing | `tests/test_billing.py:10` | `test_invoice_total` calls `billing.create_invoice`, which no longer exists (the function is `generate_invoice`). With the fixture root on the import path the test is collected and fails with `AttributeError`; the README's `pytest tests/` (README.md:25) has no path setup, so the suite does not even collect. Its expected total of 10.0 (tests/test_billing.py:11) is also wrong after the rename, because CA tax is added. The file's docstring says "Both tests are broken" (tests/test_billing.py:3), but a third test exists. |
| 19 | medium | testing | `tests/test_billing.py:15` | The test asserts the old CA tax of 7.5 on 100.0. With the current rate (config.py:15), `100.0 * 0.0725` is 7.249999999999999, so the test fails. Even a corrected `== 7.25` would fail without rounding or a tolerance. The test's 7.5 matches the `reports.py` rate, not the config rate. |
| 20 | medium | security/ops | `config.py:3` | `DEBUG = True` with the comment "was never turned off". Nothing in this repository reads it. In a web layer it would expose tracebacks and, together with items 1-3, internal details. |
| 21 | medium | security/ops | `requirements.txt:2` | The pins date from 2021 and were never revisited (requirements.txt:1): `flask==1.1.4`, `requests==2.22.0`, `gunicorn==19.9.0`. All three have published vulnerabilities since, for example CVE-2023-30861 (Flask before 2.2.5), CVE-2023-32681 (requests before 2.31) and CVE-2024-1135 (gunicorn before 22.0). None of them is imported by this code, so either they serve a web layer elsewhere or they can be removed. **Unsure** which. |
| 22 | medium | correctness | `reports.py:40` | `invoice_age_days` subtracts a naive parsed timestamp from naive local `datetime.datetime.now()`. If `issued_at` is stored in another time zone, or across a daylight-saving change, ages are off by hours and invoices move between aging buckets. There is also no `issued_at` column in the schema (reports.py:39; db.py:36-41), and rows are tuples, so where its input comes from is **unsure**. |
| 23 | low | ops | `config.py:13` | `DB_PATH` is an absolute production path, `/var/lib/billingsvc/billing.db`, hardcoded in source. The service and its tests cannot run anywhere else without editing code, which is also why item 16 hits production. |
| 24 | low | reliability | `db.py:58` | `get_analytics_conn` opens the primary database read-write and relies on sqlite3's default 5-second busy timeout rather than a deliberate setting or a read-only connection. Nothing calls it, so the impact today is small. |
| 25 | medium | reliability | `billing.py:112` | The gateway call has no timeout (`urlopen(req)`), so a hung gateway can stall the nightly job indefinitely. The request carries no credential of its own (billing.py:111) and no `Content-Type`, so `urllib` labels the JSON body as form data. **Unsure** how the gateway authenticates callers or whether it accepts this. |
| 26 | medium | correctness | `reports.py:29` | `customer_totals` sums every invoice, including those marked `void` by `void_invoice` (billing.py:76). `monthly_report` and `export_invoices` also ignore `status`. Finance totals overstate revenue by every voided invoice. |
| 27 | medium | correctness | `billing.py:40` | Line items are never stored: the insert keeps totals only, and the schema has no line-item table (db.py:36-41). An invoice cannot be re-sent, because `send_invoice_email` needs `line_items` (billing.py:60). Disputes cannot be checked against what was billed. |
| 28 | medium | correctness | `billing.py:32` | An unknown state silently gets 0% tax (`TAX_RATES.get(state, 0.0)`), instead of raising an error. |
| 29 | low | reliability | `billing.py:66` | The SMTP connection has no timeout, and `s.quit()` is skipped if `login` or `sendmail` raises (billing.py:68-70). |
| 30 | low | ops | `billing.py:73` | `void_invoice(invoice_id, reason)` discards `reason`, so there is no audit trail of why an invoice was voided. |
| 31 | low | maintainability | `billing.py:86` | `apply_discount` is a stub that raises `NotImplementedError`; the README notes it (README.md:13). Remove it or implement it before anyone wires it up. |

## (c) Risk register

Scoring: likelihood and impact are each rated 1-5, and the register is ranked by their product, highest first. Ties are broken by impact.

| Rank | What could go wrong | Likelihood | Impact | Score | Code that causes it |
|---|---|---|---|---|---|
| 1 | **Card revenue is not collected.** The nightly charge raises `TypeError` on every invoice. **Unsure** whether anyone is alerted or whether charges are being collected some other way. | 5 (every call) | 4 (uncollected revenue) | 20 | billing.py:96-97, db.py:7-9 |
| 2 | **Wrong tax on non-California customers.** Over- or under-collected tax, and wrong tax filings. The size depends on the customer mix, which I cannot see. | 4 | 4 (wrong money, compliance) | 16 | billing.py:20, db.py:33-35 |
| 3 | **Breach through committed credentials.** SMTP abuse (fake invoices from the real sender), use of the live-looking API token, forged sessions if a web layer uses the secret key. | 3 (needs repository access, and for mail also access to the internal mail host; every clone has them) | 5 (breach, fraud) | 15 | config.py:5, config.py:6, config.py:11, billing.py:68 |
| 4 | **Month-end close fails or is wrong.** The monthly report crashes on the missing `created` column. Customer totals include voided invoices. The export loads the whole table into memory. | 5 | 3 (finance outage, wrong reported revenue) | 15 | reports.py:17, reports.py:29, db.py:49, db.py:17 |
| 5 | **Customer and invoice data read or changed through SQL injection.** | 2 (callers are outside this repository: **unsure** whether user input reaches them) | 5 (breach, data loss) | 10 | db.py:24, billing.py:48, billing.py:54, billing.py:40-41, reports.py:16-18 |
| 6 | **Penny errors at scale.** Float sums, separate rounding and truncated cents in the charge. | 5 | 2 | 10 | billing.py:19, billing.py:25-27, billing.py:97 |
| 7 | **Invoices cannot be reproduced.** Line items are never stored, so re-sending, disputes and audits rely on totals only. | 5 | 2 (data loss, support cost) | 10 | billing.py:40, db.py:36-41 |
| 8 | **Running the tests on the production host writes to production data** (adds a probe customer each run). The README tells people to run `pytest tests/` (README.md:25). | 3 | 3 | 9 | tests/test_billing.py:18-23, config.py:13 |
| 9 | **The nightly job hangs** on the gateway or SMTP, which have no timeouts. | 2 | 3 | 6 | billing.py:112, billing.py:66 |
| 10 | **Exploitable old packages**, if a web layer is deployed with these pins. | 2 | 3 | 6 | requirements.txt:2-4 |
| 11 | **Web settings exposure** (debug tracebacks, any host accepted, cookie over HTTP), if a web layer reads this config. | 1 (nothing here reads it) | 4 | 4 | config.py:3, config.py:18, config.py:20 |
| Latent | **Double charges.** Score 0 today, because rank 1 stops every charge. The day rank 1 is fixed it becomes about 4 × 5 = 20, because a rerun or retry charges again. Fix both in one change. | 0 now, 4 after the fix | 5 | 0 → 20 | billing.py:94-102 |

Every fix above carries more risk than it should because there is no working test suite (items 16, 18 and 19 in (b)). Each change must therefore start with tests that pin current behavior.

## (d) 30/60/90-day modernization plan

The plan assumes two engineers, called P1 and P2, at most one deploy a day, and finance and payments contacts available for decisions (README.md:29-31). Each step names the files it touches and what "done" means.

### Days 1-30: stop the money and credential problems

1. **Rotate and remove secrets** (P1, days 1-3). Rotate the SMTP password, the API token and the secret key. Read them from the environment or a secret store, and remove them from source. Decide with the platform team whether to purge them from git history. Files: `config.py` (config.py:5-11), `billing.py` (billing.py:8, billing.py:68). Done when `config.py` contains no secrets and the old values are revoked.
2. **Make the database path configurable and isolate the tests** (P2, days 1-5). Read `DB_PATH` from the environment, with no production default (config.py:13). Add a new `tests/conftest.py` that points the code at a temporary SQLite file and puts the project root on the import path. Rewrite `test_db_roundtrip` to use it (tests/test_billing.py:18-23). Fix the two stale tests to assert current behavior, with a tolerance for float tax (tests/test_billing.py:9-15). Add `pytest` to a dev requirements file. Done when `pytest` passes on a laptop and cannot open the production database.
3. **Fix the charge path and make it idempotent, in one change** (P1, days 4-15).
   - Have `get_invoice` return named columns, either through `sqlite3.Row` in `get_conn` (db.py:7-9) or explicit indexing (billing.py:47-49).
   - Convert the total to cents with `Decimal` rounding half-up (billing.py:97).
   - Send the invoice id as the idempotency key if the payments team's gateway supports one. **Unsure** whether it does; ask them.
   - Record each charge attempt before posting it, with a schema change in `db.py` (db.py:36-41): a charges table with a unique constraint on the invoice id, inserted in the same transaction that claims the invoice, so two overlapping runs of the nightly job cannot both post a charge; mark the attempt succeeded or failed from the gateway's answer, and have the job skip invoices with a succeeded charge (billing.py:94-103).
   - Add a timeout and error handling to the gateway call (billing.py:106-113).
   - Before deploying, check with finance which invoices have gone uncharged, and plan a controlled catch-up run.
4. **Fix the tax state** (P2, days 6-20). Agree with finance where a customer's state comes from. Add a column to `customers` (db.py:33-35) and backfill it. Pass the state into `generate_invoice` instead of `"CA"` (billing.py:12-20). Make an unknown state an error instead of 0% (billing.py:32). Get finance's decision on whether past non-California invoices need correcting.
5. **Parameterize all SQL** (P1 and P2, days 15-30). Change `run_query(sql, params=())` (db.py:12-19). Convert every caller: db.py:22-25, billing.py:36-55, billing.py:73-77, reports.py:14-31. Add a test with a quote character in a name. Close connections with a context manager while touching these functions (db.py:7-19, billing.py:36-44, billing.py:73-77).

### Days 31-60: make the numbers right and the reports run

6. **Move money to `Decimal` and integer cents** (P1). Change `generate_invoice` and `calculate_tax` (billing.py:12-33) and migrate the `REAL` columns to integer cents (db.py:36-41), with characterization tests first. Delete the duplicate `_tax` (reports.py:9-11) so `config.py` (config.py:15) is the single source of tax rates.
7. **Repair month-end reporting** (P2).
   - Add an `issued_at` timestamp column, set in `save_invoice` (billing.py:39-41, db.py:36-41).
   - Point `monthly_report` and `invoice_age_days` at it, using time-zone-aware UTC timestamps (reports.py:14-24, reports.py:37-41).
   - Exclude `void` invoices from totals, the report and the export (reports.py:27-31, db.py:47-53).
   - Write CSV with the `csv` module (reports.py:20-23, db.py:50-52).
   - Stream the export from the cursor instead of reading every row into memory (db.py:47-53).
   - Agree with finance which tax rate past reports used.
8. **Persist line items and void reasons** (P1). Add a line-item table and a void reason column (db.py:28-44). Save both (billing.py:36-44, billing.py:73-77). This makes invoices re-sendable and auditable.
9. **Add timeouts and cleanup to outbound calls** (P2). Use an SMTP timeout and `try/finally` around the session (billing.py:66-70), and give the analytics connection a deliberate timeout in read-only mode (db.py:56-58).
10. **Add CI** (P2). Create a CI workflow file (for example `.github/workflows/tests.yml`) that runs `pytest` with the `tests/conftest.py` of step 2 on every change.

### Days 61-90: reduce the cost of change

11. **Settle the web-layer question and the dependency pins** (P1). Find out whether any deployed web layer imports `config.py`.
    - If none does, remove `flask`, `requests` and `gunicorn`, and delete `DEBUG`, `ALLOWED_HOSTS` and `SESSION_COOKIE_SECURE` (requirements.txt:2-4, config.py:3, config.py:18-20).
    - If one does, upgrade the pins to supported versions, set `DEBUG = False`, list real host names, set `SESSION_COOKIE_SECURE = True`, and test that layer.
12. **Break up `billing.py`** (P1 and P2), now that tests exist. Create new modules for invoice math and tax, persistence, email, and payments. Move the code from billing.py:12-113 into them, keeping `billing.py` as a thin compatibility layer for one release. Decide whether to implement `apply_discount` (billing.py:80-86) or remove it.
13. **Operational basics** (P2). Add logging and failure alerts to the nightly charge (billing.py:94-113) and the report jobs (reports.py:14-41); no module in this repository logs anything today. Bring the job scripts into this repository so the entry points are visible, and correct the run instructions in `README.md` (README.md:20-25).

Out of scope for the first 90 days: replacing SQLite, and any rewrite beyond the module division. Both should wait until the tests and the money fixes have been in production for a full month-end close.

## Open questions and things I could not verify

- **Charges:** is the nightly charge actually failing in production, as the code says (billing.py:97)? If so, since when, and how have customers been charged meanwhile?
- **Customer location:** where does a customer's state live today? Nothing in the schema stores it (db.py:33-35).
- **Production schema:** does the production database match `init_schema`? In particular, does it have a `created` or `issued_at` column (reports.py:17, reports.py:39)?
- **Web layer:** is there one that reads `config.py` and uses the pinned flask and gunicorn? Items 1, 6, 15, 20 and 21 change severity with the answer.
- **API token:** what is `API_TOKEN` (config.py:6) used for, and how does the gateway authenticate this service (billing.py:111)?
- **Test command:** following the README, `pytest tests/` (README.md:25) will probably fail to import `billing`, because nothing puts the project root on the import path. I did not run it.
