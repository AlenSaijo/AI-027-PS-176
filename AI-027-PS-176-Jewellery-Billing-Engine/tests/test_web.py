import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from jewellery_billing.web import create_server

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class WebServerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.server, self.state = create_server(
            PROJECT_ROOT / "data",
            PROJECT_ROOT / "data" / "invoice_commands.json",
            self.tmp.name,
            host="127.0.0.1",
            port=0,
        )
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.tmp.cleanup()

    def _get(self, path):
        try:
            with urlopen(f"http://127.0.0.1:{self.port}{path}") as resp:
                return resp.status, resp.read().decode("utf-8")
        except HTTPError as err:
            return err.code, err.read().decode("utf-8")

    def _post(self, path, payload=None):
        data = b"" if payload is None else json.dumps(payload).encode("utf-8")
        req = Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_served_javascript_has_valid_syntax(self):
        status, html = self._get("/")
        self.assertEqual(status, 200)
        match = re.search(r"<script>(.*)</script>", html, re.DOTALL)
        self.assertIsNotNone(match)
        node = shutil.which("node")
        if node:
            proc = subprocess.run(
                [node, "--check", "-"],
                input=match.group(1),
                text=True,
                capture_output=True,
            )
            self.assertEqual(proc.returncode, 0, msg=f"JS syntax error: {proc.stderr}")

    def test_index_state_and_report_files(self):
        status, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("Jewellery Retail Billing Engine", html)

        status, body = self._get("/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertIsNone(state["error"])
        self.assertEqual(state["summary"]["accepted_count"], 2)
        self.assertEqual(state["summary"]["returns_count"], 1)
        self.assertEqual(state["summary"]["rejected_count"], 0)
        self.assertEqual([i["invoice_id"] for i in state["invoices"]], ["INV-0001", "INV-0002"])

        inv1 = state["invoices"][0]
        self.assertEqual(inv1["totals"]["gst"], "1869.56")
        self.assertEqual(inv1["totals"]["making"], "1296.00")
        self.assertEqual(inv1["totals"]["wastage"], "2786.80")
        self.assertEqual(inv1["totals"]["exchange_value"], "13655.16")
        self.assertEqual(inv1["totals"]["payable"], "-6499.00")

        self.assertEqual(len(state["reference"]["catalogue"]), 4)
        self.assertEqual(len(state["reference"]["rates"]), 8)
        self.assertIn("C-001", state["reference"]["customers"])
        self.assertIn("SCH-001", state["reference"]["schemes"])

        status, csv_text = self._get("/api/files/daily_metal_report.csv")
        self.assertEqual(status, 200)
        self.assertIn("GOLD,55736.00,8.00,0,1", csv_text)

        status, inv_json = self._get("/api/files/invoices/INV-0001.json")
        self.assertEqual(status, 200)
        self.assertIn("INV-0001", inv_json)

        status, inv_txt = self._get("/api/files/invoices/INV-0001.txt")
        self.assertEqual(status, 200)
        self.assertIn("PAYABLE: Rs -6499.00", inv_txt)

    def test_interactive_command_accept_reject_and_reset_no_duplicates(self):
        status, res = self._post(
            "/api/command",
            {
                "type": "INVOICE",
                "invoice_id": "INV-0003",
                "timestamp": "2026-12-06T15:00:00",
                "customer_id": "C-001",
                "items": [{"tag_id": "G-1002"}],
                "payments": [{"mode": "UPI", "amount": "50000"}],
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["snapshot"]["summary"]["accepted_count"], 3)
        self.assertTrue((Path(self.tmp.name) / "invoices" / "INV-0003.json").exists())

        # Duplicate invoice_id should be rejected cleanly.
        status, dup_id = self._post(
            "/api/command",
            {
                "type": "INVOICE",
                "invoice_id": "INV-0003",
                "timestamp": "2026-12-06T15:05:00",
                "customer_id": "C-001",
                "items": [{"tag_id": "G-1003"}],
                "payments": [{"mode": "UPI", "amount": "50000"}],
            },
        )
        self.assertEqual(status, 422)
        self.assertFalse(dup_id["ok"])
        self.assertIn("Duplicate invoice_id", dup_id["reason"])

        # Duplicate HUID for G-1001 (already sold in INV-0001) should be rejected.
        status, bad = self._post(
            "/api/command",
            {
                "type": "INVOICE",
                "invoice_id": "INV-0004",
                "timestamp": "2026-12-06T15:10:00",
                "customer_id": "C-001",
                "items": [{"tag_id": "G-1001"}],
                "payments": [{"mode": "UPI", "amount": "100000"}],
            },
        )
        self.assertEqual(status, 422)
        self.assertFalse(bad["ok"])
        self.assertIn("Duplicate HUID", bad["reason"])
        self.assertEqual(bad["snapshot"]["summary"]["rejected_count"], 2)

        # Re-running batch resets back to the input command file state without duplicates.
        status, reset_state = self._post("/api/run")
        self.assertEqual(status, 200)
        self.assertEqual(reset_state["summary"]["accepted_count"], 2)
        self.assertEqual(reset_state["summary"]["rejected_count"], 0)
        self.assertFalse((Path(self.tmp.name) / "invoices" / "INV-0003.json").exists())

        # Re-running a second time produces identical count (no duplicates).
        status, rerun_again = self._post("/api/run")
        self.assertEqual(status, 200)
        self.assertEqual(rerun_again["summary"]["accepted_count"], 2)

    def test_missing_data_files_returns_meaningful_error(self):
        missing_dir = Path(self.tmp.name) / "nonexistent_data"
        srv, _ = create_server(missing_dir, missing_dir / "commands.json", self.tmp.name, host="127.0.0.1", port=0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/state") as resp:
                    code, body = resp.status, json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                code, body = err.code, json.loads(err.read().decode("utf-8"))
            self.assertEqual(code, 500)
            self.assertIn("Failed to load workspace data", body["error"])
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)
