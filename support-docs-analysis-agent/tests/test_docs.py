import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from db_analyst import AnalysisError
from docx import Document
from openpyxl import load_workbook
from pypdf import PdfWriter

from docs_analyst.analysis import analyse, batches
from docs_analyst.cli import execute
from docs_analyst.readers import discover


class DocumentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "documents"
        self.root.mkdir()
        self.config = self.base / "config.json"
        self.config.write_text("{}")

    def test_word_heading_table_multiline_and_reordered_columns(self):
        doc = Document()
        doc.add_heading("Checkout", 1)
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = "Ref", "Functional requirement and business acceptance"
        table.cell(1, 0).text = "FR-014"
        table.cell(1, 1).text = "Print a receipt."
        table.cell(1, 1).add_paragraph("Business acceptance: The amount is visible.")
        doc.add_heading("Returns", 1)
        other = doc.add_table(rows=2, cols=3)
        for i, name in enumerate(("Acceptance criteria", "Requirement", "ID")):
            other.cell(0, i).text = name
        for i, value in enumerate(("Refund appears", "Refund the payment", "PAY-2")):
            other.cell(1, i).text = value
        doc.save(self.root / "input.docx")
        data = analyse(*discover(self.root))
        self.assertEqual(data["coverage"], {"Explicit criterion": 2})
        first, second = data["evidence"]
        self.assertEqual((first["reference"], first["acceptance"]), ("FR-014", "The amount is visible."))
        self.assertEqual((second["section"], second["reference"], second["location"]), ("Returns", "PAY-2", "Table 2, row 2"))

    def test_directory_conflict_duplicates_and_explicit_links(self):
        sub = self.root / "nested"
        sub.mkdir()
        text = "# Requirements\n| ID | Requirement | Acceptance |\n|---|---|---|\n|REQ-1|Allow refunds|TBD|\n|REQ-2|Print receipt| |\n"
        (self.root / "a.md").write_text(text)
        (sub / "copy.MD").write_text(text)
        (sub / "b.txt").write_text("REQ-1: Reject refunds\nScenarios\nTC-4: Validate REQ-2\n")
        (sub / "broken.docx").write_bytes(b"broken")
        (sub / "~$draft.docx").write_bytes(b"locked")
        data = analyse(*discover(self.root))
        self.assertEqual(data["counts"]["Requirement"], 3)
        self.assertIn("Potential conflict", {f["kind"] for f in data["findings"]})
        self.assertEqual(data["coverage"], {"Not located": 2, "Scenario reference only": 1})
        self.assertEqual(sum(doc["status"] == "analysed" for doc in data["documents"]), 2)

    def test_preview_is_offline_and_untrusted_text_is_literal(self):
        src = self.root / "case.md"
        src.write_text("# Requirements\nFR-50: =1+1\nAcceptance: Displays <script> markup\n")
        original = src.read_bytes()
        with patch("docs_analyst.cli.DocsAnalyst") as client:
            execute("preview", src, self.config)
            client.assert_not_called()
        out = next(self.base.rglob("traceability.xlsx")).parent
        sheet = load_workbook(out / "traceability.xlsx")["Requirements"]
        self.assertEqual(sheet["F2"].value, "=1+1")
        self.assertEqual(sheet["F2"].data_type, "s")
        self.assertIn("Displays", sheet["G2"].value)
        self.assertNotIn("<script>", (out / "report.html").read_text(encoding="utf-8"))
        self.assertTrue((out / "report.md").is_file())
        self.assertEqual(original, src.read_bytes())
        with self.assertRaisesRegex(AnalysisError, "outside"):
            self.config.write_text('{"output_dir":"documents"}')
            execute("preview", self.root, self.config)

    def test_scanned_pdf_has_explicit_coverage_warning(self):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        writer.write(self.root / "blank.pdf")
        (self.root / "note.txt").write_text("Users must have a receipt.")
        inventory, blocks = discover(self.root)
        self.assertEqual(len(blocks), 1)
        self.assertIn("OCR", inventory[0]["warnings"][0])

    def test_outbound_projection_and_validated_ai_citations(self):
        src = self.root / "private-contract.txt"
        src.write_text("FR-4: Record payment. Contact demo@example.invalid\npassword: secret555\n"
                       "4111 1111 1111 1111\n" + r"C:\Private Docs\restricted.docx")
        facts = batches(analyse(*discover(src)))
        self.assertIn("Record payment", json.dumps(facts))
        payload = {"assessment": "Draft", "migration": "Confirm scope", "reviews": [
            dict(ref="E00001", observation="Receipt missing", recommendation="Clarify", validation="Test")]}
        with patch.dict(os.environ, {"AZURE_OPENAI_API_KEY": "test-key", "AZURE_OPENAI_ENDPOINT": "https://example.invalid",
                                     "AZURE_OPENAI_DEPLOYMENT": "test"}), patch("urllib.request.build_opener") as factory:
            call = factory.return_value.open
            for ref in ("E00001", "E99999"):
                payload["reviews"][0]["ref"] = ref
                call.return_value = io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop",
                    "message": {"content": json.dumps(payload)}}]}).encode())
                if ref == "E00001":
                    execute("run", src, self.config)
                else:
                    with self.assertRaisesRegex(AnalysisError, "unknown reference"):
                        execute("run", src, self.config)
            body = call.call_args.args[0].data.decode()
            for forbidden in ("restricted.docx", "secret555", "demo@example.invalid", "4111", src.name,
                              "Private Docs", "location", "test-key"):
                self.assertNotIn(forbidden, body)
        self.assertEqual(len(list(self.base.rglob("analysis.json"))), 1)
