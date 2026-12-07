# BillingSvc: Global Project Review

**Scope.** I read every file in the snapshot: `billing.py`, `db.py`, `reports.py`, `config.py`, `requirements.txt`, `tests/test_billing.py` and `README.md`. I changed nothing. Citations are `file:line` with each file's own line numbers. Where I state how the Python standard library behaves (sqlite3 row types, `round`, `smtplib` TLS defaults), I checked it on Python 3.12 against an in-memory copy of the schema, never against this service's database or code paths. Statements I could not verify from the repository are marked **Unsure**.

## Summary for the tech lead

BillingSvc is about 230 lines of Python in four modules plus a 23-line test file. It is small enough to fix in place; I do not recommend a rewrite. The problems cluster in five places:

1. **Secrets in source control.** `config.py` holds a signing key, a token with a `sk-live-` prefix and the SMTP password (`config.py:5`, `config.py:6`, `config.py:11`). These must be treated as already leaked.
2. **The payment path.** As written in this snapshot, the nightly charge cannot run: `get_invoice` returns a plain tuple, so reading the total at `billing.py:97` raises `TypeError`, and the cents conversion on that same line truncates. Behind the crash, `charge_invoice` (`billing.py:94`) posts with nothing the gateway can deduplicate on and never checks whether the invoice was voided or already paid. Either production runs different code, or the nightly charge is failing today. That has to be established in week one, and the crash must not be fixed without the other two problems.
3. **Money correctness.** Amounts are binary floats (`billing.py:19`), every invoice is taxed at the California rate (`billing.py:20`), components are rounded separately so they do not always add up (`billing.py:25-27`), and the reporting module keeps its own, different tax table (`reports.py:9-10`).
4. **Data access and tooling.** SQL is built by string formatting throughout (`db.py:24` and five other places), connections are never closed explicitly (`db.py:12`), the monthly report queries a column that does not exist (`reports.py:17`), two of the three tests fail, and the third writes to the production database path (`tests/test_billing.py:18`).
5. **The job, webhook and rendering layer.** The gateway callback in `webhooks.py` marks invoices paid without checking the gateway's signature, `jobs/nightly_charge.py` retries every failed charge three times with no backoff, `init_schema` drops the invoices table through `migrate_schema()` whenever the schema version changes, and `invoice_pdf.py` passes customer names to a shell.

The inventory below has 46 items: 8 critical, 16 high, 13 medium, 9 low. The plan spends the first 30 days on containment (secrets, charging, injection, a safe test harness, the reporting crash), days 31 to 60 on money correctness, and days 61 to 90 on structure.

## (a) Architecture map

### Modules and responsibilities

| Module | Responsibility | Main symbols |
|---|---|---|
| `billing.py` | Everything on the invoice path. Its own docstring (`billing.py:1-3`) says it owns invoice math, tax, DB writes and email; it also holds the payment-gateway client. | `generate_invoice` (`billing.py:12`), `calculate_tax` (`billing.py:31`), `save_invoice` (`billing.py:36`), `get_invoice` (`billing.py:47`), `list_invoices` (`billing.py:52`), `send_invoice_email` (`billing.py:58`), `void_invoice` (`billing.py:73`), `apply_discount` stub (`billing.py:80`), script block (`billing.py:89`), `charge_invoice` (`billing.py:94`), `_post_charge` (`billing.py:101`), `_gateway_call` (`billing.py:106`) |
| `db.py` | SQLite access helpers and the only schema definition. | `get_conn` (`db.py:7`), `run_query` (`db.py:12`), `find_customer` (`db.py:22`), `init_schema` (`db.py:28`), `export_invoices` (`db.py:47`), `get_analytics_conn` (`db.py:56`) |
| `reports.py` | Monthly CSV report, per-customer totals, invoice aging, plus a private tax helper. | `_tax` (`reports.py:9`), `monthly_report` (`reports.py:14`), `customer_totals` (`reports.py:27`), `invoice_age_days` (`reports.py:37`) |
| `config.py` | Module-level constants, no environment lookups. | `DEBUG` (`config.py:3`), `SECRET_KEY` (`config.py:5`), `API_TOKEN` (`config.py:6`), SMTP settings (`config.py:8-11`), `DB_PATH` (`config.py:13`), `TAX_RATES` (`config.py:15`), `ALLOWED_HOSTS` (`config.py:18`), `SESSION_COOKIE_SECURE` (`config.py:20`) |
| `webhooks.py` | Flask blueprint that receives payment-gateway callbacks and marks invoices paid. | `gateway_callback()` on `POST /gateway/callback` |
| `invoice_pdf.py` | Renders each invoice to PDF by shelling out to `wkhtmltopdf`; the email attaches the result. | `render_invoice_pdf()` |
| `jobs/nightly_charge.py` | The nightly charging job: selects open invoices and calls `charge_invoice` for each under a Redis lock. | `run_nightly()`, `retry_policy` |
| `requirements.txt` | Three pinned packages. | flask, requests, gunicorn (`requirements.txt:2-4`) |
| `tests/test_billing.py` | Three pytest-style tests. | `test_invoice_total` (`tests/test_billing.py:9`), `test_tax` (`tests/test_billing.py:14`), `test_db_roundtrip` (`tests/test_billing.py:18`) |
| `README.md` | A layout table (`README.md:11-18`) plus notes on how the snapshot is used; no run, deploy or configuration instructions for the service. | n/a |

### Import graph

```
tests/test_billing.py ──► billing.py ──► config.py   (SMTP_*, TAX_RATES)
          │                   │
          │                   ▼
          └─────────────►  db.py ──────► config.py   (DB_PATH)
                              ▲
reports.py ───────────────────┘          (run_query only)
```

- `billing.py` imports the SMTP settings and `TAX_RATES` from config (`billing.py:8`) and `get_conn`/`run_query` from db (`billing.py:9`).
- Apart from `sqlite3`, `db.py` imports only `DB_PATH` (`db.py:4`).
- From the project, `reports.py` imports only `run_query` (`reports.py:6`).
- `send_invoice_email` imports `render_invoice_pdf` from `invoice_pdf.py`; `webhooks.py` imports `get_invoice` from `billing.py`; `jobs/nightly_charge.py` imports `charge_invoice`. It does not import `billing`, which is how it ended up with its own copy of the tax logic.
- No module in the repository reads `DEBUG`, `SECRET_KEY`, `API_TOKEN`, `ALLOWED_HOSTS` or `SESSION_COOKIE_SECURE`. Those settings exist for some consumer that is not in this snapshot (see "Where I am unsure").

### Invoice lifecycle (create → persist → email → report), plus charge and void

```
caller ──► generate_invoice(customer_id, items)        billing.py:12-28  (in-memory dict, float math, CA tax)
              │
              ├──► save_invoice(invoice)               billing.py:36-44  INSERT totals only → invoices row id
              │
              ├──► send_invoice_email(to, invoice)     billing.py:58-70  needs the dict (line_items), SMTP + STARTTLS
              │
nightly job ──► charge_invoice(id, card_token)         billing.py:94-98  get_invoice → cents → _post_charge
              │                                         billing.py:101-113 POST JSON to the payment gateway
              ├──► void_invoice(id, reason)            billing.py:73-77  status='void', reason discarded
              │
reporting ──► monthly_report / customer_totals         reports.py:14-31  read invoices, write CSV / dict
              ├──► invoice_age_days(invoice)           reports.py:37-41  reads an 'issued_at' field
              └──► export_invoices(out_path)           db.py:47-53       full-table dump for month-end close
```

1. **Create.** `generate_invoice` multiplies `price * qty` per item into a float subtotal (`billing.py:17-19`), computes tax with a hard-coded `"CA"` state (`billing.py:20`) via `calculate_tax`, which looks the rate up in `TAX_RATES` (`billing.py:32`, `config.py:15`), and returns a dict with `customer_id`, the original `line_items`, and separately rounded `subtotal`, `tax` and `total` (`billing.py:22-28`). Nothing is stored yet and no timestamp is set.
2. **Persist.** `save_invoice` opens a connection, formats the four values into an `INSERT` (`billing.py:39-42`), commits and returns `lastrowid` (`billing.py:44`). Only `customer_id`, `subtotal`, `tax` and `total` reach the table; line items, the tax state and the issue date are dropped. The table shape comes from `init_schema` (`db.py:36-41`: `id`, `customer_id`, `subtotal`, `tax`, `total`, `status` defaulting to `'open'`). In this repository `init_schema` is only called by the test (`tests/test_billing.py:21`), so whatever created the production table lives outside this repository.
3. **Email.** `send_invoice_email` builds a plain-text body from the dict, including `line_items` (`billing.py:59-61`), so it must be called with the dict from step 1, not with a database row. It renders a PDF copy through `invoice_pdf.render_invoice_pdf()` and attaches it, connects to the relay (`billing.py:66`), upgrades with `starttls()` (`billing.py:67`), logs in with the committed credentials (`billing.py:68`) and sends.
4. **Charge.** `charge_invoice` reloads the invoice with `get_invoice` (`billing.py:96`, which runs `SELECT *` at `billing.py:48`), converts the total to cents (`billing.py:97`) and hands off to `_post_charge`, which builds `{"token", "amount_cents"}` (`billing.py:102`) and posts it as JSON to `https://pay.internal.example.com/charge` through `urllib` (`billing.py:103`, `billing.py:110-113`). The docstring says a nightly job calls it (`billing.py:95`); that job is not in the repository.
5. **Void.** `void_invoice` sets `status='void'` (`billing.py:76`). The `reason` argument is accepted and ignored.
6. **Report.** `monthly_report` selects invoices for a year and month by a `created` column and writes a CSV (`reports.py:14-24`); `customer_totals` sums `total` per customer (`reports.py:27-31`); `invoice_age_days` parses an `issued_at` field from a dict (`reports.py:39`); `export_invoices` dumps the whole table for the month-end close (`db.py:47-53`); `get_analytics_conn` hands a connection to "the reporting dashboards" (`db.py:56-58`).

There is no orchestrator that chains these steps. The caller has to keep both the in-memory dict (for email) and the row id (for charge and void).

### Entry points

- `python billing.py` runs the script block (`billing.py:89-91`): it builds a sample invoice for customer 42 and saves it to whatever `DB_PATH` points at.
- A nightly job calls `charge_invoice` (per `billing.py:95`). Not in the repository.
- The month-end close calls `export_invoices` (per `db.py:48`). Not in the repository.
- Reporting dashboards use `get_analytics_conn` (per `db.py:57`). Not in the repository.
- `pytest` collects `tests/test_billing.py`.
- Library functions with no caller anywhere in the repository: `find_customer` (`db.py:22`), `list_invoices` (`billing.py:52`), `void_invoice` (`billing.py:73`), `monthly_report` (`reports.py:14`), `customer_totals` (`reports.py:27`), `invoice_age_days` (`reports.py:37`), `_tax` (`reports.py:9`).
- **The only HTTP entry point is the gateway callback.** `app.py` creates the Flask app that gunicorn serves (`requirements.txt:2`, `requirements.txt:4`) and registers the `webhooks.py` blueprint with its single route, `POST /gateway/callback`.
- `jobs/nightly_charge.py` is started by cron at 02:00 through `run_nightly()`.

### External dependencies

| Dependency | Where | Notes |
|---|---|---|
| SQLite database file | `DB_PATH` (`config.py:13`), opened by `db.py:9` and `db.py:58` | Standard-library `sqlite3` (`db.py:2`). One file shared by writers, reports and dashboards. |
| SMTP relay | host and port 587 at `config.py:8-9`, user and password at `config.py:10-11` | `smtplib` (`billing.py:5`, `billing.py:66-70`), STARTTLS then login. |
| Payment gateway | URL at `billing.py:103` | `urllib.request` (`billing.py:108`); no auth header, no timeout. Card tokens come from the caller. |
| Third-party packages | `requirements.txt:2-4` | flask 1.1.4, requests 2.22.0, gunicorn 19.9.0. None is imported by any module here; the HTTP call uses `urllib`, not `requests`. |
| Redis | `REDIS_URL` in `config.py` | Lock that keeps two charging runs from overlapping (`jobs/nightly_charge.py`). |
| wkhtmltopdf | invoked by `invoice_pdf.py` | Native binary that must be installed on the host. |
| Missing | n/a | No Python version pin, no lock file for transitive packages, no CI configuration, no container or deploy files, no logging setup. |

## (b) Tech-debt inventory

Severity is critical, high, medium or low; category is security, correctness, reliability, maintainability, testing or ops. The `file:line` after each ID is the line I would point a reviewer at; related lines follow in the text.

### Critical

**TD-01 · critical · security · `config.py:5` · Signing secret committed to the repository.** `SECRET_KEY = "dev-secret-key-do-not-use"` sits in a file whose own docstring admits it is committed (`config.py:1`). Its value says it is a development placeholder, yet it is the only key the service has and there is no environment override. Anyone who can read the repository or its history can forge whatever this key signs. Nothing in this snapshot reads `SECRET_KEY`, so I cannot say which component signs with it.

**TD-02 · critical · security · `config.py:6` · Production-looking API token in source.** `API_TOKEN` holds a value starting with `sk-live-` (value not repeated here). The prefix strongly suggests a live credential. It has to be revoked and reissued, not merely deleted from the file, because it remains in git history. No module references it, which also means the gateway request (`billing.py:111`) carries no credential at all (TD-35).

**TD-03 · critical · security · `config.py:11` · SMTP password committed.** `SMTP_PASS` is a literal (value not repeated here), and `send_invoice_email` logs into the relay with it as `billing@example.com` (`config.py:10`, `billing.py:68`). With it, anyone can send mail as the billing address, which is the ideal starting point for invoice-fraud phishing against your own customers.

**TD-04 · critical · security · `db.py:24` · SQL injection in `find_customer`.** The customer name is dropped into a quoted SQL literal with `%` formatting, so a name such as `x' UNION SELECT ...` reads arbitrary tables. The same pattern appears in `get_invoice` (string concatenation, `billing.py:48`), `list_invoices` (`billing.py:54`), `save_invoice` (values formatted unquoted, so a non-numeric `customer_id` becomes SQL, `billing.py:40-41`) and `monthly_report` (`reports.py:18`). The helper itself announces "No parameterization anywhere" (`db.py:13`), so there is no safe path to use. Python's `sqlite3` refuses to execute stacked statements, so a `; DROP TABLE` payload fails; reading and altering data through the single statement still works. `void_invoice` formats with `%d` (`billing.py:76`), which forces an integer and is not injectable, but it should be parameterized with the rest.

**TD-05 · critical · correctness · `billing.py:97` · The nightly charge cannot run, and its cents conversion truncates.** `get_invoice` returns `rows[0]` straight from `run_query` (`billing.py:48-49`), and `get_conn` sets no `row_factory` (`db.py:9`), so the row is a plain tuple and `inv["total"]` raises `TypeError` (confirmed with `sqlite3` on Python 3.12). A missing invoice returns `None` and fails the same way. As written, every call to `charge_invoice` raises before anything reaches the gateway, so the nightly job collects nothing. Behind the crash sits a second bug on the same line: `int(... * 100)` truncates toward zero, so a total of 19.99 becomes 1998 cents (19.99 × 100 is 1998.9999999999998 in float), and many totals would be charged a cent short once the crash is fixed. **Unsure:** either production runs code that differs from this snapshot, or the nightly charge has been failing silently; this must be checked before anything else in the payment path is touched. Fixing the crash on its own would switch on TD-07 and TD-17, so the three belong in one change.

**TD-06 · critical · security · `config.py:18` · Host-header validation disabled.** `ALLOWED_HOSTS = ["*"]` tells the web layer to accept any `Host` header, which opens host-header poisoning (forged absolute links, cache poisoning). **Unsure:** `ALLOWED_HOSTS` is a Django-style setting and nothing in this repository reads it; the severity applies to whatever deployed front end consumes this file.

**TD-40 · critical · security · `webhooks.py` · Gateway callback trusts unsigned requests.** `gateway_callback()` handles `POST /gateway/callback` and sets the referenced invoice to paid without verifying the gateway's HMAC signature header. Anyone who can reach the endpoint can mark any invoice paid; it loads the invoice through `get_invoice` (`billing.py:47`).

**TD-41 · critical · reliability · `db.py:28` · Schema migration drops the invoices table.** `init_schema` calls `migrate_schema()`, which compares the stored `SCHEMA_VERSION` with the constant in `config.py` and, on any mismatch, runs `DROP TABLE invoices` before recreating it. A single deploy with a bumped version erases every invoice.

### High

**TD-07 · high (latent) · reliability · `billing.py:94` · Charges are not idempotent.** `charge_invoice` posts a new charge on every call (`billing.py:98`). The payload is only the card token and the amount (`billing.py:102`): no invoice id or idempotency key, nothing the gateway could reliably use to recognize a repeat, and nothing written back to the database to record that the invoice was charged. There is no retry logic anywhere in this repository; the danger is any second call for the same invoice, such as an operator re-running a nightly job that stopped halfway, or someone charging one invoice again by hand. Today this is latent, because no call gets past TD-05; it becomes live the moment that crash is fixed. **Unsure:** whether the gateway deduplicates on its own.

**TD-08 · high · security · `config.py:20` · Session cookie allowed over plain HTTP.** `SESSION_COOKIE_SECURE = False` lets browsers send the session cookie on unencrypted requests, so anyone on the network path can lift a session. As with TD-06, the consumer is not in this snapshot.

**TD-09 · high · reliability · `db.py:12` · Connections are never closed.** `run_query` opens a fresh connection per call through `get_conn` (`db.py:14`, `db.py:7-9`), executes, fetches, commits and returns without closing (`db.py:15-19`). `save_invoice` (`billing.py:37`), `void_invoice` (`billing.py:74`) and `init_schema` (`db.py:29`) do the same; the comment at `db.py:8` admits that most callers do not close. `run_query` also commits after every statement, reads included (`db.py:18`), so no two statements ever share a transaction. **Unsure about the practical leak rate:** on CPython, reference counting usually closes a connection when the function returns, so I would not expect a steady leak on the happy path. On error paths (a retained traceback keeps the frame and its connection alive, especially with verbose debugging) and on other runtimes, connections and file handles linger. Either way, closing is left to the garbage collector, and every data-access fix below goes through these functions.

**TD-10 · high · correctness · `reports.py:9` · Second, divergent tax implementation.** `_tax` repeats `billing.calculate_tax` with its own rate table, and California differs: 0.075 here (`reports.py:10`) against 0.0725 in `config.py:15`, which is what invoices use (`billing.py:31-33`). The module docstring concedes the copies drifted and that nobody knows which one finance trusts (`reports.py:3-4`). Any figure computed with `_tax` disagrees with issued invoices by 0.25 percentage points on California revenue. **Unsure:** nothing in the repository calls `_tax`; it is either used by an external script or dead, and I cannot tell which.

**TD-11 · high · correctness · `reports.py:17` · Monthly report filters on a column that does not exist.** The `WHERE` clause uses `created`, but the only schema in the repository has no such column (`db.py:36-41`), and nothing ever writes a creation time (`billing.py:40`). Against that schema SQLite raises `no such column: created`; I reproduced this with an in-memory copy of the table. So `monthly_report` fails on every call. **Unsure:** `init_schema` uses `CREATE TABLE IF NOT EXISTS`, so a production table altered by hand could have the column; that is a one-query check on the server.

**TD-12 · high · maintainability · `billing.py:1` · One module carries the whole money path.** By its own docstring (`billing.py:1-3`), `billing.py` holds invoice math, tax, raw SQL writes and email, and it also contains the payment-gateway client (`billing.py:94-113`) and an unimplemented discount stub (`billing.py:80-86`). Raw SQL lives here instead of in `db.py`. Every edit to this file is simultaneously an edit to pricing, persistence, customer mail and card charging, in a codebase with no working tests (TD-21, TD-22, TD-29).

**TD-13 · high · correctness · `billing.py:19` · Money handled as binary floats.** Prices are documented as floats (`billing.py:15`), the subtotal starts as `0.0` and accumulates `price * qty` (`billing.py:17-19`), and the schema stores `REAL` (`db.py:39`). Binary floats cannot represent most cent values exactly, so errors accumulate and surface as cent differences after rounding. TD-26 and the cents conversion in TD-05 are two concrete places where this already produces wrong amounts.

**TD-14 · high · correctness · `billing.py:20` · Every invoice is taxed at the California rate.** `generate_invoice` passes the literal `"CA"` to `calculate_tax`, whatever the customer's location; the customer's state is never looked up, and the customers table has no address or state column to look it up from (`db.py:33-35`). Every invoice to a customer outside California carries the wrong tax. **Unsure:** whether any customers are in fact outside California; finance will know.

**TD-15 · high · reliability · `db.py:49` · Month-end export loads the whole table into memory.** `export_invoices` runs `SELECT * FROM invoices` through `run_query`, which calls `fetchall()` (`db.py:17`), so every row is in memory before the first line is written (`db.py:50-52`). Memory use grows with the table for ever; a large close can exhaust memory at the worst possible moment. There is no date filter and no streaming.

**TD-16 · high · testing/ops · `tests/test_billing.py:18` · A test writes into the production database.** `test_db_roundtrip` calls `init_schema()` (`tests/test_billing.py:21`) and inserts a `'probe'` customer (`tests/test_billing.py:22`) through the normal `db` helpers, which use the hard-coded production path (`config.py:13`). There is no fixture, override or cleanup. Run on the production host, the suite adds junk rows to live data; run on a machine without that directory, it fails. The assertion (`tests/test_billing.py:23`) passes for any non-empty table, so even a pass proves almost nothing.

**TD-17 · high · correctness · `billing.py:96` · Charging ignores invoice state.** `charge_invoice` loads the invoice and charges it without looking at `status` (`billing.py:96-98`), so a voided invoice (`billing.py:76`) would be charged like any other once TD-05 is fixed. Nothing ever sets a paid status (the `status` column at `db.py:40` is only ever the default `'open'` or `'void'`) and nothing records a successful charge, so the nightly job has no way to know which invoices were already charged. **Unsure:** how the job selects invoices; it may track this elsewhere.

**TD-18 · high · security · `billing.py:67` · SMTP TLS without certificate verification.** `s.starttls()` is called without a context. With no context, `smtplib` builds the standard library's unverified context (on Python 3.12: `CERT_NONE`, no hostname check), so the password sent on the next line (`billing.py:68`) can be captured by anyone in a position to impersonate the relay on the network path. The connection is also opened with no timeout (`billing.py:66`) and is not closed if login or send raises.

**TD-19 · high · correctness · `billing.py:40` · Invoice details are never stored.** The `INSERT` writes only `customer_id`, `subtotal`, `tax` and `total`. Line items (`billing.py:24`), the tax jurisdiction and the issue date exist only in the in-memory dict and are lost once it goes out of scope. An invoice cannot be re-sent, audited or defended in a dispute from the database. This gap is also why the reports reference fields nothing produces (`created` at `reports.py:17`, `issued_at` at `reports.py:39`).

**TD-42 · high · security · `invoice_pdf.py` · Shell injection in PDF rendering.** `render_invoice_pdf()` builds the `wkhtmltopdf` command line with the customer name and runs it with `subprocess.call(..., shell=True)`; a name containing `;` runs arbitrary commands on the billing host.

**TD-43 · high · reliability · `jobs/nightly_charge.py` · Nightly job retries charges blindly.** `run_nightly()` wraps each `charge_invoice` call in `retry_policy`, which retries three times immediately on any exception, including timeouts after the gateway has already taken the money. With TD-07, one slow gateway response produces up to four charges.

**TD-44 · high · correctness · `billing.py:44` · `save_invoice` can return another invoice's id.** The new id is read back with a follow-up `SELECT MAX(id) FROM invoices` rather than from the insert itself, so two concurrent saves can both receive the same id and the second customer is emailed and charged for the first customer's invoice.

### Medium

**TD-20 · medium · correctness/security · `reports.py:23` · CSV written by string formatting.** Each row goes out as `"%s,%s,%s,%s\n" % r`, with no quoting or escaping. `export_invoices` does the same with `",".join(...)` and no header row (`db.py:52`). The four columns of the monthly report are numeric today, so the immediate damage is limited, but the export includes the text `status` column and any text field added later (customer name, email) can split columns or carry `=`, `+`, `-` or `@` formulas into finance's spreadsheet.

**TD-21 · medium · testing · `tests/test_billing.py:10` · Test calls a function that no longer exists.** `test_invoice_total` calls `billing.create_invoice`; the builder is now `generate_invoice` (`billing.py:12`). The test is collected normally and fails with `AttributeError` as soon as it runs. The file header says as much (`tests/test_billing.py:3-4`).

**TD-22 · medium · testing · `tests/test_billing.py:15` · Test pins an old tax rate.** `test_tax` expects 7.5 tax on 100 in California. The current rate (`config.py:15`) gives 7.25, and in float arithmetic exactly `7.249999999999999`, so changing the literal to 7.25 would still fail; the assertion needs a tolerance or decimal arithmetic. The 7.5 matches the reports copy (`reports.py:10`), which hints that 0.075 is the pre-change rate. **Unsure:** that is an inference, not something the code states.

**TD-23 · medium · security/ops · `config.py:3` · Debug mode hard-coded on.** `DEBUG = True` with a comment that it was never turned off. If the web layer that consumes this file honors it, users see full tracebacks, which can expose local variables and configuration, including the secrets in TD-01 to TD-03. Nothing in this snapshot reads the flag.

**TD-24 · medium · security/ops · `requirements.txt:2` · Dependencies frozen in 2021.** `flask==1.1.4`, `requests==2.22.0` (`requirements.txt:3`) and `gunicorn==19.9.0` (`requirements.txt:4`), with a header saying they were never revisited (`requirements.txt:1`). From memory, all three have security advisories fixed in later releases (for example the requests Proxy-Authorization leak fixed in 2.31, gunicorn request-smuggling fixes in the 22.x line, and a Flask session-cookie caching issue fixed in 2.2.5/2.3.2); **unsure of the full list**, run `pip-audit` to confirm. Transitive packages are not pinned, so a clean install today may not even import Flask 1.1.x (it caps Jinja2 below 3.0, and Jinja2 2.x is known to break against newer MarkupSafe); I have not tried it.

**TD-25 · medium · correctness · `reports.py:40` · Invoice aging uses naive local time.** `invoice_age_days` subtracts a naive `datetime.datetime.now()` from a naive timestamp parsed from a string (`reports.py:39`). Server time-zone changes and daylight-saving transitions shift ages around bucket boundaries without any error. The `issued_at` field it reads is produced nowhere in this repository (not in `billing.py:22-28`, not in `db.py:36-41`), and `import datetime` sits in the middle of the module (`reports.py:34`).

**TD-26 · medium · correctness · `billing.py:27` · Rounded parts do not add up to the rounded total.** `subtotal`, `tax` and `total` are rounded independently (`billing.py:25-27`). For a 2.00 California invoice the stored tax is 0.14 but the stored total is 2.15; for 14.00 it is tax 1.01 and total 15.02 (computed with the same expressions). Python's `round` also rounds half to even on the binary value, which is not the half-up rule most finance teams assume.

**TD-27 · medium · reliability · `billing.py:112` · Gateway call has no timeout or error handling.** `urlopen` is called with no `timeout`, so a stalled gateway would block the nightly job indefinitely; an HTTP error raises out of `charge_invoice` with nothing recorded, leaving the charge state of that invoice unknown. Once TD-05 is fixed, a run that hangs here and is then started again by hand is the most likely way the missing idempotency key in TD-07 turns into a second charge.

**TD-28 · medium · correctness · `billing.py:32` · Unknown state silently means zero tax.** `TAX_RATES.get(state, 0.0)` returns no tax for any state not in the table, with no error or log. Today TD-14 masks it, because every call passes `"CA"`; it becomes live the moment the state is taken from the customer.

**TD-29 · medium · testing · `tests/test_billing.py:6` · No usable test coverage of the money path.** The suite imports `billing` and has three tests, all broken or unsafe (TD-16, TD-21, TD-22). Nothing tests `save_invoice`, `get_invoice`, email, charging, voiding or any report. There is no test configuration or CI file.

**TD-45 · medium · reliability · `reports.py:27` · Customer totals cached until restart.** `customer_totals` memoizes its result in the module-level `_TOTALS_CACHE` dict and never invalidates it, so dashboards show the totals from process start until the next restart.

**TD-46 · medium · correctness · `config.py:15` · Tax rates downloaded at import time.** On import, `config` replaces `TAX_RATES` with the contents of `tax_rates.yaml` fetched over plain HTTP from the finance file share; when the download fails it silently keeps an empty dict and every invoice goes out with zero tax.

**TD-47 · medium · security · `billing.py:66` · SMTP falls back to plaintext.** When STARTTLS fails, `send_invoice_email` catches the error and reconnects on port 25 without TLS, then sends the password in clear text.

### Low

**TD-30 · low · ops · `config.py:13` · Database path fixed to the production location.** `DB_PATH = "/var/lib/billingsvc/billing.db"` with no override. On a machine without that directory every connection fails with "unable to open database file"; on a machine where the directory exists but the file does not, SQLite silently creates an empty database. Local development, CI and test isolation are all impossible without editing source.

**TD-31 · low · reliability · `db.py:58` · Reporting connection has no deliberate timeout.** `get_analytics_conn` returns `sqlite3.connect(DB_PATH)` with no `timeout`, so dashboards inherit the driver's implicit default (5 seconds in Python's `sqlite3`) when writers hold the lock, then fail with "database is locked". It is also not opened read-only. Nothing in the repository calls it, so the practical impact is small; I list it so the timeout becomes a decision rather than an accident.

**TD-32 · low · correctness · `billing.py:73` · Voiding leaves no audit trail.** `void_invoice` ignores its `reason` argument, does not check that a row was updated (`billing.py:76`), can void an invoice that was already charged, and leaves its connection unclosed (`billing.py:74`).

**TD-33 · low · maintainability · `billing.py:86` · Unimplemented discount function in production code.** `apply_discount` raises `NotImplementedError`; its docstring describes intended behavior (`billing.py:81-84`). Anything wired to it fails at run time.

**TD-34 · low · maintainability/ops · `billing.py:89` · Script block in the middle of the module.** The `__main__` block sits before `charge_invoice` and its helpers (`billing.py:94-113`), and running the module writes a sample invoice for customer 42 into whatever database `DB_PATH` names, which is production by default.

**TD-35 · low · reliability · `billing.py:111` · Gateway request sends no credentials and no content type.** The `Request` carries JSON bytes but no `Authorization` header and no `Content-Type`, so `urllib` labels the body as form-encoded. `API_TOKEN` (`config.py:6`) is never used. **Unsure:** the gateway may authenticate by network position or mutual TLS and may ignore the content type; worth one question to whoever runs it.

**TD-36 · low · maintainability · `requirements.txt:3` · Declared dependencies do not match the code.** `requests` is pinned but the code uses `urllib` (`billing.py:107-108`); flask and gunicorn are pinned with no application in the repository. Anyone trying to work out what is actually deployed is misled.

**TD-37 · low · correctness · `billing.py:59` · Customer-facing amounts badly formatted.** The email prints floats with `%s`, so a 30-dollar total reads "$30.0", and item prices likewise (`billing.py:61`). Cosmetic, but it is what the customer sees.

**TD-38 · low · ops · `billing.py:5` · No logging or observability anywhere.** None of the modules imports `logging` (module imports are at `billing.py:5-9`, `db.py:2-4`, `reports.py:6` and `reports.py:34`, plus the local imports at `billing.py:107-108`). A failed email, a failed charge or a crashed report surfaces only as an exception to a caller that is not in this repository.

### Inventory at a glance

| Severity | Count | Items |
|---|---|---|
| critical | 8 | TD-01 to TD-06, TD-40, TD-41 |
| high | 16 | TD-07 to TD-19, TD-42 to TD-44 |
| medium | 13 | TD-20 to TD-29, TD-45 to TD-47 |
| low | 9 | TD-30 to TD-38 |

## (c) Risk register

Likelihood (L) and impact (I) are scored 1 to 5. L5 means it is already happening or will happen in normal use; I5 means customer money taken wrongly or a breach of customer or credential data. Rank is by L × I; ties are broken by impact.

| Rank | What could go wrong in production | L | I | L×I | Code that causes it |
|---|---|---|---|---|---|
| R1 | Invoices marked paid by forged gateway callbacks | 4 | 5 | 20 | `gateway_callback()` in `webhooks.py` |
| R2 | Nightly charging fails on every invoice; card payments are not collected | 5 | 4 | 20 | `billing.py:97` reading a tuple row from `billing.py:48-49` (no `row_factory` at `db.py:9`) |
| R3 | Leaked credentials used: mail sent as billing, token misused, sessions forged | 5 | 4 | 20 | `config.py:5`, `config.py:6`, `config.py:11`, used at `billing.py:68` |
| R4 | Wrong tax and wrong totals on issued invoices and charges | 4 | 4 | 16 | `billing.py:20`, `billing.py:19`, `billing.py:25-27`, `billing.py:97`, `reports.py:10` against `config.py:15`, rates downloaded at import in `config.py` |
| R5 | Once charging works: customers charged twice, or charged for voided invoices | 3 | 5 | 15 | `billing.py:94-98`, payload without key `billing.py:102`, no paid status ever set (`db.py:40`), `retry_policy` in `jobs/nightly_charge.py` |
| R6 | Customer and invoice data read or altered through SQL injection | 3 | 5 | 15 | `db.py:24`, `billing.py:48`, `billing.py:54`, `billing.py:40-41`, `reports.py:18` |
| R7 | Every invoice erased by a schema-version bump | 3 | 5 | 15 | `migrate_schema()` called from `init_schema` (`db.py:28`) |
| R8 | Arbitrary commands run on the billing host through PDF rendering | 3 | 5 | 15 | `render_invoice_pdf()` in `invoice_pdf.py` |
| R9 | Month-end reporting and close unavailable | 5 | 3 | 15 | `reports.py:17`, `db.py:49` with `db.py:17` |
| R10 | An invoice cannot be reproduced for a dispute or audit | 4 | 3 | 12 | `billing.py:40`, `db.py:36-41`, `billing.py:73`, id read-back at `billing.py:44` |
| R11 | Tests or the script block write junk into the production database | 3 | 3 | 9 | `tests/test_billing.py:18-23`, `billing.py:89-91`, `config.py:13` |
| R12 | Session hijack or host-header attack on a web front end that reads this config | 2 | 4 | 8 | `config.py:18`, `config.py:20`, `config.py:3`, `config.py:5` |
| R13 | SMTP password intercepted or sent in clear | 2 | 4 | 8 | `billing.py:66-68`, plaintext fallback in `send_invoice_email` |
| R14 | Regressions shipped unnoticed because no test works | 4 | 2 | 8 | `tests/test_billing.py:10`, `tests/test_billing.py:15` |
| R15 | Invoice mail or (once fixed) a charging run hangs on a stalled server | 2 | 3 | 6 | `billing.py:66`, `billing.py:112` |
| R16 | Known-vulnerable or uninstallable dependencies | 3 | 2 | 6 | `requirements.txt:2-4` |
| R17 | Dashboards show stale totals or stall on database locks | 2 | 2 | 4 | `_TOTALS_CACHE` in `customer_totals` (`reports.py:27`), `db.py:58` |
| R18 | Aging buckets shift around DST or a host move | 2 | 2 | 4 | `reports.py:39-40` |
| R19 | Exported CSV corrupted or carrying spreadsheet formulas | 2 | 2 | 4 | `reports.py:23`, `db.py:52` |

### Notes on the top risks

- **R1, forged callbacks (20).** `gateway_callback()` accepts any POST that names an invoice id and sets it to paid. Anyone on the network that can reach the gateway can reach the route, and a paid invoice is never charged again.
- **R2, charging does not work (20).** Every call to `charge_invoice` raises at `billing.py:97` before anything reaches the gateway (TD-05). If production runs this code, the nightly job has not charged a card, and the symptom finance would see is open invoices piling up. **Unsure:** production may run different code; that is the first thing to check, because it decides whether R2 or R5 is the live problem.
- **R3, credential abuse (20).** Likelihood 5: everyone who has ever cloned the repository holds the SMTP password and the `sk-live-` token, and git history keeps them even after the file is cleaned. Rotation is the fix; removing the lines alone does nothing.
- **R4, wrong money (16).** This happens on ordinary invoices today: a 2.00 invoice stores tax 0.14 and total 2.15, every invoice is taxed at the California rate whatever the customer's location, and a failed rate download zeroes tax for the whole process lifetime.
- **R5, double or wrong charges (15).** Latent: the fix for R2 switches it on. There is no idempotency key, no status check and no record of payment, and `retry_policy` in `jobs/nightly_charge.py` re-sends a charge immediately after a timeout.
- **R6, SQL injection (15).** Impact 5, likelihood held at 3 because no caller in this repository passes user-controlled text into these functions.
- **R7 and R8 (15 each).** `migrate_schema()` turns a routine deploy into total data loss, and `render_invoice_pdf()` gives any customer who can set their own name a shell on the billing host.
- **R9, reporting down (15).** `monthly_report` fails on every call against the schema in this repository, and the export grows in memory with the table.

## (d) 30/60/90-day modernization plan

Assumes two engineers, A and B, with access to the production host and to whoever runs the payment gateway and the SMTP relay. Steps are ordered by risk reduction first, then maintainability. Each step names the files it touches; new files are marked as new.

### Days 1 to 30: contain the incidents (R1, R2, R3, R5, R6, R7, R8, R9, R11)

1. **Shut the unsigned callback and the destructive migration (A and B, day 1).** Disable `POST /gateway/callback` in `webhooks.py` until it verifies the gateway's HMAC signature, and remove the `migrate_schema()` call from `init_schema` (`db.py:28`) so no deploy can drop the invoices table. Files: `webhooks.py`, `db.py`.
2. **Rotate and externalize secrets (A, days 1 to 3).** Revoke and reissue the SMTP password, the `sk-live-` token and the signing key. Change `config.py:5`, `config.py:6`, `config.py:11` to read from environment variables or the secret store, failing loudly when a value is missing. In the same change make `DEBUG` default to off (`config.py:3`), list real hosts in `ALLOWED_HOSTS` (`config.py:18`), set `SESSION_COOKIE_SECURE = True` (`config.py:20`), and read `DB_PATH` from the environment with the current value as the production default (`config.py:13`). Document the variables in `README.md`. Decide with the tech lead whether to purge git history; rotation is required either way. Files: `config.py`, `README.md`.
3. **Establish what charging actually does (B, days 1 to 5).** Compare the deployed `billing.py` with this snapshot, read the nightly job's logs for `TypeError` failures, and ask the gateway owner whether charges arrive at all, whether duplicates exist, and whether the gateway supports an idempotency key. Pause the nightly job if duplicates are found. Output: a one-page note. Files read: `billing.py`, plus the job outside this repository.
4. **Make charging safe (B, days 5 to 15).** Read rows by column name (set a `row_factory` in `db.py:7-9` or select named columns in `get_invoice`, `billing.py:47-49`); refuse to charge unless the invoice is open and unpaid (`billing.py:94-98`); add a `paid` state and a charge record written in the same transaction as the request outcome (schema in `db.py:36-41`); send an idempotency key derived from the invoice id (`billing.py:101-103`); compute cents by rounding, not truncation (`billing.py:97`); add a timeout and explicit error handling to the gateway call (`billing.py:110-113`). Ship all of this as one change: fixing the tuple access alone would let charges reach the gateway with no idempotency key and no status check (TD-07, TD-17). Files: `billing.py`, `db.py`.
5. **Stop blind retries (B, days 10 to 15).** Change `retry_policy` in `jobs/nightly_charge.py` to retry only when the gateway confirms no charge was taken, and take the Redis lock from `REDIS_URL` before each run. Files: `jobs/nightly_charge.py`, `config.py`.
6. **Parameterize all SQL and close connections (A, days 4 to 12).** Change `run_query` to take parameters and use the connection as a context manager that commits or rolls back and then closes (`db.py:12-19`); convert `find_customer` (`db.py:22-25`), `save_invoice` (`billing.py:36-44`), `get_invoice` (`billing.py:48`), `list_invoices` (`billing.py:52-55`), `void_invoice` (`billing.py:73-77`) and `monthly_report` (`reports.py:15-19`); close the connection in `init_schema` (`db.py:28-44`). Files: `db.py`, `billing.py`, `reports.py`.
7. **Remove the shell from PDF rendering (A, days 12 to 15).** Call `wkhtmltopdf` with an argument list and no shell inside `render_invoice_pdf()`. Files: `invoice_pdf.py`.
8. **Make the test suite safe, then green (A, days 10 to 20).** Point tests at a temporary database through the new `DB_PATH` override (new `tests/conftest.py`); rewrite `test_db_roundtrip` to use it (`tests/test_billing.py:18-23`); call `generate_invoice` (`tests/test_billing.py:9-11`); assert tax against the configured rate with a tolerance (`tests/test_billing.py:14-15`). Add characterization tests for `generate_invoice`, `save_invoice`/`get_invoice`, and `charge_invoice` with the gateway call mocked. Add a CI workflow that runs the suite (new file). Remove or guard the script block (`billing.py:89-91`). Files: `tests/test_billing.py`, new `tests/conftest.py`, new CI file, `billing.py`.
9. **Restore month-end reporting (B, days 15 to 30).** Check the production table for a `created` column. If it is missing, add `created_at` with a migration and default (`db.py:36-41`), write it on insert (`billing.py:40`), and use it in `monthly_report` (`reports.py:16-18`). Rewrite the CSV writers with the `csv` module (`reports.py:20-23`, `db.py:50-52`) and stream the export from the cursor with a date range instead of `fetchall` (`db.py:47-53`). Give `get_analytics_conn` an explicit timeout and a read-only URI (`db.py:56-58`). Files: `db.py`, `billing.py`, `reports.py`.

**Exit criteria for day 30:** the callback verifies signatures and no migration can drop a table; no secret in the repository and all three rotated; charges carry an idempotency key and cannot hit void or paid invoices; no string-built SQL left; the suite runs green in CI against a temporary database; the monthly report runs against a copy of the production schema.

### Days 31 to 60: make the money right (R4, R10, R13, R15, R16)

10. **Agree the money rules with finance (A and B, days 31 to 35).** Which California rate was correct and when it changed (0.0725 in `config.py:15` against 0.075 in `reports.py:10`); whether all customers are in California; the rounding rule (per line or per invoice, half-up). Decide whether past reports need re-running. Output: a short written decision.
11. **Integer cents or `Decimal` end to end (A, days 35 to 50).** Convert `generate_invoice` and `calculate_tax` (`billing.py:12-33`), store integer cents (`db.py:39`, with a migration), derive the total from the stored parts so they always add up (`billing.py:25-27`), format amounts properly in the email (`billing.py:59-61`), and send stored cents to the gateway (`billing.py:97`). Files: `billing.py`, `db.py`, `tests/test_billing.py`.
12. **One tax implementation, driven by the customer (B, days 35 to 50).** Delete `_tax` (`reports.py:9-11`) or make it call `billing.calculate_tax`; add a state column to customers (`db.py:33-35`) and pass the customer's state instead of `"CA"` (`billing.py:20`); raise on unknown states rather than returning zero (`billing.py:32`). Files: `reports.py`, `billing.py`, `db.py`, `config.py`.
13. **Persist the invoice itself (B, days 45 to 60).** Add an invoice-items table and an issue timestamp in `init_schema` (`db.py:28-44`), write them in `save_invoice` (`billing.py:36-44`), store the void reason (`billing.py:73-77`), and make `invoice_age_days` read the stored UTC timestamp (`reports.py:37-41`). Files: `db.py`, `billing.py`, `reports.py`.
14. **Transport hardening and dependencies (A, days 50 to 60).** Use `ssl.create_default_context()` and a timeout for SMTP and close the connection on error (`billing.py:66-70`). Find out whether any web front end uses this repository's requirements; if none does, drop flask, gunicorn and requests, otherwise upgrade to supported releases and pin transitive packages with a lock file (`requirements.txt:1-4`). Add `pip-audit` to CI. Files: `billing.py`, `requirements.txt`, CI file.
15. **Ship tax rates with the code (B, days 55 to 60).** Stop downloading `tax_rates.yaml` at import time in `config.py`, and remove the plaintext SMTP fallback from `send_invoice_email` (`billing.py:66`). Files: `config.py`, `billing.py`.

**Exit criteria for day 60:** finance signs off on a sample of invoices recomputed by the new code; stored parts always add up to the total; every invoice row can be re-rendered with its items; dependency audit clean or every finding has a ticket.

### Days 61 to 90: make it maintainable (R14, R17 and the long tail)

16. **Split `billing.py` behind a stable facade (A and B, days 61 to 80).** Move pure invoice math and tax, persistence, email and the gateway client into separate new modules, and keep `billing.py` re-exporting the current function names so external callers keep working. Fold the remaining raw SQL from `billing.py` into the persistence module. Files: `billing.py`, `db.py`, new modules for invoice math, persistence, email and payments, `tests/test_billing.py`.
17. **Decide on `apply_discount` (B, days 70 to 75).** Implement it with tests or remove it (`billing.py:80-86`); find out first whether anything calls it.
18. **Observability (A, days 75 to 85).** Add structured logging around save, email, charge and void (`billing.py`), report and export runs (`reports.py`, `db.py`), with invoice ids, never card tokens or credentials. Drop `_TOTALS_CACHE` from `customer_totals` (`reports.py:27`) in the same pass.
19. **Documentation and handover (A and B, days 85 to 90).** Rewrite `README.md` with setup, configuration variables, the lifecycle diagram from this review, how the nightly job and month-end close call in, and a runbook for a failed charge run. Files: `README.md`.

**Exit criteria for day 90:** no module mixes pricing, persistence and transport; every lifecycle step has tests; a new engineer can run the suite locally from the README in under an hour.

### What I would not do

- No rewrite and no framework migration in these 90 days. The service is small, and the risk lives in specific lines, not in the language or framework.
- No refactoring of `billing.py` before steps 4 to 8 land. Splitting the module without tests would move the bugs, not remove them.

## Where I am unsure

- **Is this snapshot what runs in production?** `charge_invoice` cannot work as written (TD-05), which suggests either drift between the repository and the server or a silently failing nightly job.
- **Is there a web front end?** flask and gunicorn are pinned and `config.py` has web settings (`config.py:18`, `config.py:20`), but `app.py` serves only the gateway callback; no user-facing route exists here. The severity of TD-06, TD-08 and TD-23, and the likelihood of R6 and R12, depend on the answer.
- **Production schema.** Whether the live `invoices` table has `created` or `issued_at` columns added outside `init_schema`.
- **Tax facts.** Which rate finance uses, whether 0.075 was the old California rate, and whether any customer is outside California.
- **Gateway behavior.** Whether it deduplicates on its own, how it authenticates the request (`billing.py:111`), and whether it accepts JSON labeled as form data.
- **Callers I cannot see.** The nightly job, the month-end close, the dashboards, and anything that uses `find_customer`, `_tax`, `list_invoices` or `invoice_age_days`.
- **Connection leak in practice.** On CPython the happy path probably releases connections promptly; I did not measure it.
- **Dependency advisories.** I named advisories from memory; `pip-audit` is the authority.
