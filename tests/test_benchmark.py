import importlib
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "benchmark"))

import bench  # noqa: E402
import generate  # noqa: E402


class GeneratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(os.path.join(ROOT, "benchmark", "manifest.json"), encoding="utf-8") as fh:
            cls.manifest = json.load(fh)

    def test_thirty_pdfs_with_truth(self):
        items = self.manifest["items"]
        self.assertEqual(self.manifest["count"], 30)
        self.assertEqual(len(items), 30)
        for item in items:
            self.assertTrue(os.path.getsize(os.path.join(ROOT, "benchmark", item["file"])) > 500, item["file"])
            with open(os.path.join(ROOT, "benchmark", item["truth"]), encoding="utf-8") as fh:
                truth = json.load(fh)
            self.assertTrue(truth["synthetic"])
            self.assertEqual(truth["id"], item["id"])

    def test_truth_is_internally_consistent(self):
        for item in self.manifest["items"]:
            with open(os.path.join(ROOT, "benchmark", item["truth"]), encoding="utf-8") as fh:
                truth = json.load(fh)
            for led in truth["ledgers"]:
                computed = led["opening_balance_minor"] + sum(t["amount_minor"] for t in led["transactions"])
                self.assertEqual(computed, led["computed_closing_minor"])
                self.assertEqual(led["balanced"], computed == led["printed_closing_minor"])
                running = led["opening_balance_minor"]
                for t in led["transactions"]:
                    running += t["amount_minor"]
                    if led["running_balance_consistent"]:
                        self.assertEqual(running, t["printed_balance_minor"])

    def test_regeneration_is_byte_identical(self):
        first = generate.build_ledgers(generate.SPECS[9])
        again = generate.build_ledgers(generate.SPECS[9])
        self.assertEqual(first, again)
        spec = generate.SPECS[0]
        a = render_bytes(spec)
        b = render_bytes(spec)
        self.assertEqual(a, b)
        with open(os.path.join(ROOT, "benchmark", "pdfs", "01_plain-us-single-page.pdf"), "rb") as fh:
            self.assertEqual(a, fh.read())

    def test_trap_specs_are_flagged_in_truth(self):
        by_id = {}
        for item in self.manifest["items"]:
            with open(os.path.join(ROOT, "benchmark", item["truth"]), encoding="utf-8") as fh:
                by_id[item["id"]] = json.load(fh)
        self.assertFalse(by_id[10]["ledgers"][0]["balanced"])
        self.assertFalse(by_id[11]["ledgers"][0]["running_balance_consistent"])
        self.assertFalse(by_id[12]["ledgers"][0]["running_balance_consistent"])
        self.assertTrue(by_id[1]["ledgers"][0]["balanced"])
        self.assertEqual(len(by_id[28]["ledgers"]), 2)
        self.assertEqual(len(by_id[29]["ledgers"]), 3)
        self.assertEqual([l["currency"] for l in by_id[29]["ledgers"]], ["GBP", "JPY", "CHF"])


def render_bytes(spec):
    ledgers = generate.build_ledgers(spec)
    probe = generate.render(spec, ledgers, 1)
    pages = probe.count(b"/Type /Page ")
    return generate.render(spec, generate.build_ledgers(spec), pages)


@unittest.skipUnless(importlib.util.find_spec("pypdf"), "pypdf not installed")
class BenchTests(unittest.TestCase):
    def test_generic_pipeline_passes_plain_statement(self):
        pages = bench.extract_pypdf(os.path.join(ROOT, "benchmark", "pdfs", "01_plain-us-single-page.pdf"))
        with open(os.path.join(ROOT, "benchmark", "truth", "01_plain-us-single-page.json"), encoding="utf-8") as fh:
            truth = json.load(fh)
        sections, orphans = bench.generic_extract(pages)
        leds = [bench.to_ledger(s)[0] for s in sections]
        sc = bench.score(leds, truth, orphans)
        self.assertTrue(sc["exact_cent_pass"], sc)
        self.assertTrue(sc["verdict_ok"])

    def test_generic_pipeline_spots_the_one_cent_trap(self):
        pages = bench.extract_pypdf(os.path.join(ROOT, "benchmark", "pdfs", "10_closing-balance-off-by-one-cent.pdf"))
        with open(os.path.join(ROOT, "benchmark", "truth", "10_closing-balance-off-by-one-cent.json"), encoding="utf-8") as fh:
            truth = json.load(fh)
        sections, orphans = bench.generic_extract(pages)
        leds = [bench.to_ledger(s)[0] for s in sections]
        sc = bench.score(leds, truth, orphans)
        self.assertTrue(sc["exact_cent_pass"])
        self.assertFalse(bench.audit(leds[0])["ok"])
        self.assertIn("BALANCE_OFF_BY_ONE_CENT", [i["code"] for i in bench.audit(leds[0])["errors"]])

    def test_uninstalled_parser_is_labelled_not_faked(self):
        res = bench.summarize([{"error": "x", "time_ms": None, "row_completeness": 0.0, "exact_cent_pass": False,
                                "verdict_ok": False, "id_recall": None}])
        self.assertEqual(res["errors"], 1)
        self.assertEqual(res["exact_cent_pass_rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
