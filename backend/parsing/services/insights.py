"""Optional extra checks that run on top of the generic blocks.

Right now there is one: if a table looks like line items (it has rate/price and amount
columns), check qty x rate = amount per row and that the amounts add up to the printed total.
Documents without such a table simply get no insights.
"""

import re

TOLERANCE = 0.01


def to_num(s: str | None) -> float | None:
    """'836-' -> 836.0, '2300.' -> 2300.0, '240-550-' -> None (ambiguous)."""
    if s is None:
        return None
    s = str(s).strip().replace(",", "").rstrip("-./ ")
    return float(s) if re.fullmatch(r"\d+(\.\d+)?", s) else None


def _col(header: list[str], *keys: str) -> int | None:
    for i, cell in enumerate(header):
        if any(k in cell for k in keys):
            return i
    return None


def _has_digit(s: str) -> bool:
    return any(ch.isdigit() for ch in s)


def arithmetic_check(blocks: list[dict]) -> dict | None:
    for bi, b in enumerate(blocks or []):
        if not isinstance(b, dict):
            continue
        rows = b.get("rows")
        if b.get("type") != "table" or not rows or len(rows) < 2:
            continue
        header = [str(c).lower() for c in rows[0]]
        rate_i, amt_i = _col(header, "rate", "price"), _col(header, "amount")
        if rate_i is None or amt_i is None or rate_i == amt_i:
            continue
        qty_i = _col(header, "qty", "quantity")

        bad_rows: list[int] = []
        warnings: list[str] = []
        total: float | None = None
        amounts: list[float] = []

        for ri, r in enumerate(rows[1:], start=1):
            r = ["" if c is None else str(c) for c in r] + [""] * (len(header) - len(r))
            label = r[0] or str(ri)
            if any("total" in c.lower() for c in r):
                nums = [n for n in (to_num(c) for c in r) if n is not None]
                total = nums[-1] if nums else None
                continue
            if not (_has_digit(r[rate_i]) or _has_digit(r[amt_i])):
                continue  # not a line item (stamp row, note, blank)
            rate, amount = to_num(r[rate_i]), to_num(r[amt_i])
            if rate is None or amount is None:
                bad_rows.append(ri)
                warnings.append(f"Row {label}: can't read rate/amount ({r[rate_i]!r} / {r[amt_i]!r})")
                continue
            amounts.append(amount)
            qty = to_num(r[qty_i]) if qty_i is not None else None
            q = qty if qty is not None else 1  # blank qty counts as 1
            if abs(q * rate - amount) > TOLERANCE:
                bad_rows.append(ri)
                warnings.append(f"Row {label}: {q:g} x {rate:g} = {q * rate:g}, but amount is {amount:g}")

        if not amounts and not bad_rows:
            continue
        items_sum = round(sum(amounts), 2)
        if total is not None and abs(items_sum - total) > TOLERANCE:
            warnings.append(f"Amounts add up to {items_sum:g} but the printed total is {total:g}")
        return {"kind": "arithmetic_check", "block_index": bi, "bad_rows": bad_rows,
                "items_sum": items_sum, "printed_total": total, "warnings": warnings}
    return None


def compute_insights(blocks: list[dict]) -> list[dict]:
    found = arithmetic_check(blocks)
    return [found] if found else []
