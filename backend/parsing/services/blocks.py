"""Turn an OCR response into generic content blocks, and blocks back into text formats.

Pure functions, no Django. A block is
{"page": int, "type": str, "text": str, "rows": list[list[str]] | None, "box": [x1,y1,x2,y2] | None}.
"""

import csv
import io
import re
from html.parser import HTMLParser

IMAGE_MD = re.compile(r"!\[[^\]]*\]\([^)]*\)")


class TableParser(HTMLParser):
    """Turns an HTML <table> into a list of rows (list of cell strings)."""

    def __init__(self):
        super().__init__()
        self.rows, self.row, self.cell, self.in_cell = [], None, [], False

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.in_cell, self.cell = True, []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.row is not None:
            text = " ".join("".join(self.cell).split())
            self.row.append(IMAGE_MD.sub("[image]", text))
            self.in_cell = False
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.in_cell:
            self.cell.append(data)


def parse_table(html: str) -> list[list[str]]:
    p = TableParser()
    p.feed(html)
    width = max((len(r) for r in p.rows), default=0)
    return [r + [""] * (width - len(r)) for r in p.rows]


def _norm_box(bbox, size: dict) -> list[float] | None:
    """[x1, y1, x2, y2] in page pixels -> fractions of the page, clamped to 0-1."""
    w, h = size.get("w"), size.get("h")
    if not (w and h and isinstance(bbox, (list, tuple)) and len(bbox) == 4):
        return None
    try:
        x1, y1, x2, y2 = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None
    clamp = lambda v: round(min(max(v, 0.0), 1.0), 4)
    box = [clamp(x1 / w), clamp(y1 / h), clamp(x2 / w), clamp(y2 / h)]
    return box if box[2] > box[0] and box[3] > box[1] else None


def extract_blocks(resp: dict) -> tuple[list[dict], int]:
    """Return (blocks, page_count) from a SoMark sync-parse response."""
    pages = resp["data"]["result"]["outputs"]["json"]["pages"]
    blocks: list[dict] = []
    for p in pages:
        page_no = int(p.get("page_num", 0)) + 1
        size = p.get("page_size") or {}
        for b in p.get("blocks", []):
            box = _norm_box(b.get("bbox"), size)
            content = b.get("content") or ""
            btype = b.get("type") or "text"
            if btype == "table" and content.lstrip().startswith("<table"):
                rows = parse_table(content)
                if rows:
                    blocks.append({"page": page_no, "type": "table", "text": "", "rows": rows, "box": box})
                continue
            text = IMAGE_MD.sub("[image]", content).strip()
            if text:
                blocks.append({"page": page_no, "type": btype, "text": text, "rows": None, "box": box})
    return blocks, max(len(pages), 1)


# ---- output formats ---------------------------------------------------------

def _md_cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def _table_md(rows: list[list[str]]) -> str:
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(_md_cell(c) for c in rows[0]) + " |",
             "|" + "|".join([" --- "] * width) + "|"]
    lines += ["| " + " | ".join(_md_cell(c) for c in r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def to_markdown(blocks: list[dict]) -> str:
    parts: list[str] = []
    last_page = None
    for b in blocks:
        if last_page is not None and b["page"] != last_page:
            parts.append("---")
        last_page = b["page"]
        if b["type"] == "table" and b.get("rows"):
            parts.append(_table_md(b["rows"]))
        elif b["type"] == "title":
            parts.append("## " + b["text"])
        else:
            parts.append(b["text"])
    return "\n\n".join(parts) + "\n"


def to_text(blocks: list[dict]) -> str:
    parts: list[str] = []
    for b in blocks:
        if b["type"] == "table" and b.get("rows"):
            parts.append("\n".join("\t".join(r) for r in b["rows"]))
        else:
            parts.append(b["text"])
    return "\n\n".join(parts) + "\n"


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection from OCR'd text (keeps plain negative numbers)."""
    if value[:1] in ("=", "+", "-", "@") and not re.fullmatch(r"-?\d+(\.\d+)?", value):
        return "'" + value
    return value


def tables_to_csv(blocks: list[dict]) -> str | None:
    """All tables as one CSV (blank row + 'Table N' label between them); None if there are none."""
    tables = [b["rows"] for b in blocks if b["type"] == "table" and b.get("rows")]
    if not tables:
        return None
    buf = io.StringIO()
    w = csv.writer(buf)
    for n, rows in enumerate(tables, 1):
        if len(tables) > 1:
            if n > 1:
                w.writerow([])
            w.writerow([f"Table {n}"])
        for r in rows:
            w.writerow([_csv_safe(c) for c in r])
    return buf.getvalue()
