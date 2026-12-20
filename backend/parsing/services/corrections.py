"""Learning from user corrections.

Every time a user edits extracted blocks, the before/after pair is stored
(CorrectionEvent) and mined for whole-word fixes (DictionaryEntry). Pairs
seen in at least ``MIN_COUNT`` separate edit sessions are applied to future
OCR output automatically. Tokens containing digits are never learned or
applied — a corrected amount must never silently rewrite another amount.
"""

import difflib
import logging
import re

logger = logging.getLogger(__name__)

MIN_COUNT = 2          # edit sessions a fix must appear in before auto-applying
MAX_ENTRIES = 2000     # applied-dictionary cap (oldest/least-used fall off)
_MAX_RUN = 3           # longest token run treated as one substitution


def _flatten_words(blocks) -> list[str]:
    words: list[str] = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        if b.get("rows"):
            for row in b["rows"]:
                for cell in row or []:
                    words.extend(str(cell).split())
        elif b.get("text"):
            words.extend(str(b["text"]).split())
    return words


def learn_pairs(before_blocks, after_blocks) -> set[tuple[str, str]]:
    """Word-level substitution pairs (wrong, right) between two block lists."""
    before = _flatten_words(before_blocks)
    after = _flatten_words(after_blocks)
    if not before or not after:
        return set()
    pairs = set()
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace":
            continue
        old, new = before[i1:i2], after[j1:j2]
        if not old or not new or len(old) != len(new) or len(old) > _MAX_RUN:
            continue
        for w, r in zip(old, new):
            if w == r or any(ch.isdigit() for ch in w + r):
                continue
            if len(w) < 2 or len(r) < 2:
                continue
            pairs.add((w, r))
    return pairs


def record_correction(document, before_blocks, after_blocks) -> None:
    """Store the edit event and update dictionary counts. DB errors are logged, never raised
    into the save path (see api.update_document)."""
    from ..models import CorrectionEvent, DictionaryEntry

    CorrectionEvent.objects.create(
        document=document, engine=getattr(document, "ocr_engine", "") or "",
        before_blocks=before_blocks, after_blocks=after_blocks)
    for wrong, right in learn_pairs(before_blocks, after_blocks):
        entry, created = DictionaryEntry.objects.get_or_create(
            wrong=wrong, right=right, defaults={"count": 1})
        if not created:
            entry.count += 1
            entry.save(update_fields=["count", "updated_at"])


# ---- applying the dictionary ----------------------------------------------------

def dictionary_pairs(min_count: int = MIN_COUNT, limit: int = MAX_ENTRIES) -> list[tuple[str, str]]:
    from ..models import DictionaryEntry
    return list(
        DictionaryEntry.objects.filter(count__gte=min_count)
        .order_by("-count")[:limit]
        .values_list("wrong", "right")
    )


def apply_to_text(text: str, pairs) -> str:
    if not text or not pairs:
        return text
    for wrong, right in pairs:
        if any(ch.isdigit() for ch in wrong):
            continue
        text = re.sub(r"(?<![A-Za-z])" + re.escape(wrong) + r"(?![A-Za-z])", right, text)
    return text


def apply_to_blocks(blocks, pairs) -> list[dict]:
    if not pairs:
        return blocks
    out = []
    for b in blocks or []:
        if not isinstance(b, dict):
            out.append(b)
            continue
        nb = dict(b)
        if nb.get("text"):
            nb["text"] = apply_to_text(str(nb["text"]), pairs)
        if nb.get("rows"):
            nb["rows"] = [[apply_to_text(str(c), pairs) for c in row] for row in nb["rows"]]
        out.append(nb)
    return out


# ---- few-shot examples for the LLM clean pass -------------------------------------

def recent_examples(limit: int = 3) -> list[dict]:
    """Most recent correction pairs as {before, after} text snippets (first differing block)."""
    from ..models import CorrectionEvent

    examples = []
    for event in CorrectionEvent.objects.order_by("-created_at")[:limit * 3]:
        before_texts = _block_texts(event.before_blocks)
        after_texts = _block_texts(event.after_blocks)
        for b_text, a_text in zip(before_texts, after_texts):
            if b_text != a_text:
                examples.append({"before": b_text[:300], "after": a_text[:300]})
                break
        if len(examples) >= limit:
            break
    return examples


def _block_texts(blocks) -> list[str]:
    texts = []
    for b in blocks or []:
        if not isinstance(b, dict):
            texts.append("")
        elif b.get("rows"):
            texts.append("\n".join(" ".join(str(c) for c in row) for row in b["rows"]))
        else:
            texts.append(str(b.get("text") or ""))
    return texts
