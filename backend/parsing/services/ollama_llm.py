"""Local LLM access through Ollama (https://ollama.com), stdlib HTTP only.

All of OCR reading works without this module. It powers the optional extras:
cleaning up OCR text, summarising a document, answering a question about it,
and (as a fallback OCR engine) transcribing an image with a vision model.

Failure policy: never raise a bare urllib exception or an opaque 500. Every
failure becomes an :class:`OllamaError` carrying an HTTP status and a message
a non-technical user can act on ("start Ollama", "pull model X", ...).
"""

import json
import re
import urllib.error
import urllib.request
from collections import Counter

from django.conf import settings

# Preference order when the user has not picked a model explicitly. These are
# fallbacks only; an explicitly requested-but-missing model is an error, never
# a silent substitution. Vision preference puts gemma4 first because it is the
# most widely reliable vision runner in Ollama releases around this writing;
# qwen3.5 vision is an excellent second choice on healthy installs.
TEXT_PREFERENCE = ["qwen3:1.7b", "qwen2.5:3b", "gemma4:12b", "qwen3.5:4b", "qwen3.8:27b"]
VISION_PREFERENCE = ["gemma4:12b", "qwen3.5:4b", "qwen3.8:27b"]

_VISION_NAME_HINTS = ("gemma3", "gemma4", "vision", "-vl", "llava", "pixtral", "qwen3.5", "qwen3-vl", "moondream")

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)
_NUMBER_RE = re.compile(r"\d[\d,]*\.?\d*")
_CAPITALIZED_RE = re.compile(r"\b[A-Z][A-Za-z']+\b")


class OllamaError(Exception):
    """A user-facing Ollama failure with the HTTP status the API should return."""

    def __init__(self, message: str, status: int = 503):
        super().__init__(message)
        self.message = message
        self.status = status


def _base() -> str:
    return (getattr(settings, "OLLAMA_BASE_URL", "http://localhost:11434") or "http://localhost:11434").rstrip("/")


def _request(path: str, payload: dict | None, timeout: float) -> dict:
    url = _base() + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:  # Ollama answered, with an error payload
        detail = ""
        try:
            detail = json.loads(exc.read().decode("utf-8", "replace")).get("error", "")
        except Exception:
            detail = ""
        hint = _http_hint(exc.code, detail)
        raise OllamaError(hint, status=_http_status(exc.code)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OllamaError(
            f"Cannot reach Ollama at {_base()}. Is Ollama running? "
            "Start the Ollama app (or run `ollama serve`), then try again.",
            status=503,
        ) from exc
    try:
        return json.loads(body)
    except ValueError as exc:
        raise OllamaError("Ollama returned an unreadable response.", status=502) from exc


def _http_status(code: int) -> int:
    if code == 404:
        return 503  # usually "model not found" on a healthy server
    if code == 500:
        return 502  # runner crash etc. - the model failed, not the request
    return 502


def _http_hint(code: int, detail: str) -> str:
    detail = (detail or "")[:300]
    if code == 404 and "model" in detail.lower():
        return f"That model is not installed in Ollama. Install it with: ollama pull <model>. ({detail})"
    if code == 500:
        return (
            "Ollama's model runner failed (HTTP 500). This can happen with some "
            f"vision models on some machines. ({detail or 'no details'})"
        )
    return f"Ollama error (HTTP {code}): {detail or 'unexpected response'}"


# ---- model discovery ---------------------------------------------------------

def _is_vision(model: dict) -> bool:
    caps = model.get("capabilities") or []
    if caps:
        return "vision" in caps
    name = (model.get("name") or "").lower()
    return any(h in name for h in _VISION_NAME_HINTS)


def list_models(timeout: float = 5.0) -> list[dict]:
    """Installed Ollama models as [{name, vision, size}], or OllamaError."""
    try:
        body = _request("/api/tags", None, timeout)
    except OllamaError as exc:
        # A short timeout on a busy/loading server should still say "unreachable".
        raise OllamaError(exc.message, status=503) from exc
    models = []
    for m in body.get("models") or []:
        if isinstance(m, dict) and m.get("name"):
            models.append({"name": m["name"], "vision": _is_vision(m), "size": m.get("size")})
    return models


def pick_models(kind: str, requested: str | None, timeout: float = 10.0) -> list[str]:
    """Ordered candidate model names for 'text' or 'vision'.

    An explicitly requested model must be first (and must exist, else error).
    With no request, settings default + preference order, filtered to what is
    actually installed and, for vision, vision-capable.
    """
    models = list_models(timeout)
    names = [m["name"] for m in models]
    suitable = [m["name"] for m in models if kind == "text" or m["vision"]]
    if requested:
        if requested not in names:
            installed = ", ".join(names) or "(none)"
            raise OllamaError(
                f"Model '{requested}' is not installed in Ollama. Installed: {installed}. "
                f"Install it with: ollama pull {requested}",
                status=503,
            )
        if kind == "vision" and requested not in suitable:
            raise OllamaError(f"Model '{requested}' cannot see images (no vision capability).", status=503)
        return [requested]

    configured = getattr(settings, "OLLAMA_TEXT_MODEL", "") if kind == "text" else getattr(settings, "OLLAMA_VISION_MODEL", "")
    preference = ([configured] if configured else []) + (TEXT_PREFERENCE if kind == "text" else VISION_PREFERENCE)
    seen: list[str] = []
    for name in preference:
        if name in suitable and name not in seen:
            seen.append(name)
    if not seen and suitable:  # some other installed model will do
        seen = suitable[:1]
    if not seen:
        if kind == "vision":
            raise OllamaError(
                "No vision-capable model is installed in Ollama. Install one with: ollama pull gemma4:12b",
                status=503,
            )
        installed = ", ".join(names) or "(none)"
        raise OllamaError(f"No text model is installed in Ollama. Installed: {installed}.", status=503)
    return seen


# ---- chat ---------------------------------------------------------------------

def _clean_content(message: dict) -> str:
    content = message.get("content") or ""
    content = _THINK_RE.sub("", content).strip()
    if not content:
        thinking = _THINK_RE.sub("", message.get("thinking") or "").strip()
        content = thinking
    return content.strip()


def chat(messages: list[dict], model: str | None = None, timeout: float | None = None,
         kind: str = "text", num_predict: int | None = None) -> tuple[str, str]:
    """Run one chat round against the first suitable model. Returns (text, model_used)."""
    timeout = timeout if timeout is not None else float(getattr(settings, "OLLAMA_TIMEOUT", 120))
    candidates = pick_models(kind, model, timeout=min(timeout, 15.0))
    last_error: OllamaError | None = None
    for candidate in candidates[:1]:  # text chat: one honest attempt, no silent model roulette
        payload: dict = {
            "model": candidate,
            "stream": False,
            "think": False,  # thinking models otherwise spend the budget thinking
            "messages": messages,
        }
        if num_predict:
            payload["options"] = {"num_predict": num_predict}
        try:
            body = _request("/api/chat", payload, timeout)
        except OllamaError as exc:
            # Very old Ollama without the `think` flag: retry once without it.
            if exc.status == 502 and "think" in exc.message.lower():
                payload.pop("think", None)
                try:
                    body = _request("/api/chat", payload, timeout)
                except OllamaError as retry_exc:
                    raise OllamaError(retry_exc.message, status=retry_exc.status) from retry_exc
            else:
                raise
        text = _clean_content(body.get("message") or {})
        if not text:
            raise OllamaError(
                f"Model '{candidate}' returned an empty response. Try another model.",
                status=502,
            )
        return text, candidate
    raise last_error or OllamaError("No usable Ollama model answered.", status=503)


def truncate_for_llm(text: str) -> tuple[str, bool]:
    limit = int(getattr(settings, "LLM_MAX_CHARS", 30000))
    if len(text) <= limit:
        return text, False
    return text[:limit], True


def _numbers(text: str) -> Counter:
    return Counter(n.replace(",", "") for n in _NUMBER_RE.findall(text))


def fidelity_ok(source: str, cleaned: str, dictionary_pairs=()) -> bool:
    """Meaning guardrail for LLM cleanup: every number in the source must
    survive exactly (multiset), and no *new* capitalised name may appear
    (words introduced by the learned dictionary are allowed)."""
    if _numbers(source) != _numbers(cleaned):
        return False
    allowed = {right for _, right in dictionary_pairs} | {w.lower() for w, _ in dictionary_pairs}
    allowed |= {r for _, r in dictionary_pairs}
    source_caps = set(_CAPITALIZED_RE.findall(source))
    for token in _CAPITALIZED_RE.findall(cleaned):
        if token not in source_caps and token not in allowed and token.lower() not in allowed:
            return False
    return True


def deterministic_clean(text: str, dictionary_pairs=()) -> str:
    """Safe cleanup with no rewriting: de-hyphenate line breaks, tidy blank
    lines and trailing spaces, then apply the learned dictionary."""
    from .corrections import apply_to_text

    out = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
    out = "\n".join(line.rstrip() for line in out.split("\n"))
    out = re.sub(r"\n{3,}", "\n\n", out).strip()
    return apply_to_text(out, dictionary_pairs)


def clean_text(text: str, model: str | None = None, examples=None, dictionary_pairs=()):
    """LLM cleanup guarded by fidelity checks, with few-shot correction examples.

    Returns (text, model_used, truncated, guardrail) where guardrail is
    "llm" when the rewrite passed fidelity checks, else the rewrite is
    rejected and deterministic cleanup of the *full* text is returned.
    """
    body, truncated = truncate_for_llm(text)
    user = body
    if examples:
        shots = "\n\n".join(f"OCR:\n{e['before']}\nCorrected:\n{e['after']}" for e in examples)
        user = ("Apply the same kind of fixes shown in these examples from this user's corrections:\n\n"
                + shots + "\n\n---\nText to clean:\n" + body)
    out, used = chat([
        {"role": "system", "content": (
            "You clean up OCR output from scanned documents. Fix obvious OCR mistakes "
            "(broken words, stray characters), restore natural paragraph breaks, but "
            "never invent, drop or change facts, names or numbers. Keep headings and "
            "table-like lines readable. Output only the cleaned text.")},
        {"role": "user", "content": user},
    ], model=model)
    if fidelity_ok(body, out, dictionary_pairs):
        return out, used, truncated, "llm"
    return deterministic_clean(text, dictionary_pairs), used, truncated, "deterministic-fallback"


def summarize(text: str, model: str | None = None) -> tuple[str, str, bool]:
    body, truncated = truncate_for_llm(text)
    out, used = chat([
        {"role": "system", "content": (
            "You summarise documents. Be accurate and concise; mention key facts, "
            "amounts, dates and names exactly as written. If something is unclear "
            "in the text, say so rather than guessing.")},
        {"role": "user", "content": "Summarise this document:\n\n" + body},
    ], model=model)
    return out, used, truncated


def ask_about(text: str, question: str, model: str | None = None) -> tuple[str, str, bool]:
    body, truncated = truncate_for_llm(text)
    out, used = chat([
        {"role": "system", "content": (
            "You answer questions strictly from the document text provided. If the "
            "answer is not in the document, say 'Not found in this document.' "
            "Quote numbers and names exactly.")},
        {"role": "user", "content": f"Document:\n{body}\n\nQuestion: {question}"},
    ], model=model)
    return out, used, truncated


def vision_transcribe(png_bytes: bytes, requested_model: str | None = None) -> tuple[str, str]:
    """Transcribe one page image with a vision model. Returns (markdown_text, model).

    Tries the preferred vision model, then (only on a fast hard failure such as
    a runner crash) the next installed vision model. A timeout is not retried:
    vision calls are slow and a second attempt would double the wait.
    """
    import base64

    timeout = float(getattr(settings, "VISION_TIMEOUT", 600))
    candidates = pick_models("vision", requested_model, timeout=15.0)
    prompt = (
        "Transcribe ALL text visible in this document page exactly, in reading order. "
        "Do not add, explain or omit anything. Preserve headings (# for a heading), "
        "line breaks, and tables as Markdown tables. If part is illegible, write [illegible]."
    )
    last_error: OllamaError | None = None
    for candidate in candidates[:2]:
        payload = {
            "model": candidate,
            "stream": False,
            "think": False,
            "messages": [{"role": "user", "content": prompt,
                          "images": [base64.b64encode(png_bytes).decode("ascii")]}],
        }
        try:
            body = _request("/api/chat", payload, timeout)
        except OllamaError as exc:
            last_error = exc
            if exc.status == 502:  # runner crash / model error: next candidate may work
                continue
            raise
        text = _clean_content(body.get("message") or {})
        if text:
            return text, candidate
        last_error = OllamaError(f"Vision model '{candidate}' returned an empty transcription.", status=502)
    raise last_error or OllamaError("Vision transcription failed.", status=502)
