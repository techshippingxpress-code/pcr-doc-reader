"""Local OCR: turn an uploaded image/PDF into content blocks, fully offline.

Engines (``OCR_ENGINE`` setting; ``auto`` is the default chain):

1. **PDF embedded text** - a digital PDF already contains its text; PyMuPDF
   extracts it directly (with real boxes) and no OCR is needed at all.
2. **RapidOCR** (``rapidocr`` pip package, ONNX models bundled in the wheel) -
   fast, works offline after install, reports a box per line.
3. **Tesseract** - if the ``tesseract`` binary is on PATH or in its standard
   Windows install location. Optional; the app works without it.
4. **Ollama vision model** (default ``gemma4:12b``) - slowest but best on
   handwriting / messy layouts. Used only as a fallback in ``auto`` mode, or
   when explicitly selected. Boxes are ``None`` (models don't report reliable
   coordinates), and Markdown tables in its output become table blocks.
5. **SoMark** (cloud, needs ``SOMARK_API_KEY``) - only when explicitly chosen,
   preserved from the upstream project.

Page images are auto-rotated upright before OCR when needed (sideways or
upside-down uploads), via a probe pass described at ``_correct_orientation``.

Failure policy: a file that *cannot be read* (corrupt, encrypted, absurdly
large) raises :class:`OcrError` with a user-facing status. A file that is
readable but contains no detectable text is **not** an error - it returns
zero blocks plus a warning, so the user sees "no text found" next to their
image instead of a dead end. If no engine is available at all, that is a
clear 503 listing exactly what to install/start.
"""

import csv
import io
import logging
import re
import shutil
import subprocess
import threading

from django.conf import settings

from . import blocks as blocklib
from . import filetypes
from . import layout
from . import ollama_llm

logger = logging.getLogger(__name__)


class OcrError(Exception):
    """User-facing OCR failure carrying the HTTP status the API should return."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


# ---- image preparation ---------------------------------------------------------

def _load_image(content: bytes):
    """Decode an uploaded image with Pillow, applying EXIF rotation and safety caps.

    Returns (PIL.Image in RGB, (width, height) after any downscale).
    """
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError as exc:  # pragma: no cover - pillow is a hard dependency
        raise OcrError("The Pillow image library is not installed on the server.", status=503) from exc

    max_pixels = int(getattr(settings, "OCR_MAX_PIXELS", 40_000_000))
    Image.MAX_IMAGE_PIXELS = max_pixels
    try:
        img = Image.open(io.BytesIO(content))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise OcrError(
            "That file looks like an image but could not be read - it may be corrupt "
            "or truncated. Try re-saving or re-exporting it.",
            status=400,
        ) from exc
    except Exception as exc:  # DecompressionBombError and friends
        raise OcrError(f"That image is too large to process safely ({exc}).", status=413) from exc

    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    elif img.mode != "RGB":
        img = img.convert("RGB")

    max_side = int(getattr(settings, "OCR_MAX_SIDE", 2800))
    longest = max(img.size)
    if longest > max_side:
        scale = max_side / longest
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))))
    return img, img.size


def _png_bytes(img, max_side: int = 1600) -> bytes:
    longest = max(img.size)
    if longest > max_side:
        scale = max_side / longest
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


# ---- line -> block grouping ------------------------------------------------------

def _norm_box(box, size) -> list[float] | None:
    w, h = size
    if not box or len(box) != 4 or not (w and h):
        return None
    x1, y1, x2, y2 = (float(v) for v in box)
    clamp = lambda v: round(min(max(v, 0.0), 1.0), 4)
    out = [clamp(x1 / w), clamp(y1 / h), clamp(x2 / w), clamp(y2 / h)]
    return out if out[2] > out[0] and out[3] > out[1] else None


def lines_to_blocks(lines: list[dict], page: int, size) -> list[dict]:
    """Turn OCR lines into typed content blocks in correct reading order.

    Pipeline: filter noise → column segmentation (see services/layout.py) →
    paragraph grouping within each column → table detection / block typing.
    Falls back to plain top-to-bottom paragraphs when no confident structure
    is found. Each line: {"text": str, "box": [x1,y1,x2,y2] px, "score": float}.
    """
    clean = []
    for ln in lines or []:
        text = (ln.get("text") or "").strip()
        box = ln.get("box") or [0, 0, 0, 0]
        try:
            score = float(ln.get("score", 1.0))
        except (TypeError, ValueError):
            score = 1.0
        if text and score >= 0.30:
            clean.append({"text": text, "box": [float(v) for v in box]})
    if not clean:
        return []
    _, page_h = size
    page_h = page_h or 0

    heights = sorted(max(l["box"][3] - l["box"][1], 1.0) for l in clean)
    median_h = heights[len(heights) // 2] if heights else 0

    # Tables first: pull grid-like regions out before column segmentation,
    # otherwise a bordered table is chopped into per-column prose.
    regions, remaining = layout.extract_table_regions(clean, size)
    # Borderless tables have no grid lines; detect them by stable column
    # x-alignment and merge wrapped (multi-line) cells into one logical row.
    borderless, remaining = layout.extract_borderless_table_regions(remaining, size)
    regions.extend(borderless)
    segments = layout.segment_columns(remaining, size) if remaining else []
    seg_ranges = [(min(l["box"][1] for l in seg), max(l["box"][3] for l in seg)) for seg in segments]

    grouped: list[tuple[int, list[dict]]] = []
    for seg_idx, segment in enumerate(segments):
        grouped.extend((seg_idx, g) for g in layout.group_segment(segment, size))

    seg_blocks: dict[int, list[dict]] = {}
    prev_y2 = None
    prev_seg = None
    for idx, (seg_idx, group) in enumerate(grouped):
        if seg_idx != prev_seg:
            prev_y2 = None
            prev_seg = seg_idx
        x1 = min(l["box"][0] for l in group)
        y1 = min(l["box"][1] for l in group)
        x2 = max(l["box"][2] for l in group)
        y2 = max(l["box"][3] for l in group)
        height = max(y2 - y1, 1.0)
        text = "\n".join(l["text"] for l in group)
        box = _norm_box([x1, y1, x2, y2], size)
        prev_gap_frac = ((y1 - prev_y2) / page_h) if (prev_y2 is not None and page_h) else 0.0
        prev_y2 = y2

        rows = layout.detect_table(group) if len(group) >= 4 else None
        if rows:
            seg_blocks.setdefault(seg_idx, []).append(
                {"page": page, "type": "table", "text": "", "rows": rows, "box": box})
            continue
        title_like = bool(len(group) == 1 and median_h and height >= 1.6 * median_h
                          and len(text) <= 90 and page_h and y1 < 0.35 * page_h)
        # A signature sits just above the footer, so "last" also counts the
        # block before a bottom-margin footer block.
        is_last = idx == len(grouped) - 1
        if not is_last and idx == len(grouped) - 2 and page_h:
            last = grouped[-1][1]
            if min(l["box"][1] for l in last) >= 0.89 * page_h:
                is_last = True
        btype = layout.classify_block(
            text=text, n_lines=len(group), box_frac=box,
            page_h_frac_top=(y1 / page_h) if page_h else 0.0,
            is_last_on_page=is_last,
            prev_gap_frac=max(prev_gap_frac, 0.0), title_like=title_like,
        )
        seg_blocks.setdefault(seg_idx, []).append(
            {"page": page, "type": btype, "text": text, "rows": None, "box": box})

    # Interleave extracted tables: after every segment lying entirely above them.
    tables_by_pos: dict[int, list[dict]] = {}
    for region in regions:
        pos = sum(1 for _, seg_bottom in seg_ranges if seg_bottom <= region["box"][1] + 1)
        tables_by_pos.setdefault(pos, []).append({
            "page": page, "type": "table", "text": "", "rows": region["rows"],
            "box": _norm_box(region["box"], size),
        })

    blocks = []
    for seg_idx in range(len(segments) + 1):
        blocks.extend(tables_by_pos.get(seg_idx, []))
        blocks.extend(seg_blocks.get(seg_idx, []))
    return blocks


# ---- RapidOCR engine --------------------------------------------------------------

_engine_lock = threading.Lock()
_engine = None
_engine_failed = False


def rapidocr_available() -> bool:
    import importlib.util
    return importlib.util.find_spec("rapidocr") is not None


def _get_rapidocr():
    global _engine, _engine_failed
    if _engine is not None:
        return _engine
    if _engine_failed:
        return None
    with _engine_lock:
        if _engine is None and not _engine_failed:
            try:
                from rapidocr import RapidOCR
                _engine = RapidOCR()
            except Exception:
                logger.exception("RapidOCR engine failed to initialise")
                _engine_failed = True
    return _engine


def _rapidocr_lines(img, engine=None) -> list[dict]:
    """Run RapidOCR on a PIL image; normalise both the v3 and legacy result shapes."""
    engine = engine if engine is not None else _get_rapidocr()
    if engine is None:
        raise OcrError("RapidOCR is installed but failed to start. See server logs.", status=503)
    import numpy as np
    result = engine(np.asarray(img))
    return _normalise_rapidocr_result(result)


def _to_list(value) -> list:
    """None -> [], ndarray -> .tolist(), anything else iterable -> list()."""
    if value is None:
        return []
    if hasattr(value, "tolist"):
        return value.tolist()
    return list(value)


def _normalise_rapidocr_result(result) -> list[dict]:
    if result is None:
        return []
    # rapidocr >= 3: RapidOCROutput with .boxes/.txts/.scores attributes
    # (boxes/scores are numpy arrays - a plain `or []` bool check would raise).
    if hasattr(result, "txts") and hasattr(result, "boxes"):
        lines = []
        txts = _to_list(result.txts)
        boxes = _to_list(result.boxes)
        scores = _to_list(getattr(result, "scores", None))
        for i, text in enumerate(txts):
            box_pts = boxes[i] if i < len(boxes) else None
            if box_pts is None:
                continue
            xs = [float(p[0]) for p in box_pts]
            ys = [float(p[1]) for p in box_pts]
            lines.append({"text": str(text), "box": [min(xs), min(ys), max(xs), max(ys)],
                          "score": float(scores[i]) if i < len(scores) else 1.0})
        return lines
    # Legacy rapidocr-onnxruntime: [[box, text, score], ...] or (lines, elapse).
    items = result[0] if isinstance(result, tuple) else result
    lines = []
    for item in items or []:
        try:
            box_pts, text, score = item[0], item[1], float(item[2])
            xs = [float(p[0]) for p in box_pts]
            ys = [float(p[1]) for p in box_pts]
        except (TypeError, ValueError, IndexError):
            continue
        lines.append({"text": str(text), "box": [min(xs), min(ys), max(xs), max(ys)], "score": score})
    return lines


# ---- Tesseract engine --------------------------------------------------------------

def find_tesseract() -> str | None:
    configured = getattr(settings, "TESSERACT_CMD", "")
    candidates = [configured] if configured else []
    candidates.append(shutil.which("tesseract") or "")
    candidates += [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    for cand in candidates:
        if cand and shutil.os.path.isfile(cand):
            return cand
        if cand and shutil.which(cand):
            return shutil.which(cand)
    return None


def _tesseract_lines(img) -> list[dict]:
    exe = find_tesseract()
    if not exe:
        raise OcrError("Tesseract binary not found.", status=503)
    lang = getattr(settings, "TESSERACT_LANG", "eng") or "eng"
    try:
        proc = subprocess.run(
            [exe, "stdin", "stdout", "--psm", "6", "-l", lang, "tsv"],
            input=_png_bytes(img), capture_output=True, timeout=180, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrError(f"Tesseract failed to run: {exc}", status=502) from exc
    if proc.returncode != 0:
        raise OcrError("Tesseract could not read this image.", status=502)
    text = proc.stdout.decode("utf-8", "replace")
    rows = list(csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))
    grouped: dict[tuple, dict] = {}
    for row in rows:
        try:
            if int(row.get("level") or 0) != 5:
                continue
            conf = float(row.get("conf") or -1)
            word = (row.get("text") or "").strip()
            if conf < 30 or not word:
                continue
            key = (row.get("block_num"), row.get("par_num"), row.get("line_num"))
            x, y = float(row["left"]), float(row["top"])
            w, h = float(row["width"]), float(row["height"])
        except (TypeError, ValueError, KeyError):
            continue
        entry = grouped.setdefault(key, {"words": [], "box": [x, y, x + w, y + h]})
        entry["words"].append(word)
        entry["box"] = [min(entry["box"][0], x), min(entry["box"][1], y),
                        max(entry["box"][2], x + w), max(entry["box"][3], y + h)]
    return [{"text": " ".join(e["words"]), "box": e["box"], "score": 0.9} for e in grouped.values()]


# ---- vision engine -----------------------------------------------------------------

def _vision_blocks(img, page: int) -> tuple[list[dict], str]:
    text, model_used = ollama_llm.vision_transcribe(_png_bytes(img))
    return blocklib.blocks_from_markdown(text, page=page), model_used


# ---- orientation correction ----------------------------------------------------------
#
# A sideways/upside-down upload (common for phone photos and scans saved
# without EXIF) OCRs into scrambled line order: RapidOCR still *recognises*
# the text (its angle classifier flips crops), but line boxes come back
# portrait-oriented and reading order inverts. Confidence from the normal
# engine therefore cannot tell orientations apart. A dedicated probe engine
# with the angle classifier disabled can: upright text scores ~0.99 while
# upside-down text degrades to garbled low-confidence output, and 90/270
# rotations are betrayed by portrait line boxes. Probe at reduced size,
# rotate the full image once, then run the real engines on upright pixels.

_probe_engine = None
_probe_engine_failed = False
_ROTATIONS = (0, 90, 180, 270)


def _get_probe_engine():
    """RapidOCR instance with the 180-degree classifier disabled (see above)."""
    global _probe_engine, _probe_engine_failed
    if _probe_engine is not None:
        return _probe_engine
    if _probe_engine_failed:
        return None
    with _engine_lock:
        if _probe_engine is None and not _probe_engine_failed:
            try:
                from rapidocr import RapidOCR
                engine = RapidOCR()
                engine.use_cls = False
                _probe_engine = engine
            except Exception:
                logger.exception("Orientation probe engine failed to initialise")
                _probe_engine_failed = True
    return _probe_engine


def _rotation_transpose(degrees: int):
    from PIL import Image
    return {0: None, 90: Image.Transpose.ROTATE_90,
            180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[degrees]


def _orientation_quality(lines) -> float:
    """Score how upright OCR lines look: confidence x plausibility x landscape boxes."""
    valid = []
    for ln in lines or []:
        try:
            score = float(ln.get("score", 1.0))
        except (TypeError, ValueError):
            score = 1.0
        if (ln.get("text") or "").strip() and score >= 0.30:
            valid.append((ln["text"], score, ln.get("box") or [0, 0, 0, 0]))
    if not valid:
        return 0.0
    conf = sum(s for _, s, _ in valid) / len(valid)
    alpha = plausible = 0
    landscape = 0
    for text, _, box in valid:
        for tok in text.split():
            word = re.sub(r"[^A-Za-z]", "", tok)
            if len(word) >= 2:
                alpha += 1
                if re.search(r"[aeiouyAEIOUY]", word):
                    plausible += 1
        if (box[2] - box[0]) >= (box[3] - box[1]):
            landscape += 1
    plausible_ratio = (plausible / alpha) if alpha else 0.7
    landscape_ratio = landscape / len(valid)
    return conf * (0.35 + 0.65 * plausible_ratio) * (0.15 + 0.85 * landscape_ratio)


def _choose_rotation(qualities: dict) -> int:
    """Pick the best-scoring rotation; 0 wins unless another is clearly better."""
    best = max(_ROTATIONS, key=lambda d: qualities.get(d, 0.0))
    if best != 0 and qualities.get(best, 0.0) <= qualities.get(0, 0.0) * 1.15 + 0.02:
        return 0
    return best


def _correct_orientation(img, size, warnings: list[str]):
    """Rotate a sideways/upside-down image upright before OCR. Never raises."""
    try:
        if not rapidocr_available():
            return img, size
        probe_engine = _get_probe_engine()
        if probe_engine is None:
            return img, size
        probe = img
        longest = max(img.size)
        if longest > 1200:
            scale = 1200 / longest
            probe = img.resize((max(1, round(img.width * scale)),
                                max(1, round(img.height * scale))))
        qualities = {0: _orientation_quality(_rapidocr_lines(probe, engine=probe_engine))}
        if qualities[0] >= 0.72:
            return img, size
        for degrees in (90, 180, 270):
            candidate = probe.transpose(_rotation_transpose(degrees))
            qualities[degrees] = _orientation_quality(
                _rapidocr_lines(candidate, engine=probe_engine))
        chosen = _choose_rotation(qualities)
        if chosen == 0:
            return img, size
        img = img.transpose(_rotation_transpose(chosen))
        warnings.append(
            f"The image appeared rotated {chosen} degrees; it was corrected before reading.")
        logger.info("Orientation correction: rotated image by %d degrees", chosen)
        return img, img.size
    except Exception:
        logger.exception("Orientation detection failed; continuing with the image as-is")
        return img, size


# ---- per-image dispatch --------------------------------------------------------------

def _ocr_image(img, size, page: int, engine: str, warnings: list[str]) -> tuple[list[dict], str]:
    """OCR one prepared image. Returns (blocks, engine_used).

    In auto mode engines are tried in order; an engine that *ran* but found
    nothing still counts, so later (slow) engines are only a fallback for
    engines that could not run or found nothing at all.
    """
    img, size = _correct_orientation(img, size, warnings)
    attempts: list[str] = []

    def try_rapidocr():
        if not rapidocr_available():
            raise OcrError("RapidOCR is not installed (pip install rapidocr).", status=503)
        lines = _rapidocr_lines(img)
        return lines_to_blocks(lines, page, size), "rapidocr"

    def try_tesseract():
        if not find_tesseract():
            raise OcrError("Tesseract is not installed.", status=503)
        lines = _tesseract_lines(img)
        return lines_to_blocks(lines, page, size), "tesseract"

    def try_vision():
        blocks, model_used = _vision_blocks(img, page)
        return blocks, f"vision:{model_used}"

    def try_somark():
        raise OcrError("SoMark only reads whole files; use it via OCR_ENGINE=somark on the upload.", status=503)

    table = {"rapidocr": try_rapidocr, "tesseract": try_tesseract, "vision": try_vision, "somark": try_somark}
    if engine in table and engine != "auto":
        try:
            blocks, used = table[engine]()
        except ollama_llm.OllamaError as exc:
            raise OcrError(exc.message, status=exc.status) from exc
        except OcrError:
            raise
        except Exception as exc:
            logger.exception("OCR engine %s crashed", engine)
            raise OcrError(f"The '{engine}' OCR engine failed unexpectedly on this file. See server logs.", status=502) from exc
        return blocks, used

    last_unavailable: OcrError | None = None
    ran_any = False
    for name in ("rapidocr", "tesseract", "vision"):
        # Vision in auto mode is a last resort for when no local engine could
        # run at all. It is minutes-slow, so it never runs merely because a
        # working engine found no text (that would punish every blank photo);
        # selecting OCR_ENGINE=vision (or engine=vision on the upload) forces it.
        if name == "vision" and ran_any:
            break
        try:
            blocks, used = table[name]()
        except ollama_llm.OllamaError as exc:
            attempts.append(f"{name}: {exc.message}")
            last_unavailable = OcrError(exc.message, status=exc.status)
            if exc.status == 503:
                continue
            ran_any = True
            continue
        except OcrError as exc:
            attempts.append(f"{name}: {exc.message}")
            if exc.status == 503:
                last_unavailable = exc
                continue
            ran_any = True
            continue
        except Exception as exc:  # an engine bug must not 500 the whole upload
            logger.exception("OCR engine %s crashed", name)
            attempts.append(f"{name}: crashed ({exc.__class__.__name__})")
            ran_any = True
            continue
        ran_any = True
        if blocks:
            return blocks, used
    if ran_any:
        return [], "local"
    detail = " ".join(attempts)
    raise OcrError(
        "No local OCR engine is available. Install RapidOCR with "
        "`pip install rapidocr` (see LOCAL_SETUP.md), install Tesseract, "
        "or start Ollama with a vision model such as gemma4:12b."
        + (f" Details: {detail}" if detail else ""),
        status=503,
    ) from last_unavailable


# ---- PDF handling ----------------------------------------------------------------------

def _pdf_blocks(content: bytes, engine: str, warnings: list[str]) -> tuple[list[dict], int, str]:
    try:
        try:
            import pymupdf as fitz  # current name; the `fitz` alias is deprecated
        except ImportError:
            import fitz
    except ImportError as exc:
        raise OcrError("PyMuPDF is not installed, so PDFs cannot be read (pip install pymupdf).", status=503) from exc
    try:
        doc = fitz.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise OcrError("That PDF could not be opened - it may be corrupt or truncated.", status=400) from exc
    try:
        if doc.needs_pass:
            raise OcrError("That PDF is password-protected. Remove the password and try again.", status=400)
        total_pages = len(doc)
        if total_pages == 0:
            raise OcrError("That PDF has no pages.", status=400)
        cap = int(getattr(settings, "MAX_PDF_PAGES", 20))
        if total_pages > cap:
            warnings.append(f"This PDF has {total_pages} pages; only the first {cap} were read.")
        blocks: list[dict] = []
        engines_used: set[str] = set()
        for page_no in range(min(total_pages, cap)):
            page = doc[page_no]
            page_blocks, used = _pdf_page_blocks(page, page_no + 1, engine, warnings)
            blocks.extend(page_blocks)
            engines_used.add(used)
        engine_label = "+".join(sorted(engines_used)) or "pdf-text"
        return blocks, min(total_pages, cap), engine_label
    finally:
        doc.close()


def _render_pdf_page(page, fitz) -> object:
    """Render a PDF page to a PIL RGB image at OCR resolution (200 dpi capped)."""
    max_side = int(getattr(settings, "OCR_MAX_SIDE", 2800))
    rect = page.rect
    zoom = 200 / 72.0
    longest_pt = max(rect.width, rect.height) or 1.0
    zoom = min(zoom, max_side / longest_pt) if longest_pt else zoom
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
    from PIL import Image
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _pdf_page_blocks(page, page_no: int, engine: str, warnings: list[str]) -> tuple[list[dict], str]:
    """Digital pages give their embedded text; scanned pages are rendered and OCR'd."""
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover - older PyMuPDF naming
        import fitz
    rect = page.rect
    text_blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
    total_chars = sum(len(b[4]) for b in text_blocks)
    if text_blocks and total_chars >= 40:
        # Line-level extraction: get_text("blocks") merges same-band columns
        # into one block, which would scramble two-column PDFs. Lines feed the
        # same column-aware pipeline as OCR output.
        lines = []
        for block in page.get_text("dict").get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
                bbox = line.get("bbox")
                if text and bbox:
                    lines.append({"text": text, "box": [float(v) for v in bbox]})
        if lines:
            return lines_to_blocks(lines, page_no, (rect.width, rect.height)), "pdf-text"

    # Scanned page: render at a sane resolution and OCR the image.
    try:
        img = _render_pdf_page(page, fitz)
    except Exception as exc:
        raise OcrError(f"Page {page_no} of this PDF could not be rendered ({exc}).", status=400) from exc
    blocks, used = _ocr_image(img, img.size, page_no, engine, warnings)
    return blocks, used


# ---- deep-structure (vision) merge + learned dictionary ------------------------------

def _apply_learned(blocks: list[dict]) -> list[dict]:
    """Apply the correction dictionary learned from user edits (best-effort)."""
    try:
        from . import corrections
        pairs = corrections.dictionary_pairs()
    except Exception:
        logger.warning("Learned dictionary unavailable; skipping", exc_info=True)
        return blocks
    if not pairs:
        return blocks
    return corrections.apply_to_blocks(blocks, pairs)


def _block_plain_text(b: dict) -> str:
    if b.get("rows"):
        return " ".join(str(c) for row in b["rows"] for c in row)
    return str(b.get("text") or "")


def _merge_deep_page(deterministic: list[dict], vision_blocks: list[dict], page: int) -> list[dict]:
    """Take the vision model's sequence/types/tables; borrow boxes from the
    deterministic blocks by best text match (each deterministic block used once)."""
    import difflib
    det = [b for b in deterministic if b.get("page") == page]
    used: set[int] = set()
    merged = []
    for vb in vision_blocks:
        nb = dict(vb)
        vtext = " ".join(_block_plain_text(nb).lower().split())
        best_i, best_ratio = None, 0.0
        for i, db in enumerate(det):
            if i in used:
                continue
            dtext = " ".join(_block_plain_text(db).lower().split())
            if not vtext or not dtext:
                continue
            ratio = difflib.SequenceMatcher(None, vtext, dtext).ratio()
            if vtext in dtext or dtext in vtext:
                ratio = max(ratio, 0.85)
            if ratio > best_ratio:
                best_i, best_ratio = i, ratio
        if best_i is not None and best_ratio >= 0.5:
            nb["box"] = det[best_i].get("box")
            used.add(best_i)
        merged.append(nb)
    return merged


def _deep_merge(blocks, page_count, kind, content, img, warnings) -> tuple[list[dict], str]:
    """Replace per-page blocks with vision-structured ones. Raises OcrError on failure;
    the caller keeps the deterministic result and records a warning."""
    if kind == "image":
        vblocks, model_used = _vision_blocks(img, 1)
        return _merge_deep_page(blocks, vblocks, 1), f"vision-deep:{model_used}"
    # PDF: re-open, render each processed page, structure it.
    try:
        import pymupdf as fitz
    except ImportError:  # pragma: no cover
        import fitz
    doc = fitz.open(stream=content, filetype="pdf")
    try:
        merged: list[dict] = []
        models = []
        for page_no in range(1, page_count + 1):
            page_img = _render_pdf_page(doc[page_no - 1], fitz)
            vblocks, model_used = _vision_blocks(page_img, page_no)
            merged.extend(_merge_deep_page(blocks, vblocks, page_no))
            models.append(model_used)
        return merged, "vision-deep:" + "+".join(sorted(set(models)))
    finally:
        doc.close()


# ---- entry point -----------------------------------------------------------------------

def parse_file(filename: str, content: bytes, content_type: str | None = None,
               engine_override: str | None = None, structure_override: str | None = None) -> dict:
    """Parse an upload locally. Returns {blocks, page_count, engine, warnings, format}.

    Raises OcrError (with a user-facing status) for unreadable files and for
    missing engines. A readable file with no text returns blocks=[] plus a
    warning instead of raising.
    """
    info = filetypes.describe(content)
    if info is None:
        raise OcrError(f"Unsupported file type. {filetypes.SUPPORTED_HINT}", status=415)

    engine = ((engine_override or getattr(settings, "OCR_ENGINE", "auto")) or "auto").lower()
    structure = (structure_override or "auto").lower()
    warnings: list[str] = []

    def finish(result: dict) -> dict:
        result["blocks"] = _apply_learned(result["blocks"])
        return result

    if engine == "somark":
        from . import somark
        try:
            resp = somark.parse_file(filename, content, info["content_type"])
            blocks, page_count = blocklib.extract_blocks(resp)
        except somark.SomarkError as exc:
            raise OcrError(str(exc), status=502) from exc
        return finish({"blocks": blocks, "page_count": page_count, "engine": "somark",
                       "warnings": warnings, "format": info["format"]})

    if engine not in ("auto", "rapidocr", "tesseract", "vision"):
        warnings.append(f"Unknown OCR_ENGINE '{engine}'; using 'auto'.")
        engine = "auto"

    img = None
    if info["kind"] == "pdf":
        blocks, page_count, used = _pdf_blocks(content, engine, warnings)
    else:
        img, size = _load_image(content)
        blocks, used = _ocr_image(img, size, 1, engine, warnings)
        page_count = 1

    if structure == "deep" and engine != "vision" and blocks:
        try:
            blocks, deep_label = _deep_merge(blocks, page_count, info["kind"], content, img, warnings)
            used = f"{used}+{deep_label}"
        except (OcrError, ollama_llm.OllamaError) as exc:
            message = getattr(exc, "message", str(exc))
            warnings.append(f"Deep layout (vision) could not be applied: {message} Showing the standard result.")
        except Exception:
            logger.exception("Deep-structure merge failed; keeping deterministic blocks")
            warnings.append("Deep layout (vision) failed unexpectedly. Showing the standard result.")

    if not blocks:
        warnings.append("No text could be found in this file. The image may be blank, "
                        "too blurry, or the text too small/faint - try a clearer scan or photo.")
    return finish({"blocks": blocks, "page_count": page_count, "engine": used,
                   "warnings": warnings, "format": info["format"]})


def engine_status() -> dict:
    """Cheap availability probe for /api/health (no model loading)."""
    return {
        "rapidocr_installed": rapidocr_available(),
        "tesseract_path": find_tesseract(),
    }
