# BillingSvc: Global Project Review

**Scope.** I read every file in the snapshot: `billing.py`, `db.py`, `reports.py`, `config.py`, `requirements.txt`, `tests/test_billing.py` and `README.md`. I changed nothing. Citations are `file:line` with each file's own line numbers. Where I state how the Python standard library behaves (sqlite3 row types, `round`, `smtplib` TLS defaults), I checked it on Python 3.12 against an in-memory copy of the schema, never against this service's database or code paths. Statements I could not verify from the repository are marked **Unsure**.

## (a) Architecture map

### Modules and responsibilities

| Module | Responsibility | Main symbols |
|---|---|---|
| `billing.py` | Everything on the invoice path. Its own docstring (`billing.py:1-3`) says it owns invoice math, tax, DB writes and email; it also holds the payment-gateway client. | `generate_invoice` (`billing.py:12`), `calculate_tax` (`billing.py:31`), `save_invoice` (`billing.py:36`), `get_invoice` (`billing.py:47`), `list_invoices` (`billing.py:52`), `send_invoice_email` (`billing.py:58`), `void_invoice` (`billing.py:73`), `apply_discount` stub (`billing.py:80`), script block (`billing.py:89`), `charge_invoice` (`billing.py:94`), `_post_charge` (`billing.py:101`), `_gateway_call` (`billing.py:106`) |
| `db.py` | SQLite access helpers and the only schema definition. | `get_conn` (`db.py:7`), `run_query` (`db.py:12`), `find_customer` (`db.py:22`), `init_schema` (`db.py:28`), `export_invoices` (`db.py:47`), `get_analytics_conn` (`db.py:56`) |
| `reports.py` | Monthly CSV report, per-customer totals, invoice aging, plus a private tax helper. | `_tax` (`reports.py:9`), `monthly_report` (`reports.py:14`), `customer_totals` (`reports.py:27`), `invoice_age_days` (`reports.py:37`) |
| `config.py` | Module-level constants, no environment lookups. | `DEBUG` (`config.py:3`), `SECRET_KEY` (`config.py:5`), `API_TOKEN` (`config.py:6`), SMTP settings (`config.py:8-11`), `DB_PATH` (`config.py:13`), `TAX_RATES` (`config.py:15`), `ALLOWED_HOSTS` (`config.py:18`), `SESSION_COOKIE_SECURE` (`config.py:20`) |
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
- From the project, `reports.py` imports only `run_query` (`reports.py:6`). It does not import `billing`, which is how it ended up with its own copy of the tax logic.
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
3. **Email.** `send_invoice_email` builds a plain-text body from the dict, including `line_items` (`billing.py:59-61`), so it must be called with the dict from step 1, not with a database row. It connects to the relay (`billing.py:66`), upgrades with `starttls()` (`billing.py:67`), logs in with the committed credentials (`billing.py:68`) and sends.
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
- **No HTTP entry point exists in this snapshot.** There is no Flask app object, route or WSGI module, even though flask and gunicorn are pinned (`requirements.txt:2`, `requirements.txt:4`) and `config.py` carries web-framework settings.

### External dependencies

| Dependency | Where | Notes |
|---|---|---|
| SQLite database file | `DB_PATH` (`config.py:13`), opened by `db.py:9` and `db.py:58` | Standard-library `sqlite3` (`db.py:2`). One file shared by writers, reports and dashboards. |
| SMTP relay | host and port 587 at `config.py:8-9`, user and password at `config.py:10-11` | `smtplib` (`billing.py:5`, `billing.py:66-70`), STARTTLS then login. |
| Payment gateway | URL at `billing.py:103` | `urllib.request` (`billing.py:108`); no auth header, no timeout. Card tokens come from the caller. |
| Third-party packages | `requirements.txt:2-4` | flask 1.1.4, requests 2.22.0, gunicorn 19.9.0. None is imported by any module here; the HTTP call uses `urllib`, not `requests`. |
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
| critical | 6 | TD-01 to TD-06 |
| high | 13 | TD-07 to TD-19 |
| medium | 10 | TD-20 to TD-29 |
| low | 9 | TD-30 to TD-38 |

## (c) Risk register

The risk assessment for this service has not been carried out yet. Ranking what could go wrong in production needs access to the production host, its logs and the people who run the service day to day, none of which this review had. This section will be filled in once that access is arranged.

## (d) 30/60/90-day modernization plan

No modernization plan has been drawn up yet. Sequencing three months of work depends on priorities the tech lead has not set and on staffing that is not yet confirmed, so any order proposed now would be a guess. A plan will be written once those decisions have been made.
