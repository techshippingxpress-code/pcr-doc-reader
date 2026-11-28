"""Thin client for the SoMark sync parse API (https://docs.somark.ai/en/api-reference)."""

import json

import requests
from django.conf import settings


class SomarkError(Exception):
    pass


ELEMENT_FORMATS = {"image": "url", "formula": "latex", "table": "html", "cs": "image"}
FEATURE_CONFIG = {
    "enable_text_cross_page": False,
    "enable_table_cross_page": False,
    "enable_title_level_recognition": False,
    "enable_inline_image": False,
    "enable_table_image": True,
    "enable_image_understanding": True,
    "enable_image_ocr": True,
    "keep_header_footer": True,
}


def parse_file(filename: str, content: bytes, content_type: str | None = None) -> dict:
    """Send an image/PDF to SoMark and return the decoded JSON response."""
    if not settings.SOMARK_API_KEY:
        raise SomarkError("SOMARK_API_KEY is not configured on the server.")

    data = {
        "output_formats": ["markdown", "json"],
        "api_key": settings.SOMARK_API_KEY,
        "element_formats": json.dumps(ELEMENT_FORMATS),
        "feature_config": json.dumps(FEATURE_CONFIG),
    }
    try:
        resp = requests.post(
            settings.SOMARK_URL,
            data=data,
            files={"file": (filename, content, content_type or "application/octet-stream")},
            timeout=settings.SOMARK_TIMEOUT,
        )
        body = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise SomarkError(f"SoMark request failed: {exc.__class__.__name__}") from exc

    if body.get("code") != 0:
        raise SomarkError(f"SoMark error {body.get('code')}: {body.get('message')}")
    return body
