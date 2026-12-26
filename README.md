# bank-statement-audit

> Offline, zero-network CLI that audits exported bank statement files (QBO, QFX, OFX, IIF, CSV) for exact-cent reconciliation errors and duplicate FITIDs. Ships with a 30-PDF synthetic benchmark for bank statement parsing. Python 3 standard library only. MIT.

[![License: MIT](https://img.shields.io/badge/License-MIT-0f4c3a.svg)](LICENSE)

**Network: 0 bytes uploaded.** There is no HTTP code in this repository. Run it on client files on an air-gapped machine.

## Try in 10 Seconds with Your AI Agent (Claude Code / Cursor / Codex)

Paste the prompt below into Claude Code, Cursor, or Codex. The agent stays on this machine, runs the bundled Wise / Mercury / Capital One / Wells Fargo samples, and reports exact-cent failures. Nothing is uploaded.

```
You are in the bank-statement-audit repository. Stay offline. Do not upload any file.

1. From the repository root, audit the four trap samples. If Node 18+ is available, run:
   npx bank-statement-audit banks/samples/wise-business-fee-split-break.csv banks/samples/mercury-startup-sign-flip.csv banks/samples/capital-one-spark-duplicate-fitid.qbo banks/samples/wells-fargo-one-cent-drift.csv --json
   Otherwise run:
   python3 bsaudit.py banks/samples/wise-business-fee-split-break.csv banks/samples/mercury-startup-sign-flip.csv banks/samples/capital-one-spark-duplicate-fitid.qbo banks/samples/wells-fargo-one-cent-drift.csv --json

2. Confirm the traps in the JSON: Wise fee-split running-balance break, Mercury debit-column sign flip, Capital One duplicate FITID, and Wells Fargo 1-cent balance drift. Quote each failing file, error code, line, and cent difference.

3. If I give you a local CSV, QBO, QFX, OFX, or IIF export, audit that file the same way with npx bank-statement-audit or python3 bsaudit.py. Do not invent amounts.

4. If my source is an original bank PDF statement rather than an export, stop. This CLI does not read PDFs. Tell me to convert the PDF locally with StatementLocal at https://statementlocal.app/ — a local offline desktop application with zero data uploaded to the cloud — then re-run the audit on the exported CSV or Excel.
```

Need the original PDF turned into an auditable CSV or Excel file first? Use [StatementLocal](https://statementlocal.app/), a local offline desktop application with zero data uploaded to the cloud. Convert on your machine, then audit the export with this CLI.

---

## Why this exists

- **One cent off breaks a client close.** A dropped continuation page, a flipped debit sign or a rounded float silently corrupts a QuickBooks or Xero import, and nobody notices until the reconciliation is out by $0.01 on the last day.
- **Duplicate FITIDs double-post transactions.** Importing the same `.qbo` twice, or a file whose bank reused a `FITID`, creates phantom transactions that are tedious to find by eye.
- **"Just parse the PDF with a script" fails quietly.** Generic PDF text extraction plus regex loses rows on multi-column layouts, row splits and mixed locales. The benchmark in this repo measures that, in public, with exact numbers.

`bsaudit` reads the file you already exported and answers three questions with integer arithmetic (never floats):

1. Does `Opening Balance + ΣCredits − ΣDebits == Closing Balance`?
2. Is every running balance continuous with the previous row? If not, on which line, by how much?
3. Are all `FITID`s present and unique?

## Quick start

No install, no dependencies, Python 3.9+ (tested on 3.9.6, standard library only):

```bash
# from the repository root
python3 bsaudit.py examples/one-cent-off.csv
```

Or through npm, once published (the wrapper runs the same Python CLI and passes its exit code
through; it needs `python3` on PATH):

```bash
npx bank-statement-audit examples/one-cent-off.csv --json
```

```
# Bank statement audit

Overall: **FAIL**

## examples/one-cent-off.csv (CSV)

Result: **FAIL**

| Item | Value |
| --- | --- |
| Transactions | 3 |
| Balance equation checked | yes |
| Opening balance | 1000.00 |
| Total credits | 1200.00 |
| Total debits | 1045.50 |
| Expected closing | 1154.50 |
| Closing balance | 1154.49 |
| Date convention | mdy |
| Decimal separator | dot |

| Severity | Line | Code | Detail |
| --- | --- | --- | --- |
| error | 3 | `RUNNING_BALANCE_OFF_BY_ONE_CENT` | Running balance on line 3 is off by -0.01 |
| error | - | `BALANCE_OFF_BY_ONE_CENT` | Opening 1000.00 + credits 1200.00 - debits 1045.50 = 1154.50, but closing balance is 1154.49 (diff 0.01) |
```

JSON for CI:

```bash
python3 bsaudit.py statements/*.qbo exports/*.csv --format json --out audit.json
echo "exit code: $?"
```

```json
{"ok": false, "results": [{"source": "...", "ok": false, "opening": 100000, "closing": 115449,
  "errors": [{"code": "RUNNING_BALANCE_OFF_BY_ONE_CENT", "line": 3, "diff": -1}], "warnings": []}]}
```

Amounts in JSON are **integer minor units** (cents). Multiply by 10^-scale to display.

### Exit codes

| Code | Meaning |
| --- | --- |
| `0` | every file passed (warnings allowed) |
| `1` | at least one file failed the audit, or `--strict` turned a warning into a failure |
| `2` | usage error: unreadable file or bad arguments |

```yaml
# GitHub Actions
- run: python3 bsaudit.py exports/*.csv --format json --out audit.json --strict
```

### Options

| Flag | Purpose |
| --- | --- |
| `--format markdown\|json` | report format (default markdown) |
| `--json` | shorthand for `--format json` |
| `-o, --out PATH` | write the report to a file instead of stdout |
| `--currency USD` | force the currency when the file does not state it (sets the minor-unit scale) |
| `--scale N` | override the minor-unit scale: `0` for JPY, `3` for KWD |
| `--strict` | warnings fail the run |
| `--version` | print the version |

## Formats

| Format | Detected by | Notes |
| --- | --- | --- |
| QuickBooks `.qbo` / `.qfx`, OFX 1.x SGML, OFX 2.x XML | `OFXHEADER`, `<OFX>` | `STMTTRN` rows, `FITID`, `BALTYPE` OPEN/CLOSING and `LEDGERBAL` balances, several `STMTRS` blocks per file |
| QuickBooks `.iif` | `!TRNS` / `!SPL` headers | `TRNS` rows are movements; `SPL` splits are not double counted; an "Opening Bal" account row sets the opening balance |
| Xero and generic CSV | header names | `,` `;` `\t` or `\|` delimited; UTF-8, UTF-16 or Latin-1; column names matched loosely (`Date`, `Transaction Date`, `Amount`, `Credit`/`Debit`, `Balance`, `Transaction ID`, `Currency`) |

Currency scale is ISO 4217: JPY, KRW, ISK and other zero-decimal currencies use whole units; BHD, KWD, OMR, TND use three decimals; everything else two. A CSV with a `Currency` column holding several codes is split into one ledger per currency and each is audited on its own.

## What it checks

| Code | Severity | What it means |
| --- | --- | --- |
| `BALANCE_MISMATCH` | error | opening + credits − debits ≠ closing |
| `BALANCE_OFF_BY_ONE_CENT` | error | same, and the difference is exactly one minor unit |
| `RUNNING_BALANCE_BREAK` | error | a row's running balance does not follow from the previous one; line number and signed difference given |
| `RUNNING_BALANCE_OFF_BY_ONE_CENT` | error | same, one minor unit |
| `SIGN_FLIP_SUSPECTED` | error | the running balance reconciles only if every credit and debit is swapped |
| `SIGN_FLIP_POSSIBLE` | warning | swapping signs leaves fewer breaks than keeping them |
| `DUPLICATE_FITID` / `DUPLICATE_TRNSID` | error | the same identifier is on several rows; a second import double-posts them |
| `MISSING_FITID` / `MISSING_TRNSID` | error | a transaction with no identifier |
| `MIXED_DATE_FORMAT` | error | the file mixes `MM/DD/YYYY` and `DD/MM/YYYY` (a row that proves which one is which exists) |
| `AMBIGUOUS_DATE_FORMAT` | warning | slash dates, and no row proves whether month or day comes first |
| `MIXED_DECIMAL_SEPARATOR` | error | some amounts use `1.234,56`, others `1,234.56` |
| `NEGATIVE_IN_SIGNED_COLUMN` | warning | a negative number in a Debit (or Credit) column is a credit (or debit) once imported |
| `BOTH_COLUMNS_FILLED` | warning | a row has both a credit and a debit |
| `TRUNCATED_TRAILING_ROW` | error / warning | the last row is short or followed by blank lines: an export cut off mid-row |
| `SHORT_ROW` | warning | a row has fewer columns than the header |
| `UNPARSEABLE_AMOUNT`, `UNPARSEABLE_DATE`, `EMPTY_DATE`, `EMPTY_AMOUNT` | error | a cell that cannot be read |
| `UNRECOGNISED_COLUMNS`, `UNREADABLE_FILE`, `EMPTY_LEDGER` | error | the file is not a statement export this tool understands |

## The synthetic benchmark (`benchmark/`)

30 statement PDFs generated by `benchmark/generate.py` from code alone, with an exact truth JSON each: multi-page tables with repeated headers, a two-column page layout, bracket negatives, German and French number formats, Swiss apostrophe grouping, multi-currency statements, zero- and three-decimal currencies, transaction-ID columns, a 1.5° tilt, and deliberate traps (closing balance one cent off, a running-balance break, unsorted chronology, a row split across a page break, a refund printed as a negative credit). No real bank, person, account or amount appears anywhere.

`benchmark/bench.py` runs every open-source PDF text extractor that is installed on your machine through **one generic, bank-agnostic row extractor** and scores the result against the truth. Parsers that are not installed are reported as `not installed`; nothing is estimated.

Result on the machine that produced this README (Python 3.9.6, macOS, 30 files, 626 transactions):

| Parser | Status | Version | Row completeness | Exact-cent pass | Verdict accuracy | Txn-ID recall | Median ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| pypdf | ok | 6.11.0 | 96.5% | 28/30 | 28/30 | 100.0% | 2.79 |
| pdfplumber | ok | 0.11.8 | 96.5% | 28/30 | 28/30 | 100.0% | 16.79 |
| pymupdf | ok | 1.26.5 | 96.5% | 28/30 | 28/30 | 100.0% | 2.81 |
| tabula | not installed | - | - | - | - | - | - |
| docling | not installed | - | - | - | - | - | - |

The two files every text-only pipeline fails are `09_two-column-page-layout` (columns overlap once flattened to text) and `13_row-split-across-page-break` (one row's amounts land on the next page). The timings are from this machine only; rerun `python3 benchmark/bench.py` for yours. See [`benchmark/README.md`](benchmark/README.md) for the scoring definitions and the per-file table.

Regenerate the corpus (byte-identical output, no clock, no random module):

```bash
python3 benchmark/generate.py
python3 benchmark/bench.py --json benchmark/results/latest.json
```

## The four-bank pack (`banks/`)

Eight 100% synthetic statement samples from four high-frequency Western commercial / digital
banks — Wise Business (multi-currency, fee-split rows), Mercury Startup Checking (ACH refunds and
sign flips), Capital One Spark Business (card refunds, duplicate FITIDs) and Wells Fargo Business
Choice (one-cent drift) — each with a truth JSON the test suite holds the CLI to. See
[`banks/README.md`](banks/README.md).

## Tests

```bash
python3 -m unittest discover -s tests
```

## What this tool does not do

`bank-statement-audit` verifies exports you already have. It does not read real bank PDFs.

| Capability | `bank-statement-audit` (MIT) | [StatementLocal](https://statementlocal.app/) (commercial desktop app) |
| --- | --- | --- |
| Exact-cent reconciliation and FITID checks on exported QBO / OFX / IIF / CSV | yes, open source | built in, live |
| 30 synthetic statement PDFs and a parser benchmark | yes, open source | tested against it, not shipped with it |
| Bank-specific PDF layout rules for 100+ institutions | **no** | yes |
| Local OCR for scanned statements | **no** | yes (macOS, on-device) |
| Production PDF to QBO / IIF / Xero / DATEV / freee / Pennylane / Reconciled XLSX conversion | **no** | yes: free 15-row workbench, one-time licence for unlimited rows |
| Watch-folder batch processing and multi-month merge | **no** | yes |

If the audit above fails because your source is a PDF rather than an export, try the free tools from StatementLocal: a [15-row workbench](https://statementlocal.app/) that runs offline in the browser, and a [3-second offline preflight](https://statementlocal.app/preflight/) that shows what a converter can read in your statement before you commit to anything. Neither uploads the file.

## Privacy

- No network access of any kind. No telemetry. No update check.
- Nothing is written except the report path you pass with `--out`.
- The benchmark PDFs are synthetic. Do not commit real statements to this repository.

## License

[MIT](LICENSE)
