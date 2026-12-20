# Plan: Layout-aware OCR reconstruction + learning from corrections

## Goal

Fix scrambled reading order, wrong text alignment/grouping, and meaning drift.
NOT literal ML fine-tuning initially: teach the system document structure
(layout reconstruction + block typing) and learn from the user's corrections,
capturing a labeled dataset so real fine-tuning can be revisited later only if
golden-set metrics show recognition-bound (not layout-bound) errors.

## Decisions made

- Document mix: **mixed docs** (invoices, letters, forms, general pages) → generic layout engine, no single template.
- Approach: **layout + corrections learning**, not RapidOCR/layout-model fine-tuning (needs GPU + thousands of labeled pages; fixes characters, not order).
- Block identification: **hybrid** — deterministic geometry/rules by default (keeps boxes, fast); Ollama vision (`gemma4:12b`) only opt-in (`structure=deep`) or when layout is ambiguous.
- Corrections: **capture + auto-apply safe learnings** (dictionary) + few-shot examples to LLM clean.
- Validation: **golden set** seeded synthetically + grown from user corrections.
- LLM "Clean up": **guardrailed** — numeric/name fidelity auto-checked; on violation, reject rewrite and fall back to deterministic cleanup.

## Root causes in current code (verified)

- `backend/parsing/services/local_ocr.py:131` — `lines_to_blocks` sorts row-major `(y1, x1)`: multi-column/letterhead/sidebar layouts interleave. Grouping is vertical-gap only; only typing is a lone title heuristic.
- Same `(y2, x1)` sort flaw in `_pdf_page_blocks` for embedded-text PDFs.
- RapidOCR lines carry only line boxes (no word boxes in the small model) → table detection must use line geometry + vision fallback, honestly.
- `backend/parsing/api.py` `update_document` overwrites blocks; corrections are discarded — no dataset.
- `ollama_llm.clean_text` is free-form rewriting → can change meaning.
- `Document` model (`models.py`) has blocks/insights/raw_response only — no correction log; invoice arithmetic in `insights.py` starves because tables are rarely emitted as `rows`.

## Tasks (ordered)

### 1. Golden-set harness + baseline (do first, proves the fix)
- Fixture generators (PIL/fitz, in test code): (a) two-column letter, (b) invoice with sender/recipient addresses + line-item table + totals, (c) letterhead with header/footer + signature block, (d) single-column control page, (e) scanned-image variants of a/b.
- Scorer: normalized block-text sequence match (reading order), block-type accuracy, numeric-token multiset fidelity (source numbers ⊆ output), table cell accuracy where ground truth has tables.
- Run against current code; record baseline metrics in the PR/test output. These become regression tests.

### 2. Reading-order reconstruction (`local_ocr.py`)
- Replace row-major sort in `lines_to_blocks` with column-aware ordering:
  - Detect persistent vertical whitespace gutter(s) from line x-intervals (XY-cut style, recursive); require gutter persistence across the page band and minimum column width to avoid false splits (centered titles, short lines).
  - Order: columns left→right; within a column top→bottom (then x). No gutter found → current behavior (single-column regression guard).
  - Group lines into blocks within a column by gap relative to median line height, plus indent/x-shift breaks.
- Apply the same column ordering to `_pdf_page_blocks` (embedded text blocks, using their rects).
- Keep boxes (union of member lines), score filtering, and function signature compatibility.

### 3. Block typing + table candidates (`local_ocr.py` or new `services/typing.py`)
Type blocks from geometry + patterns: `title` (refine existing heuristic), `header`/`footer` (top/bottom margin zones), `address` (short-line blocks near top / after cues, pin-code-like pattern), `signature` (bottom zone, short, after a large gap or "for …" cue), `text` default.
- Table candidate: ≥3 consecutive lines whose segments form ≥3 persistent x-column clusters (from line boxes/segment splits) with numeric density → emit `type=table` + `rows` only when confident; otherwise stay `text`. This feeds the existing arithmetic insight.
- Never guess silently: uncertain → `text`.

### 4. Deep-structure vision pass (opt-in)
- Upload form field `structure=deep` (validated in `api.py` alongside existing `engine=`), UI toggle in `UploadZone`/page passed through `parseDocument` (`frontend/src/lib/api.ts`).
- When set (or engine=`vision`): run existing `vision_transcribe`, take its block sequence/types/tables, attach deterministic line boxes by text-similarity match where possible, else `box=null` (current honest behavior).
- Document cost in UI/docs: minutes/page on CPU.

### 5. Correction capture (models + migration 0004)
- New `CorrectionEvent` model: FK to Document, `created_at`, `before_blocks`, `after_blocks` (JSON), engine/format snapshot.
- `update_document`: if incoming blocks differ from stored, write event BEFORE overwriting. Unchanged saves → no event. Register in admin.

### 6. Learned dictionary (capture → apply)
- From events: word-align before/after block texts (difflib); extract single-token substitutions where surrounding text unchanged → `DictionaryEntry(wrong, right, count)`.
- Apply in OCR post-processing (`local_ocr.py`): whole-word replacement only when `count >= 2` (threshold constant), never tokens containing digits, capped dictionary size.
- Trust controls: `GET /api/corrections/dictionary` + `DELETE /api/corrections/dictionary/{id}`; admin.

### 7. Guardrailed LLM clean (`ollama_llm.py`, `schemas.py`, frontend)
- `clean_text`: accept recent correction examples (latest events, truncated pairs) as few-shot context.
- Post-check output vs source: numeric-token multiset must match (dictionary fixes allowed); capitalized name tokens must be preserved. Violation → reject LLM text.
- Fallback (server-side, deterministic): join hyphenated/line breaks, normalize whitespace, apply learned dictionary.
- `LlmOut`: add `guardrail` field (`"llm"` | `"deterministic-fallback"`); `LlmPanel.tsx` displays which path produced the text and why when fallen back.

### 8. Tests (extend `backend/parsing/tests.py`, keep existing 33 green)
- Column split: synthetic two-column lines → correct order; single-column unchanged.
- Typing rules: header/footer/address/signature/title fixtures; table-candidate positive + negative (prose must not become a table).
- PDF embedded two-column ordering (fitz-generated).
- Correction capture: PUT with changes creates event; PUT without changes does not.
- Dictionary: learns from synthetic before/after; applies at count≥2; never digit tokens; delete endpoint works.
- Clean guardrail: mocked LLM altering a number → deterministic fallback + flag; faithful LLM output → pass; few-shot examples passed through.
- Deep-structure: mocked vision merge keeps boxes where matched.

### 9. Validation & rollout
- Run golden harness before/after; report order/type/number-fidelity/table metrics delta.
- Live E2E: upload two-column letter + invoice-with-table images and a scanned PDF via API; confirm order/typing; one `structure=deep` page timed.
- `npm run lint && npm run build`; update `LOCAL_SETUP.md` (engine chain, dictionary endpoints, guardrail behavior, "training" roadmap note).

## Risks / edge cases

- Gutter false positives on centered headings/tables spanning columns → persistence + min-width rules; table detection runs before/independent of column split for wide blocks.
- Skewed photos make geometry noisy → degrade to current order; `structure=deep` is the escape hatch.
- Dictionary false learns (user typo "corrected" the wrong way) → threshold, digit exclusion, deletable entries, admin visibility.
- Guardrail false rejects (legit reformatting) → fallback is still a useful cleanup; flag explains.

## Out of scope

- Fine-tuning RapidOCR recognition/detection or a layout model (dataset from task 5 makes this possible later; revisit only on golden-set evidence).
- Handwriting-specific training; GPU training infrastructure.
- Per-document-type hard templates (mixed-docs decision); templates may be layered later from captured corrections if metrics justify.

## Files touched

`backend/parsing/services/local_ocr.py`, new `backend/parsing/services/typing.py`, `backend/parsing/services/ollama_llm.py`, `backend/parsing/api.py`, `backend/parsing/models.py` + migration 0004, `backend/parsing/schemas.py`, `backend/parsing/admin.py`, `backend/parsing/tests.py`, `frontend/src/lib/api.ts`, `frontend/src/components/LlmPanel.tsx`, `frontend/src/components/UploadZone.tsx`, `frontend/src/app/page.tsx`, `LOCAL_SETUP.md`.
