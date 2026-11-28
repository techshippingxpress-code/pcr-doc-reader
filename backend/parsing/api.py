"""FastAPI routes for the document reader. Mounted by config/asgi.py.

Routes are plain `def` (not `async def`) on purpose: they use the synchronous Django ORM
and `requests`, so FastAPI runs them in its threadpool.
"""

from urllib.parse import quote

from django.conf import settings
from django.core.files.base import ContentFile
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from .models import Document
from .schemas import DocumentOut, DocumentSummary, DocumentUpdate
from .services import blocks as blocklib
from .services import insights, somark

app = FastAPI(title="Document Reader API", version="0.2.0", docs_url="/api/docs",
              openapi_url="/api/openapi.json")

ALLOWED_TYPES = {
    "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif",
    "image/bmp": ".bmp", "image/tiff": ".tiff", "application/pdf": ".pdf",
}


def _out(doc: Document) -> dict:
    return DocumentOut(
        id=doc.id, original_filename=doc.original_filename, content_type=doc.content_type,
        has_file=bool(doc.file), page_count=doc.page_count,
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


@app.get("/api/health")
def health():
    return {"status": "ok", "ocr_configured": bool(settings.SOMARK_API_KEY)}


@app.post("/api/documents/parse", response_model=DocumentOut, status_code=201)
def parse_document(file: UploadFile = File(...)):
    if file.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, f"Unsupported file type: {file.content_type}")

    max_bytes = settings.MAX_UPLOAD_MB * 1024 * 1024
    content = file.file.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise HTTPException(413, f"File too large (max {settings.MAX_UPLOAD_MB} MB)")
    if not content:
        raise HTTPException(400, "Empty file")

    try:
        resp = somark.parse_file(file.filename or "upload", content, file.content_type)
        blocks, page_count = blocklib.extract_blocks(resp)
    except somark.SomarkError as exc:
        raise HTTPException(502, str(exc))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(502, "Unexpected response format from the OCR service")

    doc = Document.objects.create(
        original_filename=(file.filename or "")[:255], content_type=file.content_type or "",
        page_count=page_count, blocks=blocks, insights=insights.compute_insights(blocks),
        raw_response=resp,
    )
    doc.file.save(f"upload{ALLOWED_TYPES[file.content_type]}", ContentFile(content), save=True)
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
    """Save manual corrections to the extracted content and refresh the extra checks."""
    doc = _get_or_404(doc_id)
    doc.blocks = [b.model_dump() for b in payload.blocks]
    doc.insights = insights.compute_insights(doc.blocks)
    doc.save(update_fields=["blocks", "insights"])
    return _out(doc)


@app.delete("/api/documents/{doc_id}", status_code=204)
def delete_document(doc_id: int):
    doc = _get_or_404(doc_id)
    if doc.file:
        doc.file.delete(save=False)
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
