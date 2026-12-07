# BillingSvc global project review

**Scope and confidence.** Reviewed the supplied README, all listed Python modules, configuration, requirements, and tests. The repository describes a small service, but it does not show a web application, scheduler, deployment configuration, or the production database schema. Where production behavior could depend on those missing pieces, I call that out rather than assume.

## (a) Architecture map

### Modules and responsibilities

| Module | Responsibility and observations |
|---|---|
| `billing.py` | Invoice calculation, persistence, retrieval, listing, voiding, email, and payment-gateway calls are combined in one module. Its `__main__` block generates and saves a sample invoice (`billing.py:89-92`). `apply_discount()` is an explicit unimplemented stub (`billing.py:80-86`). |
| `db.py` | Opens SQLite connections, executes SQL, initializes the customer and invoice tables, and exports invoice rows (`db.py:7-58`). |
| `config.py` | Holds the SQLite path, tax rates, SMTP settings, credentials, and several web-style security settings (`config.py:3-20`). |
| `reports.py` | Produces monthly CSV output and customer totals, and contains tax and invoice-aging helpers (`reports.py:9-41`). The monthly report expects a `created` column not defined by the included schema. |
| `tests/test_billing.py` | Contains three pytest-style tests. Two are stale and fail against the current API/rate; the database test writes to the configured database (`tests/test_billing.py:9-23`). |
| `requirements.txt` | Pins Flask, Requests, and Gunicorn (`requirements.txt:2-4`). None is imported by the supplied application modules. |

### Invoice lifecycle and data flow

1. **Create:** A caller supplies a customer ID and line items to `generate_invoice()`. It totals the items, calculates tax using the hard-coded state `"CA"`, and returns an in-memory dictionary containing the line items and monetary totals (`billing.py:12-28`).
2. **Persist:** A caller passes that dictionary to `save_invoice()`, which inserts only customer ID, subtotal, tax, and total (`billing.py:36-44`). The supplied schema has no line-item or issue-date columns (`db.py:33-41`).
3. **Email:** A caller can pass the original in-memory invoice to `send_invoice_email()`. The function sends an SMTP message with the total and line items (`billing.py:58-70`). No function in the supplied code coordinates saving and sending, or reconstructs an email-ready invoice from a stored record.
4. **Report:** `monthly_report()` queries invoices by `created` and writes CSV (`reports.py:14-24`). `customer_totals()` sums totals by customer (`reports.py:27-31`). The included schema does not define `created`, and reports do not filter by status.

There is also a payment path: `charge_invoice()` retrieves an invoice, converts its total to cents, and posts a token and amount to an internal HTTPS URL (`billing.py:94-113`). The “nightly job” mentioned in its docstring is not present in the supplied files.

### Entry points and external dependencies

- The only explicit executable entry point is the sample-invoice block in `billing.py` (`billing.py:89-92`). It does not call `init_schema()`.
- Other functions appear to be called by external code, but no web app, scheduler, job runner, or report CLI is included. The presence of Flask and Gunicorn in requirements is not evidence that a Flask app exists here.
- **Database:** SQLite at `DB_PATH` (`config.py:13`), accessed through the standard-library `sqlite3` module.
- **Email:** SMTP at the configured internal host, using Python’s standard-library `smtplib` and email classes (`billing.py:5-6`, `config.py:8-11`).
- **Payment:** A JSON POST using standard-library `urllib.request` to `https://pay.internal.example.com/charge` (`billing.py:101-113`). Gateway authentication, idempotency, and response semantics are not established by the supplied code.
- **Third-party packages:** Flask, Requests, and Gunicorn are pinned but unused in the supplied Python modules. The tests use pytest-style functions, but pytest is not listed in `requirements.txt`.

## (b) Tech-debt inventory

Severity reflects the issue in the supplied code; conditional risks are marked as such.

| # | Severity | Category | Issue and reference |
|---|---|---|---|
| 1 | **High** | security | Credentials and token-like values are committed in configuration. Rotate them if active, and load secrets from a managed secret source rather than source control. **`config.py:5-6`, `config.py:10-11`** |
| 2 | **High** | security | SQL is assembled by string interpolation or concatenation, including customer lookup and invoice retrieval/listing. Untrusted values can alter queries. **`db.py:22-25`, `billing.py:39-42`, `billing.py:47-55`** |
| 3 | **High** | security | The monthly-report query interpolates year and month into SQL. Validate inputs and use bound parameters. **`reports.py:15-19`** |
| 4 | **High** | correctness | Invoice tax is always calculated for California, regardless of customer location; no state is accepted by `generate_invoice()`. **`billing.py:12-21`** |
| 5 | **High** | correctness | The payment path indexes the result of `get_invoice()` by string, but `run_query()` returns SQLite rows as tuples. For an existing invoice, `inv["total"]` will fail; a missing invoice also is not handled. **`billing.py:47-49`, `billing.py:94-98`, `db.py:14-19`** |
| 6 | **High** | correctness | Monetary values use binary floats, and payment cents are computed with `int(total * 100)`, which truncates rather than explicitly rounding. This can produce inaccurate amounts. **`billing.py:15-27`, `billing.py:97`** |
| 7 | **High** | reliability | The visible payment call has no idempotency key, payment-state update, or guard against charging an already-paid invoice. Retried or repeated calls may charge more than once, depending on gateway behavior. **`billing.py:94-103`, `db.py:36-41`** |
| 8 | **High** | correctness | The initialized schema has no `created` column, but `monthly_report()` filters on it. With the schema created by `init_schema()`, that report query fails. A different production schema is possible but not shown. **`db.py:33-41`, `reports.py:14-19`** |
| 9 | **High** | correctness | Voiding an invoice updates only its status; the supplied code does not record the reason or check whether it was already paid. Whether a void should reverse or exclude a charge is not specified. **`billing.py:73-77`** |
| 10 | **High** | reliability | The schema stores only invoice totals, not line items or issue dates. Persisted invoices therefore cannot supply the original itemized email from the database, and the supplied schema cannot support the date-based report. **`billing.py:36-44`, `db.py:36-41`** |
| 11 | **Medium** | correctness | The report’s copied tax table disagrees with billing for California (7.5% versus 7.25%). The helper is not used by the shown report function, so current impact depends on external callers. **`billing.py:31-34`, `reports.py:3-11`** |
| 12 | **Medium** | correctness | `invoice_age_days()` expects a mapping with `issued_at`, but the initialized schema lacks that field and `get_invoice()` returns a tuple. Its compatibility with stored invoices is not established. **`reports.py:37-41`, `db.py:36-41`, `billing.py:47-49`** |
| 13 | **Medium** | reliability | Connections are created without a context manager or explicit close in `run_query()` and other visible callers. Repeated use can retain resources; exact impact depends on runtime and workload. **`db.py:7-19`, `db.py:28-45`, `billing.py:36-44`, `billing.py:73-77`** |
| 14 | **Medium** | reliability | SMTP and payment requests have no explicit timeout. SMTP cleanup occurs only on the success path, so network stalls or exceptions can delay work or leave resources open. **`billing.py:66-70`, `billing.py:106-113`** |
| 15 | **Medium** | correctness | Invoice inputs are not validated for allowed quantities, prices, or customer IDs, and the function has no state argument. Invalid values can generate incorrect invoices or propagate to SQL. **`billing.py:12-21`** |
| 16 | **Medium** | correctness | Reporting includes all invoice statuses. If these totals are intended to represent collected or active revenue, void invoices may be counted; the intended finance semantics are not shown. **`reports.py:15-18`, `reports.py:27-30`** |
| 17 | **Medium** | correctness | The CSV export joins raw field values with commas and does not use CSV quoting. Values containing commas or newlines can produce malformed output. **`db.py:47-53`** |
| 18 | **Medium** | testing | `test_invoice_total()` calls `create_invoice()`, which is not defined in the supplied `billing.py`. **`tests/test_billing.py:9-11`, `billing.py:12-28`** |
| 19 | **Medium** | testing | The tax test expects 7.5%, whereas the current billing rate is 7.25%. **`tests/test_billing.py:14-15`, `billing.py:31-34`** |
| 20 | **Medium** | testing | The database test uses the configured database, inserts persistent data, and has no cleanup or isolation. It can contaminate shared data and depends on database setup and permissions. **`tests/test_billing.py:18-23`, `config.py:13`** |
| 21 | **Medium** | security | `DEBUG` is true, and the configuration includes wildcard hosts and a non-secure session-cookie setting. No web application is shown, so whether these settings are active in production is unknown; if consumed by a server, they need review. **`config.py:3`, `config.py:18-20`** |
| 22 | **Medium** | maintainability | Dependencies are pinned to old versions and described as last updated in 2021. Their current support and vulnerability status should be checked before deployment; this review does not assert a specific vulnerability. **`requirements.txt:1-4`** |
| 23 | **Low** | maintainability | `apply_discount()` is explicitly unimplemented and raises `NotImplementedError`. It should not be exposed as a supported operation until implemented and tested. **`billing.py:80-86`** |
| 24 | **Low** | maintainability | Flask, Requests, and Gunicorn are declared but not used by the supplied modules; their runtime purpose is unclear. **`requirements.txt:2-4`** |
| 25 | **Low** | correctness | `void_invoice()` accepts a reason but does not persist or otherwise use it, limiting auditability. **`billing.py:73-77`** |

## (c) Risk register

Ranked by likely production likelihood × impact, assuming the corresponding paths are used. “Likelihood” is uncertain where the code does not show its caller or the production schema.

| Rank | Likelihood × impact | What could go wrong | Code causing the risk |
|---|---|---|---|
| 1 | **High** | **Wrong tax and invoice totals.** Every generated invoice uses California tax, even if the customer is elsewhere. Float arithmetic and truncating cents can also make an amount wrong. | `billing.py:12-27`, `billing.py:31-34`, `billing.py:97` |
| 2 | **High** | **Payment outage on use.** For a row returned by this SQLite helper, `get_invoice()` returns a tuple, so `charge_invoice()` fails when it indexes by `"total"`. Missing invoices also fail without a controlled response. | `billing.py:47-49`, `billing.py:94-98`, `db.py:14-19` |
| 3 | **High** | **Duplicate or inconsistent charges.** Repeated calls have no visible idempotency key or payment-status transition. A timeout/retry could leave callers unsure whether to repeat the charge. Gateway behavior is unknown. | `billing.py:94-113`, `db.py:36-41` |
| 4 | **High** | **Credential compromise.** Committed SMTP credentials and a token-like value could be usable if still active or copied into other environments. Their validity is unknown; rotate and audit them. | `config.py:5-6`, `config.py:10-11` |
| 5 | **High** | **Database compromise or invoice tampering through SQL injection.** If attacker-controlled values reach the interpolated query paths, they can change query meaning. Whether external users can supply these values is not shown. | `db.py:22-25`, `billing.py:39-42`, `billing.py:47-55`, `reports.py:15-19` |
| 6 | **High** | **Month-end report outage.** The schema created here has no `created` column, so the monthly query fails against that schema. A separately managed production schema could change this outcome, but none is supplied. | `db.py:33-41`, `reports.py:14-19` |
| 7 | **Medium–High** | **Invoice/email lifecycle gaps.** The database omits line items, and there is no coordinating function or transactional handoff. A saved invoice may not be emailed; a retry may send duplicates; stored data cannot reconstruct the itemized message. | `billing.py:36-44`, `billing.py:58-70`, `db.py:36-41` |
| 8 | **Medium–High** | **Data loss or reporting errors from voided invoices.** The void operation records only a status, while reports do not filter statuses. If reports are intended to describe active or realized revenue, void invoices may be included. | `billing.py:73-77`, `reports.py:15-18`, `reports.py:27-30` |
| 9 | **Medium** | **Resource exhaustion or stalled jobs.** Database connections are not explicitly closed, and SMTP/payment calls have no explicit timeout. The operational impact depends on call volume, runtime, and network behavior. | `db.py:7-19`, `billing.py:66-70`, `billing.py:106-113` |
| 10 | **Medium** | **Weak assurance allows regressions to escape.** Two tests fail against the current API/rate, and the database test is not isolated. The actual CI configuration is not included, so whether these tests run is unknown. | `tests/test_billing.py:9-23` |

## (d) 30/60/90-day modernization plan

Assume two engineers: one leads security, payment, and data changes; the other establishes tests and migrates reporting/lifecycle behavior. Coordinate schema changes with whoever owns the production SQLite file. Back up that file before any migration; deployment and backup arrangements are not present in the supplied code.

### Days 1–30: Contain the highest-risk failures

1. **Rotate exposed credentials and remove secrets from source.** Rotate the SMTP password and any active token; check whether the values were used in other environments. Load replacements from the runtime environment or a secret manager, and fail clearly if required values are missing. Review debug, host, and cookie settings against the actual deployment.  
   **Files:** `config.py`; deployment/secret-store configuration is not supplied and must be identified.

2. **Gate payment charging until the path is safe to use.** Confirm the gateway contract and whether calls are already gated externally. Fix the tuple/mapping mismatch, explicitly handle a missing invoice, and add tests for existing and missing IDs. Until duplicate-charge handling is in place, do not enable unattended retries.  
   **Files:** `billing.py`, `tests/test_billing.py`.

3. **Make money handling explicit.** Use decimal arithmetic from input through tax and cents conversion; validate prices and quantities; pass or derive the customer’s tax jurisdiction instead of hard-coding CA. Confirm tax and rounding rules with finance before changing production calculations.  
   **Files:** `billing.py`, `config.py`, `tests/test_billing.py`.

4. **Parameterize SQL and isolate the test database.** Replace interpolated values with SQLite bound parameters, including customer lookup, invoice writes and reads, and report date filters. Run tests against a temporary database rather than the configured production path.  
   **Files:** `db.py`, `billing.py`, `reports.py`, `tests/test_billing.py`.

5. **Restore a useful test baseline.** Replace the removed `create_invoice()` call with the current API, update tax expectations only after finance confirms the rate, and add regression tests for SQL inputs, money rounding, voiding, and payment behavior. Add the test runner to the documented development setup.  
   **Files:** `tests/test_billing.py`, `requirements.txt`.

### Days 31–60: Make persistence and reporting consistent

6. **Define the invoice record and migrate safely.** Agree on required fields with finance: issue/creation time, jurisdiction, line items, and payment/void state. Add a versioned migration or an explicit migration procedure, back up and test against a copy of the real database, and preserve existing invoices. The exact production schema is unknown, so reconcile it before writing the migration.  
   **Files:** `db.py`, `billing.py`, `reports.py`, `tests/test_billing.py`; migration mechanism may require a new file.

7. **Make charging retry-safe and observable.** Add a durable payment state and use a gateway-supported idempotency mechanism if available. Define safe retry behavior, persist the gateway result/reference, and test timeouts and repeated requests. Do not assume gateway support without confirming its contract.  
   **Files:** `billing.py`, `db.py`, `tests/test_billing.py`; update the migration from step 6.

8. **Make email delivery explicit.** Introduce a clear lifecycle boundary so invoice persistence and email delivery cannot be confused. For reliable retries, use a durable delivery record/outbox and record send failures; use explicit timeouts and cleanup. Keep the original invoice data available for message generation.  
   **Files:** `billing.py`, `db.py`, `tests/test_billing.py`; the schema migration from step 6.

9. **Repair reporting against the agreed schema.** Use the canonical tax logic rather than a divergent copy, query the actual stored dates, define whether void invoices are included, and use