"""Exact integer money handling. Amounts are integer minor units (cents)."""

import re
from decimal import Decimal, InvalidOperation

ZERO_DECIMAL = {
    "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF",
    "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
}
THREE_DECIMAL = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}

SYMBOL_RE = re.compile(r"[A-Za-z$€£¥₹₽₩₫¢\u00a0\u202f]+")
_DIGITS_RE = re.compile(r"^\(?-?[\d.,' \u00a0\u202f]+\)?$")


def scale_for(currency, override=None):
    if override is not None:
        return int(override)
    code = (currency or "").upper()
    if code in ZERO_DECIMAL:
        return 0
    if code in THREE_DECIMAL:
        return 3
    return 2


def to_minor(value, scale):
    """Exact Decimal/str -> integer minor units. Raises ValueError on loss."""
    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError("not a number: %r" % (value,))
    quantum = Decimal(1).scaleb(-scale)
    if dec != dec.quantize(quantum):
        raise ValueError("more than %d fractional digits: %r" % (scale, value))
    return int((dec.scaleb(scale)).to_integral_value())


def format_minor(amount, scale):
    sign = "-" if amount < 0 else ""
    whole, frac = divmod(abs(int(amount)), 10 ** scale)
    if scale == 0:
        return "%s%d" % (sign, whole)
    return "%s%d.%0*d" % (sign, whole, scale, frac)


class NumberStyle:
    """Per-file number convention: which separator is the decimal mark."""

    DOT = "dot"
    COMMA = "comma"

    def __init__(self):
        self.mode = None
        self.dot_votes = 0
        self.comma_votes = 0
        self.ambiguous = []

    def observe(self, text):
        s = SYMBOL_RE.sub("", (text or "").strip()).replace("(", "").replace(")", "")
        s = s.lstrip("-\u2212")
        if not s or not _DIGITS_RE.match(s):
            return
        has_dot, has_comma = "." in s, "," in s
        if has_dot and has_comma:
            if s.rfind(",") > s.rfind("."):
                self.comma_votes += 1
            else:
                self.dot_votes += 1
        elif has_comma:
            tail = s.rsplit(",", 1)[1]
            if len(tail) == 3 and re.match(r"^\d{1,3}(,\d{3})+$", s):
                self.ambiguous.append(text)
            elif len(tail) == 2:
                self.comma_votes += 1
            else:
                self.ambiguous.append(text)
        elif has_dot:
            tail = s.rsplit(".", 1)[1]
            if len(tail) == 2:
                self.dot_votes += 1
            elif len(tail) == 3 and re.match(r"^\d{1,3}(\.\d{3})+$", s):
                self.ambiguous.append(text)
            else:
                self.ambiguous.append(text)

    def decide(self):
        if self.comma_votes > self.dot_votes:
            self.mode = self.COMMA
        else:
            self.mode = self.DOT
        return self.mode


def _resolve_single_separator(s, sep, decimal_mode, scale):
    """Resolve a number with a single separator kind (1,234 / 1.234 / 12,34)."""
    tail = s.rsplit(sep, 1)[1]
    grouped = re.match(r"^\d{1,3}([" + re.escape(sep) + r"]\d{3})+$", s) is not None
    sep_is_decimal = (sep == "," and decimal_mode == NumberStyle.COMMA) or (
        sep == "." and decimal_mode == NumberStyle.DOT)
    if grouped and len(tail) == 3 and not (sep_is_decimal and scale >= 3):
        return s.replace(sep, "")
    return s


def parse_amount(text, scale, decimal_mode=NumberStyle.DOT):
    """Parse a printed amount into integer minor units.

    Returns (minor_units, style_used) where style_used is 'dot' or 'comma'.
    Raises ValueError when the text is not a plain decimal number.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("empty amount")
    negative = False
    if raw.startswith("(") and raw.endswith(")"):
        negative = True
    s = SYMBOL_RE.sub("", raw).replace("(", "").replace(")", "")
    s = s.replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", "-")
    s = s.replace("\u00a0", " ").replace("\u202f", " ")
    if s.startswith("-"):
        negative = True
    s = s.lstrip("-").strip()
    if s.startswith("+"):
        s = s[1:].strip()
    if not re.match(r"^\d([\d.,' ]*\d)?$", s):
        raise ValueError("not a number: %r" % (text,))

    has_dot, has_comma = "." in s, "," in s
    if has_dot and has_comma:
        # 1,234.56 or 1.234,56: the last separator is the decimal mark
        used = "comma" if s.rfind(",") > s.rfind(".") else "dot"
        decimal_sep = "," if used == "comma" else "."
        group_sep = "." if used == "comma" else ","
        s = s.replace(group_sep, "").replace(decimal_sep, ".")
    elif has_comma:
        used = "comma"
        s = _resolve_single_separator(s, ",", decimal_mode, scale)
    elif has_dot:
        used = "dot"
        s = _resolve_single_separator(s, ".", decimal_mode, scale)
    else:
        used = decimal_mode
    s = s.replace(",", ".").replace(" ", "").replace("'", "")
    minor = to_minor(s, scale)
    return (-minor if negative else minor), used
