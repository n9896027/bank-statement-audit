"""Readers for OFX/QBO (SGML and XML), IIF and CSV exports.

Every reader returns a list of Ledger objects with amounts as integer minor
units. Problems found while reading are appended to ``ledger.issues``.
"""

import csv
import io
import re
import xml.etree.ElementTree as ET
from collections import OrderedDict

from .dates import DateFormat, parse_date
from .money import NumberStyle, parse_amount, scale_for


def issue(code, message, line=None, severity="error", **extra):
    out = {"code": code, "severity": severity, "message": message}
    if line is not None:
        out["line"] = line
    out.update(extra)
    return out


class Ledger:
    def __init__(self, fmt, source):
        self.format = fmt
        self.source = source
        self.account = None
        self.currency = None
        self.scale = 2
        self.decimal_mode = NumberStyle.DOT
        self.date_family = None
        self.opening = None
        self.closing = None
        self.rows = []
        self.issues = []
        self.id_field = "fitid"

    @property
    def total_credits(self):
        return sum(r["credit"] for r in self.rows)

    @property
    def total_debits(self):
        return sum(r["debit"] for r in self.rows)


def sniff_format(text):
    head = text[:4000].lstrip()
    low = head.lower()
    if low.startswith(":ofx") or re.search(r"<ofx>[\s>]", low) or "<stmttrn>" in low or "<banktranlist>" in low:
        return "ofx"
    if "\t!trns" in low or low.startswith("!trns") or "!trns\t" in low:
        return "iif"
    return "csv"


def detect_encoding(raw):
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", "replace")


# ---------------------------------------------------------------- OFX / QBO

_TAG_SGML = r"<%s>([^<\r\n]*)"
SGML_FID_RE = re.compile(r"<FITID>([^<\r\n]*)", re.I)


def _localname(tag):
    return tag.rsplit("}", 1)[-1].upper() if isinstance(tag, str) else ""


def _ofx_field(block, name):
    m = re.search(_TAG_SGML % name, block, re.I)
    return m.group(1).strip() if m else None


def _ofx_balances(block, led):
    opening = closing = None
    explicit_closing = False
    bal_re = r"(?is)<(BAL|LEDGERBAL|AVAILBAL)>(.*?)(?=</(?:BAL|LEDGERBAL|AVAILBAL)>|<(?:BAL|LEDGERBAL|AVAILBAL|BANKTRANLIST|STMTRS)\b|$)"
    for m in re.finditer(bal_re, block):
        bal = m.group(2)
        btype = (_ofx_field(bal, "BALTYPE") or "").upper()
        amt = _ofx_field(bal, "BALAMT")
        if amt is None:
            continue
        try:
            value = parse_amount(amt, led.scale, NumberStyle.DOT)[0]
        except ValueError as exc:
            led.issues.append(issue("UNPARSEABLE_AMOUNT", "Balance %r: %s" % (amt, exc), None))
            continue
        if btype.startswith("OPEN"):
            opening = value
        elif btype.startswith("CLOS"):
            closing, explicit_closing = value, True
        elif not explicit_closing and m.group(1).upper() == "LEDGERBAL":
            closing = value
    return opening, closing


def _load_ofx_sgml(text, path, override_scale, override_currency):
    ledgers = []
    for stmt in re.split(r"(?i)<STMTRS>", text)[1:]:
        stmt = re.split(r"(?i)</STMTRS>|<STMTRS>", stmt)[0]
        led = Ledger("ofx", path)
        cur = _ofx_field(text, "CURDEF") or _ofx_field(stmt, "CURDEF") or override_currency
        led.currency = cur
        led.scale = scale_for(cur, override_scale)
        acct = re.search(r"(?is)<BANKACCTFROM>(.*?)(?=<BANKTRANLIST>|<LEDGERBAL>|<BAL>|$)", stmt)
        if acct:
            led.account = _ofx_field(acct.group(1), "ACCTID")
        line_base = text[:text.find(stmt)].count("\n") + 1
        led.opening, led.closing = _ofx_balances(stmt, led)
        for m in re.finditer(r"(?is)<STMTTRN>(.*?)(?=<STMTTRN>|</BANKTRANLIST>|$)", stmt):
            block = m.group(1)
            line = line_base + stmt[:m.start(1)].count("\n") + 1
            row = {"line": line, "date": None, "fitid": None, "credit": 0, "debit": 0,
                   "balance": None, "raw": " ".join(block.split())[:120]}
            raw_fit = _ofx_field(block, "FITID")
            row["fitid"] = raw_fit
            if not raw_fit:
                led.issues.append(issue("MISSING_FITID", "Transaction without <FITID>", line))
            posted = _ofx_field(block, "DTPOSTED")
            if posted:
                row["date"] = posted[:8]
            amt = _ofx_field(block, "TRNAMT")
            if amt is None:
                led.issues.append(issue("UNPARSEABLE_AMOUNT", "Transaction without <TRNAMT>", line))
            else:
                try:
                    value = parse_amount(amt, led.scale, NumberStyle.DOT)[0]
                except ValueError as exc:
                    led.issues.append(issue("UNPARSEABLE_AMOUNT", "Amount %r: %s" % (amt, exc), line))
                else:
                    if value < 0:
                        row["debit"] = -value
                    else:
                        row["credit"] = value
            led.rows.append(row)
        ledgers.append(led)
    return ledgers


def _load_ofx_xml(text, path, override_scale, override_currency):
    body = text[text.find("<OFX") if text.find("<OFX") >= 0 else 0:]
    body = re.sub(r"&(?!(amp|lt|gt|quot|apos);)", "&amp;", body)
    try:
        root = ET.fromstring(body.encode("utf-8"))
    except ET.ParseError as exc:
        led = Ledger("ofx", path)
        led.issues.append(issue("UNREADABLE_FILE", "OFX XML could not be parsed: %s" % exc))
        return [led]
    ledgers = []
    parents = {child: par for par in root.iter() for child in par}
    for stmt in [el for el in root.iter() if _localname(el.tag) == "STMTRS"]:
        led = Ledger("ofx", path)
        cur = override_currency
        for el in stmt.iter():
            if _localname(el.tag) == "CURDEF":
                cur = el.text.strip() if el.text else cur
        led.currency = cur
        led.scale = scale_for(cur, override_scale)
        for el in stmt.iter():
            if _localname(el.tag) == "ACCTID" and led.account is None:
                led.account = (el.text or "").strip()
        for bal in [el for el in stmt.iter() if _localname(el.tag) == "BAL"]:
            fields = {_localname(c.tag): (c.text or "").strip() for c in bal}
            btype = fields.get("BALTYPE", "").upper()
            try:
                value = parse_amount(fields.get("BALAMT", ""), led.scale, NumberStyle.DOT)[0]
            except ValueError as exc:
                led.issues.append(issue("UNPARSEABLE_AMOUNT", "BALAMT: %s" % exc))
                continue
            if btype.startswith("OPEN"):
                led.opening = value
            else:
                led.closing = value
        for el in [e for e in stmt.iter() if _localname(e.tag) == "STMTTRN"]:
            fields = {_localname(c.tag): (c.text or "").strip() for c in el}
            row = {"line": None, "date": fields.get("DTPOSTED", "")[:8] or None,
                   "fitid": fields.get("FITID") or None, "credit": 0, "debit": 0,
                   "balance": None,
                   "raw": (fields.get("NAME") or fields.get("MEMO") or "")[:120]}
            if not row["fitid"]:
                led.issues.append(issue("MISSING_FITID", "Transaction without <FITID>"))
            amt = fields.get("TRNAMT")
            try:
                value = parse_amount(amt, led.scale, NumberStyle.DOT)[0]
            except ValueError as exc:
                led.issues.append(issue("UNPARSEABLE_AMOUNT", "TRNAMT %r: %s" % (amt, exc)))
            else:
                if value < 0:
                    row["debit"] = -value
                else:
                    row["credit"] = value
            led.rows.append(row)
        ledgers.append(led)
    if not ledgers:
        led = Ledger("ofx", path)
        led.issues.append(issue("EMPTY_LEDGER", "No STMTRS statement found in OFX/QBO file"))
        ledgers.append(led)
    return ledgers


def load_ofx(text, path, override_scale=None, override_currency=None):
    if re.search(r"<\?xml", text[:5000], re.I) or "</stmttrn>" in text[:20000].lower():
        ledgers = _load_ofx_xml(text, path, override_scale, override_currency)
        # Hybrid QBO exports close </STMTTRN> but leave sibling tags unclosed, so they are not
        # well-formed XML and the XML parser fails on them; the SGML loader reads them. Fall
        # back to it when the XML pass could not parse and the SGML pass finds transactions.
        if any(i["code"] == "UNREADABLE_FILE" for led in ledgers for i in led.issues):
            sgml = _load_ofx_sgml(text, path, override_scale, override_currency)
            if any(led.rows for led in sgml):
                return sgml
        return ledgers
    ledgers = _load_ofx_sgml(text, path, override_scale, override_currency)
    if not ledgers:
        led = Ledger("ofx", path)
        led.issues.append(issue("EMPTY_LEDGER", "No STMTRS statement found in OFX/QBO file"))
        ledgers.append(led)
    return ledgers


# ---------------------------------------------------------------- IIF

def _split_iif(line):
    if "\t" in line:
        return line.rstrip("\r\n").split("\t")
    return next(csv.reader([line.rstrip("\r\n")]))


def load_iif(text, path, override_scale=None, override_currency=None):
    led = Ledger("iif", path)
    led.currency = override_currency
    led.scale = scale_for(override_currency, override_scale)
    led.id_field = "trnsid"
    headers = {}
    raw_rows = []
    for no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        cells = _split_iif(line)
        key = cells[0].strip().upper()
        if key.startswith("!"):
            headers[key[1:]] = [c.strip().upper() for c in cells[1:]]
            continue
        kind = key
        if kind not in headers:
            continue
        cols = headers[kind]
        rec = dict(zip(cols, cells[1:]))
        raw_rows.append((no, kind, rec))
    if not raw_rows:
        led.issues.append(issue("EMPTY_LEDGER", "No TRNS rows found in IIF file"))
        return [led]
    numstyle = NumberStyle()
    datefmt = DateFormat()
    for no, kind, rec in raw_rows:
        numstyle.observe(rec.get("AMOUNT", ""))
        datefmt.observe(no, rec.get("DATE", ""))
    led.decimal_mode = numstyle.decide()
    led.date_family = datefmt.decide()
    _flag_mixed(led, numstyle, datefmt)
    for no, kind, rec in raw_rows:
        if kind != "TRNS":
            continue  # SPL rows are splits of the TRNS row above, not movements
        amt = rec.get("AMOUNT", "")
        try:
            value = parse_amount(amt, led.scale, led.decimal_mode)[0]
        except ValueError as exc:
            led.issues.append(issue("UNPARSEABLE_AMOUNT", "Amount %r: %s" % (amt, exc), no))
            continue
        row = {"line": no, "date": None, "fitid": rec.get("TRNSID") or None, "credit": 0,
               "debit": 0, "balance": None, "raw": (rec.get("NAME") or rec.get("MEMO") or "")[:120]}
        row["date"], _ = parse_date(rec.get("DATE", ""), led.date_family)
        if not row["fitid"]:
            led.issues.append(issue("MISSING_FITID", "TRNS row without TRNSID", no))
        account = " ".join((rec.get(k) or "") for k in ("ACCNT", "NAME", "MEMO")).lower()
        if "opening" in account and value != 0:
            led.opening = (led.opening or 0) + value
            continue
        if value < 0:
            row["debit"] = -value
        else:
            row["credit"] = value
        led.rows.append(row)
    return [led]


# ---------------------------------------------------------------- CSV

HEADER_ALIASES = {
    "date": {"date", "datum", "transaction date", "posted date", "posting date", "trans date", "value date", "txn date"},
    "credit": {"credit", "eingang", "einnahme", "haben", "credit(in)", "credit (in)", "credits", "deposit", "deposits", "money in", "in", "credit amount",
               "paid in", "amount in", "deposit amount", "currency in"},
    "debit": {"debit", "ausgang", "ausgabe", "soll", "debit(out)", "debit (out)", "debits", "withdrawal", "withdrawals", "money out", "out", "debit amount",
              "paid out", "amount out", "withdrawal amount", "currency out"},
    "amount": {"amount", "betrag", "transaction amount", "value", "amt", "net amount"},
    "balance": {"balance", "running balance", "account balance", "balance in account", "saldo",
                "available balance", "ledger balance", "current balance", "closing balance"},
    "fitid": {"fitid", "transaction id", "txn id", "txid", "id", "reference id", "transaction number", "check number"},
    "currency": {"currency", "currency code", "ccy"},
}


OPENING_LABEL_RE = re.compile(r"\bopen(ing| balance| bal)|brought forward|balance forward|beginning balance")


def _map_headers(header):
    mapping = {}
    for idx, name in enumerate(header):
        key = re.sub(r"[^a-z ]", " ", (name or "").lower()).strip()
        key = re.sub(r"\s+", " ", key)
        for field, aliases in HEADER_ALIASES.items():
            if key in aliases and field not in mapping:
                mapping[field] = idx
    return mapping


def _flag_mixed(led, numstyle, datefmt):
    if datefmt.family == "mixed":
        led.issues.append(issue("MIXED_DATE_FORMAT", "File mixes MM/DD/YYYY and DD/MM/YYYY rows",
                                severity="error", family="mixed"))
    elif datefmt.rows and datefmt.family is None:
        led.issues.append(issue("AMBIGUOUS_DATE_FORMAT",
                                "Slash dates could be MM/DD/YYYY or DD/MM/YYYY; no row proves which",
                                severity="warning"))


def load_csv(text, path, override_scale=None, override_currency=None):
    sample = text[:65536]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    records = []
    for no, row in enumerate(reader, 1):
        if not any(c.strip() for c in row):
            if no == len(text.splitlines()) and records:
                records.append((no, row, True))
            continue
        records.append((no, row, False))
    if not records:
        led = Ledger("csv", path)
        led.issues.append(issue("EMPTY_LEDGER", "File has no rows"))
        return [led]
    header = records[0][1]
    mapping = _map_headers(header)
    if "date" not in mapping or not ({"amount", "credit", "debit"} & set(mapping)):
        led = Ledger("csv", path)
        led.issues.append(issue("UNRECOGNISED_COLUMNS",
                                "Need a date column plus an amount, credit or debit column; header was %r"
                                % [h.strip() for h in header][:12]))
        return [led]
    body = records[1:]
    led = Ledger("csv", path)
    led.currency = override_currency
    led.scale = scale_for(override_currency, override_scale)
    if "currency" in mapping:
        codes = sorted({(r[mapping["currency"]] or "").strip().upper() for _, r, _ in body if len(r) > mapping["currency"]})
        codes = [c for c in codes if c]
        if len(codes) == 1:
            led.currency = codes[0]
            led.scale = scale_for(codes[0], override_scale)
        elif len(codes) > 1:
            return _split_csv_by_currency(text, path, dialect, mapping, override_scale)
    numstyle = NumberStyle()
    datefmt = DateFormat()
    amount_fields = [f for f in ("amount", "credit", "debit", "balance") if f in mapping]
    for no, row, _ in body:
        for f in amount_fields:
            if len(row) > mapping[f]:
                numstyle.observe(row[mapping[f]])
        if len(row) > mapping["date"]:
            datefmt.observe(no, row[mapping["date"]])
    led.decimal_mode = numstyle.decide()
    led.date_family = datefmt.decide()
    _flag_mixed(led, numstyle, datefmt)

    last_no = body[-1][0]
    for no, row, blank in body:
        if blank:
            led.issues.append(issue("TRUNCATED_TRAILING_ROW",
                                    "Blank line(s) before end of file; a trailing row may be cut off", no,
                                    severity="warning"))
            continue
        width = len(header)
        if len(row) < width:
            missing = [header[i].strip() for i in range(len(row), width)]
            led.issues.append(issue("TRUNCATED_TRAILING_ROW" if no == last_no else "SHORT_ROW",
                                    "Row has %d of %d columns (missing %s)"
                                    % (len(row), width, ", ".join(missing[:4])), no,
                                    severity="error" if no == last_no else "warning"))
        cell = lambda f: row[mapping[f]].strip() if f in mapping and len(row) > mapping[f] else ""
        rowrec = {"line": no, "date": None, "fitid": cell("fitid") or None, "credit": 0,
                  "debit": 0, "balance": None, "raw": ",".join(row)[:120]}
        if "fitid" in mapping and not rowrec["fitid"]:
            led.issues.append(issue("MISSING_FITID", "Row without %s" % header[mapping["fitid"]].strip(), no,
                                    severity="warning"))
        date_text = cell("date")
        if not date_text:
            led.issues.append(issue("EMPTY_DATE", "Row has no date", no, severity="error"))
        else:
            iso, matched = parse_date(date_text, led.date_family)
            rowrec["date"] = iso
            if iso is None:
                led.issues.append(issue("UNPARSEABLE_DATE", "Date %r is not a recognised format" % date_text, no,
                                        severity="error"))
            elif matched in ("mdy", "dmy") and led.date_family in ("mdy", "dmy") and matched != led.date_family:
                led.issues.append(issue("MIXED_DATE_FORMAT",
                                        "Date %r is %s while the file is %s" % (date_text, matched.upper(), led.date_family.upper()),
                                        no, severity="error"))
        for field in ("credit", "debit", "amount"):
            text_value = cell(field)
            if not text_value:
                continue
            try:
                value, used = parse_amount(text_value, led.scale, led.decimal_mode)
            except ValueError as exc:
                led.issues.append(issue("UNPARSEABLE_AMOUNT", "%s %r: %s" % (field, text_value, exc), no))
                continue
            if used != led.decimal_mode:
                led.issues.append(issue("MIXED_DECIMAL_SEPARATOR",
                                        "Amount %r uses a decimal %s while the file uses a decimal %s"
                                        % (text_value, used, led.decimal_mode), no, severity="error"))
            if field == "credit":
                rowrec["credit"] += value
            elif field == "debit":
                if value < 0:
                    led.issues.append(issue("NEGATIVE_IN_SIGNED_COLUMN",
                                            "Debit %r is negative; a negative debit is a credit when imported"
                                            % text_value, no, severity="warning"))
                rowrec["debit"] += value
            else:
                if value < 0:
                    rowrec["debit"] += -value
                else:
                    rowrec["credit"] += value
        bal = cell("balance")
        if bal:
            try:
                rowrec["balance"] = parse_amount(bal, led.scale, led.decimal_mode)[0]
            except ValueError as exc:
                led.issues.append(issue("UNPARSEABLE_AMOUNT", "Balance %r: %s" % (bal, exc), no))
        desc = " ".join(c for i, c in enumerate(row) if i not in set(mapping.values())).lower()
        if (not rowrec["credit"] and not rowrec["debit"] and rowrec["balance"] is not None
                and OPENING_LABEL_RE.search(desc)):
            led.opening = rowrec["balance"]
            continue
        if rowrec["credit"] and rowrec["debit"]:
            led.issues.append(issue("BOTH_COLUMNS_FILLED",
                                    "Row has both a credit and a debit", no, severity="warning"))
        if not rowrec["credit"] and not rowrec["debit"] and not any(cell(f) for f in ("credit", "debit", "amount")):
            led.issues.append(issue("EMPTY_AMOUNT", "Row has no amount", no, severity="error"))
        led.rows.append(rowrec)
    return [led]


def _split_csv_by_currency(text, path, dialect, mapping, override_scale):
    groups = OrderedDict()
    reader = csv.reader(io.StringIO(text, newline=""), dialect)
    header = next(reader)
    for row in reader:
        if not any(c.strip() for c in row):
            continue
        code = (row[mapping["currency"]] or "").strip().upper() if len(row) > mapping["currency"] else ""
        groups.setdefault(code, []).append(row)
    ledgers = []
    for code, rows in groups.items():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(header)
        writer.writerows(rows)
        ledgers.extend(load_csv(buf.getvalue(), path, override_scale, override_currency=None)
                       if code == "" else
                       [led for led in load_csv(buf.getvalue(), path, override_scale, code)])
    return ledgers


def parse_file(path, override_scale=None, override_currency=None):
    with open(path, "rb") as handle:
        raw = handle.read()
    text = detect_encoding(raw)
    fmt = sniff_format(text)
    if fmt == "ofx":
        return load_ofx(text, path, override_scale, override_currency)
    if fmt == "iif":
        return load_iif(text, path, override_scale, override_currency)
    return load_csv(text, path, override_scale, override_currency)
