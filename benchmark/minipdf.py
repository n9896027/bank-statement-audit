"""A tiny dependency-free PDF writer (base-14 fonts, text and lines only).

Enough to lay out synthetic bank statements for the benchmark. It is not a
general PDF library and never will be.
"""

import zlib

PAGE_W, PAGE_H = 612.0, 792.0
FONTS = {"Courier": "F1", "Helvetica": "F2", "Helvetica-Bold": "F3"}


def _esc(text):
    out = []
    for ch in text:
        if ch in "()\\":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out).encode("cp1252", "replace").decode("latin-1")


class Page:
    def __init__(self):
        self.ops = []

    def text(self, x, y, text, size=9.0, font="Courier", rot=0.0):
        import math
        a, b = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        self.ops.append("BT /%s %s Tf %s %s %s %s %s %s Tm (%s) Tj ET"
                        % (FONTS[font], _num(size), _num(a), _num(b), _num(-b), _num(a),
                           _num(x), _num(PAGE_H - y), _esc(text)))

    def text_line(self, cells, size=9.0, font="Courier", rot=0.0):
        """Several cells on one visual line inside a single text object."""
        import math
        a, b = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        ops = ["BT /%s %s Tf" % (FONTS[font], _num(size))]
        for x, y, text in cells:
            ops.append("%s %s %s %s %s %s Tm (%s) Tj"
                       % (_num(a), _num(b), _num(-b), _num(a), _num(x), _num(PAGE_H - y), _esc(text)))
        ops.append("ET")
        self.ops.append(" ".join(ops))

    def right(self, x_right, y, text, size=9.0, font="Courier", rot=0.0):
        width = len(text) * 0.6 * size if font == "Courier" else len(text) * 0.5 * size
        self.text(x_right - width, y, text, size, font, rot)

    def line(self, x1, y1, x2, y2):
        self.ops.append("%s %s m %s %s l 0.5 w 0 G S"
                        % (_num(x1), _num(PAGE_H - y1), _num(x2), _num(PAGE_H - y2)))


def _num(value):
    return ("%.2f" % value).rstrip("0").rstrip(".")


class Pdf:
    def __init__(self):
        self.pages = []

    def add_page(self):
        page = Page()
        self.pages.append(page)
        return page

    def build(self, title=""):
        objs = []
        objs.append("<< /Type /Catalog /Pages 2 0 R >>")
        kids = " ".join("%d 0 R" % (6 + 2 * i) for i in range(len(self.pages)))
        objs.append("<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(self.pages)))
        objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
        objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        info_id = 5 + 2 * len(self.pages) + 1
        for i, page in enumerate(self.pages):
            content = "\n".join(page.ops).encode("latin-1")
            stream = zlib.compress(content)
            content_id = 6 + 2 * i
            objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                        "/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >> "
                        "/Contents %d 0 R >>" % (content_id + 1))
            objs.append(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objs.append("<< /Title (%s) /Producer (bank-statement-audit synthetic generator) >>" % _esc(title))
        out = [b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"]
        offsets = [0]
        body = bytearray()
        for i, obj in enumerate(objs, 1):
            offsets.append(len(out[0]) + len(body))
            data = obj if isinstance(obj, bytes) else obj.encode("latin-1")
            body += b"%d 0 obj\n" % i + data + b"\nendobj\n"
        out.append(bytes(body))
        xref_at = len(out[0]) + len(body)
        lines = ["xref", "0 %d" % (len(objs) + 1), "0000000000 65535 f "]
        lines += ["%010d 00000 n " % off for off in offsets[1:]]
        lines.append("trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF"
                     % (len(objs) + 1, info_id, xref_at))
        out.append("\n".join(lines).encode("latin-1"))
        return b"".join(out)
