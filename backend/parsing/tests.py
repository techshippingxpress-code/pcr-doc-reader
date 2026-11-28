import os
import shutil
import tempfile
from unittest.mock import patch

from django.test import SimpleTestCase, TransactionTestCase, override_settings

from .services import blocks as blocklib
from .services import insights

TABLE = (
    "<table><tr><td>Sr. No</td><td>PARTICULARS</td><td>QTY PCS.</td><td>SIZE</td>"
    "<td>RATE</td><td>AMOUNT</td></tr>"
    "<tr><td>1)</td><td>Pipe</td><td>2</td><td></td><td>195</td><td>390-</td></tr>"
    "<tr><td>2)</td><td>Labour</td><td></td><td></td><td>800</td><td>800</td></tr>"
    "<tr><td>Rupees in words</td><td>Total</td><td>1190-</td></tr></table>"
)
OTHER_TABLE = "<table><tr><td>Name</td><td>City</td></tr><tr><td>Asha</td><td>Pune</td></tr></table>"


def fake_response(*items, pages=1):
    blocks = [{"type": t, "content": c} for t, c in items]
    return {"code": 0, "data": {"result": {"outputs": {"json": {"pages": [
        {"page_num": 0, "blocks": blocks}] + [{"page_num": n, "blocks": []} for n in range(1, pages)]}}}}}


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


_MEDIA = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=_MEDIA)
class ApiTests(TransactionTestCase):  # routes run in worker threads, so TestCase rollback would not cover them
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(_MEDIA, ignore_errors=True)

    def test_original_file_is_stored_served_and_deleted(self):
        with patch("parsing.services.somark.parse_file", return_value=fake_response(("text", "hello"))):
            doc = self.client.post("/api/documents/parse",
                                   files={"file": ("my scan.png", b"PNGDATA", "image/png")}).json()
        self.assertTrue(doc["has_file"])
        r = self.client.get(f"/api/documents/{doc['id']}/file")
        self.assertEqual((r.status_code, r.content, r.headers["content-type"]), (200, b"PNGDATA", "image/png"))
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")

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

    def setUp(self):
        shutil.rmtree(os.path.join(_MEDIA, "uploads"), ignore_errors=True)  # files left by other tests
        from fastapi.testclient import TestClient
        from .api import app
        self.client = TestClient(app)

    def test_rejects_bad_type(self):
        r = self.client.post("/api/documents/parse", files={"file": ("a.txt", b"hi", "text/plain")})
        self.assertEqual(r.status_code, 415)

    def test_full_flow(self):
        resp = fake_response(("title", "Report"), ("table", TABLE))
        with patch("parsing.services.somark.parse_file", return_value=resp):
            r = self.client.post("/api/documents/parse", files={"file": ("a.png", b"x", "image/png")})
        self.assertEqual(r.status_code, 201)
        doc = r.json()
        self.assertFalse(doc["needs_review"])

        doc["blocks"][1]["rows"][1][5] = "1"  # break a row
        r = self.client.put(f"/api/documents/{doc['id']}", json={"blocks": doc["blocks"]})
        self.assertTrue(r.json()["needs_review"])

        self.assertIn("| Sr. No |", self.client.get(f"/api/documents/{doc['id']}/export?format=md").text)
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}/export?format=bogus").status_code, 400)
        self.assertEqual(len(self.client.get("/api/documents").json()), 1)
        self.assertEqual(self.client.delete(f"/api/documents/{doc['id']}").status_code, 204)
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}").status_code, 404)

    def test_csv_404_without_tables(self):
        with patch("parsing.services.somark.parse_file", return_value=fake_response(("text", "just text"))):
            doc = self.client.post("/api/documents/parse", files={"file": ("a.png", b"x", "image/png")}).json()
        self.assertEqual(self.client.get(f"/api/documents/{doc['id']}/export?format=csv").status_code, 404)
