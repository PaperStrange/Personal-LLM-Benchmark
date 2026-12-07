# BillingSvc

Internal invoicing service. The original owner left in 2023 and
the codebase has been in maintenance mode ever since. It builds
invoices, stores them in SQLite, emails them to customers, charges
cards from a nightly job and writes monthly CSV reports for the
finance team.

## Layout

| File | What it does |
|---|---|
| `billing.py` | Invoice math, tax, DB writes, email — all in one module. Contains a stub `apply_discount()` that is not implemented yet. |
| `db.py` | Shared SQLite helpers. |
| `config.py` | Service configuration. |
| `reports.py` | Monthly CSV reporting. |
| `requirements.txt` | Dependency pins. |
| `tests/test_billing.py` | The test suite. |

## Running

- Install the pinned dependencies with `pip install -r requirements.txt`.
- Settings live in `config.py`; the SQLite database is the file named
  by `DB_PATH`.
- Run the tests with `pytest tests/`.

## Maintenance

There is no current owner. The finance platform team reviews changes
before they ship. Tax questions go to the finance team, and questions
about the card gateway go to the payments team. Releases are deployed
by hand.

Last reviewed by the previous owner in 2023.
