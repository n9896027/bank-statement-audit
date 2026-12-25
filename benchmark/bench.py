#!/usr/bin/env python3
"""Benchmark open-source PDF text extraction against the 30 synthetic statements.

For every parser that is installed, bench.py extracts text with that parser,
feeds the text through ONE generic, bank-agnostic row extractor (the same code
for every parser) and scores the result against the truth JSON:

* row completeness  - share of truth transactions recovered with the exact date
                      and exact signed amount in minor units
* exact-cent pass   - whole statement reconstructed: every row plus opening
                      and printed closing balances
* verdict accuracy  - does the exact-cent check on the extracted ledger agree
                      with the truth (balanced statement, or trap detected)
* transaction-ID    - share of recovered rows carrying the right reference
                      (only for statements that print one)
* time              - median / total extraction wall time

Parsers that are not installed are reported as ``not installed``. Nothing is
faked, estimated or cached. No network access. Usage::

    python3 bench.py                 # markdown table on stdout
    python3 bench.py --json out.json # also write full per-file results
"""

import argparse
import importlib
import json
import os
import re
import statistics
import sys
import time
from collections import Counter
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from bsaudit.audit import audit  # noqa: E402
from bsaudit.dates import DateFormat  # noqa: E402
from bsaudit.money import NumberStyle, parse_amount, scale_for  # noqa: E402
from bsaudit.parsers import Ledger  # noqa: E402

DATE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{1,2}[./]\d{2,4}|\d{1,2} [A-Z][a-z]{2},? \d{4}|[A-Z][a-z]{2} \d{1,2},? \d{4})\b")
def _num_pattern(scale):
    # thousands groups; with a 3-decimal currency "321,547" is a decimal, so
    # "," and "." stop acting as group separators and only spaces group digits
    group = ",.' \u00a0\u202f" if scale < 3 else "' \u00a0\u202f"
    alts = [r"\d{1,3}(?:[" + group + r"]\d{3})+(?:[.,]\d{1,3})?", r"\d+[.,]\d{1,3}", r"\d+"]
    if scale == 3:
        alts.insert(0, r"\d{1,3}[.,]\d{3}[.,]\d{3}")  # 1.000,000
    return re.compile(r"(?<![\w.\-])\(?[-+\u2212]?[\u20ac\xa3$]?\(?(" + "|".join(alts) + r")\)?")


NUM_RE = _num_pattern(2)
NUM_RE_3 = _num_pattern(3)


OPEN_RE = re.compile(r"opening balance|brought forward|previous balance|beginning balance", re.I)
CLOSE_RE = re.compile(r"closing balance|carried forward|ending balance|closing balance this statement", re.I)
CREDIT_RE = re.compile(r"\bcredits?\b|\bdeposits?\b", re.I)
DEBIT_RE = re.compile(r"\bdebits?\b|\bwithdrawals?\b", re.I)
BALANCE_RE = re.compile(r"\bbalances?\b|\bsaldo\b", re.I)
NOISE_RE = re.compile(r"account|sort code|page \d+ of \d+|statement|synthetic test data", re.I)
CURRENCY_RE = re.compile(r"\bcurrency:?\s*([A-Z]{3})\b|\(([A-Z]{3})\)\s*$", re.I)


# ------------------------------------------------------------------ parsers

def extract_pypdf(path):
    from pypdf import PdfReader
    return [page.extract_text() or "" for page in PdfReader(path).pages]


def extract_pdfplumber(path):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        return [page.extract_text() or "" for page in pdf.pages]


def extract_pymupdf(path):
    """PyMuPDF emits one text line per positioned cell, so re-join words that
    share a baseline (within 3 pt) into reading-order lines."""
    import fitz
    doc = fitz.open(path)
    out = []
    try:
        for page in doc:
            words = page.get_text("words")
            rows = []
            for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
                cy = (w[1] + w[3]) / 2
                if rows and abs(rows[-1][0] - cy) <= 3:
                    rows[-1][1].append(w)
                else:
                    rows.append([cy, [w]])
            lines = []
            for _, ws in rows:
                ws.sort(key=lambda w: w[0])
                text = ""
                for w in ws:
                    if text and w[0] - last_x1 > 1.5:
                        text += " "
                    text += w[4]
                    last_x1 = w[2]
                lines.append(text)
            out.append("\n".join(lines))
    finally:
        doc.close()
    return out


def extract_tabula(path):
    import tabula
    frames = tabula.read_pdf(path, pages="all", stream=True, silent=True, multiple_texts=True,
                             pandas_options={"dtype": str})
    out = []
    for frame in frames:
        out.append("\n".join(" ".join(str(c) for c in row if str(c) != "nan") for row in frame.itertuples(index=False)))
    return out


def extract_docling(path):
    from docling.document_converter import DocumentConverter
    result = DocumentConverter().convert(path)
    return [result.document.export_to_markdown()]


PARSERS = [
    ("pypdf", "pypdf", extract_pypdf),
    ("pdfplumber", "pdfplumber", extract_pdfplumber),
    ("pymupdf", "pymupdf", extract_pymupdf),
    ("tabula", "tabula-py", extract_tabula),
    ("docling", "docling", extract_docling),
]


# ------------------------------------------------------- generic extractor

def tokenize_numbers(rest, numstyle, scale):
    tokens = []
    for m in (NUM_RE_3 if scale == 3 else NUM_RE).finditer(rest):
        try:
            raw = m.group(0)
            if scale == 3 and re.fullmatch(r"\(?-?\d{1,3},\d{3}\)?", raw):
                raw = raw.replace(",", ".")  # three-decimal currency: 321,547 is a decimal comma
            value = parse_amount(raw, scale, numstyle.mode)[0]
        except ValueError:
            continue
        tokens.append((m.group(0), value))
    return tokens


def parse_date_generic(text, family):
    best = None
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%b %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    fmts = {"mdy": "%m/%d/%Y", "dmy": "%d/%m/%Y"}
    order = ("dmy", "mdy") if family == "dmy" else ("mdy", "dmy")
    for fam in order:
        for fmt in (fmts[fam],):
            try:
                return datetime.strptime(text, fmt).date().isoformat()
            except ValueError:
                continue
    return best


def generic_extract(pages):
    """Bank-agnostic reconstruction of ledgers from plain text lines."""
    lines = []
    for page in pages:
        lines.extend(l.strip() for l in page.splitlines() if l.strip())

    numstyle = NumberStyle()
    datefmt = DateFormat()
    for line in lines:
        m = DATE_RE.match(line)
        rest = line[m.end():] if m else line
        if m:
            datefmt.observe(0, m.group(1))
        numstyle.observe(rest)
    numstyle.decide()
    family = datefmt.decide()
    family = "dmy" if family == "dmy" else "mdy"

    sections = []  # each: dict(currency, scale, opening, closing, rows, header)
    current = {"currency": None, "scale": 2, "opening": None, "closing": None, "rows": [], "header": None,
               "balance_column": False, "credit_debit": False}
    sections.append(current)
    orphans = []
    for line in lines:
        cur = CURRENCY_RE.search(line)
        if cur and (cur.group(1) or current["currency"] is None):
            code = cur.group(1) or cur.group(2)
            if cur.group(1) and current["rows"]:
                current = {"currency": code, "scale": scale_for(code), "opening": None, "closing": None,
                           "rows": [], "header": None, "balance_column": False, "credit_debit": False}
                sections.append(current)
            current["currency"] = code
            current["scale"] = scale_for(code)
        m = DATE_RE.match(line)
        if not m:
            lowered = line.lower()
            tokens = tokenize_numbers(line, numstyle, current["scale"])
            if OPEN_RE.search(lowered) and tokens and current["opening"] is None:
                current["opening"] = tokens[-1][1]
            elif CLOSE_RE.search(lowered) and tokens:
                current["closing"] = tokens[-1][1]
            elif BALANCE_RE.search(lowered) and CREDIT_RE.search(lowered) and DEBIT_RE.search(lowered):
                current["header"] = line
                current["credit_debit"] = True
            elif "date" in lowered and (BALANCE_RE.search(lowered) or "amount" in lowered or "credit" in lowered):
                current["header"] = line
            if (tokens and not OPEN_RE.search(lowered) and not CLOSE_RE.search(lowered)
                    and not NOISE_RE.search(lowered)):
                orphans.append(line)
            continue
        rest = line[m.end():]
        tokens = tokenize_numbers(rest, numstyle, current["scale"])
        if tokens:
            current["rows"].append({"date": parse_date_generic(m.group(1), family), "tokens": tokens, "raw": line})
        elif OPEN_RE.search(rest) or CLOSE_RE.search(rest):
            pass
    return sections, orphans


def to_ledger(section):
    led = Ledger("pdf", "generic-extract")
    led.currency = section["currency"]
    led.scale = section["scale"]
    led.opening = section["opening"]
    led.closing = section["closing"]
    has_bal = bool(section["header"]) and BALANCE_RE.search(section["header"]) is not None
    credit_debit = bool(section["header"]) and CREDIT_RE.search(section["header"]) is not None
    rows = section["rows"]
    unknown = 0
    for i, r in enumerate(rows):
        tokens = r["tokens"]
        balance = None
        amount = None
        prev_bal = rows[i - 1]["balance"] if i else None
        if credit_debit and len(tokens) >= 2:
            amount = tokens[0][1]
            balance = tokens[1][1]
        elif len(tokens) == 1:
            amount = tokens[0][1]
        elif len(tokens) >= 2:
            amount, balance = tokens[-2][1], tokens[-1][1]
        r["balance"] = balance
        if credit_debit and amount is not None:
            delta = None
            if balance is not None and prev_bal is not None:
                delta = balance - prev_bal
            elif balance is not None and led.opening is not None:
                delta = balance - led.opening
            elif balance is not None and i > 0:
                # previous row had no balance: fall back to the previous amount
                delta = None
            sign = 1 if delta is None else (1 if delta >= 0 else -1)
            amount = abs(amount) * sign  # column alone does not tell credit from debit
            if delta is None:
                unknown += 1
        if amount is None:
            continue
        row = {"line": i + 1, "date": r["date"], "fitid": None, "credit": max(amount, 0),
               "debit": max(-amount, 0), "balance": balance, "raw": r["raw"]}
        led.rows.append(row)
    return led, unknown


# ------------------------------------------------------------------ scoring

def score(section_ledgers, truth, orphans):
    t_ledgers = truth["ledgers"]
    rows_expected = sum(len(l["transactions"]) for l in t_ledgers)
    matched = 0
    id_total = id_ok = 0
    closing_ok = opening_ok = True
    for led, tl in zip(section_ledgers, t_ledgers):
        want = Counter((t["date"], t["amount_minor"]) for t in tl["transactions"])
        got = Counter((r["date"], r["credit"] - r["debit"]) for r in led.rows)
        matched += sum((want & got).values())
        if tl["opening_balance_minor"] != led.opening:
            opening_ok = False
        if tl["printed_closing_minor"] != led.closing:
            closing_ok = False
        want_ids = {t["id"]: (t["date"], t["amount_minor"]) for t in tl["transactions"] if t["id"]}
        if want_ids:
            id_total += len(want_ids)
            for r in led.rows:
                for tid, key in want_ids.items():
                    if tid in r["raw"] and key == (r["date"], r["credit"] - r["debit"]):
                        id_ok += 1
                        break
    completeness = matched / rows_expected if rows_expected else 0.0
    exact_pass = completeness == 1.0 and opening_ok and closing_ok and len(section_ledgers) == len(t_ledgers)
    truth_balanced = all(l["balanced"] and l.get("running_balance_consistent", True) for l in t_ledgers)
    verdicts = [audit(led)["ok"] for led in section_ledgers]
    verdict_ok = all(verdicts) == truth_balanced
    if len(section_ledgers) != len(t_ledgers):
        verdict_ok = False
    return {
        "rows_expected": rows_expected, "rows_matched": matched, "row_completeness": completeness,
        "exact_cent_pass": exact_pass, "opening_ok": opening_ok, "closing_ok": closing_ok,
        "truth_balanced": truth_balanced, "verdict_ok": verdict_ok,
        "id_recall": (id_ok / id_total) if id_total else None,
        "orphan_amount_lines": len(orphans),
    }


def run(parser, manifest, repeat=3):
    results = []
    for item in manifest["items"]:
        path = os.path.join(HERE, item["file"])
        with open(os.path.join(HERE, item["truth"]), encoding="utf-8") as fh:
            truth = json.load(fh)
        pages, err = None, None
        times = []
        for _ in range(repeat):
            t0 = time.perf_counter()
            try:
                pages = parser(path)
            except Exception as exc:  # parser failure is a result, not a crash
                err = "%s: %s" % (type(exc).__name__, exc)
                break
            times.append((time.perf_counter() - t0) * 1000.0)
        if err:
            results.append({"id": item["id"], "name": item["name"], "error": err, "time_ms": None,
                            "row_completeness": 0.0, "exact_cent_pass": False, "verdict_ok": False, "id_recall": None})
            continue
        sections, orphans = generic_extract(pages)
        leds = []
        unknown_sign = 0
        for sec in sections:
            led, unk = to_ledger(sec)
            unknown_sign += unk
            leds.append(led)
        sc = score(leds, truth, orphans)
        results.append(dict(sc, id=item["id"], name=item["name"], pages=len(pages),
                            time_ms=min(times), ledgers_found=len(sections), unknown_sign_rows=unknown_sign))
    return results


def summarize(results):
    n = len(results)
    ok = [r for r in results if not r.get("error")]
    comp = [r["row_completeness"] for r in ok]
    ids = [r["id_recall"] for r in ok if r["id_recall"] is not None]
    times = [r["time_ms"] for r in ok]
    return {
        "files": n,
        "errors": n - len(ok),
        "row_completeness": statistics.mean(comp) if comp else 0.0,
        "exact_cent_pass_rate": sum(r["exact_cent_pass"] for r in ok) / n if n else 0.0,
        "verdict_accuracy": sum(r["verdict_ok"] for r in ok) / n if n else 0.0,
        "id_recall": statistics.mean(ids) if ids else None,
        "median_ms": statistics.median(times) if times else None,
        "total_ms": sum(times) if times else None,
    }


def version_of(module):
    try:
        mod = importlib.import_module(module)
    except Exception:
        return None
    return getattr(mod, "__version__", None) or getattr(mod, "Version", None) or "unknown"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", help="write full per-file results to this path")
    ap.add_argument("--only", action="append", help="run only these parsers (repeatable)")
    args = ap.parse_args()
    with open(os.path.join(HERE, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)

    table = []
    full = {}
    for key, module, fn in PARSERS:
        if args.only and key not in args.only:
            continue
        ver = version_of(module)
        if ver is None:
            table.append({"parser": key, "status": "not installed", "version": None})
            full[key] = {"status": "not installed"}
            continue
        t0 = time.perf_counter()
        res = run(fn, manifest)
        summary = summarize(res)
        summary["wall_s"] = time.perf_counter() - t0
        table.append(dict(summary, parser=key, status="ok", version=str(ver)))
        full[key] = dict(summary, version=str(ver), files=res)

    print("| Parser | Status | Version | Row completeness | Exact-cent pass | Verdict accuracy | Txn-ID recall | Median ms |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in table:
        if row["status"] != "ok":
            print("| %s | %s | - | - | - | - | - | - |" % (row["parser"], row["status"]))
            continue
        idr = "%.1f%%" % (100 * row["id_recall"]) if row["id_recall"] is not None else "n/a"
        print("| %s | ok | %s | %.1f%% | %d/%d | %d/%d | %s | %.2f |"
              % (row["parser"], row["version"], 100 * row["row_completeness"],
                 round(row["exact_cent_pass_rate"] * row["files"]), row["files"],
                 round(row["verdict_accuracy"] * row["files"]), row["files"], idr, row["median_ms"] or 0))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"python": sys.version.split()[0], "generated": datetime.now().isoformat(timespec="seconds"),
                       "parsers": full}, fh, indent=1)
        print("\nfull results written to %s" % args.json)


if __name__ == "__main__":
    main()
