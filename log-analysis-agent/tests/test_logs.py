import gzip
import io
import json
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from db_analyst import AnalysisError
from log_analyst import cli, discovery
from log_analyst.analysis import model_facts


class LogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "evidence"
        self.root.mkdir()
        self.config = self.base / "config.json"
        self.config.write_text('{"ai":{"api_style":"v1"}}')
        self.enterContext(patch.dict(os.environ, {
            "AZURE_OPENAI_ENDPOINT": "https://gateway.invalid", "AZURE_OPENAI_DEPLOYMENT": "example",
            "AZURE_OPENAI_API_KEY": "fake-test-key"}))

    def test_arbitrary_layout_archives_and_decompressed_deduplication(self):
        sub = self.root / "any" / "server_BK"
        sub.mkdir(parents=True)
        raw = b"2026-12-08 09:00:00 INFO payment started\n2026-12-08 09:01:00 INFO payment completed in 52 ms\n"
        (self.root / "custom").write_bytes(raw)
        (sub / "worker.log.1").write_bytes(raw)
        (sub / "old.gz").write_bytes(gzip.compress(raw))
        (sub / "another.gz").write_bytes(gzip.compress(b"WARN retry connection\n"))
        with zipfile.ZipFile(sub / "snapshots.zip", "w") as z:
            z.writestr("backup.log.2026-12-08", raw)
            z.writestr("../outside.log", "FATAL disk full\n")
        (self.root / "notes.txt").write_text("Some error handling notes\n")
        (sub / "image").write_bytes(b"\x00ERROR")
        (sub / "bad.zip").write_bytes(b"not zip")
        before = {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()}
        data = discovery.Scan(self.root).run()
        self.assertEqual((data["events"], data["analysed"], data["duplicates"], data["skipped"]), (4, 3, 3, 3))
        self.assertEqual(data["levels"], {"INFO": 2, "WARN": 1, "FATAL": 1})
        self.assertFalse((self.base / "outside.log").exists())
        self.assertEqual(before, {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()})

    def test_multiline_timing_and_aggregate_privacy(self):
        (self.root / "private-name.log").write_text(
            "2026-12-07 11:30:00,101 ERROR [thread] com.example.PayClient - payment failed password=secret99\n"
            "java.sql.SQLException: user=person@example.net\n"
            "    at com.example.PayClient.doTransfer(PayClient.java:11)\n"
            "Caused by: java.net.SocketTimeoutException: timed out\n"
            "2026-12-07 12:30:00,101 ERROR [thread] com.example.PayClient - payment failed password=another\n"
            "Caused by: java.net.SocketTimeoutException: timed out\n")
        (self.root / "activity.jsonl").write_text(json.dumps({
            "timestamp": "2026-12-08T01:00:00+04:00", "level": "INFO", "message": "batch job completed for 4555555555555555",
            "duration_ms": 10200}) + "\n")
        data = discovery.Scan(self.root).run()
        self.assertEqual(data["events"], 3)
        self.assertEqual(data["timeline"]["2026-12-07"]["ERROR"], 2)
        self.assertEqual(data["timeline"]["2026-12-07"]["INFO"], 1)
        self.assertEqual(data["signals"]["timeout"], 2)
        self.assertEqual(data["signals"]["slow operation"], 1)
        self.assertEqual(data["patterns"][0]["cause"], "SocketTimeoutException")
        self.assertEqual(data["patterns"][0]["line"], 1)
        self.assertEqual(data["patterns"][-1]["mean_ms"], 10200)
        for value in ("secret99", "person@example.net", "4555555555555555"):
            self.assertNotIn(value, json.dumps(data))
        for value in ("PayClient", "private-name", "SocketTimeoutException", "2026-12-07", "example", "source"):
            self.assertNotIn(value, json.dumps(model_facts(data)))

    def test_access_and_tomcat_records(self):
        (self.root / "http.txt").write_text(
            '10.1.1.1 - - [08/Dec/2026:01:02:03 +0000] "GET /orders/124?token=private HTTP/1.1" 503 94\n'
            '10.1.1.1 [08/Dec/2026:01:03:03 +0000] GET /orders/125;jsessionid=private HTTP/1.1 200 40\n')
        (self.root / "service.log").write_text("Dec 8, 2026 5:10:08 AM org.apache.coyote.Protocol pause\n"
                                              "SEVERE: connection refused\n", encoding="utf-16")
        data = discovery.Scan(self.root).run()
        self.assertEqual(data["statuses"], {503: 1, 200: 1})
        self.assertEqual(data["levels"], {"ERROR": 2, "INFO": 1})
        self.assertNotIn("private", json.dumps(data))
        self.assertIn("GET /orders/*", json.dumps(data))

    def test_skip_limit_without_publishing_partial_events(self):
        (self.root / "ok.log").write_text("INFO job started\n")
        (self.root / "too-big.gz").write_bytes(gzip.compress(b"ERROR hidden\n" * 200))
        with patch.object(discovery, "MAX_FILE", 100):
            data = discovery.Scan(self.root).run()
        self.assertEqual(data["levels"], {"INFO": 1})
        self.assertEqual(data["skipped"], 1)

    def test_required_ai_and_safe_reports(self):
        with zipfile.ZipFile(self.root / "audit.zip", "w") as z:
            z.writestr("<script>.log", "WARN user=confidential token=fake123 payment retry\n")
        reply = dict(assessment="Risk <script>", migration="test", reviews=[
            dict(ref="P1", observation="Retry observed", recommendation="Review", validation="Confirm")])
        payload = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(reply)}}]}
        with patch("urllib.request.build_opener") as factory:
            call = factory.return_value.open
            call.return_value = io.BytesIO(json.dumps(payload).encode())
            self.assertEqual(cli.main(["run", str(self.root), "--config", str(self.config)]), 0)
            request = call.call_args.args[0]
            self.assertIn(b"log_assessment", request.data)
            for value in (b"confidential", b"fake123", b"audit.zip", b"<script>", b"fake-test-key"):
                self.assertNotIn(value, request.data)
        report = next(self.base.rglob("report.html"))
        self.assertNotIn("<script>", report.read_text())
        self.assertIn("P1", report.with_suffix(".md").read_text())
        self.assertEqual(json.loads((report.parent / "analysis.json").read_text())["events"], 1)
        with patch.object(cli.LogAnalyst, "review", side_effect=AnalysisError("model unavailable")), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["run", str(self.root), "--config", str(self.config)]), 1)
        self.assertEqual(len(list(self.base.rglob("report.html"))), 1)

    def test_empty_input_and_output_inside_source_abort_before_ai(self):
        with patch.object(cli.LogAnalyst, "review") as model:
            with self.assertRaisesRegex(AnalysisError, "No readable"):
                cli.execute(self.root, self.config, False)
            self.config.write_text('{"output_dir":"evidence/reports"}')
            with self.assertRaisesRegex(AnalysisError, "outside"):
                cli.execute(self.root, self.config, False)
            model.assert_not_called()
