"""Command line entry point: ``python3 -m bsaudit FILE...``."""

import argparse
import sys

from . import __version__
from .audit import audit
from .parsers import Ledger, issue, parse_file
from .report import to_json, to_markdown

EXIT_OK, EXIT_AUDIT_FAILED, EXIT_USAGE = 0, 1, 2


def build_parser():
    p = argparse.ArgumentParser(
        prog="bsaudit",
        description="Offline exact-cent audit of exported bank statement files (QBO, OFX, IIF, CSV). "
                    "Makes no network requests.")
    p.add_argument("files", nargs="+", help="QBO / QFX / OFX / IIF / CSV files to audit")
    p.add_argument("--format", choices=("markdown", "json"), default="markdown", help="report format (default: markdown)")
    p.add_argument("--json", dest="format_json", action="store_const", const="json", help="shorthand for --format json")
    p.add_argument("-o", "--out", help="write the report to this path instead of stdout")
    p.add_argument("--currency", help="force the statement currency (sets the minor unit scale)")
    p.add_argument("--scale", type=int, help="override minor-unit scale, e.g. 0 for JPY, 3 for KWD")
    p.add_argument("--strict", action="store_true", help="treat warnings as failures")
    p.add_argument("--version", action="version", version="bsaudit %s" % __version__)
    return p


def run(argv=None):
    args = build_parser().parse_args(argv)
    if args.format_json:
        args.format = args.format_json
    results = []
    for path in args.files:
        try:
            ledgers = parse_file(path, args.scale, args.currency)
        except OSError as exc:
            print("bsaudit: cannot read %s: %s" % (path, exc.strerror or exc), file=sys.stderr)
            return EXIT_USAGE
        for led in ledgers:
            results.append(audit(led, strict=args.strict))
        if not results:
            led = Ledger("unknown", path)
            led.issues.append(issue("UNREADABLE_FILE", "No statement could be read"))
            results.append(audit(led, args.strict))
    text = to_json(results) if args.format == "json" else to_markdown(results)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    else:
        print(text)
    if any(not r["ok"] for r in results):
        return EXIT_AUDIT_FAILED
    return EXIT_OK


def main():
    sys.exit(run())


if __name__ == "__main__":
    main()
