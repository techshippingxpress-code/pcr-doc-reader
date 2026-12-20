"""Layout reconstruction and block typing for OCR lines.

Pure geometry/text heuristics (no Django, no ML): given OCR lines with boxes,
work out (1) reading order across columns, (2) paragraph groups, (3) what each
block *is* (title / header / address / table / signature …) and (4) whether a
run of lines is really a table. Everything is conservative by design: when the
evidence is not strong, the block stays plain ``text`` in (2)-ordered sequence
— the old behaviour — instead of a confident wrong guess.
"""

import re

_PIN_RE = re.compile(r"\b\d{6}\b")
_SUBJECT_RE = re.compile(r"^(subject|re|ref)\s*[:.\-]")
_DATE_RE = re.compile(r"^\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b")
_BOX_RE = re.compile(r"\b(p\.?\s*o\.?\s*box|post box|head office|registered office)\b", re.I)
_NUMERIC_TOKEN = re.compile(r"[₹$€£]?\s*-?[\d][\d,]*(\.\d+)?%?[-.]?")


# ---- column segmentation (recursive vertical XY-cut) --------------------------------

def _sorted(items):
    return sorted(items, key=lambda l: (l["box"][1], l["box"][0]))


def _find_gutter(items, page_w):
    """Widest persistent vertical whitespace gutter splitting items, or None.

    Returns (gutter_x1, gutter_x2). A valid gutter: wide enough, leaves lines
    on both sides whose y-span persists (>=50% of the band), and at most one
    line crosses it (a spanning title).
    """
    if len(items) < 4:
        return None
    intervals = sorted((l["box"][0], l["box"][2]) for l in items)
    merged = []
    for x1, x2 in intervals:
        if merged and x1 <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], x2))
        else:
            merged.append((x1, x2))
    band_top = min(l["box"][1] for l in items)
    band_bottom = max(l["box"][3] for l in items)
    band_h = max(band_bottom - band_top, 1.0)
    min_width = max(24.0, 0.03 * (page_w or 0))

    best = None
    for (_, prev_x2), (next_x1, _) in zip(merged, merged[1:]):
        width = next_x1 - prev_x2
        if width < min_width:
            continue
        left = [l for l in items if l["box"][2] <= prev_x2 + 1]
        right = [l for l in items if l["box"][0] >= next_x1 - 1]
        crossing = len(items) - len(left) - len(right)
        if not left or not right or crossing > 1:
            continue
        def span(group):
            return (max(l["box"][3] for l in group) - min(l["box"][1] for l in group)) / band_h
        if span(left) < 0.5 or span(right) < 0.5:
            continue
        if best is None or width > best[1] - best[0]:
            best = (prev_x2, next_x1)
    return best


def segment_columns(items, size) -> list[list[dict]]:
    """Split box-carrying items into reading-order segments (columns L→R).

    Wide items hugging the top/bottom of the page (letterheads, footers,
    spanning titles) are peeled off first/last so they never block column
    detection below them. Each segment is sorted top→bottom. Falls back to a
    single sorted segment when no persistent gutter exists.
    """
    items = list(items or [])
    if not items:
        return []
    page_w, page_h = size if size else (0, 0)
    if not page_w or not page_h:
        return [_sorted(items)]

    top_y = min(l["box"][1] for l in items)
    bottom_y = max(l["box"][3] for l in items)

    def is_wide(l):
        return (l["box"][2] - l["box"][0]) > 0.55 * page_w

    wide_top = [l for l in items if is_wide(l) and l["box"][3] <= top_y + 0.18 * page_h]
    wide_ids = {id(l) for l in wide_top}
    wide_bottom = [l for l in items if is_wide(l) and id(l) not in wide_ids
                   and l["box"][1] >= bottom_y - 0.18 * page_h]
    wide_ids |= {id(l) for l in wide_bottom}
    middle = [l for l in items if id(l) not in wide_ids]

    def recurse(group):
        gutter = _find_gutter(group, page_w)
        if gutter is None:
            return [_sorted(group)]
        g1, g2 = gutter
        left = [l for l in group if l["box"][2] <= g1 + 1]
        right = [l for l in group if l["box"][0] >= g2 - 1]
        crossing = [l for l in group if l not in left and l not in right]
        parts = []
        # A spanning item near the top (title) reads before the columns;
        # one lower down reads after the left column.
        band_top = min(l["box"][1] for l in group)
        late = [l for l in crossing if l["box"][1] > band_top + 0.18 * page_h]
        early = [l for l in crossing if l not in late]
        if early:
            parts.extend(recurse(early))
        if left:
            parts.extend(recurse(left))
        if late:
            parts.extend(recurse(late))
        if right:
            parts.extend(recurse(right))
        return parts

    segments: list[list[dict]] = []
    if wide_top:
        segments.append(_sorted(wide_top))
    if middle:
        segments.extend(recurse(middle))
    if wide_bottom:
        segments.append(_sorted(wide_bottom))
    return segments or [_sorted(items)]


def group_segment(lines, size) -> list[list[dict]]:
    """Group one column's sorted lines into paragraphs.

    Breaks on: large vertical gap, or a strong indent/x-shift combined with a
    noticeable gap.
    """
    if not lines:
        return []
    page_w = size[0] if size else 0
    groups: list[list[dict]] = [[lines[0]]]
    for ln in lines[1:]:
        prev = groups[-1][-1]
        prev_h = max(prev["box"][3] - prev["box"][1], 1.0)
        gap = ln["box"][1] - prev["box"][3]
        x_shift = abs(ln["box"][0] - prev["box"][0])
        big_gap = gap > max(10.0, 1.4 * prev_h)
        indent_break = x_shift > max(50.0, 0.06 * (page_w or 0)) and gap > prev_h
        if big_gap or indent_break:
            groups.append([ln])
        else:
            groups[-1].append(ln)
    return groups


# ---- table detection -------------------------------------------------------------------

def _segments(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\s{2,}|\t", text) if p.strip()]
    return parts


def _is_numeric(token: str) -> bool:
    return bool(_NUMERIC_TOKEN.fullmatch(token.strip()))


def _looks_like_key_value(rows: list[list[str]]) -> bool:
    """True if most rows read "Key ... : Value [Unit]" — a key-value list, not a table."""
    if not rows:
        return False
    kv = 0
    for r in rows:
        if len(r) >= 2:
            first = r[0]
            has_colon = any(c.strip() in (":", ":-", "-:") for c in r)
            has_numeric = any(bool(re.search(r"\d", c)) for c in r)
            if (re.match(r"^[A-Za-z][A-Za-z &()/%.-]*$", first or "")
                    and has_colon and has_numeric):
                kv += 1
    return kv >= max(2, int(0.7 * len(rows)))


def detect_table(lines: list[dict]) -> list[list[str]] | None:
    """Return table rows if these lines confidently form a table, else None.

    Two evidence paths: explicit multi-space/tab column segments with a
    consistent column count per row, or consistent token counts with a
    numeric-heavy body (invoice-style). Prose (variable lengths, few numbers)
    never qualifies.
    """
    texts = [l["text"] for l in lines]
    if len(texts) < 4:
        return None

    seg_rows = [_segments(t) for t in texts]
    counts = [len(r) for r in seg_rows]
    if min(counts) >= 3 and len(set(counts)) == 1 and not _looks_like_key_value(seg_rows):
        return seg_rows

    token_rows = [t.split() for t in texts]
    token_counts = [len(r) for r in token_rows]
    common = max(set(token_counts), key=token_counts.count)
    if common < 3 or token_counts.count(common) < max(4, int(0.75 * len(texts))):
        return None
    rows = [r if len(r) == common else r + [""] * (common - len(r)) for r in token_rows]
    body = rows[1:]
    numeric = sum(1 for r in body for c in r if _is_numeric(c))
    body_cells = sum(len(r) for r in body) or 1
    header_numeric = sum(1 for c in rows[0] if _is_numeric(c))
    if numeric / body_cells >= 0.35 and header_numeric <= max(1, common // 3):
        return rows
    return None


# ---- table-region extraction (runs BEFORE column segmentation) -----------------------
#
# A bordered table OCRs as one line box per cell. Column segmentation would
# happily split it into per-column "page columns" and read it column-by-column
# as prose — the exact failure this pre-pass prevents: find grid-like row
# bands first, pull them out, and only then segment the remaining text.

_SEPARATOR_ONLY = re.compile(r"^[\s\-+=|_]+$")


def _clean_cell(text: str) -> str:
    return text.strip().strip("|").strip()


def _row_clusters(items):
    """Cluster items into visual rows by y-centre; each row sorted by x."""
    if not items:
        return []
    heights = sorted(max(l["box"][3] - l["box"][1], 1.0) for l in items)
    median_h = heights[len(heights) // 2]
    tol = max(12.0, 0.6 * median_h)
    rows: list[list[dict]] = []
    row_cy: list[float] = []
    for item in sorted(items, key=lambda l: ((l["box"][1] + l["box"][3]) / 2, l["box"][0])):
        cy = (item["box"][1] + item["box"][3]) / 2
        if rows and abs(cy - row_cy[-1]) <= tol:
            rows[-1].append(item)
            row_cy[-1] = sum((x["box"][1] + x["box"][3]) / 2 for x in rows[-1]) / len(rows[-1])
        else:
            rows.append([item])
            row_cy.append(cy)
    return [sorted(r, key=lambda l: l["box"][0]) for r in rows]


def _row_cells(row_items):
    """Represent one visual row as (mode, cells).

    modes: "cells" (one OCR line per cell, cells = [(text, centre_x)]),
    "segments" (one line split by wide gaps), "tokens" (one line split by
    spaces), "single" (not table-like).
    """
    if len(row_items) >= 2:
        return "cells", [(_clean_cell(l["text"]), (l["box"][0] + l["box"][2]) / 2) for l in row_items]
    text = row_items[0]["text"]
    segs = [_clean_cell(s) for s in _segments(text)]
    if len(segs) >= 3:
        return "segments", segs
    toks = [_clean_cell(t) for t in text.split()]
    if len(toks) >= 3:
        return "tokens", toks
    return "single", [text]


def _table_evidence(grid) -> bool:
    """Enough evidence this grid is a table, not prose with columns."""
    body = grid[1:]
    if not body:
        return False
    cells = [c for r in body for c in r]
    numeric = sum(1 for c in cells if _is_numeric(c))
    if cells and numeric / len(cells) >= 0.25:
        return True
    return len(grid) >= 4  # a larger consistent grid is textual evidence enough


def _grid_from_window(window, mode, size):
    """Validate a run of same-mode rows as a grid; return rows or None."""
    page_w = size[0] if size else 0
    counts = [len(cells) for _, cells in window]
    modal = max(set(counts), key=counts.count)
    if modal < 3:
        return None
    need = (4 * len(window) + 4) // 5  # ceil(80% of rows)
    if counts.count(modal) < max(2, need):
        return None
    if modal > 12:
        return None

    if mode == "cells":
        avg_tokens = sum(len(c[0].split()) for _, cells in window for c in cells) / max(
            sum(len(cells) for _, cells in window), 1)
        if avg_tokens > 6:
            return None  # long wrapping lines, not cells
        centers = sorted(c for _, cells in window for _, c in cells)
        tol = max(36.0, 0.06 * (page_w or 0))
        clusters: list[float] = []
        for c in centers:
            if clusters and c - clusters[-1] <= tol:
                clusters[-1] = (clusters[-1] + c) / 2
            else:
                clusters.append(c)
        if len(clusters) < 3:
            return None
        grid = []
        filled = 0
        col_filled = [0] * len(clusters)
        for _, cells in window:
            row = [""] * len(clusters)
            for text, cx in cells:
                idx = min(range(len(clusters)), key=lambda i: abs(clusters[i] - cx))
                if abs(clusters[idx] - cx) > tol * 1.5:
                    continue
                row[idx] = (row[idx] + " " + text).strip()
            filled += sum(1 for v in row if v)
            for i, v in enumerate(row):
                if v:
                    col_filled[i] += 1
            grid.append(row)
        total = len(grid) * len(clusters)
        if total == 0 or filled / total < 0.6:
            return None
        if any(n < len(grid) * 0.5 for n in col_filled):
            return None
    else:
        grid = []
        for _, cells in window:
            grid.append([_clean_cell(c) for c in cells] + [""] * (modal - len(cells)))
        grid = [r[:modal] for r in grid]

    return grid if _table_evidence(grid) else None


def _joined_cells(cells) -> str:
    return " ".join(c[0] if isinstance(c, tuple) else c for c in cells)


def _row_gap(prev_row, next_row) -> float:
    return (min(l["box"][1] for l in next_row)
            - max(l["box"][3] for l in prev_row))


def extract_table_regions(items, size):
    """Pull table-like regions out of OCR lines before any column logic.

    Returns ([{"items": [...], "rows": [...], "box": [...]}, ...], remaining_items).

    A same-mode run of rows is not automatically one table: a prose/address
    line directly above the header row (tight spacing, or a blank line before
    the table) would otherwise be absorbed as the first grid row. Two guards:
    windows never extend across a vertical gap far larger than the run's
    typical row gap, and edge rows carrying *more* cells than the modal row
    width (or a PIN-style address line) are trimmed back to prose when the
    remaining window still validates as a grid.
    """
    items = [l for l in (items or []) if not _SEPARATOR_ONLY.match(l.get("text", ""))]
    rows_items = _row_clusters(items)
    infos = []
    for row in rows_items:
        mode, cells = _row_cells(row)
        infos.append((mode, cells, row))

    def window_grid(a, b):
        return _grid_from_window([(m, c) for m, c, _ in infos[a:b]], infos[a][0], size)

    regions = []
    used: set[int] = set()
    i = 0
    while i < len(infos):
        mode, cells, _ = infos[i]
        if mode == "single" or len(cells) < 3:
            i += 1
            continue
        # Maximal same-mode run starting here (for gap statistics).
        run_end = i
        while (run_end < len(infos) and infos[run_end][0] == mode
               and len(infos[run_end][1]) >= 3):
            run_end += 1
        gaps = [_row_gap(infos[k][2], infos[k + 1][2]) for k in range(i, run_end - 1)]
        if gaps:
            med_gap = sorted(gaps)[len(gaps) // 2]
            heights = sorted(max(l["box"][3] - l["box"][1], 1.0)
                             for k in range(i, run_end) for l in infos[k][2])
            med_h = heights[len(heights) // 2] if heights else 0.0
            gap_thresh = max(2.0 * med_gap, med_gap + 0.6 * med_h)
        else:
            gap_thresh = float("inf")
        # Window: extend while same-mode and no oversized vertical gap.
        j = i
        while j + 1 < run_end and _row_gap(infos[j][2], infos[j + 1][2]) <= gap_thresh:
            j += 1
        j += 1
        grid = window_grid(i, j) if j - i >= 2 else None
        if grid:
            # Trim prose-like edge rows (too many cells / PIN address line)
            # when the rest of the window is still a valid grid.
            while j - i > 2:
                counts = [len(infos[k][1]) for k in range(i, j)]
                modal = max(set(counts), key=counts.count)
                first_n = len(infos[i][1])
                if first_n > modal or (first_n != modal
                                       and _PIN_RE.search(_joined_cells(infos[i][1]))):
                    trimmed = window_grid(i + 1, j)
                    if trimmed:
                        i, grid = i + 1, trimmed
                        continue
                last_n = len(infos[j - 1][1])
                if last_n > modal or (last_n != modal
                                      and _PIN_RE.search(_joined_cells(infos[j - 1][1]))):
                    trimmed = window_grid(i, j - 1)
                    if trimmed:
                        j, grid = j - 1, trimmed
                        continue
                break
            # A consistent "Key : Value [Unit]" run is a key-value list,
            # not a table — keep it as prose so it reads line by line.
            if _looks_like_key_value(grid):
                i = j
                continue
            region_items = [it for _, _, row in infos[i:j] for it in row]
            used.update(id(it) for it in region_items)
            regions.append({
                "items": region_items,
                "rows": grid,
                "box": [min(it["box"][0] for it in region_items), min(it["box"][1] for it in region_items),
                        max(it["box"][2] for it in region_items), max(it["box"][3] for it in region_items)],
            })
            i = j
        else:
            i += 1
    remaining = [it for it in items if id(it) not in used]
    return regions, remaining


# ---- borderless-table detection (consistent column x-alignment) -----------------------
#
# A borderless table has no grid lines, so row-based grid detection cannot find it.
# Instead it is detected by stable vertical column alignment: several columns whose
# left edges line up across many lines. One logical row may span multiple OCR lines
# (wrapped cells); a line that starts in the first column begins a new logical row,
# while lines in later columns continue the current row's cell.


def _cluster_1d(values: list[float], tol: float) -> list[float]:
    values = sorted(float(v) for v in values)
    clusters: list[list[float]] = []
    for v in values:
        if clusters and v - clusters[-1][-1] <= tol:
            clusters[-1].append(v)
        else:
            clusters.append([v])
    return [sum(c) / len(c) for c in clusters]


def _column_of(cx: float, centers: list[float]) -> int:
    return min(range(len(centers)), key=lambda i: abs(centers[i] - cx))


def extract_borderless_table_regions(lines, size):
    """Detect borderless tables by consistent column x-alignment.

    Returns ([{items, rows, box}], remaining_lines).

    Multi-line cells are merged into one logical row: a line starting in the
    first column opens a new row; lines in later columns are appended to the
    current row's matching column. Requires >=3 stable columns and >=2 rows that
    open in the first column, so ordinary prose is never mistaken for a table.
    """
    items = [l for l in (lines or []) if (l.get("text") or "").strip()]
    if len(items) < 4:
        return [], list(items)
    page_w, page_h = (size or (0, 0))
    if not page_w or not page_h:
        return [], list(items)
    tol = max(30.0, 0.04 * page_w)
    # Column left edges are stable for left-aligned cells; cluster by x1.
    raw_centers = _cluster_1d([l["box"][0] for l in items], tol)
    if len(raw_centers) < 3:
        return [], list(items)

    # Stability: how many lines start in each raw column (by left edge).
    raw_counts = [0] * len(raw_centers)
    for l in items:
        lx = l["box"][0]
        raw_counts[_column_of(lx, raw_centers)] += 1

    # Fold indented/wrapped-cell centers into their left neighbor so a wrapped
    # cell line (e.g. "(21x8x8 cm)" indented inside a wide cell) never becomes a
    # phantom column. The rightmost center is always kept (it's a real column).
    max_gap = max(100.0, 0.12 * page_w)
    centers: list[float] = []
    kept_counts: list[int] = []
    for idx, c in enumerate(raw_centers):
        if centers and c - centers[-1] <= max_gap and idx != len(raw_centers) - 1:
            # Indented supplemental column: merge into the left neighbor when
            # it is smaller; the rightmost center is never merged away.
            if raw_counts[idx] <= kept_counts[-1]:
                continue
        centers.append(c)
        kept_counts.append(raw_counts[idx])
    if len(centers) < 3:
        return [], list(items)

    # Assign each line to its nearest column (by left edge); require stability.
    assigned: list[tuple[int, dict]] = []
    for l in items:
        lx = l["box"][0]
        assigned.append((_column_of(lx, centers), l))
    counts = [0] * len(centers)
    for ci, _ in assigned:
        counts[ci] += 1
    if sum(1 for c in counts if c >= 2) < 3:
        return [], list(items)

    # Build logical rows sorted by y. Lines at the same visual height form one
    # band; a band that opens in the first column starts a new logical row, and
    # bands without a first-column cell are wrapped continuations of the current
    # row's matching column. This keeps multi-line cells intact regardless of the
    # order RapidOCR returns same-height lines in.
    heights = sorted(max(l["box"][3] - l["box"][1], 1.0) for l in items)
    median_h = heights[len(heights) // 2] if heights else 0
    band_tol = max(10.0, 0.45 * median_h)

    ordered = sorted(assigned, key=lambda t: (t[1]["box"][1], t[1]["box"][0]))
    bands: list[list[tuple[int, dict]]] = []
    current_band: list[tuple[int, dict]] = []
    prev_y2 = None
    for ci, l in ordered:
        y1 = l["box"][1]
        if prev_y2 is not None and y1 - prev_y2 > band_tol:
            bands.append(current_band)
            current_band = []
        current_band.append((ci, l))
        prev_y2 = l["box"][3]
    if current_band:
        bands.append(current_band)

    row_groups: list[dict[int, list[dict]]] = []
    current: dict[int, list[dict]] = {}
    for band in bands:
        band_cells: dict[int, list[dict]] = {}
        for ci, l in band:
            text = (l.get("text") or "").strip()
            if not text:
                continue
            band_cells.setdefault(ci, []).append(l)
        if not band_cells:
            continue
        if 0 in band_cells and current:
            row_groups.append(current)
            current = {}
        for ci, cells in band_cells.items():
            current.setdefault(ci, []).extend(cells)
    if current:
        row_groups.append(current)

    rows_with_first = [r for r in row_groups if 0 in r]
    if len(row_groups) < 2 or len(rows_with_first) < 2:
        return [], list(items)

    grid: list[list[str]] = []
    used: set[int] = set()
    all_boxes: list[list[float]] = []
    for rg in row_groups:
        row: list[str] = []
        for ci in range(len(centers)):
            cells = rg.get(ci, [])
            for it in cells:
                used.add(id(it))
                all_boxes.append(it["box"])
            row.append(" ".join((it.get("text") or "").strip() for it in cells))
        grid.append(row)

    region_items = [it for rg in row_groups for cells in rg.values() for it in cells]
    box = [min(b[0] for b in all_boxes), min(b[1] for b in all_boxes),
           max(b[2] for b in all_boxes), max(b[3] for b in all_boxes)]
    region = {"items": region_items, "rows": grid, "box": box}
    remaining = [it for it in items if id(it) not in used]
    return [region], remaining


# ---- block typing ------------------------------------------------------------------------

def classify_block(*, text: str, n_lines: int, box_frac, page_h_frac_top: float,
                   is_last_on_page: bool, prev_gap_frac: float, title_like: bool) -> str:
    """Assign a semantic type from geometry + text patterns. Conservative."""
    if title_like:
        return "title"
    y1 = box_frac[1] if box_frac else page_h_frac_top
    y2 = box_frac[3] if box_frac else y1
    if y2 <= 0.11:
        return "header"
    if y1 >= 0.89:
        return "footer"
    stripped = text.strip()
    if _SUBJECT_RE.match(stripped.lower()):
        return "subject"
    if (is_last_on_page and y1 >= 0.55 and n_lines <= 2 and len(stripped) <= 80
            and (prev_gap_frac >= 0.03 or re.search(r"\b(for|signature|sign)\b", stripped, re.I))):
        return "signature"
    if n_lines >= 2 and y1 < 0.5 and (_PIN_RE.search(text) or _BOX_RE.search(text)):
        return "address"
    if _DATE_RE.match(stripped):
        return "date"
    return "text"
