import json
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
        with urlopen(f"http://127.0.0.1:{self.port}{path}") as resp:
            return resp.status, resp.read().decode("utf-8")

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

    def test_index_and_state_endpoints(self):
        status, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("Jewellery Retail Billing Engine", html)

        status, body = self._get("/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["summary"]["accepted_count"], 2)
        self.assertEqual(state["summary"]["returns_count"], 1)
        self.assertEqual(state["summary"]["rejected_count"], 0)
        self.assertEqual([i["invoice_id"] for i in state["invoices"]], ["INV-0001", "INV-0002"])

        status, csv_text = self._get("/api/files/daily_metal_report.csv")
        self.assertEqual(status, 200)
        self.assertIn("GOLD,55736.00", csv_text)

    def test_interactive_command_accept_reject_and_reset(self):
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
        self.assertEqual(bad["snapshot"]["summary"]["rejected_count"], 1)

        # Re-running batch resets back to the input command file state.
        status, reset_state = self._post("/api/run")
        self.assertEqual(status, 200)
        self.assertEqual(reset_state["summary"]["accepted_count"], 2)
        self.assertEqual(reset_state["summary"]["rejected_count"], 0)
