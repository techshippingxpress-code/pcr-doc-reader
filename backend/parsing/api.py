"""FastAPI routes for the document reader. Mounted by config/asgi.py.

Routes are plain `def` (not `async def`) on purpose: they use the synchronous Django ORM
and blocking OCR/LLM calls, so FastAPI runs them in its threadpool.
"""

import logging
from urllib.parse import quote

from django.conf import settings
from django.core.files.base import ContentFile
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from .models import CorrectionEvent, DictionaryEntry, Document
from .schemas import DocumentOut, DocumentSummary, DocumentUpdate, LlmOut, LlmRequest, ExtractOut, TextProcessIn, TextProcessOut, Block as BlockSchema
from .services import blocks as blocklib
from .services import corrections, filetypes, insights, local_ocr, ollama_llm

logger = logging.getLogger(__name__)

app = FastAPI(title="Document Reader API (local)", version="0.3.0", docs_url="/api/docs",
              openapi_url="/api/openapi.json")

ALLOWED_ENGINES = {"auto", "rapidocr", "tesseract", "vision", "somark"}
ALLOWED_STRUCTURES = {"auto", "deep"}


def _out(doc: Document) -> dict:
    return DocumentOut(
        id=doc.id, original_filename=doc.original_filename, content_type=doc.content_type,
        has_file=bool(doc.file), page_count=doc.page_count, ocr_engine=doc.ocr_engine or "",
        blocks=doc.blocks, insights=doc.insights, needs_review=doc.needs_review,
        created_at=doc.created_at.isoformat(),
    ).model_dump()


def _get_or_404(doc_id: int) -> Document:
    try:
        return Document.objects.get(pk=doc_id)
    except Document.DoesNotExist:
        raise HTTPException(404, "Document not found")


def _attachment(doc: Document, ext: str) -> dict:
    stem = (doc.original_filename.rsplit(".", 1)[0] or f"document-{doc.id}")[:80]
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(stem)}.{ext}"}


def _doc_insights(blocks: list[dict], warnings: list[str]) -> list[dict]:
    found = insights.compute_insights(blocks)
    if warnings:
        found.append({"kind": "warning", "block_index": -1, "bad_rows": [],
                      "items_sum": 0, "printed_total": None, "warnings": list(warnings)})
    return found


@app.get("/api/health")
def health():
    """Liveness plus what this machine can actually do (checked, not assumed)."""
    status = local_ocr.engine_status()
    try:
        models = ollama_llm.list_models(timeout=3.0)
        ollama = {
            "reachable": True,
            "models": models,
            "text_model": next((m["name"] for m in models if m["name"] == settings.OLLAMA_TEXT_MODEL), None),
            "vision_model": next((m["name"] for m in models if m["name"] == settings.OLLAMA_VISION_MODEL), None),
        }
    except ollama_llm.OllamaError:
        ollama = {"reachable": False, "models": [], "text_model": None, "vision_model": None}
    any_ocr = bool(status["rapidocr_installed"] or status["tesseract_path"]
                   or ollama["reachable"] or settings.SOMARK_API_KEY)
    return {
        "status": "ok",
        "ocr_configured": any_ocr,  # legacy field kept for older frontends
        "ocr_ready": any_ocr,
        "ocr_engine": getattr(settings, "OCR_ENGINE", "auto"),
        "rapidocr_installed": status["rapidocr_installed"],
        "tesseract_path": status["tesseract_path"],
        "somark_configured": bool(settings.SOMARK_API_KEY),
        "ollama": ollama,
    }


@app.get("/api/llm/models")
def llm_models():
    try:
        models = ollama_llm.list_models(timeout=5.0)
    except ollama_llm.OllamaError as exc:
        raise HTTPException(exc.status, exc.message)
    return {"models": models, "text_default": settings.OLLAMA_TEXT_MODEL,
            "vision_default": settings.OLLAMA_VISION_MODEL}


@app.post("/api/documents/parse", response_model=DocumentOut, status_code=201)
def parse_document(file: UploadFile = File(...), engine: str | None = Form(default=None),
                   structure: str | None = Form(default=None)):
    if engine is not None and engine.lower() not in ALLOWED_ENGINES:
        raise HTTPException(422, f"Unknown engine '{engine}'. Use one of: {', '.join(sorted(ALLOWED_ENGINES))}.")
    if structure is not None and structure.lower() not in ALLOWED_STRUCTURES:
        raise HTTPException(422, f"Unknown structure '{structure}'. Use one of: {', '.join(sorted(ALLOWED_STRUCTURES))}.")

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    content = file.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(413, f"File too large (max {settings.MAX_UPLOAD_MB} MB)")
    if not content:
        raise HTTPException(400, "Empty file")

    info = filetypes.describe(content)
    if info is None:
        raise HTTPException(415, f"Unsupported file type. {filetypes.SUPPORTED_HINT}")

    try:
        result = local_ocr.parse_file(file.filename or "upload", content, info["content_type"],
                                      engine_override=engine, structure_override=structure)
    except local_ocr.OcrError as exc:
        raise HTTPException(exc.status, exc.message)
    except ollama_llm.OllamaError as exc:  # pragma: no cover - converted in service layer
        raise HTTPException(exc.status, exc.message)
    except Exception:
        logger.exception("Unexpected OCR failure for upload %r", file.filename)
        raise HTTPException(502, "OCR failed unexpectedly on this file. If it keeps happening, try another engine (engine=vision) or re-export the file.")

    doc = Document.objects.create(
        original_filename=(file.filename or "")[:255],
        content_type=info["content_type"],
        page_count=result["page_count"],
        ocr_engine=result["engine"],
        blocks=result["blocks"],
        insights=_doc_insights(result["blocks"], result["warnings"]),
        raw_response={"engine": result["engine"], "format": result["format"],
                      "warnings": result["warnings"]},
    )
    try:
        doc.file.save(f"upload{info['extension']}", ContentFile(content), save=True)
    except Exception:
        logger.exception("Failed to store upload for document %s", doc.id)
        doc.delete()
        raise HTTPException(500, "The document was read but could not be stored. Check disk space and try again.")
    return _out(doc)


@app.get("/api/documents", response_model=list[DocumentSummary])
def list_documents(limit: int = 50):
    limit = max(1, min(limit, 200))
    return [
        {"id": d.id, "original_filename": d.original_filename, "page_count": d.page_count,
         "snippet": d.snippet, "needs_review": d.needs_review, "created_at": d.created_at.isoformat()}
        for d in Document.objects.all()[:limit]
    ]


@app.get("/api/documents/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: int):
    return _out(_get_or_404(doc_id))


@app.put("/api/documents/{doc_id}", response_model=DocumentOut)
def update_document(doc_id: int, payload: DocumentUpdate):
    """Save manual corrections, capture them as learning data, refresh checks."""
    doc = _get_or_404(doc_id)
    before_blocks = doc.blocks
    new_blocks = [b.model_dump() for b in payload.blocks]
    if new_blocks != before_blocks:
        try:
            corrections.record_correction(doc, before_blocks, new_blocks)
        except Exception:
            logger.exception("Failed to record correction for document %s (save continues)", doc.id)
    doc.blocks = new_blocks
    # Keep earlier warnings (e.g. truncated PDF) across edits; recompute checks.
    prior = [i for i in (doc.insights or []) if i.get("kind") == "warning"]
    doc.insights = insights.compute_insights(doc.blocks) + prior
    doc.save(update_fields=["blocks", "insights"])
    return _out(doc)


@app.get("/api/corrections/dictionary")
def list_dictionary():
    """Learned word fixes (applied automatically once seen in >=2 edit sessions)."""
    return [
        {"id": e.id, "wrong": e.wrong, "right": e.right, "count": e.count,
         "auto_applies": e.count >= corrections.MIN_COUNT}
        for e in DictionaryEntry.objects.all()[:500]
    ]


@app.delete("/api/corrections/dictionary/{entry_id}", status_code=204)
def delete_dictionary_entry(entry_id: int):
    try:
        DictionaryEntry.objects.get(pk=entry_id).delete()
    except DictionaryEntry.DoesNotExist:
        raise HTTPException(404, "Dictionary entry not found")
    return Response(status_code=204)


@app.delete("/api/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int):
    doc = _get_or_404(doc_id)
    if doc.file:
        try:
            doc.file.delete(save=False)
        except Exception:
            logger.warning("Failed to delete stored file for document %s", doc.id, exc_info=True)
    doc.delete()
    return Response(status_code=204)


@app.get("/api/documents/{doc_id}/file")
def get_original_file(doc_id: int):
    """The original upload, shown next to the extracted content."""
    doc = _get_or_404(doc_id)
    if not doc.file:
        raise HTTPException(404, "The original file was not saved for this document")
    return FileResponse(doc.file.path, media_type=doc.content_type or "application/octet-stream",
                        content_disposition_type="inline",
                        headers={"X-Content-Type-Options": "nosniff"})


@app.post("/api/documents/{doc_id}/llm", response_model=LlmOut)
def document_llm(doc_id: int, payload: LlmRequest):
    """Clean up, summarise or ask about a document using a local Ollama model.

    The LLM never modifies the stored document; its output is a side result
    the user may copy. If Ollama is unreachable this returns 503 with the raw
    OCR text untouched (nothing is lost).
    """
    doc = _get_or_404(doc_id)
    text = blocklib.to_text(doc.blocks).strip()
    if not text:
        raise HTTPException(422, "This document has no extracted text for the LLM to work on.")
    if payload.action == "ask" and not (payload.question or "").strip():
        raise HTTPException(422, "action 'ask' needs a 'question'.")
    guardrail = "llm"
    try:
        if payload.action == "clean":
            try:
                examples = corrections.recent_examples()
                pairs = corrections.dictionary_pairs()
            except Exception:
                examples, pairs = [], []
            out, used, truncated, guardrail = ollama_llm.clean_text(
                text, model=payload.model, examples=examples, dictionary_pairs=pairs)
        elif payload.action == "summarize":
            out, used, truncated = ollama_llm.summarize(text, model=payload.model)
        else:
            out, used, truncated = ollama_llm.ask_about(text, payload.question.strip(), model=payload.model)
    except ollama_llm.OllamaError as exc:
        raise HTTPException(exc.status, exc.message)
    return LlmOut(action=payload.action, model=used, text=out, truncated=truncated, guardrail=guardrail)


@app.get("/api/documents/{doc_id}/export")
def export_document(doc_id: int, format: str = "md"):
    doc = _get_or_404(doc_id)
    if format == "json":
        return JSONResponse(_out(doc), headers=_attachment(doc, "json"))
    if format == "md":
        return Response(blocklib.to_markdown(doc.blocks), media_type="text/markdown; charset=utf-8",
                        headers=_attachment(doc, "md"))
    if format == "txt":
        return Response(blocklib.to_text(doc.blocks), media_type="text/plain; charset=utf-8",
                        headers=_attachment(doc, "txt"))
    if format == "csv":
        data = blocklib.tables_to_csv(doc.blocks)
        if data is None:
            raise HTTPException(404, "This document has no tables")
        # utf-8-sig so Excel opens it correctly
        return Response(data.encode("utf-8-sig"), media_type="text/csv", headers=_attachment(doc, "csv"))
    raise HTTPException(400, "format must be one of: md, txt, csv, json")


# ---- stateless external API endpoints --------------------------------------------
#
# These endpoints process images/text directly without storing documents.
# They are intended for API integration use cases.

@app.post("/api/extract", response_model=ExtractOut)
def extract_text(file: UploadFile = File(...), engine: str | None = Form(default=None),
                       structure: str | None = Form(default=None)):
    """Upload an image/PDF and get extracted text/blocks without saving a document.

    Returns plain text + structured blocks. Accepts the same engine/structure
    options as /api/documents/parse but never writes to the database.
    """
    if engine is not None and engine.lower() not in ALLOWED_ENGINES:
        raise HTTPException(422, f"Unknown engine '{engine}'. Use one of: {', '.join(sorted(ALLOWED_ENGINES))}.")
    if structure is not None and structure.lower() not in ALLOWED_STRUCTURES:
        raise HTTPException(422, f"Unknown structure '{structure}'. Use one of: {', '.join(sorted(ALLOWED_STRUCTURES))}.")

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    content = file.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(413, f"File too large (max {settings.MAX_UPLOAD_MB} MB)")
    if not content:
        raise HTTPException(400, "Empty file")

    info = filetypes.describe(content)
    if info is None:
        raise HTTPException(415, f"Unsupported file type. {filetypes.SUPPORTED_HINT}")

    try:
        result = local_ocr.parse_file(file.filename or "upload", content, info["content_type"],
                                      engine_override=engine, structure_override=structure)
    except local_ocr.OcrError as exc:
        raise HTTPException(exc.status, exc.message)
    except ollama_llm.OllamaError as exc:
        raise HTTPException(exc.status, exc.message)
    except Exception:
        logger.exception("Unexpected OCR failure for extract upload %r", file.filename)
        raise HTTPException(502, "OCR failed unexpectedly on this file. If it keeps happening, try another engine (engine=vision) or re-export the file.")

    text = blocklib.to_text(result["blocks"]).strip()
    return ExtractOut(
        text=text,
        blocks=[BlockSchema(**b) for b in result["blocks"]],
        engine=result["engine"],
        page_count=result["page_count"],
        warnings=result["warnings"],
    )


@app.post("/api/clean", response_model=TextProcessOut)
def clean_text(payload: TextProcessIn):
    """Clean up raw OCR text using the local LLM (same guardrails as document LLM)."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(400, "Input text is empty")
    try:
        examples = corrections.recent_examples()
        pairs = corrections.dictionary_pairs()
    except Exception:
        examples, pairs = [], []
    out, used, truncated, guardrail = ollama_llm.clean_text(
        text, model=payload.model, examples=examples, dictionary_pairs=pairs)
    return TextProcessOut(text=out, model=used, truncated=truncated, guardrail=guardrail)


@app.post("/api/summarize", response_model=TextProcessOut)
def summarize_text(payload: TextProcessIn):
    """Summarize text using the local LLM."""
    text = payload.text.strip()
    if not text:
        raise HTTPException(400, "Input text is empty")
    out, used, truncated = ollama_llm.summarize(text, model=payload.model)
    return TextProcessOut(text=out, model=used, truncated=truncated, guardrail="llm")
