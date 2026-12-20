import base64
import io
import os
import shutil
import tempfile
from unittest.mock import patch

from django.test import SimpleTestCase, TransactionTestCase, override_settings

from .services import blocks as blocklib
from .services import corrections, filetypes, insights, layout, local_ocr, ollama_llm

TABLE = (
    "<table><tr><td>Sr. No</td><td>PARTICULARS</td><td>QTY PCS.</td><td>SIZE</td>"
    "<td>RATE</td><td>AMOUNT</td></tr>"
    "<tr><td>1)</td><td>Pipe</td><td>2</td><td></td><td>195</td><td>390-</td></tr>"
    "<tr><td>2)</td><td>Labour</td><td></td><td></td><td>800</td><td>800</td></tr>"
    "<tr><td>Rupees in words</td><td>Total</td><td>1190-</td></tr></table>"
)
OTHER_TABLE = "<table><tr><td>Name</td><td>City</td></tr><tr><td>Asha</td><td>Pune</td></tr></table>"

# A real 1x1 PNG: magic bytes matter now that uploads are sniffed, not claimed.
PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


def fake_response(*items, pages=1):
    blocks = [{"type": t, "content": c} for t, c in items]
    return {"code": 0, "data": {"result": {"outputs": {"json": {"pages": [
        {"page_num": 0, "blocks": blocks}] + [{"page_num": n, "blocks": []} for n in range(1, pages)]}}}}}


def fake_local(blocks, engine="rapidocr", warnings=None, page_count=1):
    return {"blocks": blocks, "page_count": page_count, "engine": engine,
            "warnings": warnings or [], "format": "png"}


def blank_png_bytes(width=400, height=200):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buf, "PNG")
    return buf.getvalue()


def digital_pdf_bytes(encrypted=False):
    import pymupdf as fitz
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), "Invoice number 1024 dated today.")
    page.insert_text((72, 120), "Pipe fittings and labour charges total 1190 rupees only.")
    buf = io.BytesIO()
    kw = {"encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": "secret"} if encrypted else {}
    doc.save(buf, **kw)
    doc.close()
    return buf.getvalue()


class BlockTests(SimpleTestCase):
    def test_boxes_are_normalised_to_page_fractions(self):
        resp = {"data": {"result": {"outputs": {"json": {"pages": [{
            "page_num": 0, "page_size": {"w": 800, "h": 1000},
            "blocks": [
                {"type": "text", "content": "hi", "bbox": [80, 100, 400, 200]},
                {"type": "text", "content": "off page", "bbox": [-50, 900, 900, 1200]},
                {"type": "text", "content": "no box"},
                {"type": "table", "content": OTHER_TABLE, "bbox": [0, 0, 800, 500]},
            ]}]}}}}}
        blocks, _ = blocklib.extract_blocks(resp)
        self.assertEqual(blocks[0]["box"], [0.1, 0.1, 0.5, 0.2])
        self.assertEqual(blocks[1]["box"], [0.0, 0.9, 1.0, 1.0])  # clamped
        self.assertIsNone(blocks[2]["box"])
        self.assertEqual(blocks[3]["box"], [0.0, 0.0, 1.0, 0.5])

    def test_extract_blocks(self):
        resp = fake_response(("title", "Report"), ("text", "Hello ![x](http://a/b.png) world"),
                             ("table", OTHER_TABLE), ("text", "   "))
        blocks, pages = blocklib.extract_blocks(resp)
        self.assertEqual(pages, 1)
        self.assertEqual([b["type"] for b in blocks], ["title", "text", "table"])
        self.assertEqual(blocks[1]["text"], "Hello [image] world")
        self.assertEqual(blocks[2]["rows"], [["Name", "City"], ["Asha", "Pune"]])

    def test_ragged_table_rows_are_padded(self):
        rows = blocklib.parse_table("<table><tr><td>a</td><td>b</td></tr><tr><td>c</td></tr></table>")
        self.assertEqual(rows, [["a", "b"], ["c", ""]])

    def test_output_formats(self):
        blocks, _ = blocklib.extract_blocks(fake_response(("title", "Report"), ("table", OTHER_TABLE)))
        self.assertIn("## Report", blocklib.to_markdown(blocks))
        self.assertIn("| Name | City |", blocklib.to_markdown(blocks))
        self.assertIn("Asha\tPune", blocklib.to_text(blocks))
        self.assertEqual(blocklib.tables_to_csv(blocks).splitlines()[1], "Asha,Pune")

    def test_csv_none_without_tables_and_formula_guard(self):
        self.assertIsNone(blocklib.tables_to_csv([{"page": 1, "type": "text", "text": "x", "rows": None}]))
        evil = [{"page": 1, "type": "table", "text": "", "rows": [["=HYPERLINK(1)", "-5"]]}]
        self.assertEqual(blocklib.tables_to_csv(evil).strip(), "'=HYPERLINK(1),-5")

    def test_output_formats_survive_malformed_blocks(self):
        junk = [None, "x", {}, {"type": "table", "rows": []}, {"type": "table", "rows": [[]]},
                {"type": "text"}, {"page": 2, "type": "text", "text": "second page"}]
        self.assertIn("second page", blocklib.to_markdown(junk))
        self.assertIn("second page", blocklib.to_text(junk))
        self.assertIsNone(blocklib.tables_to_csv(junk))

    def test_blocks_from_markdown(self):
        md = ("# Invoice 1024\n\nHello world paragraph.\n\n"
              "| Item | Amount |\n| --- | --- |\n| Pipe | 390 |\n| Labour | 800 |\n\nTrailing note.")
        blocks = blocklib.blocks_from_markdown(md)
        self.assertEqual([b["type"] for b in blocks], ["title", "text", "table", "text"])
        self.assertEqual(blocks[2]["rows"], [["Item", "Amount"], ["Pipe", "390"], ["Labour", "800"]])
        self.assertTrue(all(b["box"] is None for b in blocks))
        self.assertEqual(blocklib.blocks_from_markdown(""), [])
        self.assertEqual(blocklib.blocks_from_markdown("no pipes here"), [
            {"page": 1, "type": "text", "text": "no pipes here", "rows": None, "box": None}])


class InsightTests(SimpleTestCase):
    def blocks(self, table):
        return blocklib.extract_blocks(fake_response(("table", table)))[0]

    def test_no_insight_for_ordinary_table(self):
        self.assertEqual(insights.compute_insights(self.blocks(OTHER_TABLE)), [])

    def test_line_items_pass(self):
        (ins,) = insights.compute_insights(self.blocks(TABLE))
        self.assertEqual((ins["items_sum"], ins["printed_total"], ins["warnings"]), (1190, 1190, []))

    def test_line_items_flagged(self):
        bad = TABLE.replace("<td>390-</td>", "<td>400</td>")
        (ins,) = insights.compute_insights(self.blocks(bad))
        self.assertEqual(ins["bad_rows"], [1])
        self.assertEqual(len(ins["warnings"]), 2)  # row mismatch + total mismatch


class FiletypeTests(SimpleTestCase):
    def test_magic_bytes_win_over_claims(self):
        self.assertEqual(filetypes.sniff(PNG_BYTES), "png")
        self.assertEqual(filetypes.sniff(b"\xff\xd8\xff\xe0" + b"\x00" * 8), "jpeg")
        self.assertEqual(filetypes.sniff(b"%PDF-1.7\nrest"), "pdf")
        self.assertEqual(filetypes.sniff(b"junk%PDF-1.7"), "pdf")  # header within window
        self.assertIsNone(filetypes.sniff(b"plain text"))
        self.assertIsNone(filetypes.sniff(b""))
        self.assertIsNone(filetypes.describe(b"PK\x03\x04 zip"))  # docx disguised as png


class LocalOcrUnitTests(SimpleTestCase):
    def test_lines_group_into_paragraphs_and_title(self):
        lines = [
            {"text": "INVOICE", "box": [10, 10, 200, 44], "score": 0.99},        # tall, short, top
            {"text": "first line", "box": [10, 140, 300, 160], "score": 0.9},
            {"text": "second line", "box": [10, 165, 300, 185], "score": 0.9},  # tight gap -> same block
            {"text": "far below", "box": [10, 340, 300, 360], "score": 0.9},    # big gap -> new block
            {"text": "noise", "box": [10, 440, 100, 455], "score": 0.1},        # low score -> dropped
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=(800, 1000))
        self.assertEqual([b["type"] for b in blocks], ["title", "text", "text"])
        self.assertEqual(blocks[1]["text"], "first line\nsecond line")
        self.assertEqual(blocks[0]["box"], [0.0125, 0.01, 0.25, 0.044])

    def test_lines_empty_and_garbage(self):
        self.assertEqual(local_ocr.lines_to_blocks([], 1, (100, 100)), [])
        self.assertEqual(local_ocr.lines_to_blocks(None, 1, (100, 100)), [])
        self.assertEqual(local_ocr.lines_to_blocks([{"text": "  "}], 1, (100, 100)), [])

    def test_rapidocr_result_shapes(self):
        class FakeOut:
            boxes = [[[0, 0], [10, 0], [10, 5], [0, 5]]]
            txts = ("hello",)
            scores = (0.77,)
        self.assertEqual(local_ocr._normalise_rapidocr_result(FakeOut()),
                         [{"text": "hello", "box": [0.0, 0.0, 10.0, 5.0], "score": 0.77}])
        legacy = [[[[0, 0], [10, 0], [10, 5], [0, 5]], "world", 0.5]]
        self.assertEqual(local_ocr._normalise_rapidocr_result(legacy)[0]["text"], "world")
        self.assertEqual(local_ocr._normalise_rapidocr_result(None), [])
        # Real RapidOCR returns numpy arrays (a bool `or []` check raises on them).
        import numpy as np
        class FakeNPOut:
            boxes = np.array([[[0, 0], [10, 0], [10, 5], [0, 5]]], dtype=np.float32)
            txts = np.array(["hello"])
            scores = np.array([0.9], dtype=np.float32)
        self.assertEqual(local_ocr._normalise_rapidocr_result(FakeNPOut())[0]["text"], "hello")

    def test_parse_rejects_unsupported_and_corrupt(self):
        with self.assertRaises(local_ocr.OcrError) as ctx:
            local_ocr.parse_file("a.png", b"definitely not an image", "image/png")
        self.assertEqual(ctx.exception.status, 415)
        with self.assertRaises(local_ocr.OcrError) as ctx:
            local_ocr.parse_file("a.png", PNG_BYTES[:20] + b"garbage-garbage", "image/png")
        self.assertEqual(ctx.exception.status, 400)


_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=_MEDIA)
class ApiTests(TransactionTestCase):  # routes run in worker threads, so TestCase rollback would not cover them
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def setUp(self):
        shutil.rmtree(os.path.join(_MEDIA, "uploads"), ignore_errors=True)  # files left by other tests
        from fastapi.testclient import TestClient
        from .api import app
        self.client = TestClient(app, raise_server_exceptions=False)

    def _post(self, blocks, warnings=None, name="scan.png", data=None, ctype="image/png", **kw):
        with patch("parsing.services.local_ocr.parse_file",
                   return_value=fake_local(blocks, warnings=warnings)) as mocked:
            r = self.client.post("/api/documents/parse",
                                 files={"file": (name, data if data is not None else PNG_BYTES, ctype)}, **kw)
        return r, mocked

    def test_original_file_is_stored_served_and_deleted(self):
        blocks, _ = blocklib.extract_blocks(fake_response(("text", "hello")))
        r, _ = self._post(blocks)
        self.assertEqual(r.status_code, 201)
        doc = r.json()
        self.assertTrue(doc["has_file"])
        got = self.client.get(f"/api/documents/{doc['id']}/file")
        self.assertEqual((got.status_code, got.content, got.headers["content-type"]),
                         (200, PNG_BYTES, "image/png"))
        self.assertEqual(got.headers["x-content-type-options"], "nosniff")

        stored = os.listdir(os.path.join(_MEDIA, "uploads"))
        self.assertEqual(len(stored), 1)
        self.assertNotIn("scan", stored[0])  # user-supplied filename never reaches the disk
        self.client.delete(f"/api/documents/{doc['id']}")
        self.assertEqual(os.listdir(os.path.join(_MEDIA, "uploads")), [])

    def test_file_404_when_none_saved(self):
        from .models import Document
        d = Document.objects.create(original_filename="old.png", blocks=[])
        self.assertEqual(self.client.get(f"/api/documents/{d.id}/file").status_code, 404)

    def test_box_survives_an_edit(self):
        box = [0.1, 0.1, 0.5, 0.2]
        blocks = [{"page": 1, "type": "text", "text": "a", "rows": None, "box": box}]
        from .models import Document
        d = Document.objects.create(blocks=blocks)
        blocks[0]["text"] = "edited"
        r = self.client.put(f"/api/documents/{d.id}", json={"blocks": blocks}).json()
        self.assertEqual(r["blocks"][0]["box"], box)
        bad = [{**blocks[0], "box": [0.1, 0.2]}]
        self.assertEqual(self.client.put(f"/api/documents/{d.id}", json={"blocks": bad}).status_code, 422)

    def test_rejects_bad_type_and_lying_type(self):
        r = self.client.post("/api/documents/parse", files={"file": ("a.txt", b"hi", "text/plain")})
        self.assertEqual(r.status_code, 415)
        # Claims to be a PNG, magic bytes say otherwise.
        r = self.client.post("/api/documents/parse",
                             files={"file": ("evil.png", b"PK\x03\x04docx-bytes", "image/png")})
        self.assertEqual(r.status_code, 415)

    def test_rejects_empty_and_oversize(self):
        r = self.client.post("/api/documents/parse", files={"file": ("a.png", b"", "image/png")})
        self.assertEqual(r.status_code, 400)
        with override_settings(MAX_UPLOAD_MB=0):
            r = self.client.post("/api/documents/parse",
                                 files={"file": ("a.png", PNG_BYTES, "image/png")})
        self.assertEqual(r.status_code, 413)

    def test_rejects_corrupt_image_with_400_not_500(self):
        r = self.client.post("/api/documents/parse",
                             files={"file": ("a.png", PNG_BYTES[:24] + b"brokenbroken", "image/png")})
        self.assertEqual(r.status_code, 400)

    def test_unknown_engine_rejected(self):
        r = self.client.post("/api/documents/parse",
                             files={"file": ("a.png", PNG_BYTES, "image/png")},
                             data={"engine": "magic"})
        self.assertEqual(r.status_code, 422)

    def test_full_flow(self):
        blocks, _ = blocklib.extract_blocks(fake_response(("title", "Report"), ("table", TABLE)))
        r, _ = self._post(blocks)
        self.assertEqual(r.status_code, 201)
        doc = r.json()
        self.assertFalse(doc["needs_review"])
        self.assertEqual(doc["ocr_engine"], "rapidocr")

        doc["blocks"][1]["rows"][1][5] = "1"  # break a row
        r = self.client.put(f"/api/documents/{doc['id']}", json={"blocks": doc["blocks"]})
        self.assertTrue(r.json()["needs_review"])

        self.assertIn("| Sr. No |", self.client.get(f"/api/documents/{doc['id']}/export?format=md").text)
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}/export?format=bogus").status_code, 400)
        self.assertEqual(len(self.client.get("/api/documents").json()), 1)
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}").status_code, 404)

    def test_csv_404_without_tables(self):
        blocks, _ = blocklib.extract_blocks(fake_response(("text", "just text")))
        r, _ = self._post(blocks)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.client.get(f"/api/documents/{r.json()['id']}/export?format=csv").status_code, 404)

    def test_warnings_become_insight_and_survive_edit(self):
        blocks, _ = blocklib.extract_blocks(fake_response(("text", "partial")))
        r, _ = self._post(blocks, warnings=["Only the first 20 pages were read."])
        doc = r.json()
        kinds = [i["kind"] for i in doc["insights"]]
        self.assertIn("warning", kinds)
        r = self.client.put(f"/api/documents/{doc['id']}", json={"blocks": doc["blocks"]}).json()
        self.assertIn("warning", [i["kind"] for i in r["insights"]])

    def test_digital_pdf_uses_embedded_text(self):
        try:
            import pymupdf as fitz  # noqa: F401
        except ImportError:
            self.skipTest("PyMuPDF not installed")
        r = self.client.post("/api/documents/parse",
                             files={"file": ("inv.pdf", digital_pdf_bytes(), "application/pdf")})
        self.assertEqual(r.status_code, 201, r.text)
        doc = r.json()
        self.assertEqual(doc["ocr_engine"], "pdf-text")
        joined = " ".join(b["text"] for b in doc["blocks"])
        self.assertIn("1190 rupees", joined)

    def test_encrypted_pdf_rejected(self):
        try:
            import pymupdf as fitz  # noqa: F401
        except ImportError:
            self.skipTest("PyMuPDF not installed")
        r = self.client.post("/api/documents/parse",
                             files={"file": ("locked.pdf", digital_pdf_bytes(encrypted=True), "application/pdf")})
        self.assertEqual(r.status_code, 400)

    def test_blank_image_is_empty_doc_with_warning(self):
        with patch("parsing.services.local_ocr._rapidocr_lines", return_value=[]):
            r = self.client.post("/api/documents/parse",
                                 files={"file": ("blank.png", blank_png_bytes(), "image/png")})
        self.assertEqual(r.status_code, 201, r.text)
        doc = r.json()
        self.assertEqual(doc["blocks"], [])
        self.assertTrue(any(i["kind"] == "warning" for i in doc["insights"]))

    def test_no_engine_available_is_actionable_503(self):
        down = ollama_llm.OllamaError("Cannot reach Ollama. Is Ollama running?", status=503)
        with patch("parsing.services.local_ocr.rapidocr_available", return_value=False), \
                patch("parsing.services.local_ocr.find_tesseract", return_value=None), \
                patch("parsing.services.ollama_llm.list_models", side_effect=down):
            r = self.client.post("/api/documents/parse",
                                 files={"file": ("a.png", blank_png_bytes(), "image/png")})
        self.assertEqual(r.status_code, 503)
        self.assertIn("pip install rapidocr", r.json()["detail"])

    def test_health_shape(self):
        fake_models = [{"name": "qwen3:1.7b", "vision": False, "size": 1},
                       {"name": "gemma4:12b", "vision": True, "size": 2}]
        with patch("parsing.services.ollama_llm.list_models", return_value=fake_models):
            r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ollama"]["reachable"])
        self.assertEqual(body["ollama"]["vision_model"], "gemma4:12b")
        self.assertIn("rapidocr_installed", body)

    def test_health_when_ollama_down(self):
        down = ollama_llm.OllamaError("Cannot reach Ollama.", status=503)
        with patch("parsing.services.ollama_llm.list_models", side_effect=down):
            body = self.client.get("/api/health").json()
        self.assertFalse(body["ollama"]["reachable"])
        self.assertEqual(body["ollama"]["models"], [])

    def _doc_with_text(self, text="Invoice total is 1190 rupees."):
        from .models import Document
        return Document.objects.create(
            original_filename="inv.png", content_type="image/png",
            blocks=[{"page": 1, "type": "text", "text": text, "rows": None, "box": None}])

    def test_llm_clean_and_ask(self):
        doc = self._doc_with_text()
        with patch("parsing.services.ollama_llm.clean_text",
                   return_value=("Invoice total is 1190 rupees.", "qwen3:1.7b", False, "llm")):
            r = self.client.post(f"/api/documents/{doc.id}/llm", json={"action": "clean"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["model"], "qwen3:1.7b")

        with patch("parsing.services.ollama_llm.ask_about",
                   return_value=("1190 rupees", "qwen3:1.7b", False)):
            r = self.client.post(f"/api/documents/{doc.id}/llm",
                                 json={"action": "ask", "question": "What is the total?"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("1190", r.json()["text"])

    def test_llm_validation_and_ollama_down(self):
        doc = self._doc_with_text()
        # ask without a question
        r = self.client.post(f"/api/documents/{doc.id}/llm", json={"action": "ask"})
        self.assertEqual(r.status_code, 422)
        # unknown action
        r = self.client.post(f"/api/documents/{doc.id}/llm", json={"action": "poem"})
        self.assertEqual(r.status_code, 422)
        # Ollama down -> graceful 503, document untouched
        down = ollama_llm.OllamaError("Cannot reach Ollama at http://localhost:11434. Is Ollama running?", status=503)
        with patch("parsing.services.ollama_llm.summarize", side_effect=down):
            r = self.client.post(f"/api/documents/{doc.id}/llm", json={"action": "summarize"})
        self.assertEqual(r.status_code, 503)
        self.assertIn("Ollama running", r.json()["detail"])
        # document with no text
        from .models import Document
        empty = Document.objects.create(original_filename="blank.png", blocks=[])
        r = self.client.post(f"/api/documents/{empty.id}/llm", json={"action": "summarize"})
        self.assertEqual(r.status_code, 422)
        # missing document
        r = self.client.post("/api/documents/999999/llm", json={"action": "summarize"})
        self.assertEqual(r.status_code, 404)


def _line(text, x1, y1, x2, y2, score=0.9):
    return {"text": text, "box": [x1, y1, x2, y2], "score": score}


def _norm_texts(blocks):
    return [" ".join((b.get("text") or " ".join(" ".join(r) for r in b.get("rows") or [])).split())
            for b in blocks]


class GoldenLayoutTests(SimpleTestCase):
    """Golden-set style checks: synthetic pages with known-correct structure."""

    SIZE = (1000, 1000)

    def test_two_column_reading_order(self):
        lines = [
            _line("Right first line", 520, 110, 960, 130),
            _line("Left first line", 10, 100, 370, 120),
            _line("Right second line", 520, 135, 960, 155),
            _line("Left second line", 10, 125, 370, 145),
            _line("Left new paragraph", 10, 260, 370, 280),
            _line("Right new paragraph", 520, 270, 960, 290),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        self.assertEqual(_norm_texts(blocks), [
            "Left first line Left second line",
            "Left new paragraph",
            "Right first line Right second line",
            "Right new paragraph",
        ])

    def test_single_column_order_unchanged(self):
        lines = [_line("third", 10, 300, 500, 320), _line("first", 10, 100, 500, 120),
                 _line("second", 10, 200, 500, 220)]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        self.assertEqual(_norm_texts(blocks), ["first", "second", "third"])

    def test_wide_header_then_columns(self):
        lines = [
            _line("ACME LETTERHEAD", 10, 20, 990, 45),
            _line("Left body one", 10, 150, 370, 170),
            _line("Right body one", 520, 150, 960, 170),
            _line("Left body two", 10, 180, 370, 200),
            _line("Right body two", 520, 180, 960, 200),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        self.assertEqual(blocks[0]["type"], "header")
        self.assertEqual(_norm_texts(blocks)[1:], ["Left body one Left body two", "Right body one Right body two"])

    def test_block_typing(self):
        lines = [
            _line("ACME TRADERS", 10, 10, 600, 35),
            _line("12 MG Road", 10, 150, 300, 170),
            _line("Pune 411001", 10, 178, 300, 198),
            _line("Subject: Payment overdue", 10, 260, 500, 280),
            _line("Dear Sir, please pay the enclosed bill at the earliest.", 10, 340, 800, 360),
            _line("R. Sharma", 10, 700, 300, 720),
            _line("Page 1 of 1", 10, 960, 300, 980),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        by_type = {b["type"]: b for b in blocks}
        self.assertIn("header", by_type)
        self.assertIn("address", by_type)
        self.assertIn("subject", by_type)
        self.assertIn("signature", by_type)
        self.assertIn("footer", by_type)

    def test_table_detection_positive_and_insights(self):
        lines = [
            _line("Item Qty Rate Amount", 10, 100, 700, 120),
            _line("Pipe 2 195 390", 10, 126, 700, 146),
            _line("Labour 1 800 800", 10, 152, 700, 172),
            _line("Valve 4 100 400", 10, 178, 700, 198),
            _line("Total 3 1095 1590", 10, 204, 700, 224),
        ]
        # Total row uses 3 as qty placeholder so arithmetic stays consistent except total row treated separately.
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        tables = [b for b in blocks if b["type"] == "table"]
        self.assertEqual(len(tables), 1, blocks)
        self.assertEqual(tables[0]["rows"][0], ["Item", "Qty", "Rate", "Amount"])
        self.assertEqual(tables[0]["rows"][1], ["Pipe", "2", "195", "390"])

    def test_table_detection_negative_prose(self):
        lines = [
            _line("This is a long prose sentence about the company policy", 10, 100, 900, 120),
            _line("and it continues here with more words in the same paragraph", 10, 126, 900, 146),
            _line("We shall endeavour to respond within three working days", 10, 152, 900, 172),
            _line("Thank you for reading this update and sharing feedback", 10, 178, 900, 198),
            _line("The next meeting will be held sometime next month", 10, 204, 900, 224),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        self.assertFalse(any(b["type"] == "table" for b in blocks), blocks)

    def test_segment_multi_space_columns(self):
        lines = [
            {"text": "Name    City    Sales", "box": [10, 100, 700, 120], "score": 0.9},
            {"text": "Asha    Pune    1200", "box": [10, 126, 700, 146], "score": 0.9},
            {"text": "Ravi    Surat    900", "box": [10, 152, 700, 172], "score": 0.9},
            {"text": "Meena    Indore    1500", "box": [10, 178, 700, 198], "score": 0.9},
        ]
        rows = layout.detect_table(lines)
        self.assertEqual(rows[1], ["Asha", "Pune", "1200"])

    def test_key_value_list_not_detected_as_table(self):
        # Regression: "Key : Value Unit" lines with consistent multi-space
        # segmentation must stay prose, not be misclassified as a table.
        lines = [
            _line("Length   :   33.40   cm", 10, 100, 700, 120),
            _line("width   :   25.10   cm", 10, 126, 700, 146),
            _line("Height   :   9.40   cm", 10, 152, 700, 172),
            _line("Weight   :   880   g", 10, 178, 700, 198),
            _line("Volume   :   7880   cm3", 10, 204, 700, 224),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        self.assertFalse(any(b["type"] == "table" for b in blocks), blocks)
        self.assertTrue(all(b["type"] == "text" for b in blocks), blocks)

    def test_key_value_list_with_prefix_not_detected_as_table(self):
        # "AWB No : 57043410344761" style — colon not necessarily in column 2.
        lines = [
            _line("AWB No   :   57043410344761   12   30_34_630", 10, 100, 900, 120),
            _line("Profiler ID   :   A1143-1627380963", 10, 126, 900, 146),
            _line("Datetime   :   12-12-2026   00:30:34", 10, 152, 900, 172),
            _line("Real Volume   :   6994   cm3", 10, 178, 900, 198),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        self.assertFalse(any(b["type"] == "table" for b in blocks), blocks)

    def test_borderless_table_with_wrapped_cells(self):
        # Regression: a borderless table whose cells wrap across multiple OCR
        # lines must be detected by stable column alignment, not read
        # column-by-column as prose.
        lines = [
            # header
            _line("Status Updated On", 10, 100, 200, 122),
            _line("User Name", 200, 100, 360, 122),
            _line("Shipping Details", 380, 100, 640, 122),
            _line("Applied Weight", 650, 100, 780, 122),
            # data row 1
            _line("15 Dec 2026 01:36:12", 10, 140, 200, 162),
            _line("Abhishek Mishra", 200, 140, 360, 162),
            _line("Delhivery-Surface", 380, 140, 540, 162),
            _line("0.27 kg", 650, 140, 720, 162),
            # wrapped cell in column 2 (Shipping Details)
            _line("AWB: 57043410346522   Dead Weight: 0.15 Kg", 380, 180, 640, 202),
            _line("Status: delivered   Volumetric Weight: 0.27 Kg", 380, 210, 640, 232),
            _line("(21x8x8 cm)", 500, 240, 580, 262),
            # data row 2
            _line("15 Dec 2026 01:36:35", 10, 280, 200, 302),
            _line("Abhishek Mishra", 200, 280, 360, 302),
            _line("Delhivery-Surface", 380, 280, 540, 302),
            _line("0.27 kg", 650, 280, 720, 302),
            _line("AWB: 57043410346474   Dead Weight: 0.15 Kg", 380, 320, 640, 342),
            _line("Status: delivered   Volumetric Weight: 0.27 Kg", 380, 350, 640, 372),
            _line("(21x8x8 cm)", 500, 380, 580, 402),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        tables = [b for b in blocks if b["type"] == "table"]
        self.assertEqual(len(tables), 1, blocks)
        rows = tables[0]["rows"]
        self.assertEqual(rows[0], ["Status Updated On", "User Name",
                                   "Shipping Details", "Applied Weight"])
        self.assertEqual(rows[1][0], "15 Dec 2026 01:36:12")
        self.assertEqual(rows[1][1], "Abhishek Mishra")
        self.assertEqual(rows[1][3], "0.27 kg")
        self.assertIn("AWB: 57043410346522", rows[1][2])
        self.assertIn("(21x8x8 cm)", rows[1][2])
        self.assertEqual(rows[2][0], "15 Dec 2026 01:36:35")
        self.assertEqual(rows[2][3], "0.27 kg")

    def test_bordered_table_cells_not_read_by_columns(self):
        # Regression: a bordered table whose cells OCR as separate line boxes
        # was chopped into page-columns and read column-by-column as prose.
        lines = [
            _line("Warehouse Alpha", 10, 100, 400, 122),
            _line("Sector 4, City, ZIP", 10, 130, 400, 152),
            # header row (each cell its own OCR line)
            _line("SKU", 10, 300, 90, 322), _line("Item", 110, 300, 300, 322),
            _line("Qty", 320, 300, 380, 322), _line("Price", 400, 300, 480, 322),
            _line("GST", 500, 300, 570, 322), _line("Total", 590, 300, 680, 322),
            # data row
            _line("SKU-01", 10, 340, 90, 362), _line("Product Name", 110, 340, 300, 362),
            _line("1", 330, 340, 370, 362), _line("₹100", 400, 340, 480, 362),
            _line("18%", 500, 340, 570, 362), _line("₹118", 590, 340, 680, 362),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        tables = [b for b in blocks if b["type"] == "table"]
        self.assertEqual(len(tables), 1, blocks)
        self.assertEqual(tables[0]["rows"], [
            ["SKU", "Item", "Qty", "Price", "GST", "Total"],
            ["SKU-01", "Product Name", "1", "₹100", "18%", "₹118"],
        ])
        # The warehouse heading stays before the table (reading order).
        first_text = next(b for b in blocks if b["type"] != "table")
        self.assertIn("Warehouse Alpha", first_text["text"])
        self.assertLess(blocks.index(first_text), blocks.index(tables[0]))

    def test_spaced_table_rows_extracted_before_columns(self):
        lines = [
            _line("Sales report for March", 10, 100, 600, 122),
            _line("Region    Units    Revenue", 10, 200, 800, 222),
            _line("North    42    9100", 10, 230, 800, 252),
            _line("South    37    7900", 10, 260, 800, 282),
        ]
        blocks = local_ocr.lines_to_blocks(lines, page=1, size=self.SIZE)
        tables = [b for b in blocks if b["type"] == "table"]
        self.assertEqual(len(tables), 1, blocks)
        self.assertEqual(tables[0]["rows"][1], ["North", "42", "9100"])

    def _invoice_lines(self, header_y):
        return [
            _line("ACME TRADERS", 10, 10, 400, 35),
            _line("12 MG Road Pune 411001", 10, 80, 700, 102),
            _line("Item Qty Rate Amount", 10, header_y, 700, header_y + 22),
            _line("Pipe 2 195 390", 10, header_y + 30, 700, header_y + 52),
            _line("Labour 1 800 800", 10, header_y + 58, 700, header_y + 80),
            _line("Valve 4 100 400", 10, header_y + 86, 700, header_y + 108),
            _line("Filter 3 100 300", 10, header_y + 114, 700, header_y + 136),
        ]

    def _assert_invoice(self, blocks):
        tables = [b for b in blocks if b["type"] == "table"]
        self.assertEqual(len(tables), 1, blocks)
        self.assertEqual(tables[0]["rows"][0], ["Item", "Qty", "Rate", "Amount"])
        self.assertEqual(tables[0]["rows"][1], ["Pipe", "2", "195", "390"])
        # The address line must survive intact as its own prose (not a table row).
        addr = [b for b in blocks if b["type"] != "table" and "411001" in (b["text"] or "")]
        self.assertTrue(addr, blocks)
        self.assertIn("12 MG Road Pune 411001", addr[0]["text"])

    def test_address_line_above_table_not_absorbed(self):
        # Regression (live E2E): blank line between address and table header —
        # the address line was swallowed as the table's first row.
        blocks = local_ocr.lines_to_blocks(self._invoice_lines(160), page=1, size=self.SIZE)
        self._assert_invoice(blocks)

    def test_address_line_tight_above_table_not_absorbed(self):
        # Same, but the address sits at normal line spacing above the header;
        # its 5 tokens exceed the table's modal width of 4, so it is trimmed.
        blocks = local_ocr.lines_to_blocks(self._invoice_lines(116), page=1, size=self.SIZE)
        self._assert_invoice(blocks)


class OrientationTests(SimpleTestCase):
    GOOD = [
        {"text": "Pipe 2 195 390", "box": [0, 0, 400, 30], "score": 0.99},
        {"text": "Thank you for your business", "box": [0, 40, 520, 70], "score": 0.99},
    ]
    PORTRAIT = [
        {"text": "Pipe 2 195 390", "box": [0, 0, 30, 400], "score": 0.99},
        {"text": "Thank you for your business", "box": [40, 0, 70, 520], "score": 0.99},
    ]
    GARBLED = [
        {"text": "Thnn brcks wndw", "box": [0, 0, 400, 30], "score": 0.70},
        {"text": "P5 2 3390", "box": [0, 40, 400, 70], "score": 0.70},
    ]

    def test_quality_upright_high(self):
        self.assertGreater(local_ocr._orientation_quality(self.GOOD), 0.9)

    def test_quality_portrait_boxes_low(self):
        # Same words/confidence, but vertical line boxes betray a sideways page.
        self.assertLess(local_ocr._orientation_quality(self.PORTRAIT), 0.4)

    def test_quality_garbled_upside_down_mid(self):
        good = local_ocr._orientation_quality(self.GOOD)
        garbled = local_ocr._orientation_quality(self.GARBLED)
        self.assertLess(garbled, good * 0.75)
        self.assertLess(garbled, 0.72)  # below the no-rotation fast path

    def test_quality_empty_is_zero(self):
        self.assertEqual(local_ocr._orientation_quality([]), 0.0)
        self.assertEqual(local_ocr._orientation_quality(
            [{"text": "x", "box": [0, 0, 9, 9], "score": 0.1}]), 0.0)

    def test_choose_rotation_prefers_zero_on_tie(self):
        pick = local_ocr._choose_rotation
        self.assertEqual(pick({0: 0.9, 180: 0.95}), 0)
        self.assertEqual(pick({0: 0.5, 180: 0.95}), 180)
        self.assertEqual(pick({0: 0.1, 90: 0.9, 270: 0.85}), 90)
        self.assertEqual(pick({}), 0)

    def _fake_probe_lines(self, img, engine=None):
        w, h = img.size
        if w >= h:
            return [dict(ln) for ln in self.GOOD]
        return [dict(ln) for ln in self.PORTRAIT]

    def test_correct_orientation_rotates_sideways_image(self):
        from PIL import Image
        img = Image.new("RGB", (200, 600), "white")  # portrait: sideways page
        with patch.object(local_ocr, "rapidocr_available", return_value=True), \
                patch.object(local_ocr, "_get_probe_engine", return_value=object()), \
                patch.object(local_ocr, "_rapidocr_lines", side_effect=self._fake_probe_lines):
            warnings = []
            out, size = local_ocr._correct_orientation(img, (200, 600), warnings)
        self.assertEqual(size, (600, 200))
        self.assertEqual(out.size, (600, 200))
        self.assertTrue(any("rotated" in w for w in warnings), warnings)

    def test_correct_orientation_keeps_upright_image(self):
        from PIL import Image
        img = Image.new("RGB", (600, 200), "white")
        with patch.object(local_ocr, "rapidocr_available", return_value=True), \
                patch.object(local_ocr, "_get_probe_engine", return_value=object()), \
                patch.object(local_ocr, "_rapidocr_lines", side_effect=self._fake_probe_lines):
            warnings = []
            out, size = local_ocr._correct_orientation(img, (600, 200), warnings)
        self.assertEqual(size, (600, 200))
        self.assertEqual(warnings, [])

    def test_correct_orientation_never_raises(self):
        from PIL import Image
        img = Image.new("RGB", (200, 600), "white")
        with patch.object(local_ocr, "_get_probe_engine", side_effect=RuntimeError("boom")):
            out, size = local_ocr._correct_orientation(img, (200, 600), [])
        self.assertIs(out, img)
        self.assertEqual(size, (200, 600))


class CorrectionUnitTests(SimpleTestCase):
    def _blocks(self, text):
        return [{"page": 1, "type": "text", "text": text, "rows": None, "box": None}]

    def test_learn_pairs(self):
        pairs = corrections.learn_pairs(self._blocks("Pipe fttings totla 1190"),
                                        self._blocks("Pipe fittings total 1191"))
        self.assertEqual(pairs, {("fttings", "fittings"), ("totla", "total")})  # digits never learned

    def test_apply_to_text_whole_word_only(self):
        pairs = [("fttings", "fittings")]
        self.assertEqual(corrections.apply_to_text("fttingsx and fttings,", pairs),
                         "fttingsx and fittings,")

    def test_guardrail_fidelity(self):
        self.assertTrue(ollama_llm.fidelity_ok("Total 1190 for Asha", "Total 1190 for Asha."))
        self.assertFalse(ollama_llm.fidelity_ok("Total 1190", "Total 999"))
        self.assertFalse(ollama_llm.fidelity_ok("Total for Asha", "Total for Vikram"))
        self.assertTrue(ollama_llm.fidelity_ok("fttings 390", "Fittings 390",
                                                dictionary_pairs=[("fttings", "Fittings")]))

    def test_clean_guardrail_fallback_and_faithful(self):
        src = "Pipe fttings total 1190 rupees"
        with patch("parsing.services.ollama_llm.chat", return_value=("Total is now 999 rupees", "m1")) as mocked:
            out, used, truncated, guardrail = ollama_llm.clean_text(src, dictionary_pairs=[("fttings", "fittings")])
        self.assertEqual(guardrail, "deterministic-fallback")
        self.assertIn("1190", out)
        self.assertIn("fittings", out)
        self.assertEqual(mocked.call_count, 1)

        with patch("parsing.services.ollama_llm.chat",
                   return_value=("Pipe fittings total 1190 rupees", "m1")):
            out, used, truncated, guardrail = ollama_llm.clean_text(src, dictionary_pairs=[("fttings", "fittings")])
        self.assertEqual(guardrail, "llm")

    def test_clean_passes_examples(self):
        seen = {}
        def fake_chat(messages, **kw):
            seen["messages"] = messages
            return "Pipe fittings 390", "m1"
        with patch("parsing.services.ollama_llm.chat", side_effect=fake_chat):
            ollama_llm.clean_text("Pipe fttings 390", examples=[{"before": "fttings", "after": "fittings"}])
        self.assertIn("Corrected:", seen["messages"][1]["content"])

    def test_merge_deep_page_keeps_boxes(self):
        det = [
            {"page": 1, "type": "text", "text": "INVOICE 1024", "rows": None, "box": [0.1, 0.1, 0.4, 0.2]},
            {"page": 1, "type": "text", "text": "Pipe 390", "rows": None, "box": [0.1, 0.3, 0.6, 0.4]},
        ]
        vision = [
            {"page": 1, "type": "title", "text": "INVOICE 1024", "rows": None, "box": None},
            {"page": 1, "type": "table", "text": "", "rows": [["Pipe", "390"]], "box": None},
            {"page": 1, "type": "text", "text": "unmatched footnote xyz", "rows": None, "box": None},
        ]
        merged = local_ocr._merge_deep_page(det, vision, 1)
        self.assertEqual(merged[0]["box"], [0.1, 0.1, 0.4, 0.2])
        self.assertEqual(merged[1]["box"], [0.1, 0.3, 0.6, 0.4])
        self.assertIsNone(merged[2]["box"])


@override_settings(MEDIA_ROOT=_MEDIA)
class CorrectionApiTests(TransactionTestCase):
    def setUp(self):
        from fastapi.testclient import TestClient
        from .api import app
        self.client = TestClient(app, raise_server_exceptions=False)

    def _doc(self, text):
        from .models import Document
        return Document.objects.create(
            original_filename="x.png", content_type="image/png",
            blocks=[{"page": 1, "type": "text", "text": text, "rows": None, "box": None}])

    def _put(self, doc_id, text):
        return self.client.put(f"/api/documents/{doc_id}", json={
            "blocks": [{"page": 1, "type": "text", "text": text, "rows": None, "box": None}]})

    def test_correction_captured_and_learned(self):
        from .models import CorrectionEvent, DictionaryEntry
        doc = self._doc("Pipe fttings cost")
        r = self._put(doc.id, "Pipe fittings cost")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(CorrectionEvent.objects.filter(document=doc).count(), 1)
        entry = DictionaryEntry.objects.get(wrong="fttings")
        self.assertEqual((entry.right, entry.count), ("fittings", 1))

        # Second session with the same fix -> count 2 -> auto-apply threshold reached.
        doc2 = self._doc("More fttings here")
        self._put(doc2.id, "More fittings here")
        self.assertEqual(DictionaryEntry.objects.get(wrong="fttings").count, 2)
        pairs = corrections.dictionary_pairs()
        self.assertIn(("fttings", "fittings"), pairs)
        applied = local_ocr._apply_learned([{"page": 1, "type": "text", "text": "fttings again", "rows": None, "box": None}])
        self.assertEqual(applied[0]["text"], "fittings again")

    def test_unchanged_put_records_nothing(self):
        from .models import CorrectionEvent
        doc = self._doc("same text")
        self.assertEqual(self._put(doc.id, "same text").status_code, 200)
        self.assertEqual(CorrectionEvent.objects.filter(document=doc).count(), 0)

    def test_dictionary_endpoints(self):
        from .models import DictionaryEntry
        entry = DictionaryEntry.objects.create(wrong="recieve", right="receive", count=3)
        entries = self.client.get("/api/corrections/dictionary").json()
        mine = [e for e in entries if e["id"] == entry.id]
        self.assertEqual(mine[0]["auto_applies"], True)
        self.assertEqual(self.client.delete(f"/api/corrections/dictionary/{entry.id}").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/corrections/dictionary/{entry.id}").status_code, 404)

    def test_structure_validation_and_plumbing(self):
        r = self.client.post("/api/documents/parse",
                             files={"file": ("a.png", PNG_BYTES, "image/png")},
                             data={"structure": "turbo"})
        self.assertEqual(r.status_code, 422)
        blocks = [{"page": 1, "type": "text", "text": "hi", "rows": None, "box": None}]
        with patch("parsing.services.local_ocr.parse_file", return_value=fake_local(blocks)) as mocked:
            r = self.client.post("/api/documents/parse",
                                 files={"file": ("a.png", PNG_BYTES, "image/png")},
                                 data={"structure": "deep"})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(mocked.call_args.kwargs["structure_override"], "deep")

    @override_settings(MEDIA_ROOT=_MEDIA)
    def test_pdf_two_column_order(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("PyMuPDF not installed")
        doc = fitz.open()
        page = doc.new_page(width=1000, height=1000)
        page.insert_textbox(fitz.Rect(40, 100, 460, 300),
                            "Left column first paragraph about payments and totals to remember later today.")
        page.insert_textbox(fitz.Rect(540, 100, 960, 300),
                            "Right column first paragraph about delivery and schedules for tomorrow morning.")
        page.insert_textbox(fitz.Rect(40, 340, 460, 520),
                            "Left column second paragraph continues here with closing remarks and thanks.")
        page.insert_textbox(fitz.Rect(540, 340, 960, 520),
                            "Right column second paragraph continues here with signatures and contact details.")
        buf = io.BytesIO(); doc.save(buf); doc.close()
        r = self.client.post("/api/documents/parse",
                             files={"file": ("two.pdf", buf.getvalue(), "application/pdf")})
        self.assertEqual(r.status_code, 201, r.text)
        texts = _norm_texts(r.json()["blocks"])
        lefts = [i for i, t in enumerate(texts) if t.startswith("Left")]
        rights = [i for i, t in enumerate(texts) if t.startswith("Right")]
        self.assertTrue(lefts and rights, texts)
        self.assertLess(max(lefts), min(rights), texts)  # whole left column before right column
