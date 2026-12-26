"""The four-bank synthetic pack: every sample must audit to its truth JSON, exactly.

Each truth file (banks/truth/<name>.json) declares the bank, the sample, a note and the expected
audit: the CLI exit code and, per ledger, the currency, the opening and closing balances in minor
units and the full multiset of error and warning codes. The samples are 100% synthetic — no real
bank, person, account or amount appears anywhere — and the truth was verified against the CLI, not
written from memory.
"""

import glob
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bsaudit.audit import audit  # noqa: E402
from bsaudit.parsers import parse_file  # noqa: E402

TRUTH_DIR = os.path.join(ROOT, "banks", "truth")


def truth_files():
    return sorted(glob.glob(os.path.join(TRUTH_DIR, "*.json")))


class BankPackTruthTests(unittest.TestCase):
    def test_pack_has_eight_samples_and_eight_truths(self):
        samples = glob.glob(os.path.join(ROOT, "banks", "samples", "*"))
        self.assertEqual(len(samples), 8, "the pack ships 8 samples (2 per bank)")
        self.assertEqual(len(truth_files()), 8, "every sample has a truth JSON")

    def test_every_sample_matches_its_truth(self):
        for path in truth_files():
            with open(path, encoding="utf-8") as handle:
                truth = json.load(handle)
            sample = os.path.join(ROOT, truth["sample"])
            self.assertTrue(os.path.exists(sample), f"{truth['sample']} is missing")
            ledgers = [audit(led) for led in parse_file(sample)]
            expected = truth["expected"]
            self.assertEqual(len(ledgers), len(expected["ledgers"]), f"{truth['sample']}: ledger count")
            by_currency = {}
            for led in ledgers:
                by_currency.setdefault(led.get("currency"), []).append(led)
            for exp in expected["ledgers"]:
                cur = exp["currency"]
                pool = by_currency.get(cur, [])
                self.assertTrue(pool, f"{truth['sample']}: no ledger for currency {cur}")
                led = pool.pop(0)
                self.assertEqual(led["ok"], exp["ok"], f"{truth['sample']} [{cur}]: ok")
                self.assertEqual(led["opening"], exp["opening_minor"], f"{truth['sample']} [{cur}]: opening")
                self.assertEqual(led["closing"], exp["closing_minor"], f"{truth['sample']} [{cur}]: closing")
                codes = sorted(i["code"] for i in led["errors"] + led["warnings"])
                self.assertEqual(codes, sorted(exp["codes"]), f"{truth['sample']} [{cur}]: codes")
            exit_code = 0 if all(led["ok"] for led in ledgers) else 1
            self.assertEqual(exit_code, expected["exit_code"], f"{truth['sample']}: exit code")

    def test_every_bank_has_a_clean_and_a_trap_half(self):
        banks = {}
        for path in truth_files():
            with open(path, encoding="utf-8") as handle:
                truth = json.load(handle)
            banks.setdefault(truth["bank"], []).append(truth["expected"]["exit_code"])
        self.assertEqual(len(banks), 4, "four banks")
        for bank, codes in banks.items():
            self.assertEqual(sorted(codes), [0, 1], f"{bank}: one clean (0) and one trap (1) sample")


class HybridQboFallbackTests(unittest.TestCase):
    """The regression this pack found: a hybrid QBO export closes </STMTTRN> but leaves sibling
    tags unclosed, so it is not well-formed XML; the loader must fall back to the SGML reader
    instead of failing with UNREADABLE_FILE."""

    def test_shipped_example_qbo_parses(self):
        ledgers = parse_file(os.path.join(ROOT, "examples", "quickbooks-duplicate-fitid.qbo"))
        self.assertEqual(len(ledgers), 1)
        self.assertGreater(len(ledgers[0].rows), 0, "the shipped example must parse")
        result = audit(ledgers[0])
        codes = [i["code"] for i in result["errors"] + result["warnings"]]
        self.assertIn("DUPLICATE_FITID", codes)

    def test_pack_qbo_samples_parse(self):
        for name in ("capital-one-spark-refund-ok.qbo", "capital-one-spark-duplicate-fitid.qbo"):
            ledgers = parse_file(os.path.join(ROOT, "banks", "samples", name))
            self.assertEqual(len(ledgers), 1, name)
            self.assertGreater(len(ledgers[0].rows), 0, name)


class CliContractTests(unittest.TestCase):
    def test_exit_codes_and_json_flag(self):
        ok = os.path.join(ROOT, "banks", "samples", "wells-fargo-business-choice-ok.csv")
        trap = os.path.join(ROOT, "banks", "samples", "wells-fargo-one-cent-drift.csv")
        good = subprocess.run([sys.executable, os.path.join(ROOT, "bsaudit.py"), ok, "--json"], capture_output=True, text=True)
        self.assertEqual(good.returncode, 0)
        payload = json.loads(good.stdout)
        self.assertTrue(payload["results"][0]["ok"])
        bad = subprocess.run([sys.executable, os.path.join(ROOT, "bsaudit.py"), trap], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 1)
        usage = subprocess.run([sys.executable, os.path.join(ROOT, "bsaudit.py"), "--help"], capture_output=True, text=True)
        self.assertEqual(usage.returncode, 0)
        self.assertIn("--json", usage.stdout)


if __name__ == "__main__":
    unittest.main()