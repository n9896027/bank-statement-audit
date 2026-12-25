"""Exact-cent reconciliation checks on a parsed Ledger."""

from .money import format_minor
from .parsers import issue


def _signed_breaks(led, flip):
    """Return list of (row, diff) running-balance breaks for one sign reading."""
    breaks = []
    prev = led.opening
    for row in led.rows:
        credit, debit = row["credit"], row["debit"]
        if flip:
            credit, debit = debit, credit
        if row["balance"] is None:
            if prev is not None:
                prev += credit - debit
            continue
        if prev is not None:
            expected = prev + credit - debit
            if expected != row["balance"]:
                breaks.append((row, row["balance"] - expected))
            prev = row["balance"]
        else:
            prev = row["balance"]
    return breaks


def audit(led, strict=False):
    issues = list(led.issues)
    rows = led.rows
    has_balance = any(r["balance"] is not None for r in rows)
    opening, closing = led.opening, led.closing

    if not rows and opening is None and closing is None and not [i for i in issues if i["code"] in ("UNREADABLE_FILE", "EMPTY_LEDGER", "UNRECOGNISED_COLUMNS")]:
        issues.append(issue("EMPTY_LEDGER", "No transactions found"))

    if has_balance:
        balances = [r["balance"] for r in rows if r["balance"] is not None]
        if opening is None:
            first = next(r for r in rows if r["balance"] is not None)
            opening = first["balance"] - (first["credit"] - first["debit"])
            issues.append({"code": "OPENING_DERIVED", "severity": "info",
                           "message": "No opening balance given; derived from the first running balance"})
        if closing is None:
            closing = balances[-1]
            issues.append({"code": "CLOSING_DERIVED", "severity": "info",
                           "message": "No closing balance given; last running balance used"})

    breaks = _signed_breaks(led, flip=False)
    if breaks:
        flipped = _signed_breaks(led, flip=True)
        if not flipped:
            for row in rows:
                row["credit"], row["debit"] = row["debit"], row["credit"]
            if opening is not None:
                opening = led.opening
                first = next((r for r in rows if r["balance"] is not None), None)
                if led.opening is None and first is not None:
                    opening = first["balance"] - (first["credit"] - first["debit"])
            issues.append(issue("SIGN_FLIP_SUSPECTED",
                                "Running balance only reconciles when every credit and debit is swapped",
                                severity="error", affected_lines=[r["line"] for r, _ in breaks]))
            breaks = []
        elif len(flipped) < len(breaks):
            issues.append(issue("SIGN_FLIP_POSSIBLE",
                                "%d balance breaks as read, %d with credits and debits swapped" % (len(breaks), len(flipped)),
                                severity="warning"))
    for row, diff in breaks:
        code = "RUNNING_BALANCE_OFF_BY_ONE_CENT" if abs(diff) == 1 and led.scale >= 2 else "RUNNING_BALANCE_BREAK"
        issues.append(issue(code, "Running balance on line %s is off by %s" % (row["line"], _amt(diff, led)),
                            row["line"], diff=diff))

    expected_closing = None
    if opening is not None:
        expected_closing = opening + led.total_credits - led.total_debits
    if expected_closing is not None and closing is not None:
        diff = expected_closing - closing
        if diff != 0:
            code = "BALANCE_OFF_BY_ONE_CENT" if abs(diff) == 1 and led.scale >= 2 else "BALANCE_MISMATCH"
            issues.append(issue(code, "Opening %s + credits %s - debits %s = %s, but closing balance is %s (diff %s)"
                                % (_amt(opening, led), _amt(led.total_credits, led), _amt(led.total_debits, led),
                                   _amt(expected_closing, led), _amt(closing, led), _amt(diff, led)), diff=diff))
        else:
            issues.append({"code": "EQUATION_OK", "severity": "info", "message": "Opening + credits - debits == closing"})

    seen = {}
    for row in rows:
        if not row["fitid"]:
            continue
        seen.setdefault(row["fitid"], []).append(row["line"])
    for fitid, lines in seen.items():
        if len(lines) > 1:
            label = "TRNSID" if led.id_field == "trnsid" else "FITID"
            issues.append(issue("DUPLICATE_%s" % label, "%s %r appears on %d rows; re-importing duplicates the transaction"
                                % (label, fitid, len(lines)), lines[1], severity="error", fitid=fitid, lines=lines))
    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]
    ok = not errors and not (strict and warnings)
    checked = opening is not None and closing is not None
    return {
        "source": led.source,
        "format": led.format,
        "account": led.account,
        "currency": led.currency,
        "scale": led.scale,
        "opening": opening,
        "closing": closing,
        "expected_closing": expected_closing,
        "total_credits": led.total_credits,
        "total_debits": led.total_debits,
        "transaction_count": len(rows),
        "balance_checked": checked,
        "date_family": led.date_family,
        "decimal_mode": led.decimal_mode,
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "issues": issues,
    }


def _amt(value, led):
    return format_minor(value, led.scale)
