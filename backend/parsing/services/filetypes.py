"""Content sniffing by magic bytes.

The browser-supplied ``Content-Type`` of an upload is a claim, not a fact, so
every upload is classified by its actual leading bytes before it is stored or
sent to an OCR engine. Pure functions, no Django.
"""

# (content_type, extension, kind) keyed by sniffed format name.
FORMATS = {
    "png": ("image/png", ".png", "image"),
    "jpeg": ("image/jpeg", ".jpg", "image"),
    "gif": ("image/gif", ".gif", "image"),
    "webp": ("image/webp", ".webp", "image"),
    "bmp": ("image/bmp", ".bmp", "image"),
    "tiff": ("image/tiff", ".tiff", "image"),
    "pdf": ("application/pdf", ".pdf", "pdf"),
}

SUPPORTED_HINT = "Supported files: PNG, JPEG, WebP, GIF, BMP, TIFF images and PDF."


def sniff(content: bytes) -> str | None:
    """Return the format name ('png', 'pdf', ...) from magic bytes, or None."""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    if content.startswith(b"BM"):
        return "bmp"
    if content.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    # PDFs officially allow junk before %PDF-, but cap the search window.
    if content[:1024].find(b"%PDF-") >= 0:
        return "pdf"
    return None


def describe(content: bytes) -> dict | None:
    """Sniffed format details as a dict, or None when unsupported/unknown."""
    fmt = sniff(content)
    if fmt is None:
        return None
    content_type, ext, kind = FORMATS[fmt]
    return {"format": fmt, "content_type": content_type, "extension": ext, "kind": kind}
