#!/usr/bin/env python3
"""Generate the 30 synthetic statement PDFs and their exact truth JSON.

100% programmatic, deterministic (seeded LCG, no clock, no randomness module).
Every name, account number and amount is invented. Run: ``python3 generate.py``.
"""

import argparse
import json
import os
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

from minipdf import Pdf  # noqa: E402
from bsaudit.money import format_minor  # noqa: E402

PDF_DIR = os.path.join(HERE, "pdfs")
TRUTH_DIR = os.path.join(HERE, "truth")

BANK = "Northbridge Synthetic Bank"
DISCLAIMER = "SYNTHETIC TEST DATA - no real person, account or transaction"


class Rng:
    def __init__(self, seed):
        self.state = seed * 2654435761 % 2147483647 or 1

    def next(self):
        self.state = (self.state * 48271) % 2147483647
        return self.state


DESCS = ["Card payment MARKET-%04d", "Transfer SYN-%04d", "Direct debit UTIL-%04d",
         "Salary SYNTH PAYROLL", "Interest payment", "Refund SHOP-%04d", "ATM withdrawal SYN-%04d",
         "Standing order RENT SYN-%04d", "Card refund MARKET-%04d"]


def make_ledger(seed, currency, scale, n, start=date(2026, 1, 2), opening=100000, with_ids=False,
                tiny=False, zero_row=False, unsorted=False):
    rng = Rng(seed)
    txns = []
    d = start
    bal = opening
    for i in range(n):
        d += timedelta(days=1 + rng.next() % 3)
        cents = 7 + rng.next() % 110 if tiny else 150 + rng.next() % 450000
        desc = DESCS[rng.next() % len(DESCS)]
        outflow = desc.startswith(("ATM", "Direct debit", "Standing order", "Card payment", "Transfer"))
        amount = cents if not outflow else -cents
        if "%" in desc:
            desc = desc % (1000 + rng.next() % 9000)
        bal += amount
        txns.append({"date": d.isoformat(), "description": desc, "id": "TX-%06d" % (260001 + i) if with_ids else None,
                     "amount": amount, "balance": bal})
    if zero_row:
        txns[3]["amount"] = 0
        running = opening
        for t in txns:
            running += t["amount"]
            t["balance"] = running
    if unsorted:
        rng2 = Rng(seed + 7)
        txns.sort(key=lambda t: (rng2.next(), t["date"]))
    return {"currency": currency, "scale": scale, "opening": opening, "txns": txns}


def group(whole, style):
    s = str(whole)
    if len(s) <= 3 or style == "plain":
        return s
    groups = []
    while len(s) > 3:
        groups.insert(0, s[-3:])
        s = s[:-3]
    groups.insert(0, s)
    return {"us": ",", "de": ".", "fr": " ", "ch": "'"}[style].join(groups)


def fmt_amount(minor, scale, style="us", neg="minus", plus=False, symbol=""):
    sign = ""
    if minor < 0:
        sign = "-" if neg == "minus" else ""
    elif plus:
        sign = "+"
    whole, frac = divmod(abs(minor), 10 ** scale)
    body = group(whole, style) + (("." if style in ("us", "ch", "plain") else ",") + "%0*d" % (scale, frac) if scale else "")
    text = sign + symbol + body
    if minor < 0 and neg == "paren":
        text = "(" + symbol + body + ")"
    return text


DATE_FMTS = {"us": "%m/%d/%Y", "eu": "%d.%m.%Y", "uk": "%d/%m/%Y", "iso": "%Y-%m-%d", "long": "%b %d, %Y"}


def fmt_date(iso, style):
    y, m, d = iso.split("-")
    return DATE_FMTS[style].replace("%Y", y).replace("%m", m).replace("%d", d) if style != "long" else \
        date(int(y), int(m), int(d)).strftime("%b %d, %Y")


class Spec:
    def __init__(self, sid, name, tags, **kw):
        self.id = sid
        self.name = name
        self.tags = tags
        self.rows = kw.get("rows", 14)
        self.currency = kw.get("currency", "USD")
        self.scale = kw.get("scale", 2)
        self.num = kw.get("num", "us")
        self.neg = kw.get("neg", "minus")
        self.date = kw.get("date", "us")
        self.mode = kw.get("mode", "signed")
        self.ids = kw.get("ids", False)
        self.balance = kw.get("balance", True)
        self.rows_per_page = kw.get("rows_per_page", 18)
        self.repeat_header = kw.get("repeat_header", True)
        self.two_col_page = kw.get("two_col_page", False)
        self.tilt = kw.get("tilt", 0.0)
        self.split_row = kw.get("split_row", None)
        self.brought_forward = kw.get("brought_forward", False)
        self.totals = kw.get("totals", False)
        self.symbol = kw.get("symbol", "")
        self.plus = kw.get("plus", False)
        self.closing_off = kw.get("closing_off", 0)
        self.break_at = kw.get("break_at", None)
        self.unsorted = kw.get("unsorted", False)
        self.tiny = kw.get("tiny", False)
        self.zero_row = kw.get("zero_row", False)
        self.sections = kw.get("sections", None)  # [(currency, scale, rows)]


SPECS = [
    Spec(1, "plain-us-single-page", ["single-page", "signed-amount"]),
    Spec(2, "two-column-credit-debit", ["single-page", "credit-debit-columns"], mode="twocol"),
    Spec(3, "parenthesised-negatives", ["single-page", "bracket-negatives"], neg="paren"),
    Spec(4, "german-decimal-comma", ["single-page", "european-decimal-comma"], currency="EUR", num="de", date="eu"),
    Spec(5, "french-thousands-space", ["single-page", "european-decimal-comma", "space-thousands"], currency="EUR", num="fr", date="uk"),
    Spec(6, "swiss-apostrophe-grouping", ["single-page", "apostrophe-thousands"], currency="CHF", num="ch", date="eu"),
    Spec(7, "multi-page-repeated-header", ["multi-page", "page-break"], rows=44, rows_per_page=16),
    Spec(8, "multi-page-no-running-balance", ["multi-page", "page-break", "no-running-balance"], rows=40, rows_per_page=16, balance=False),
    Spec(9, "two-column-page-layout", ["single-page", "two-column-page"], rows=26, two_col_page=True),
    Spec(10, "closing-balance-off-by-one-cent", ["single-page", "balance-trap", "off-by-one-cent"], closing_off=1),
    Spec(11, "running-balance-break", ["multi-page", "page-break", "balance-trap"], rows=30, rows_per_page=13, break_at=14),
    Spec(12, "unsorted-chronology", ["single-page", "balance-trap", "unsorted"], rows=22, unsorted=True),
    Spec(13, "row-split-across-page-break", ["multi-page", "page-break", "row-split"], rows=20, rows_per_page=9, split_row=9),
    Spec(14, "explicit-plus-sign-credits", ["single-page", "plus-sign"], plus=True),
    Spec(15, "uk-format-gbp", ["single-page"], currency="GBP", date="uk", symbol="\xa3"),
    Spec(16, "iso-dates-eur", ["single-page", "european-decimal-comma"], currency="EUR", num="de", date="iso"),
    Spec(17, "jpy-zero-decimal", ["single-page", "zero-decimal"], currency="JPY", scale=0, num="plain"),
    Spec(18, "kwd-three-decimal", ["single-page", "three-decimal"], currency="KWD", scale=3, num="de"),
    Spec(19, "transaction-id-column", ["single-page", "transaction-ids"], ids=True),
    Spec(20, "transaction-id-two-column", ["multi-page", "page-break", "transaction-ids", "credit-debit-columns"],
         ids=True, mode="twocol", rows=24, rows_per_page=14),
    Spec(21, "totals-and-count-page", ["single-page", "totals-block"], totals=True),
    Spec(22, "no-grouping-plain-amounts", ["single-page"], num="plain"),
    Spec(23, "currency-symbol-prefix", ["single-page", "currency-symbol"], currency="EUR", num="de", date="eu", symbol="\u20ac"),
    Spec(24, "dense-60-rows", ["multi-page", "page-break"], rows=60, rows_per_page=28),
    Spec(25, "small-cent-amounts", ["single-page", "balance-trap", "sub-unit-amounts"], tiny=True, rows=30),
    Spec(26, "tilted-1.5-degree", ["single-page", "tilted"], tilt=1.5),
    Spec(27, "zero-amount-row", ["single-page", "zero-amount-row"], zero_row=True),
    Spec(28, "multi-currency-two-sections", ["multi-currency", "multi-page", "page-break"],
         sections=[("USD", 2, 12), ("EUR", 2, 12)]),
    Spec(29, "multi-currency-three-sections", ["multi-currency", "multi-page", "page-break"],
         sections=[("GBP", 2, 10), ("JPY", 0, 10), ("CHF", 2, 10)]),
    Spec(30, "refund-as-negative-credit", ["multi-page", "page-break", "negative-in-credit-column", "balance-trap"],
         mode="twocol", rows=24, rows_per_page=14),
]


class Writer:
    def __init__(self, total_pages, tilt=0.0):
        self.pdf = Pdf()
        self.total = total_pages
        self.tilt = tilt
        self.page = None
        self.y = 0
        self.n = 0
        self.pending = []

    def text(self, x, y, s, size=9.0, font="Courier"):
        self.pending.append((x, y, s, size, font))

    def right(self, xr, y, s, size=9.0):
        self.text(xr - len(s) * 0.6 * size, y, s, size)

    def flush(self):
        if self.page is None or not self.pending:
            return
        groups = {}
        for x, y, s, size, font in self.pending:
            groups.setdefault((round(y, 2), size, font), []).append((x, y, s))
        for (y, size, font), cells in groups.items():
            self.page.text_line(sorted(cells, key=lambda c: c[0]), size, font, self.tilt)
        self.pending = []

    def rule(self, y, x1=50, x2=560):
        self.flush()
        self.page.line(x1, y, x2, y)

    def new_page(self, heading_lines):
        if self.page is not None:
            self.flush()
            self.footer()
        self.page = self.pdf.add_page()
        self.n += 1
        self.y = 46
        for text, size, font in heading_lines:
            if text is None:
                self.y += size + 2
                continue
            self.text(50, self.y, text, size, font)
            self.y += size + 7

    def footer(self):
        self.flush()
        self.rule(740)
        self.text(50, 758, "%s - Page %d of %d" % (DISCLAIMER, self.n, self.total), 7)
        self.text(470, 758, BANK, 7)

    def ensure(self, lines=1):
        if self.y + 13 * lines > 728:
            return True
        return False

    def finish(self):
        self.flush()
        self.footer()
        return self.pdf.build(title="synthetic statement")


def heading(spec, ledger, first, carried=None):
    lines = [(BANK, 13, "Helvetica-Bold"), ("STATEMENT - %s" % spec.name, 9, "Helvetica"),
             ("Account: SYNTH-0001   Sort code: 00-00-00", 9, "Courier"),
             ("Currency: %s" % ledger["currency"], 9, "Courier"), (None, 6, "Courier")]
    if not first:
        lines = [(BANK + "  Account SYNTH-0001  (%s)" % ledger["currency"], 10, "Helvetica-Bold"), (None, 4, "Courier")]
    return lines


def money(spec, ledger, minor, force_plus=False, unsigned=False):
    style, neg = spec.num, spec.neg
    if ledger["scale"] == 0 and style == "us":
        style = "plain"
    return fmt_amount(abs(minor) if unsigned else minor, ledger["scale"], style, neg, plus=spec.plus or force_plus, symbol=spec.symbol)


def column_header(w, spec, off=0.0, half=False):
    y = w.y
    if half:
        w.text(36 + off, y, "Date"); w.text(90 + off, y, "Description")
        w.right(196 + off, y, "Amount"); w.right(298 + off, y, "Balance")
    else:
        x = 54
        w.text(x, y, "Date"); x += 64
        if spec.ids:
            w.text(x, y, "Ref"); x += 62
        w.text(x, y, "Description")
        if spec.mode == "twocol":
            w.right(400, y, "Credit"); w.right(460, y, "Debit")
        else:
            w.right(460, y, "Amount")
        if spec.balance:
            w.right(560, y, "Balance")
    w.y += 3
    w.rule(w.y, 36 + off, 298 + off if half else 560)
    w.y += 13


def row_cells(spec, ledger, t):
    amt = t["amount"]
    if spec.mode == "twocol":
        if t.get("force_col") == "credit":
            return money(spec, ledger, amt), "", None
        credit = money(spec, ledger, amt, unsigned=True) if amt >= 0 else ""
        debit = money(spec, ledger, amt, unsigned=True) if amt < 0 else ""
        return credit, debit, None
    return None, None, money(spec, ledger, amt)


def draw_row(w, spec, ledger, t, off=0.0, half=False, skip_amounts=False, label_prefix=""):
    y = w.y
    amt, bal = t["amount"], t["balance"]
    credit, debit, signed = row_cells(spec, ledger, t)
    if half:
        w.text(36 + off, y, fmt_date(t["date"], spec.date) if not label_prefix else "")
        desc = (label_prefix + t["description"])[:13]
        w.text(90 + off, y, desc)
        if not skip_amounts:
            w.right(196 + off, y, signed)
            if spec.balance:
                w.right(298 + off, y, money(spec, ledger, bal))
    else:
        w.text(54, y, fmt_date(t["date"], spec.date) if not label_prefix else "")
        x = 118
        if spec.ids:
            w.text(x, y, t["id"] or "")
            x += 62
        w.text(x, y, (label_prefix + t["description"])[:34])
        if not skip_amounts:
            if spec.mode == "twocol":
                if credit:
                    w.right(400, y, credit)
                if debit:
                    w.right(460, y, debit)
            else:
                w.right(460, y, signed)
            if spec.balance:
                w.right(560, y, money(spec, ledger, bal))
    w.y += 13


def opening_label(spec):
    return "Balance Brought Forward:" if spec.brought_forward else "Opening Balance:"


def closing_label(spec):
    return "Balance Carried Forward:" if spec.brought_forward else "Closing Balance:"


def balance_line(w, spec, ledger, label, minor):
    y = w.y
    w.text(54, y, label, 9.5, "Helvetica-Bold")
    w.right(560, y, money(spec, ledger, minor), 9.5)
    w.y += 15


def render_section(w, spec, ledger, first):
    printed_closing = ledger["txns"][-1]["balance"] + ledger.get("closing_off", 0)
    w.new_page(heading(spec, ledger, first))
    balance_line(w, spec, ledger, opening_label(spec), ledger["opening"])
    w.y += 4
    w.rule(w.y); w.y += 13
    column_header(w, spec)
    carried = ledger["opening"]
    half = spec.two_col_page
    half_rows = (len(ledger["txns"]) + 1) // 2
    top = w.y
    on_page = 0
    for i, t in enumerate(ledger["txns"]):
        if spec.split_row is not None and i == spec.split_row:
            draw_row(w, spec, ledger, t, skip_amounts=True)
            w.new_page(heading(spec, ledger, False))
            if spec.brought_forward:
                balance_line(w, spec, ledger, "Balance Brought Forward:", carried)
            column_header(w, spec)
            draw_row(w, spec, ledger, t, skip_amounts=True, label_prefix="  continued ")
            carried += t["amount"]
            on_page = 0
            continue
        if not half and (w.ensure() or on_page >= spec.rows_per_page):
            w.new_page(heading(spec, ledger, False))
            if spec.brought_forward:
                balance_line(w, spec, ledger, "Balance Brought Forward:", carried)
            column_header(w, spec)
            on_page = 0
        if half:
            column = 0 if i < half_rows else 1
            if i == half_rows:
                w.y = top
                column_header(w, spec, off=306, half=True)
            draw_row(w, spec, ledger, t, off=306 * column, half=True)
            w.y += 0 if column else 0
            continue
        draw_row(w, spec, ledger, t)
        carried += t["amount"]
        on_page += 1
    w.rule(w.y); w.y += 15
    balance_line(w, spec, ledger, closing_label(spec), printed_closing)
    if spec.totals:
        credits = sum(t["amount"] for t in ledger["txns"] if t["amount"] > 0)
        debits = -sum(t["amount"] for t in ledger["txns"] if t["amount"] < 0)
        w.y += 6
        balance_line(w, spec, ledger, "Total Credits:", credits)
        balance_line(w, spec, ledger, "Total Debits:", debits)
        y = w.y
        w.text(54, y, "Number of Transactions: %d" % len(ledger["txns"]))
        w.y += 15
    ledger["printed_closing"] = printed_closing


def build_ledgers(spec):
    sections = spec.sections or [(spec.currency, spec.scale, spec.rows)]
    ledgers = []
    for k, (cur, scale, n) in enumerate(sections):
        ld = make_ledger(1000 + spec.id * 17 + k * 101, cur, scale, n, opening=100000 if scale == 2 else 1000000,
                         with_ids=spec.ids, tiny=spec.tiny, zero_row=spec.zero_row, unsorted=spec.unsorted)
        if spec.closing_off:
            ld["closing_off"] = spec.closing_off
        if spec.break_at is not None:
            ld["txns"][spec.break_at]["balance"] += 1
        if spec.id == 30:
            idx = 5
            t = ld["txns"][idx]
            new = -abs(t["amount"])  # a refund printed as a negative credit
            delta = new - t["amount"]
            t["amount"] = new
            t["force_col"] = "credit"
            for later in ld["txns"][idx:]:
                later["balance"] += delta
        ledgers.append(ld)
    return ledgers


def render(spec, ledgers, total_pages):
    w = Writer(total_pages, spec.tilt)
    for k, ld in enumerate(ledgers):
        render_section(w, spec, ld, first=True)
    return w.finish()


def truth_for(spec, ledgers, pages):
    out_ledgers = []
    for ld in ledgers:
        computed = ld["opening"] + sum(t["amount"] for t in ld["txns"])
        running = ld["opening"]
        consistent = True
        for t in ld["txns"]:
            running += t["amount"]
            consistent = consistent and running == t["balance"]
        out_ledgers.append({
            "currency": ld["currency"], "scale": ld["scale"],
            "running_balance_consistent": consistent,
            "opening_balance_minor": ld["opening"],
            "computed_closing_minor": computed,
            "printed_closing_minor": ld["printed_closing"],
            "balanced": computed == ld["printed_closing"],
            "transactions": [{"date": t["date"], "description": t["description"], "id": t["id"],
                              "amount_minor": t["amount"], "printed_balance_minor": t["balance"]} for t in ld["txns"]],
        })
    return {
        "id": spec.id, "name": spec.name, "file": "pdfs/%02d_%s.pdf" % (spec.id, spec.name),
        "synthetic": True, "tags": spec.tags, "pages": pages,
        "layout": {"number_style": spec.num, "negative_style": spec.neg, "date_style": spec.date,
                   "amount_columns": "credit-debit" if spec.mode == "twocol" else "signed-amount",
                   "running_balance": spec.balance, "transaction_ids": spec.ids,
                   "two_column_page": spec.two_col_page, "tilt_degrees": spec.tilt,
                   "rows_per_page": spec.rows_per_page, "repeat_header": spec.repeat_header,
                   "brought_forward_labels": spec.brought_forward, "totals_block": spec.totals,
                   "currency_symbol": spec.symbol, "explicit_plus": spec.plus,
                   "row_split_across_pages": spec.split_row is not None},
        "ledgers": out_ledgers,
    }


def generate(force=False):
    os.makedirs(PDF_DIR, exist_ok=True)
    os.makedirs(TRUTH_DIR, exist_ok=True)
    manifest = []
    for spec in SPECS:
        ledgers = build_ledgers(spec)
        first_pass = render(spec, [dict(l, txns=[dict(t) for t in l["txns"]]) for l in ledgers], 1)
        pages = first_pass.count(b"/Type /Page ")
        ledgers = build_ledgers(spec)
        pdf_bytes = render(spec, ledgers, pages)
        truth = truth_for(spec, ledgers, pages)
        name = "%02d_%s" % (spec.id, spec.name)
        with open(os.path.join(PDF_DIR, name + ".pdf"), "wb") as fh:
            fh.write(pdf_bytes)
        with open(os.path.join(TRUTH_DIR, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(truth, fh, indent=1)
        manifest.append({"id": spec.id, "name": spec.name, "file": "pdfs/%s.pdf" % name,
                         "truth": "truth/%s.json" % name, "tags": spec.tags, "pages": pages,
                         "transactions": sum(len(l["transactions"]) for l in truth["ledgers"])})
    with open(os.path.join(HERE, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump({"count": len(manifest), "statement": "All files are synthetic. No real bank data.", "items": manifest}, fh, indent=1)
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.parse_args()
    items = generate()
    print("generated %d PDFs + truth JSON in %s" % (len(items), HERE))
