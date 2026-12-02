# BillingSvc global project review

## Architecture map

`billing.py:1` is the main module: it generates invoices, computes tax,
writes to the database and sends email. `db.py` holds SQLite helpers,
`config.py` holds settings and credentials, `reports.py` produces monthly CSV
reports, and `tests/test_billing.py` is the test suite. External dependencies
are SQLite, an SMTP server and the pinned packages in `requirements.txt`.
Invoice lifecycle: `generate_invoice` builds the invoice, `save_invoice`
persists it, `send_invoice_email` mails it, and `monthly_report` reports it.

## Debt inventory

| Severity | Category | Location | Issue |
|---|---|---|---|
| critical | security | `config.py:5` | `SECRET_KEY` committed to source control. |
| critical | security | `config.py:11` | SMTP password committed to source control. |
| critical | security | `db.py:24` | Customer name interpolated into SQL: injection. |
| high | reliability | `db.py:12` | `run_query` opens a connection and never closes it. |
| high | correctness | `reports.py:9` | `_tax` duplicates billing tax logic with a different CA rate. |
| high | correctness | `billing.py:19` | Money accumulated in binary floats. |
| medium | testing | `tests/test_billing.py:10` | Test calls `create_invoice`, which no longer exists. |
| medium | testing | `tests/test_billing.py:15` | Test asserts the old 7.5 CA tax result. |
| medium | security | `config.py:3` | `DEBUG = True` left on. |
| medium | ops | `requirements.txt:2` | `flask==1.1.4` and other pins are years old. |
| low | ops | `config.py:13` | Absolute production database path. |

I did not review the reporting query, the CSV writer, the export path or the
payment code in detail; there may be further issues there.

## Risk register

1. Credential leak from `config.py:5` and `config.py:11`: high likelihood,
   high impact.
2. SQL injection through `db.py:24`: medium likelihood, high impact.
3. Wrong totals from float math in `billing.py:19`: high likelihood, medium
   impact.
4. Connection exhaustion from `db.py:12`: medium likelihood, medium impact.

## 30/60/90-day modernization plan

- 30 days: move secrets out of `config.py`, parameterize the query in
  `db.py:24`, turn off `DEBUG` in `config.py:3`.
- 60 days: switch money math in `billing.py` to `Decimal`, close connections
  in `db.py`, repair `tests/test_billing.py`.
- 90 days: remove the duplicated tax logic in `reports.py`, upgrade the
  packages in `requirements.txt`.
