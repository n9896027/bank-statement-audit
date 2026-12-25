"""Date format detection for delimited exports (MM/DD vs DD/MM and friends)."""

import re
from datetime import datetime

_SLASH = r"^\d{1,2}/\d{1,2}/\d{2,4}$"
_DOT = r"^\d{1,2}\.\d{1,2}\.\d{4}$"
_DASH = r"^\d{4}-\d{1,2}-\d{1,2}$"
_TEXT = r"^[A-Za-z]{3,9}[- ]\d{1,2},?[- ]\d{4}$|^ \d{1,2} [A-Za-z]{3,9} \d{4}$"

MDY = ("%m/%d/%Y", "%m/%d/%y")
DMY = ("%d/%m/%Y", "%d/%m/%y")


class DateFormat:
    def __init__(self):
        self.family = None  # 'mdy' | 'dmy' | None when undecidable
        self.mdy_evidence = 0
        self.dmy_evidence = 0
        self.rows = []  # (line_no, raw_value)

    def looks_like_date(self, text):
        t = (text or "").strip()
        return any(re.match(p, t) for p in (_SLASH, _DOT, _DASH, _TEXT))

    def observe(self, line_no, text):
        t = (text or "").strip()
        if not re.match(_SLASH, t):
            return
        a, b, _ = t.split("/")
        if int(b) > 12:
            self.mdy_evidence += 1  # second field cannot be a month -> MM/DD
        elif int(a) > 12:
            self.dmy_evidence += 1  # first field cannot be a month -> DD/MM
        self.rows.append((line_no, t))

    def decide(self):
        if self.mdy_evidence and self.dmy_evidence:
            self.family = "mixed"
        elif self.mdy_evidence:
            self.family = "mdy"
        elif self.dmy_evidence:
            self.family = "dmy"
        return self.family


def parse_date(text, family):
    """Return (iso_date_or_None, matched_family_or_None)."""
    t = (text or "").strip()
    if re.match(_DASH, t):
        try:
            return datetime.strptime(t, "%Y-%m-%d").date().isoformat(), "iso"
        except ValueError:
            return None, None
    if re.match(_DOT, t):
        try:
            return datetime.strptime(t, "%d.%m.%Y").date().isoformat(), "dmy"
        except ValueError:
            return None, None
    if re.match(_TEXT, t):
        for fmt in ("%b %d, %Y", "%b %d %Y", "%d %b %Y", "%d-%b-%Y", "%B %d, %Y", "%d %B %Y"):
            try:
                return datetime.strptime(t, fmt).date().isoformat(), "text"
            except ValueError:
                continue
        return None, None
    if re.match(_SLASH, t):
        order = (("dmy", DMY), ("mdy", MDY)) if family == "dmy" else (("mdy", MDY), ("dmy", DMY))
        for fam, fmts in order:
            for fmt in fmts:
                try:
                    return datetime.strptime(t, fmt).date().isoformat(), fam
                except ValueError:
                    continue
        return None, None
    return None, None
