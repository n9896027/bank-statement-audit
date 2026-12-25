"""Markdown and JSON renderers for audit results."""

import json

from .money import format_minor


def to_json(results, pretty=True):
    payload = {"ok": all(r["ok"] for r in results), "results": results}
    return json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=False) if pretty else json.dumps(payload, ensure_ascii=False)


def _money(value, scale):
    return "n/a" if value is None else format_minor(value, scale)


def _with_currency(value, result):
    text = _money(value, result["scale"])
    if text == "n/a" or not result["currency"]:
        return text
    return "%s %s" % (text, result["currency"]) if result["currency"] else text


def to_markdown(results):
    overall = all(r["ok"] for r in results)
    lines = ["# Bank statement audit", "", "Overall: **%s**" % ("PASS" if overall else "FAIL"), ""]
    for r in results:
        title = r["account"] or r["source"]
        lines.append("## %s (%s)" % (title, r["format"].upper()))
        lines.append("")
        lines.append("Result: **%s**" % ("PASS" if r["ok"] else "FAIL"))
        lines.append("")
        lines.append("| Item | Value |")
        lines.append("| --- | --- |")
        lines.append("| Transactions | %d |" % r["transaction_count"])
        lines.append("| Balance equation checked | %s |" % ("yes" if r["balance_checked"] else "no (no opening balance or running balance)"))
        lines.append("| Opening balance | %s |" % _with_currency(r["opening"], r))
        lines.append("| Total credits | %s |" % _with_currency(r["total_credits"], r))
        lines.append("| Total debits | %s |" % _with_currency(r["total_debits"], r))
        lines.append("| Expected closing | %s |" % _with_currency(r["expected_closing"], r))
        lines.append("| Closing balance | %s |" % _with_currency(r["closing"], r))
        lines.append("| Date convention | %s |" % (r["date_family"] or "n/a"))
        lines.append("| Decimal separator | %s |" % r["decimal_mode"])
        lines.append("")
        if not r["errors"] and not r["warnings"]:
            lines.append("No errors or warnings.")
        else:
            lines.append("| Severity | Line | Code | Detail |")
            lines.append("| --- | --- | --- | --- |")
            for i in r["errors"] + r["warnings"]:
                detail = i["message"].replace("|", "\\|")
                lines.append("| %s | %s | `%s` | %s |" % (i["severity"], i.get("line", "-"), i["code"], detail))
        lines.append("")
    return "\n".join(lines)
