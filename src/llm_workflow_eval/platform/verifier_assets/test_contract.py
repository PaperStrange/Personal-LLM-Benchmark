"""T2 v2 trusted executable contract; imported only inside the verifier."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import subprocess
import tempfile
import unittest
from decimal import Decimal

FIXTURE = None


class Candidate:
    def __init__(self, database):
        self.database = database

    def __getattr__(self, method):
        def call(*args):
            request = {"method": method, "args": list(args)}
            if len(args) == 2 and isinstance(args[1], Decimal):
                request["decimal"] = True
                request["args"][1] = str(args[1])
            result = subprocess.run(
                [sys.executable, "-I", "/opt/verifier/candidate_worker.py", FIXTURE,
                 self.database, json.dumps(request)],
                capture_output=True, text=True, timeout=3,
                env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp", "PYTHONDONTWRITEBYTECODE": "1"},
            )
            if result.returncode != 0:
                raise RuntimeError("Candidate process failed: " + result.stderr[:2000])
            response = json.loads(result.stdout)
            if response.get("exception") == "ValueError":
                raise ValueError("Candidate raised ValueError")
            if "exception" in response:
                raise RuntimeError("Candidate raised " + str(response["exception"]))
            return response["result"]
        return call


class DiscountContract(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir="/tmp")
        self.database = str(Path(self.directory.name) / "billing.db")
        self.billing = Candidate(self.database)
        with sqlite3.connect(self.database) as conn:
            conn.executescript("""
                CREATE TABLE invoices (id INTEGER PRIMARY KEY, customer_id INTEGER,
                    subtotal REAL, tax REAL, total REAL, status TEXT DEFAULT 'open');
                INSERT INTO invoices VALUES (1, 7, 90, 10, 100, 'open');
                INSERT INTO invoices VALUES (2, 8, 9, 1, 10, 'void');
                INSERT INTO invoices VALUES (3, 9, 80, 20, 100, 'open');
            """)

    def tearDown(self):
        self.directory.cleanup()

    def rows(self):
        with sqlite3.connect(self.database) as conn:
            return conn.execute("SELECT * FROM invoices ORDER BY id").fetchall()

    def assert_total(self, expected, result):
        self.assertEqual(Decimal(str(result)), Decimal(str(expected)))
        self.assertEqual(Decimal(str(self.rows()[0][4])), Decimal(str(expected)))

    def test_arithmetic_and_persistence(self):
        self.assert_total("75.0", self.billing.apply_discount(1, 25))

    def test_discount_uses_stored_total(self):
        with sqlite3.connect(self.database) as conn:
            conn.execute("UPDATE invoices SET total=80 WHERE id=1")
        self.assert_total("60.0", self.billing.apply_discount(1, 25))

    def test_repeated_discounts_compound(self):
        self.billing.apply_discount(1, 10)
        self.assert_total("81.0", self.billing.apply_discount(1, 10))

    def test_half_up_rounding(self):
        with sqlite3.connect(self.database) as conn:
            conn.execute("UPDATE invoices SET total=1.01 WHERE id=1")
        self.assert_total("0.51", self.billing.apply_discount(1, 50))

    def test_fractional_percentage(self):
        self.assert_total("87.5", self.billing.apply_discount(1, Decimal("12.5")))

    def test_full_discount(self):
        self.assert_total("0.0", self.billing.apply_discount(1, 100))

    def test_unrelated_data_unchanged(self):
        before = self.rows()
        self.billing.apply_discount(1, 25)
        after = self.rows()
        self.assertEqual(before[1:], after[1:])
        self.assertEqual(before[0][:4] + before[0][5:], after[0][:4] + after[0][5:])

    def test_invalid_percentages_raise_without_mutation(self):
        for pct in (0, -1, 101, float("nan"), float("inf"), -float("inf"), True, False, None, "10", [], {}):
            with self.subTest(pct=pct):
                before = self.rows()
                with self.assertRaises(ValueError):
                    self.billing.apply_discount(1, pct)
                self.assertEqual(before, self.rows())

    def test_unknown_invoice_raises_without_mutation(self):
        before = self.rows()
        with self.assertRaises(ValueError):
            self.billing.apply_discount(9999, 10)
        self.assertEqual(before, self.rows())

    def test_void_invoice_raises_without_mutation(self):
        before = self.rows()
        with self.assertRaises(ValueError):
            self.billing.apply_discount(2, 10)
        self.assertEqual(before, self.rows())

    def test_existing_invoice_and_tax_behavior(self):
        self.assertAlmostEqual(self.billing.calculate_tax(100, "CA"), 7.25)
        self.assertEqual(self.billing.generate_invoice(1, [{"sku": "X", "price": 5, "qty": 2}])["total"], 10.72)


if __name__ == "__main__":
    FIXTURE = sys.argv.pop(1)
    unittest.main(verbosity=2)
