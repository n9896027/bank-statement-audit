import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from bsaudit.audit import audit  # noqa: E402
from bsaudit.money import NumberStyle, format_minor, parse_amount, scale_for, to_minor  # noqa: E402
from bsaudit.parsers import parse_file  # noqa: E402


def run_on(text, name, *args):
    tmp = tempfile.NamedTemporaryFile("w", suffix=name, delete=False, encoding="utf-8")
    try:
        tmp.write(text)
        tmp.close()
        ledgers = parse_file(tmp.name, *(args or (None, None)))
        return [audit(led) for led in ledgers]
    finally:
        os.unlink(tmp.name)


def codes(result):
    return [i["code"] for i in result["errors"] + result["warnings"]]


CSV = """Transaction Date,Payee,Transaction ID,Amount,Balance
01/15/2026,Vendor A,REF-1001,1200.00,2200.00
01/16/2026,Coffee shop,REF-1002,-45.50,2154.50
01/20/2026,Wire out,REF-1003,-1000.00,1154.50
"""

OFX_SGML = """OFXHEADER:100
DATA:OFXSGML
VERSION:102

<OFX>
<BANKMSGSRSV1><STMTTRNRS><STMTRS><CURDEF>USD<BANKACCTFROM><BANKID>111000<ACCTID>****1234
<BANKTRANLIST>
<STMTTRN><TRNTYPE>CREDIT<FITID>A1<DTPOSTED>20260115<TRNAMT>1200.00<NAME>Vendor
<STMTTRN><TRNTYPE>DEBIT<FITID>A2<DTPOSTED>20260116<TRNAMT>-45.50<NAME>Coffee
</BANKTRANLIST>
<LEDGERBAL><BALAMT>2154.50<DTASOF>20260131
</STMTRS></STMTTRNRS></BANKMSGSRSV1>
</OFX>
"""

OFX_XML = """<?xml version="1.0" encoding="UTF-8"?>
<?OFX OFXHEADER="200" VERSION="200" TYPE="OFX"?>
<OFX><BANKMSGSRSV1><STMTTRNRS><TRNUID>1</TRNUID><STATUS><CODE>0</CODE></STATUS>
<STMTRS><CURDEF>USD</CURDEF><BANKACCTFROM><BANKID>111000</BANKID><ACCTID>X9</ACCTID></BANKACCTFROM>
<BANKTRANLIST>
<STMTTRN><TRNTYPE>CREDIT</TRNTYPE><FITID>B1</FITID><DTPOSTED>20260115</DTPOSTED><TRNAMT>100.00</TRNAMT></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><FITID>B1</FITID><DTPOSTED>20260116</DTPOSTED><TRNAMT>-30.00</TRNAMT></STMTTRN>
<STMTTRN><TRNTYPE>DEBIT</TRNTYPE><DTPOSTED>20260117</DTPOSTED><TRNAMT>-5.00</TRNAMT></STMTTRN>
</BANKTRANLIST>
<LEDGERBAL><BALAMT>65.00</BALAMT><DTASOF>20260131</DTASOF></LEDGERBAL>
</STMTRS></STMTTRNRS></BANKMSGSRSV1></OFX>
"""

IIF = """!TRNS\tTRNSID\tDATE\tACCNT\tNAME\tAMOUNT\tDOCNUM\tMEMO
!SPL\tTRNSID\tDATE\tACCNT\tNAME\tAMOUNT\tDOCNUM\tMEMO
TRNS\t1001\t01/15/2026\tChecking\t\t1000.00\t\tOpening Balance
SPL\t1001\t01/15/2026\tOpening Bal Equity\t\t-1000.00\t
TRNS\t1002\t01/16/2026\tChecking\tVendor A\t250.00\t\tSale
SPL\t1002\t01/16/2026\tIncome\t\t-250.00\t
TRNS\t1003\t01/20/2026\tChecking\tLandlord\t-900.00\t\tRent
SPL\t1003\t01/20/2026\tRent Expense\t\t900.00\t
"""


class MoneyTests(unittest.TestCase):
    def test_parse_dot(self):
        self.assertEqual(parse_amount("1,234.56", 2), (123456, "dot"))
        self.assertEqual(parse_amount("-1,234.56", 2)[0], -123456)
        self.assertEqual(parse_amount("(1,234.56)", 2)[0], -123456)

    def test_parse_comma(self):
        self.assertEqual(parse_amount("1.234,56", 2), (123456, "comma"))
        self.assertEqual(parse_amount("1 234,56", 2, NumberStyle.COMMA), (123456, "comma"))
        self.assertEqual(parse_amount("1'234'567.89", 2)[0], 123456789)

    def test_thousands_vs_decimal(self):
        self.assertEqual(parse_amount("1,234", 2), (123400, "comma"))
        self.assertEqual(parse_amount("1.234", 2, NumberStyle.COMMA), (123400, "dot"))
        self.assertEqual(parse_amount("12,34", 2, NumberStyle.COMMA), (1234, "comma"))
        self.assertEqual(parse_amount("1,234", 3, NumberStyle.COMMA)[0], 1234)

    def test_zero_and_three_decimal_currencies(self):
        self.assertEqual(scale_for("JPY"), 0)
        self.assertEqual(scale_for("KWD"), 3)
        self.assertEqual(scale_for("USD"), 2)
        self.assertEqual(parse_amount("1234", 0)[0], 1234)

    def test_rejects_lossy_values(self):
        with self.assertRaises(ValueError):
            to_minor("1.234", 2)
        with self.assertRaises(ValueError):
            parse_amount("abc", 2)
        with self.assertRaises(ValueError):
            parse_amount("", 2)

    def test_format(self):
        self.assertEqual(format_minor(-150, 2), "-1.50")
        self.assertEqual(format_minor(123456789, 2), "1234567.89")
        self.assertEqual(format_minor(150, 0), "150")


class CsvTests(unittest.TestCase):
    def test_clean_file_passes(self):
        r = run_on(CSV, ".csv")[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertEqual((r["opening"], r["closing"], r["expected_closing"]), (100000, 115450, 115450))
        self.assertEqual(r["date_family"], "mdy")

    def test_one_cent_running_balance_break_is_located(self):
        r = run_on(CSV.replace("2154.50", "2154.49"), ".csv")[0]
        self.assertFalse(r["ok"])
        breaks = [i for i in r["errors"] if i["code"] == "RUNNING_BALANCE_OFF_BY_ONE_CENT"]
        self.assertEqual([b["line"] for b in breaks], [3, 4])
        self.assertEqual([b["diff"] for b in breaks], [-1, 1])

    def test_closing_balance_off_by_one_cent(self):
        text = CSV.replace("1154.50,1154.50", "1154.50,1154.50").replace(",1154.50", ",1154.49")
        r = run_on(text, ".csv")[0]
        self.assertIn("RUNNING_BALANCE_OFF_BY_ONE_CENT", codes(r))
        self.assertFalse(r["ok"])

    def test_balance_mismatch_without_running_balance(self):
        text = "Date,Payee,Amount\n01/15/2026,A,100.00\n01/16/2026,B,-30.25\n"
        r = run_on(text, ".csv")[0]
        self.assertFalse(r["balance_checked"])

    def test_sign_flip_detected(self):
        text = CSV.replace("1200.00,2200.00", "-1200.00,2200.00").replace("-45.50", "45.50").replace("-1000.00,1154.50", "1000.00,1154.50")
        r = run_on(text, ".csv")[0]
        self.assertIn("SIGN_FLIP_SUSPECTED", codes(r))
        self.assertFalse(r["ok"])

    def test_two_column_flip_detected(self):
        text = ("Date,Description,Credit,Debit,Balance\n"
                "2026-01-15,Opening balance,,,1000.00\n"
                "2026-01-16,Sale,,100.00,1100.00\n"
                "2026-01-17,Fee,25.00,,1075.00\n")
        r = run_on(text, ".csv")[0]
        self.assertIn("SIGN_FLIP_SUSPECTED", codes(r))

    def test_negative_debit_flagged(self):
        text = ("Date,Description,Credit,Debit,Balance\n"
                "2026-01-15,Opening balance,,,1000.00\n"
                "2026-01-16,Sale,100.00,,1100.00\n"
                "2026-01-17,Fee,,-25.00,1125.00\n")
        r = run_on(text, ".csv")[0]
        self.assertIn("NEGATIVE_IN_SIGNED_COLUMN", codes(r))

    def test_mixed_date_formats(self):
        text = CSV.replace("01/20/2026", "21/01/2026")
        r = run_on(text, ".csv")[0]
        self.assertIn("MIXED_DATE_FORMAT", codes(r))

    def test_ambiguous_date_format_warns(self):
        text = CSV.replace("01/20/2026", "01/05/2026").replace("01/15/2026", "02/03/2026").replace("01/16/2026", "03/04/2026")
        r = run_on(text, ".csv")[0]
        self.assertIn("AMBIGUOUS_DATE_FORMAT", codes(r))
        self.assertTrue(r["ok"])

    def test_day_first_file(self):
        text = CSV.replace("01/15/2026", "13/01/2026").replace("01/16/2026", "16/01/2026").replace("01/20/2026", "20/01/2026")
        r = run_on(text, ".csv")[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertEqual(r["date_family"], "dmy")

    def test_european_decimal_comma(self):
        text = ("Datum;Beschreibung;Betrag;Saldo\n"
                "15.01.2026;Eröffnung;1.234,56;2.000,00\n"
                "16.01.2026;Kaffee;-12,34;1.987,66\n")
        r = run_on(text, ".csv", None, "EUR")[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertEqual(r["total_credits"], 123456)
        self.assertEqual(r["decimal_mode"], "comma")

    def test_mixed_decimal_separator(self):
        text = ("Datum;Beschreibung;Betrag;Saldo\n"
                "15.01.2026;A;1.234,56;2.000,00\n"
                "16.01.2026;B;-5.25;1.994,75\n")
        r = run_on(text, ".csv", None, "EUR")[0]
        self.assertIn("MIXED_DECIMAL_SEPARATOR", codes(r))
        self.assertFalse(r["ok"])

    def test_truncated_trailing_row(self):
        r = run_on(CSV + "01/21/2026,Cut off,REF-1004\n", ".csv")[0]
        self.assertIn("TRUNCATED_TRAILING_ROW", codes(r))
        self.assertFalse(r["ok"])
        self.assertEqual(r["errors"][-1]["line"], 5)

    def test_blank_line_before_eof_warns(self):
        r = run_on(CSV + "\n\n", ".csv")[0]
        self.assertIn("TRUNCATED_TRAILING_ROW", codes(r))
        self.assertTrue(r["ok"])

    def test_duplicate_id(self):
        r = run_on(CSV.replace("REF-1003", "REF-1002"), ".csv")[0]
        self.assertIn("DUPLICATE_FITID", codes(r))

    def test_zero_decimal_currency_from_column(self):
        text = ("Date,Description,Currency,Amount,Balance\n"
                "2026-01-15,A,JPY,1000,3000\n2026-01-16,B,JPY,-250,2750\n")
        r = run_on(text, ".csv")[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertEqual((r["scale"], r["closing"]), (0, 2750))

    def test_multi_currency_csv_splits_into_ledgers(self):
        text = ("Date,Description,Currency,Amount,Balance\n"
                "2026-01-15,A,JPY,1000,3000\n2026-01-16,B,JPY,-250,2750\n"
                "2026-01-15,C,USD,10.00,50.00\n")
        rs = run_on(text, ".csv")
        self.assertEqual(sorted(r["currency"] for r in rs), ["JPY", "USD"])
        self.assertEqual(rs[0]["closing"], 2750)
        self.assertEqual(rs[1]["closing"], 5000)

    def test_unrecognised_columns(self):
        r = run_on("a,b\n1,2\n", ".csv")[0]
        self.assertIn("UNRECOGNISED_COLUMNS", codes(r))
        self.assertFalse(r["ok"])


class OfxTests(unittest.TestCase):
    def test_sgml_qbo(self):
        r = run_on(OFX_SGML, ".qbo")[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertEqual(r["format"], "ofx")
        self.assertEqual((r["closing"], r["total_credits"], r["total_debits"]), (215450, 120000, 4550))
        self.assertEqual(r["account"], "****1234")
        self.assertEqual([row for row in r["errors"]], [])

    def test_sgml_closing_mismatch(self):
        r = run_on(OFX_SGML.replace("2154.50", "2154.51"), ".qbo")[0]
        self.assertFalse(r["balance_checked"])  # no opening balance or running balances: not provable

    def test_xml_duplicate_and_missing_fitid(self):
        r = run_on(OFX_XML, ".ofx")[0]
        self.assertIn("DUPLICATE_FITID", codes(r))
        self.assertIn("MISSING_FITID", codes(r))
        self.assertFalse(r["ok"])

    def test_sgml_open_and_closing_balances(self):
        text = OFX_SGML.replace("<LEDGERBAL>", "<BAL><BALTYPE>OPEN<BALAMT>1000.00<DTASOF>20260101</BAL><BAL><BALTYPE>CLOSING<BALAMT>2154.50<DTASOF>20260131</BAL><LEDGERBAL>")
        r = run_on(text, ".qbo")[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertTrue(r["balance_checked"])
        self.assertEqual(r["expected_closing"], 215450)

    def test_sgml_off_by_one(self):
        text = OFX_SGML.replace("<LEDGERBAL>", "<BAL><BALTYPE>OPEN<BALAMT>1000.00<DTASOF>20260101</BAL><BAL><BALTYPE>CLOSING<BALAMT>2154.51<DTASOF>20260131</BAL><LEDGERBAL>")
        r = run_on(text, ".qbo")[0]
        self.assertIn("BALANCE_OFF_BY_ONE_CENT", codes(r))


class IifTests(unittest.TestCase):
    def test_iif_splits_are_not_transactions(self):
        rs = run_on(IIF, ".iif")
        r = rs[0]
        self.assertTrue(r["ok"], codes(r))
        self.assertEqual(r["opening"], 100000)
        self.assertEqual(r["transaction_count"], 2)
        self.assertEqual(r["expected_closing"], 35000)

    def test_iif_duplicate_trnsid(self):
        r = run_on(IIF.replace("\t1003\t", "\t1002\t"), ".iif")[0]
        self.assertIn("DUPLICATE_TRNSID", codes(r))


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        proc = subprocess.run([sys.executable, os.path.join(ROOT, "bsaudit.py"), *args],
                              capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def test_exit_codes_and_formats(self):
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good.csv")
            bad = os.path.join(d, "bad.csv")
            with open(good, "w") as fh:
                fh.write(CSV)
            with open(bad, "w") as fh:
                fh.write(CSV.replace("2154.50", "2154.49"))
            rc, out, _ = self.run_cli(good)
            self.assertEqual((rc, out.splitlines()[2]), (0, "Overall: **PASS**"))
            rc, out, _ = self.run_cli(bad)
            self.assertEqual(rc, 1)
            self.assertIn("FAIL", out)
            rc, out, _ = self.run_cli(good, bad)
            self.assertEqual(rc, 1)
            rc, out, _ = self.run_cli(good, "--format", "json")
            payload = json.loads(out)
            self.assertEqual((rc, payload["ok"]), (0, True))
            rc, out, _ = self.run_cli(bad, "--format", "json")
            self.assertEqual(json.loads(out)["results"][0]["errors"][0]["code"], "RUNNING_BALANCE_OFF_BY_ONE_CENT")
            out_path = os.path.join(d, "report.md")
            rc, _, _ = self.run_cli(bad, "--out", out_path)
            self.assertEqual(rc, 1)
            with open(out_path) as fh:
                self.assertIn("RUNNING_BALANCE_OFF_BY_ONE_CENT", fh.read())
            rc, _, err = self.run_cli(os.path.join(d, "missing.csv"))
            self.assertEqual(rc, 2)
            self.assertTrue(err)
            rc, _, _ = self.run_cli("--version")
            self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
