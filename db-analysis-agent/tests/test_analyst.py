import contextlib
import io
import json
import os
import ssl
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymysql

from db_analyst import AnalysisError, catalog, cli, connection


class ConnectionTests(unittest.TestCase):
    def test_formats_and_scope(self):
        for text in ("mysql://reader:p%40ss%3Bw@db:3307/books",
                     "jdbc:mysql://db:3307/books?user=reader&password=p%40ss%3Bw&useSSL=true",
                     'Server=db;Port=3307;User Id=reader;Pwd="p@ss;w";Database=books;SslMode=VerifyFull;'):
            self.assertEqual(connection.parse_connection(text), dict(host="db", user="reader", password="p@ss;w",
                                                                      port=3307, database="books"))
        self.assertNotIn("database", connection.parse_connection("Server=db;Uid=u;Pwd=p;"))
        for suffix in ("mysql", "sys", "books?init_command=foo", "books?user=other",
                       "books?useSSL=false", "books?sslMode=disabled", "books?local_infile=true"):
            with self.assertRaises(AnalysisError):
                connection.parse_connection("mysql://reader:test@db/" + suffix)

    def test_driver_requires_tls_before_authentication(self):
        driver = pymysql.connect
        with patch.object(pymysql, "connect", side_effect=lambda **kw: driver(defer_connect=True, **kw)):
            conn = connection.connect({"user": "reader", "host": "db"}, None)
        self.assertTrue(conn.ctx.check_hostname)
        self.assertEqual(conn.ctx.verify_mode, ssl.CERT_REQUIRED)
        conn.server_version = "5.7.39"
        conn.server_capabilities = 0
        with self.assertRaises(pymysql.OperationalError) as err:
            conn._request_authentication()
        self.assertEqual(err.exception.args[0], 2026)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "config.json"
        self.config.write_text(json.dumps({"ai": {"endpoint": "https://gateway.test/openai", "model": "deployment",
                                                   "auth_header": "Ocp-Apim-Subscription-Key"}}))
        self.enterContext(patch.dict(os.environ, {
            "DB_CONNECTION_STRING": "mysql://reader:PRIVATE@db", "AZURE_OPENAI_API_KEY": "FAKE_KEY",
            "AZURE_OPENAI_ENDPOINT": "", "AZURE_OPENAI_DEPLOYMENT": ""}))
        self.conn = self.enterContext(patch.object(catalog, "connect")).return_value
        self.cur = self.conn.cursor.return_value.__enter__.return_value
        self.cur.execute.side_effect = self.execute
        self.http = self.enterContext(patch("urllib.request.build_opener")).return_value.open
        self.http.side_effect = self.respond
        self.calls = []
        self.read_only = 1
        self.selected = None
        self.table_count = 1
        self.column_count = 1
        self.ref = "S1T1"

    def execute(self, sql, args=None):
        self.calls.append((sql, args))
        if sql.startswith("SELECT VERSION"):
            self.cur.fetchone.return_value = dict(version="5.7.39", ro=self.read_only, selected_db=self.selected)
        elif "SCHEMATA" in sql:
            self.cur.fetchall.return_value = [{"db_name": n} for n in ("sys", "mysql", "information_schema",
                                                                         "performance_schema", "private_db", "second")]
        elif sql == catalog.TABLES:
            self.cur.fetchall.return_value = [
                dict(tbl=f"private`tbl{i}", kind="BASE TABLE", engine="InnoDB", estimated_rows=10,
                     data_bytes=42, index_bytes=30, collation_name="utf8_general_ci") for i in range(self.table_count)
            ] + [dict(tbl="<script>", kind="VIEW", engine=None, estimated_rows=None,
                      data_bytes=None, index_bytes=None, collation_name=None)]
        elif sql == catalog.COLUMNS:
            self.cur.fetchall.return_value = [
                dict(tbl=f"private`tbl{i}", col=col, dtype="int", type_display="int(11)", nullable="YES",
                     key_type="", extra="", collation_name=None, has_default=0, max_bytes=None)
                for i in range(self.table_count) for col in ["password"] + [f"col`{j}" for j in range(self.column_count)]]
        elif sql == catalog.LOGIC["routines"]:
            self.cur.fetchall.return_value = [dict(obj="hidden_proc", kind="PROCEDURE", body="INSERT INTO a VALUES ('RAW_LITERAL')")]
        elif sql == catalog.LOGIC["events"]:
            raise pymysql.OperationalError(1142, "denied")
        elif "bounded_sample" in sql:
            self.cur.fetchone.return_value = {"sampled": 7, **{f"{k}{i}": 4 for k in "nd" for i in range(20)}}
        elif sql == catalog.FOREIGN_KEYS:
            self.cur.fetchall.return_value = [dict(tbl="private`tbl0", fk="fk1", col=c, parent_table="parent",
                                                   parent_schema="external_name", parent_col=c, on_delete="CASCADE",
                                                   on_update="RESTRICT") for c in ("first", "second")]
        else:
            self.cur.fetchall.return_value = []

    def respond(self, req, timeout):
        self.conn.rollback.assert_called_once()
        self.conn.close.assert_called_once()
        self.assertEqual(req.full_url, "https://gateway.test/openai/deployments/deployment/chat/completions?api-version=2025-04-01-preview")
        self.assertEqual(req.get_header("Ocp-apim-subscription-key"), "FAKE_KEY")
        for forbidden in ("PRIVATE", "private_db", "private`tbl", "password", "RAW_LITERAL", "hidden_proc",
                          "external_name", "FAKE_KEY", "sampled", "distinct_non_null"):
            self.assertNotIn(forbidden, req.data.decode())
        review = {"assessment": "Summary", "migration": "Rehearse", "reviews": [
            dict(ref=self.ref, observation="<script>", recommendation="Review", validation="Confirm")]}
        return io.BytesIO(json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(review)}}]}).encode())

    def test_discovery_report_and_no_row_queries_by_default(self):
        cli.execute(self.config, False, False)
        self.assertEqual([sql for sql, args in self.calls[:2]], ["SET SESSION TRANSACTION READ ONLY", "START TRANSACTION READ ONLY"])
        self.assertTrue(all(sql.startswith("SELECT") and "bounded_sample" not in sql for sql, _ in self.calls[2:]))
        self.assertEqual([args for sql, args in self.calls if sql == catalog.TABLES], [("private_db",), ("second",)])
        report = next(self.root.rglob("report.html"))
        self.assertNotIn("<script>", report.read_text())
        self.assertTrue(report.with_suffix(".md").exists())
        raw = (report.parent / "analysis.json").read_text()
        for forbidden in ("PRIVATE", "RAW_LITERAL", "FAKE_KEY"):
            self.assertNotIn(forbidden, raw)
        schema = json.loads(raw)["schemas"][0]
        self.assertEqual(len(schema["tables"][0]["foreign_keys"][0]["columns"]), 2)
        self.assertEqual(schema["logic"][0]["signals"], ["INSERT"])
        self.assertIn("access denied", schema["warnings"][0])

    def test_profiling_is_bounded_and_skips_views_and_sensitive_columns(self):
        self.table_count, self.column_count = 52, 21
        self.selected = "private_db"
        data = catalog.collect({"database": self.selected}, None, check=False, profile=True)
        self.assertFalse(any("SCHEMATA" in sql for sql, _ in self.calls))
        queries = [sql for sql, _ in self.calls if "bounded_sample" in sql]
        self.assertEqual(len(queries), 50)
        for query in queries:
            self.assertIn("LIMIT 1000", query)
            self.assertIn("`private_db`.`private``tbl", query)
            self.assertIn("`col``0`", query)
            self.assertNotIn("password", query)
            self.assertEqual(query.count("COUNT(DISTINCT"), 20)
        tables = data["schemas"][0]["tables"]
        self.assertEqual(tables[0]["profile"]["columns"][0]["nulls"], 3)
        self.assertIn("skipped", tables[-1]["profile"])

    def test_read_only_failure_aborts_before_discovery(self):
        self.read_only = 0
        with self.assertRaisesRegex(AnalysisError, "read-only"):
            cli.execute(self.config, False, True)
        self.assertEqual(len(self.calls), 3)
        self.conn.rollback.assert_called_once()
        self.conn.close.assert_called_once()
        self.http.assert_not_called()

    def test_check_uses_synthetic_ai_evidence_only(self):
        cli.execute(self.config, True, False)
        self.assertNotIn(catalog.COLUMNS, [sql for sql, _ in self.calls])
        self.assertIn(b"primary_key", self.http.call_args.args[0].data)
        self.assertFalse(list(self.root.rglob("report.*")))

    def test_unverified_ai_reference_and_driver_errors_fail_closed(self):
        self.ref = "unknown"
        with self.assertRaisesRegex(AnalysisError, "unknown reference"):
            cli.execute(self.config, False, False)
        self.assertFalse(list(self.root.rglob("report.*")))
        self.cur.execute.side_effect = pymysql.OperationalError(1045, "PRIVATE")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["check", "--config", str(self.config)]), 1)
        self.assertIn("1045", err.getvalue())
        self.assertNotIn("PRIVATE", err.getvalue())
