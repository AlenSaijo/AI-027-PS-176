from __future__ import annotations

import json
import threading
from decimal import Decimal
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .engine import BillingEngine
from .io import load_catalogue, load_rates, read_json
from .reporting import build_daily_report, write_outputs


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, indent=2, default=str).encode("utf-8")


def _format_invoice_text(inv: dict[str, Any]) -> str:
    lines = [
        f"JEWELLERY TAX INVOICE: {inv['invoice_id']}",
        f"Timestamp: {inv['timestamp']}",
        f"Customer: {inv['customer_id']}",
        "-" * 60,
    ]
    for line in inv["lines"]:
        lines.append(
            f"{line['tag_id']} | {line['metal']} {line['purity']} | net {line['net_weight']} g | "
            f"metal {line['metal_value']} | making {line['making']} | wastage {line['wastage']} | "
            f"stones {line['stone_value']}"
        )
    lines += [
        "-" * 60,
        f"GST: {inv['totals']['gst']}",
        f"Old-gold exchange: {inv['totals']['exchange_value']}",
        f"Scheme discount: {inv['totals']['scheme_discount']}",
        f"Round off: {inv['totals']['round_off']}",
        f"PAYABLE: Rs {inv['totals']['payable']}",
    ]
    return "\n".join(lines)


class BillingWebState:
    """Thread-safe container holding the active BillingEngine and batch outputs."""

    def __init__(self, data_dir: str | Path, commands_path: str | Path, out_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.commands_path = Path(commands_path)
        self.out_dir = Path(out_dir)
        self._lock = threading.Lock()
        self.engine: BillingEngine | None = None
        self.rejected: list[dict[str, Any]] = []
        self.returns: list[dict[str, Any]] = []
        self.load_error: str | None = None
        self.reload_batch()

    def reload_batch(self) -> dict[str, Any]:
        with self._lock:
            try:
                engine = BillingEngine(
                    load_rates(self.data_dir / "rate_board.json"),
                    load_catalogue(self.data_dir / "catalogue.csv"),
                    read_json(self.data_dir / "customers.json"),
                    read_json(self.data_dir / "schemes.json"),
                )
                commands = read_json(self.commands_path)
                if not isinstance(commands, list):
                    raise ValueError(f"Commands file must contain a JSON array: {self.commands_path}")
            except Exception as exc:
                self.engine = None
                self.rejected = []
                self.returns = []
                self.load_error = f"Failed to load workspace data: {exc}"
                return self._snapshot_unlocked()

            rejected: list[dict[str, Any]] = []
            returns: list[dict[str, Any]] = []
            for command in commands:
                kind = str(command.get("type", "INVOICE")).upper()
                try:
                    if kind == "INVOICE":
                        inv_id = str(command.get("invoice_id", ""))
                        if any(x["invoice_id"] == inv_id for x in engine.accepted_invoices):
                            raise ValueError(f"Duplicate invoice_id: {inv_id}")
                        engine.create_invoice(command)
                    elif kind == "RETURN":
                        returns.append(engine.process_return(command))
                    else:
                        raise ValueError(f"Unknown command type: {kind}")
                except Exception as exc:
                    rejected.append(
                        {
                            "command_id": command.get("invoice_id", "UNKNOWN"),
                            "reason": str(exc),
                            "command": command,
                        }
                    )
            self.engine = engine
            self.rejected = rejected
            self.returns = returns
            self.load_error = None
            invoices_dir = self.out_dir / "invoices"
            if invoices_dir.exists():
                for stale in list(invoices_dir.glob("*.json")) + list(invoices_dir.glob("*.txt")):
                    stale.unlink()
            write_outputs(self.out_dir, self.engine.accepted_invoices, self.rejected, self.returns)
            return self._snapshot_unlocked()

    def run_command(self, command: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        with self._lock:
            if self.engine is None:
                reason = self.load_error or "Billing engine is not initialized"
                return False, {
                    "ok": False,
                    "status": "ERROR",
                    "reason": reason,
                    "snapshot": self._snapshot_unlocked(),
                }
            kind = str(command.get("type", "INVOICE")).upper()
            try:
                if kind == "INVOICE":
                    inv_id = str(command.get("invoice_id", ""))
                    if any(x["invoice_id"] == inv_id for x in self.engine.accepted_invoices):
                        raise ValueError(f"Duplicate invoice_id: {inv_id}")
                    result = self.engine.create_invoice(command)
                    outcome = {"ok": True, "status": "ACCEPTED", "result": result}
                elif kind == "RETURN":
                    result = self.engine.process_return(command)
                    self.returns.append(result)
                    outcome = {"ok": True, "status": result["type"], "result": result}
                else:
                    raise ValueError(f"Unknown command type: {kind}")
            except Exception as exc:
                rejection = {
                    "command_id": command.get("invoice_id", "UNKNOWN"),
                    "reason": str(exc),
                    "command": command,
                }
                self.rejected.append(rejection)
                outcome = {"ok": False, "status": "REJECTED", "reason": str(exc), "rejection": rejection}
            write_outputs(self.out_dir, self.engine.accepted_invoices, self.rejected, self.returns)
            outcome["snapshot"] = self._snapshot_unlocked()
            return outcome["ok"], outcome

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_unlocked()

    def _snapshot_unlocked(self) -> dict[str, Any]:
        if self.engine is None:
            return {
                "error": self.load_error or "Billing engine not loaded",
                "paths": {
                    "data_dir": str(self.data_dir),
                    "commands_path": str(self.commands_path),
                    "out_dir": str(self.out_dir),
                },
                "summary": {
                    "accepted_count": 0,
                    "rejected_count": 0,
                    "returns_count": 0,
                    "total_metal_value": "0.00",
                    "total_gst": "0.00",
                    "total_exchange_value": "0.00",
                    "total_payable": "0.00",
                    "total_refunds": "0.00",
                },
                "invoices": [],
                "returns": [],
                "rejections": [],
                "daily_report": [],
                "reference": {
                    "catalogue": [],
                    "rates": [],
                    "customers": {},
                    "schemes": {},
                },
            }

        invoices = []
        total_payable = Decimal("0")
        total_metal = Decimal("0")
        total_gst = Decimal("0")
        total_exchange = Decimal("0")
        for inv in self.engine.accepted_invoices:
            totals = inv["totals"]
            total_payable += totals["payable"]
            total_metal += totals["metal_value"]
            total_gst += totals["gst"]
            total_exchange += totals["exchange_value"]
            invoices.append({**inv, "receipt_text": _format_invoice_text(inv)})

        total_refunds = sum((Decimal(str(r["refund"])) for r in self.returns), Decimal("0"))
        daily_report = build_daily_report(self.engine.accepted_invoices, [])
        catalogue = [
            {
                "tag_id": item.tag_id,
                "metal": item.metal,
                "purity": item.purity,
                "gross_weight": str(item.gross_weight),
                "stone_weight": str(item.stone_weight),
                "net_weight": str(item.net_weight),
                "making_type": item.making_type,
                "making_value": str(item.making_value),
                "wastage_percent": str(item.wastage_percent),
                "stone_value": str(item.stone_value),
                "huid": item.huid,
                "handcrafted": item.handcrafted,
                "sold": bool(item.huid and item.huid in self.engine.used_huids),
            }
            for item in self.engine.catalogue.values()
        ]
        rates = [
            {
                "metal": r.metal,
                "purity": r.purity,
                "rate_per_gram": str(r.rate_per_gram),
                "effective_at": r.effective_at,
            }
            for r in self.engine.rates
        ]
        return {
            "error": None,
            "paths": {
                "data_dir": str(self.data_dir),
                "commands_path": str(self.commands_path),
                "out_dir": str(self.out_dir),
            },
            "summary": {
                "accepted_count": len(invoices),
                "rejected_count": len(self.rejected),
                "returns_count": len(self.returns),
                "total_metal_value": f"{total_metal:.2f}",
                "total_gst": f"{total_gst:.2f}",
                "total_exchange_value": f"{total_exchange:.2f}",
                "total_payable": f"{total_payable:.2f}",
                "total_refunds": f"{total_refunds:.2f}",
            },
            "invoices": invoices,
            "returns": self.returns,
            "rejections": self.rejected,
            "daily_report": daily_report,
            "reference": {
                "catalogue": catalogue,
                "rates": rates,
                "customers": self.engine.customers,
                "schemes": self.engine.schemes,
            },
        }


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI-027 PS-176 · Jewellery Retail Billing Engine</title>
  <style>
    :root {
      --bg: #f7f4ee;
      --surface: #ffffff;
      --surface-alt: #fbf9f4;
      --border: #e4dccb;
      --ink: #1f2421;
      --muted: #66635b;
      --gold: #a97c24;
      --gold-soft: #f5ecd8;
      --green: #166534;
      --green-bg: #dcfce7;
      --red: #991b1b;
      --red-bg: #fee2e2;
      --blue: #1e40af;
      --blue-bg: #dbeafe;
      --amber: #92400e;
      --amber-bg: #fef3c7;
      --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      --sans: "Segoe UI", system-ui, -apple-system, sans-serif;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: var(--sans);
      background: var(--bg);
      color: var(--ink);
      line-height: 1.45;
    }
    header {
      background: #181a18;
      color: #f8f5ee;
      padding: 18px 28px;
      border-bottom: 3px solid var(--gold);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
    }
    .brand h1 {
      margin: 0;
      font-size: 1.25rem;
      letter-spacing: 0.02em;
      font-weight: 700;
    }
    .brand p {
      margin: 4px 0 0;
      font-size: 0.82rem;
      color: #c8bfa9;
      font-family: var(--mono);
    }
    .header-actions {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
    }
    button, .btn {
      font-family: var(--sans);
      font-size: 0.86rem;
      font-weight: 600;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--ink);
      padding: 8px 14px;
      border-radius: 8px;
      cursor: pointer;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }
    button:hover, .btn:hover { background: var(--surface-alt); }
    button.primary {
      background: var(--gold);
      color: #fff;
      border-color: var(--gold);
    }
    button.primary:hover { filter: brightness(0.95); }
    main {
      max-width: 1280px;
      margin: 0 auto;
      padding: 22px 24px 48px;
    }
    .kpis {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
      gap: 14px;
      margin-bottom: 22px;
    }
    .kpi {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 15px 18px;
    }
    .kpi-label {
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
      font-weight: 600;
    }
    .kpi-value {
      margin-top: 6px;
      font-size: 1.45rem;
      font-weight: 700;
      font-variant-numeric: tabular-nums;
    }
    .kpi-sub {
      margin-top: 4px;
      font-size: 0.8rem;
      color: var(--muted);
    }
    .tabs {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      border-bottom: 1px solid var(--border);
      padding-bottom: 10px;
      margin-bottom: 18px;
    }
    .tab {
      border: 1px solid transparent;
      background: transparent;
      color: var(--muted);
      padding: 8px 14px;
      border-radius: 8px;
      font-weight: 600;
    }
    .tab.active {
      background: var(--gold-soft);
      color: #6d4f12;
      border-color: #dec99a;
    }
    .panel { display: none; }
    .panel.active { display: block; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 18px;
      margin-bottom: 16px;
    }
    .card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
      margin-bottom: 12px;
    }
    .card-title {
      margin: 0;
      font-size: 1.02rem;
      font-weight: 700;
    }
    .split {
      display: grid;
      grid-template-columns: 360px 1fr;
      gap: 16px;
      align-items: start;
    }
    @media (max-width: 900px) {
      .split { grid-template-columns: 1fr; }
    }
    .invoice-list-item {
      width: 100%;
      text-align: left;
      padding: 12px 14px;
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--surface);
      margin-bottom: 8px;
      display: block;
    }
    .invoice-list-item.selected {
      border-color: var(--gold);
      background: var(--gold-soft);
    }
    .row-between {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
    }
    .mono { font-family: var(--mono); }
    .num { font-variant-numeric: tabular-nums; text-align: right; }
    .badge {
      display: inline-block;
      padding: 2px 9px;
      border-radius: 999px;
      font-size: 0.74rem;
      font-weight: 700;
      letter-spacing: 0.03em;
    }
    .badge-green { background: var(--green-bg); color: var(--green); }
    .badge-red { background: var(--red-bg); color: var(--red); }
    .badge-blue { background: var(--blue-bg); color: var(--blue); }
    .badge-amber { background: var(--amber-bg); color: var(--amber); }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.88rem;
    }
    th, td {
      padding: 9px 10px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      vertical-align: top;
    }
    th {
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      background: var(--surface-alt);
    }
    .totals-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 10px;
      margin-top: 14px;
    }
    .total-box {
      background: var(--surface-alt);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 10px 12px;
    }
    .total-box .label { font-size: 0.76rem; color: var(--muted); }
    .total-box .val { font-size: 1rem; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
    pre {
      background: #181a18;
      color: #f3efe6;
      padding: 14px;
      border-radius: 10px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 0.82rem;
      margin: 0;
    }
    .form-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
      gap: 12px;
      margin-bottom: 14px;
    }
    label.field {
      display: flex;
      flex-direction: column;
      gap: 5px;
      font-size: 0.82rem;
      font-weight: 600;
      color: var(--muted);
    }
    input, select {
      font-family: var(--sans);
      font-size: 0.9rem;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: #fff;
      color: var(--ink);
    }
    .banner {
      padding: 11px 14px;
      border-radius: 8px;
      margin-bottom: 14px;
      font-size: 0.9rem;
      display: none;
    }
    .banner.show { display: block; }
    .banner.ok { background: var(--green-bg); color: var(--green); border: 1px solid #bbf7d0; }
    .banner.err { background: var(--red-bg); color: var(--red); border: 1px solid #fecaca; }
    .muted { color: var(--muted); font-size: 0.85rem; }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <h1>Jewellery Retail Billing Engine</h1>
      <p id="paths-subtitle">Loading workspace state...</p>
    </div>
    <div class="header-actions">
      <a class="btn" href="/api/files/daily_metal_report.csv" download="daily_metal_report.csv">Download Metal CSV</a>
      <button class="primary" id="rerun-btn" onclick="rerunBatch()">Re-run Batch Commands</button>
    </div>
  </header>

  <main>
    <div id="status-banner" class="banner"></div>
    <section class="kpis" id="kpis">
      <div class="kpi"><div class="kpi-label">Workspace</div><div class="kpi-value">Loading...</div><div class="kpi-sub">Connecting to billing engine</div></div>
    </section>

    <nav class="tabs" id="tabs">
      <button class="tab active" data-tab="invoices">Invoices</button>
      <button class="tab" data-tab="report">Daily Metal Report</button>
      <button class="tab" data-tab="returns">Returns &amp; Rejections</button>
      <button class="tab" data-tab="reference">Catalogue &amp; Rates</button>
      <button class="tab" data-tab="simulator">Run Command</button>
    </nav>

    <section id="panel-invoices" class="panel active">
      <div class="split">
        <div class="card">
          <div class="card-header">
            <h2 class="card-title">Accepted Invoices</h2>
            <span class="muted" id="invoice-count-label">Loading...</span>
          </div>
          <div id="invoice-list"><p class="muted">Loading invoices...</p></div>
        </div>
        <div id="invoice-detail"></div>
      </div>
    </section>

    <section id="panel-report" class="panel">
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Daily Metal-Wise Sales &amp; Exchange Report</h2>
          <div style="display:flex;gap:8px;">
            <a class="btn" href="/api/files/daily_metal_report.json" target="_blank">View JSON</a>
            <a class="btn" href="/api/files/daily_metal_report.csv" download="daily_metal_report.csv">Download CSV</a>
          </div>
        </div>
        <div id="daily-report-table"></div>
      </div>
    </section>

    <section id="panel-returns" class="panel">
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Processed Returns</h2>
          <a class="btn" href="/api/files/returns.json" target="_blank">returns.json</a>
        </div>
        <div id="returns-table"></div>
      </div>
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Rejected Commands</h2>
          <a class="btn" href="/api/files/rejections.json" target="_blank">rejections.json</a>
        </div>
        <div id="rejections-table"></div>
      </div>
    </section>

    <section id="panel-reference" class="panel">
      <div class="card">
        <div class="card-header"><h2 class="card-title">Tagged Jewellery Catalogue</h2></div>
        <div id="catalogue-table"></div>
      </div>
      <div class="card">
        <div class="card-header"><h2 class="card-title">Historical Rate Board</h2></div>
        <div id="rates-table"></div>
      </div>
      <div class="split" style="grid-template-columns: 1fr 1fr;">
        <div class="card">
          <div class="card-header"><h2 class="card-title">Customers</h2></div>
          <div id="customers-table"></div>
        </div>
        <div class="card">
          <div class="card-header"><h2 class="card-title">Savings Schemes</h2></div>
          <div id="schemes-table"></div>
        </div>
      </div>
    </section>

    <section id="panel-simulator" class="panel">
      <div class="card">
        <div class="card-header">
          <h2 class="card-title">Execute Interactive Invoice or Return Command</h2>
          <span class="muted">Runs directly through BillingEngine and updates output files</span>
        </div>
        <div class="form-grid">
          <label class="field">Command Type
            <select id="cmd-type" onchange="toggleCommandFields()">
              <option value="INVOICE">INVOICE</option>
              <option value="RETURN">RETURN</option>
            </select>
          </label>
          <label class="field">Invoice ID
            <input id="cmd-invoice-id" value="INV-0003" />
          </label>
          <label class="field">Timestamp (ISO)
            <input id="cmd-timestamp" value="2026-12-06T14:30:00" />
          </label>
        </div>

        <div id="invoice-fields">
          <div class="form-grid">
            <label class="field">Customer
              <select id="cmd-customer"></select>
            </label>
            <label class="field">Catalogue Tag
              <select id="cmd-tag"></select>
            </label>
            <label class="field">Making Discount (%)
              <input id="cmd-making-discount" type="number" min="0" max="50" step="0.5" value="0" />
            </label>
            <label class="field">Scheme (Optional)
              <select id="cmd-scheme">
                <option value="">None</option>
              </select>
            </label>
            <label class="field">Payment Mode
              <select id="cmd-pay-mode">
                <option value="UPI">UPI</option>
                <option value="CARD">CARD</option>
                <option value="BANK">BANK</option>
                <option value="CHEQUE">CHEQUE</option>
                <option value="CASH">CASH</option>
              </select>
            </label>
            <label class="field">Payment Amount (Rs)
              <input id="cmd-pay-amount" type="number" step="0.01" value="50000" />
            </label>
          </div>
        </div>

        <div style="display:flex;gap:10px;align-items:center;">
          <button class="primary" id="execute-cmd-btn" onclick="submitCommand()">Execute Command</button>
          <span class="muted">Use "Re-run Batch Commands" in the header anytime to reset to the input command file.</span>
        </div>
      </div>
    </section>
  </main>

  <script>
    let STATE = null;
    let SELECTED_INVOICE_ID = null;
    let INVOICE_VIEW_MODE = "structured";

    function esc(v) {
      return String(v ?? "").replace(/[&<>\"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;"
      }[c]));
    }

    function rs(v) {
      const n = Number(v);
      if (Number.isNaN(n)) return "Rs " + esc(v);
      const sign = n < 0 ? "-" : "";
      const abs = Math.abs(n).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      return sign + "Rs " + abs;
    }

    function showBanner(msg, ok) {
      const el = document.getElementById("status-banner");
      el.textContent = msg;
      el.className = "banner show " + (ok ? "ok" : "err");
    }

    function clearBanner() {
      const el = document.getElementById("status-banner");
      el.textContent = "";
      el.className = "banner";
    }

    function renderErrorState(message) {
      document.getElementById("paths-subtitle").textContent = "Workspace unavailable";
      document.getElementById("kpis").innerHTML = `
        <div class="kpi"><div class="kpi-label">Status</div><div class="kpi-value" style="color:var(--red);">Error</div><div class="kpi-sub">${esc(message)}</div></div>
      `;
      document.getElementById("invoice-count-label").textContent = "Unavailable";
      document.getElementById("invoice-list").innerHTML = `<p class="muted">${esc(message)}</p>`;
      document.getElementById("invoice-detail").innerHTML = `<div class="card"><p class="muted">${esc(message)}</p></div>`;
      document.getElementById("daily-report-table").innerHTML = `<p class="muted">${esc(message)}</p>`;
      document.getElementById("returns-table").innerHTML = `<p class="muted">${esc(message)}</p>`;
      document.getElementById("rejections-table").innerHTML = `<p class="muted">${esc(message)}</p>`;
      showBanner(message, false);
    }

    document.getElementById("tabs").addEventListener("click", (e) => {
      const btn = e.target.closest(".tab");
      if (!btn) return;
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById("panel-" + btn.dataset.tab).classList.add("active");
    });

    async function loadState() {
      if (window.location.protocol === "file:") {
        renderErrorState("Open this dashboard through the running backend server (e.g. http://127.0.0.1:8000), not directly as a local file.");
        return;
      }
      document.getElementById("paths-subtitle").textContent = "Loading workspace state...";
      try {
        const res = await fetch("/api/state", { cache: "no-store" });
        let data = null;
        try {
          data = await res.json();
        } catch (_) {
          data = null;
        }
        if (!res.ok || !data || data.error) {
          const msg = (data && data.error) ? data.error : `Backend returned HTTP ${res.status}`;
          renderErrorState(msg);
          return;
        }
        STATE = data;
        if (!SELECTED_INVOICE_ID || !STATE.invoices.some((i) => i.invoice_id === SELECTED_INVOICE_ID)) {
          SELECTED_INVOICE_ID = STATE.invoices.length ? STATE.invoices[0].invoice_id : null;
        }
        clearBanner();
        render();
      } catch (err) {
        renderErrorState(`Unable to reach backend service (${err && err.message ? err.message : "connection failed"}).`);
      }
    }

    async function rerunBatch() {
      const btn = document.getElementById("rerun-btn");
      const originalText = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Running...";
      try {
        const res = await fetch("/api/run", { method: "POST", cache: "no-store" });
        let data = null;
        try {
          data = await res.json();
        } catch (_) {
          data = null;
        }
        if (!res.ok || !data || data.error) {
          const msg = (data && data.error) ? data.error : `Batch execution failed (HTTP ${res.status})`;
          renderErrorState(msg);
          return;
        }
        STATE = data;
        SELECTED_INVOICE_ID = STATE.invoices.length ? STATE.invoices[0].invoice_id : null;
        render();
        showBanner(
          `Batch complete. Accepted: ${STATE.summary.accepted_count}, Rejected: ${STATE.summary.rejected_count}, Returns: ${STATE.summary.returns_count}.`,
          true
        );
      } catch (err) {
        showBanner(`Failed to reach backend service (${err && err.message ? err.message : "connection failed"}).`, false);
      } finally {
        btn.disabled = false;
        btn.textContent = originalText;
      }
    }

    function toggleCommandFields() {
      const isReturn = document.getElementById("cmd-type").value === "RETURN";
      document.getElementById("invoice-fields").style.display = isReturn ? "none" : "block";
    }

    async function submitCommand() {
      if (!STATE) {
        showBanner("Workspace state is not loaded yet.", false);
        return;
      }
      const type = document.getElementById("cmd-type").value;
      const invoiceId = document.getElementById("cmd-invoice-id").value.trim();
      const ts = document.getElementById("cmd-timestamp").value.trim();
      if (!invoiceId || !ts) {
        showBanner("Invoice ID and Timestamp are required.", false);
        return;
      }
      const payload = type === "RETURN"
        ? { type: "RETURN", invoice_id: invoiceId, return_timestamp: ts }
        : {
            type: "INVOICE",
            invoice_id: invoiceId,
            timestamp: ts,
            customer_id: document.getElementById("cmd-customer").value,
            items: [{ tag_id: document.getElementById("cmd-tag").value }],
            making_discount_percent: document.getElementById("cmd-making-discount").value || "0",
            ...(document.getElementById("cmd-scheme").value ? { scheme_id: document.getElementById("cmd-scheme").value } : {}),
            payments: [{
              mode: document.getElementById("cmd-pay-mode").value,
              amount: document.getElementById("cmd-pay-amount").value || "0"
            }]
          };
      const btn = document.getElementById("execute-cmd-btn");
      const originalText = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Executing...";
      try {
        const res = await fetch("/api/command", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (data && data.snapshot) {
          STATE = data.snapshot;
        }
        if (res.ok && data && data.ok) {
          if (type === "INVOICE") SELECTED_INVOICE_ID = data.result.invoice_id;
          render();
          showBanner(`${data.status} ${invoiceId} processed successfully.`, true);
        } else {
          if (STATE) render();
          const reason = (data && (data.reason || data.error)) || `Command failed (HTTP ${res.status})`;
          showBanner(`REJECTED ${invoiceId}: ${reason}`, false);
        }
      } catch (err) {
        showBanner(`Failed to execute command (${err && err.message ? err.message : "connection failed"}).`, false);
      } finally {
        btn.disabled = false;
        btn.textContent = originalText;
      }
    }

    function render() {
      if (!STATE) return;
      const s = STATE.summary;
      document.getElementById("paths-subtitle").textContent =
        `data=${STATE.paths.data_dir} | commands=${STATE.paths.commands_path} | out=${STATE.paths.out_dir}`;

      document.getElementById("kpis").innerHTML = `
        <div class="kpi"><div class="kpi-label">Accepted Invoices</div><div class="kpi-value">${s.accepted_count}</div><div class="kpi-sub">Rejected: ${s.rejected_count}</div></div>
        <div class="kpi"><div class="kpi-label">Total Metal Sales</div><div class="kpi-value">${rs(s.total_metal_value)}</div><div class="kpi-sub">GST Collected: ${rs(s.total_gst)}</div></div>
        <div class="kpi"><div class="kpi-label">Net Payable Sum</div><div class="kpi-value">${rs(s.total_payable)}</div><div class="kpi-sub">After scheme &amp; exchange</div></div>
        <div class="kpi"><div class="kpi-label">Old-Gold Exchange</div><div class="kpi-value">${rs(s.total_exchange_value)}</div><div class="kpi-sub">Adjusted in invoices</div></div>
        <div class="kpi"><div class="kpi-label">Returns Processed</div><div class="kpi-value">${s.returns_count}</div><div class="kpi-sub">Total Refund: ${rs(s.total_refunds)}</div></div>
      `;

      renderInvoices();
      renderDailyReport();
      renderReturnsAndRejections();
      renderReference();
      populateSimulatorSelects();
    }

    function renderInvoices() {
      document.getElementById("invoice-count-label").textContent = `${STATE.invoices.length} invoice(s)`;
      const listEl = document.getElementById("invoice-list");
      if (!STATE.invoices.length) {
        listEl.innerHTML = `<p class="muted">No accepted invoices yet.</p>`;
        document.getElementById("invoice-detail").innerHTML = `<div class="card"><p class="muted">Select an invoice to view details.</p></div>`;
        return;
      }
      listEl.innerHTML = STATE.invoices.map((inv) => `
        <button class="invoice-list-item ${inv.invoice_id === SELECTED_INVOICE_ID ? "selected" : ""}"
                onclick="selectInvoice('${esc(inv.invoice_id)}')">
          <div class="row-between">
            <strong class="mono">${esc(inv.invoice_id)}</strong>
            <span class="badge badge-green">${esc(inv.status)}</span>
          </div>
          <div class="row-between" style="margin-top:6px;">
            <span class="muted">${esc(inv.customer_id)} · ${esc(inv.timestamp)}</span>
            <strong class="num">${rs(inv.totals.payable)}</strong>
          </div>
        </button>
      `).join("");

      const inv = STATE.invoices.find((i) => i.invoice_id === SELECTED_INVOICE_ID) || STATE.invoices[0];
      const detailEl = document.getElementById("invoice-detail");
      const linesRows = inv.lines.map((l) => `
        <tr>
          <td class="mono">${esc(l.tag_id)}</td>
          <td>${esc(l.metal)} ${esc(l.purity)}</td>
          <td class="mono">${esc(l.huid || "—")}</td>
          <td class="num">${esc(l.gross_weight)} / ${esc(l.net_weight)} g</td>
          <td class="num">${rs(l.rate_per_gram)}</td>
          <td class="num">${rs(l.metal_value)}</td>
          <td class="num">${rs(l.making)}</td>
          <td class="num">${rs(l.wastage)}</td>
          <td class="num">${rs(l.stone_value)}</td>
          <td class="num"><strong>${rs(l.subtotal_before_gst)}</strong></td>
        </tr>
      `).join("");

      const oldGoldHtml = inv.old_gold && inv.old_gold.length ? `
        <h3 style="margin:18px 0 8px;font-size:0.95rem;">Old-Gold Exchange</h3>
        <table>
          <thead><tr><th>Weight (g)</th><th>Purity</th><th class="num">24K Rate</th><th class="num">Melting Loss</th><th class="num">Gross</th><th class="num">Net Exchange</th></tr></thead>
          <tbody>
            ${inv.old_gold.map((o) => `
              <tr>
                <td class="num">${esc(o.weight)}</td>
                <td>${esc(o.tested_purity_fraction)}</td>
                <td class="num">${rs(o.buy_rate_24k)}</td>
                <td class="num">${esc(o.melting_loss_percent)}%</td>
                <td class="num">${rs(o.gross_value)}</td>
                <td class="num"><strong>${rs(o.exchange_value)}</strong></td>
              </tr>`).join("")}
          </tbody>
        </table>` : "";

      const schemeHtml = inv.scheme ? `
        <div class="total-box" style="margin-top:12px;">
          <div class="label">Savings Scheme Applied (${esc(inv.scheme.scheme_id)})</div>
          <div class="val">${esc(inv.scheme.paid_months)} months · Bonus ${rs(inv.scheme.bonus)} · Redeemed ${rs(inv.scheme.redeemed)}</div>
        </div>` : "";

      const paymentsHtml = (inv.payments || []).map((p) => `<span class="badge badge-blue">${esc(p.mode)}: ${rs(p.amount)}</span>`).join(" ");

      let bodyHtml = "";
      if (INVOICE_VIEW_MODE === "text") {
        bodyHtml = `<pre>${esc(inv.receipt_text)}</pre>`;
      } else if (INVOICE_VIEW_MODE === "json") {
        const clean = { ...inv };
        delete clean.receipt_text;
        bodyHtml = `<pre>${esc(JSON.stringify(clean, null, 2))}</pre>`;
      } else {
        const t = inv.totals;
        bodyHtml = `
          <div style="overflow-x:auto;">
            <table>
              <thead>
                <tr>
                  <th>Tag</th><th>Metal</th><th>HUID</th><th class="num">Gross / Net</th>
                  <th class="num">Rate/g</th><th class="num">Metal</th><th class="num">Making</th>
                  <th class="num">Wastage</th><th class="num">Stones</th><th class="num">Subtotal</th>
                </tr>
              </thead>
              <tbody>${linesRows}</tbody>
            </table>
          </div>
          <div class="totals-grid">
            <div class="total-box"><div class="label">Taxable Base</div><div class="val">${rs(t.taxable_base)}</div></div>
            <div class="total-box"><div class="label">GST (${esc(t.gst_rate_percent)}%)</div><div class="val">${rs(t.gst)}</div></div>
            <div class="total-box"><div class="label">Scheme Discount</div><div class="val">${rs(t.scheme_discount)}</div></div>
            <div class="total-box"><div class="label">Old-Gold Exchange</div><div class="val">${rs(t.exchange_value)}</div></div>
            <div class="total-box"><div class="label">Round Off</div><div class="val">${esc(t.round_off)}</div></div>
            <div class="total-box" style="border-color:var(--gold);background:var(--gold-soft);">
              <div class="label">Final Payable</div><div class="val">${rs(t.payable)}</div>
            </div>
          </div>
          ${schemeHtml}
          ${oldGoldHtml}
          <div style="margin-top:14px;"><strong>Payments:</strong> ${paymentsHtml || '<span class="muted">None recorded</span>'}</div>
        `;
      }

      detailEl.innerHTML = `
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title mono">${esc(inv.invoice_id)}</h2>
              <div class="muted">Customer: <strong>${esc(inv.customer_id)}</strong> · ${esc(inv.timestamp)}</div>
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              <button class="${INVOICE_VIEW_MODE === "structured" ? "primary" : ""}" onclick="setInvoiceMode('structured')">Breakdown</button>
              <button class="${INVOICE_VIEW_MODE === "text" ? "primary" : ""}" onclick="setInvoiceMode('text')">Receipt (.txt)</button>
              <button class="${INVOICE_VIEW_MODE === "json" ? "primary" : ""}" onclick="setInvoiceMode('json')">JSON</button>
            </div>
          </div>
          ${bodyHtml}
        </div>
      `;
    }

    function selectInvoice(id) {
      SELECTED_INVOICE_ID = id;
      renderInvoices();
    }

    function setInvoiceMode(mode) {
      INVOICE_VIEW_MODE = mode;
      renderInvoices();
    }

    function renderDailyReport() {
      const rows = STATE.daily_report;
      const el = document.getElementById("daily-report-table");
      if (!rows.length) {
        el.innerHTML = `<p class="muted">No daily metal report rows available.</p>`;
        return;
      }
      el.innerHTML = `
        <table>
          <thead>
            <tr>
              <th>Date</th><th>Metal / Category</th><th class="num">Net Weight (g)</th>
              <th class="num">Metal Sales Value</th><th class="num">Exchange Value</th><th class="num">Invoice Lines</th>
            </tr>
          </thead>
          <tbody>
            ${rows.map((r) => `
              <tr>
                <td class="mono">${esc(r.date)}</td>
                <td><span class="badge ${r.metal === "GOLD_EXCHANGE" ? "badge-amber" : "badge-blue"}">${esc(r.metal)}</span></td>
                <td class="num">${esc(r.metal_net_weight)}</td>
                <td class="num">${rs(r.metal_sales_value)}</td>
                <td class="num">${rs(r.exchange_value)}</td>
                <td class="num">${esc(r.invoice_line_count)}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      `;
    }

    function renderReturnsAndRejections() {
      const retEl = document.getElementById("returns-table");
      retEl.innerHTML = STATE.returns.length ? `
        <table>
          <thead><tr><th>Invoice</th><th>Return Timestamp</th><th class="num">Days</th><th>Resolution</th><th class="num">Refund</th><th>Note</th></tr></thead>
          <tbody>
            ${STATE.returns.map((r) => `
              <tr>
                <td class="mono">${esc(r.invoice_id)}</td>
                <td class="mono">${esc(r.return_timestamp)}</td>
                <td class="num">${esc(r.days_since_sale)}</td>
                <td><span class="badge ${r.type === "REFUND" ? "badge-amber" : "badge-blue"}">${esc(r.type)}</span></td>
                <td class="num"><strong>${rs(r.refund)}</strong></td>
                <td>${esc(r.note)}</td>
              </tr>`).join("")}
          </tbody>
        </table>` : `<p class="muted">No returns recorded.</p>`;

      const rejEl = document.getElementById("rejections-table");
      rejEl.innerHTML = STATE.rejections.length ? `
        <table>
          <thead><tr><th>Command ID</th><th>Reason</th><th>Command</th></tr></thead>
          <tbody>
            ${STATE.rejections.map((r) => `
              <tr>
                <td class="mono"><span class="badge badge-red">${esc(r.command_id)}</span></td>
                <td>${esc(r.reason)}</td>
                <td><pre>${esc(JSON.stringify(r.command, null, 2))}</pre></td>
              </tr>`).join("")}
          </tbody>
        </table>` : `<p class="muted">No rejected commands (0 rejections).</p>`;
    }

    function renderReference() {
      const ref = STATE.reference;
      document.getElementById("catalogue-table").innerHTML = `
        <table>
          <thead>
            <tr>
              <th>Tag</th><th>Metal</th><th>Purity</th><th class="num">Gross / Net (g)</th>
              <th>Making</th><th class="num">Wastage</th><th class="num">Stones</th><th>HUID</th><th>Status</th>
            </tr>
          </thead>
          <tbody>
            ${ref.catalogue.map((c) => `
              <tr>
                <td class="mono">${esc(c.tag_id)}</td>
                <td>${esc(c.metal)}</td>
                <td>${esc(c.purity)}</td>
                <td class="num">${esc(c.gross_weight)} / ${esc(c.net_weight)}</td>
                <td>${esc(c.making_type)} (${esc(c.making_value)})</td>
                <td class="num">${esc(c.wastage_percent)}% ${c.handcrafted ? "(Handcrafted)" : ""}</td>
                <td class="num">${rs(c.stone_value)}</td>
                <td class="mono">${esc(c.huid || "—")}</td>
                <td>${c.sold ? '<span class="badge badge-amber">SOLD</span>' : '<span class="badge badge-green">AVAILABLE</span>'}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;

      document.getElementById("rates-table").innerHTML = `
        <table>
          <thead><tr><th>Effective At</th><th>Metal</th><th>Purity</th><th class="num">Rate / g</th></tr></thead>
          <tbody>
            ${ref.rates.map((r) => `
              <tr>
                <td class="mono">${esc(r.effective_at)}</td>
                <td>${esc(r.metal)}</td>
                <td>${esc(r.purity)}</td>
                <td class="num">${rs(r.rate_per_gram)}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;

      document.getElementById("customers-table").innerHTML = `
        <table>
          <thead><tr><th>ID</th><th>Name</th><th>PAN</th></tr></thead>
          <tbody>
            ${Object.entries(ref.customers).map(([id, c]) => `
              <tr>
                <td class="mono">${esc(id)}</td>
                <td>${esc(c.name || "—")}</td>
                <td class="mono">${esc(c.pan || "None")}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;

      document.getElementById("schemes-table").innerHTML = `
        <table>
          <thead><tr><th>Scheme ID</th><th>Customer</th><th class="num">Instalment</th><th class="num">Paid Months</th></tr></thead>
          <tbody>
            ${Object.entries(ref.schemes).map(([id, sc]) => `
              <tr>
                <td class="mono">${esc(id)}</td>
                <td class="mono">${esc(sc.customer_id)}</td>
                <td class="num">${rs(sc.monthly_instalment)}</td>
                <td class="num">${esc(sc.paid_months)}</td>
              </tr>`).join("")}
          </tbody>
        </table>`;
    }

    function populateSimulatorSelects() {
      const custSel = document.getElementById("cmd-customer");
      const prevCust = custSel.value;
      custSel.innerHTML = Object.entries(STATE.reference.customers)
        .map(([id, c]) => `<option value="${esc(id)}">${esc(id)} — ${esc(c.name || "")}</option>`).join("");
      if (prevCust) custSel.value = prevCust;

      const tagSel = document.getElementById("cmd-tag");
      const prevTag = tagSel.value;
      tagSel.innerHTML = STATE.reference.catalogue
        .map((c) => `<option value="${esc(c.tag_id)}">${esc(c.tag_id)} (${esc(c.metal)} ${esc(c.purity)}, ${esc(c.net_weight)}g${c.sold ? ", SOLD" : ""})</option>`).join("");
      if (prevTag) tagSel.value = prevTag;

      const schSel = document.getElementById("cmd-scheme");
      const prevSch = schSel.value;
      schSel.innerHTML = `<option value="">None</option>` + Object.entries(STATE.reference.schemes)
        .map(([id, sc]) => `<option value="${esc(id)}">${esc(id)} (${esc(sc.customer_id)}, ${esc(sc.paid_months)}m)</option>`).join("");
      if (prevSch) schSel.value = prevSch;
    }

    loadState();
  </script>
</body>
</html>
"""


def make_handler(state: BillingWebState):
    class BillingHTTPHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, "text/html; charset=utf-8", INDEX_HTML.encode("utf-8"))
                return
            if path == "/api/state":
                snap = state.snapshot()
                status = HTTPStatus.INTERNAL_SERVER_ERROR if snap.get("error") else HTTPStatus.OK
                self._send(status, "application/json; charset=utf-8", _json_bytes(snap))
                return
            allowed_files = {
                "/api/files/daily_metal_report.json": ("application/json; charset=utf-8", state.out_dir / "daily_metal_report.json"),
                "/api/files/daily_metal_report.csv": ("text/csv; charset=utf-8", state.out_dir / "daily_metal_report.csv"),
                "/api/files/returns.json": ("application/json; charset=utf-8", state.out_dir / "returns.json"),
                "/api/files/rejections.json": ("application/json; charset=utf-8", state.out_dir / "rejections.json"),
            }
            if path in allowed_files:
                ctype, file_path = allowed_files[path]
                if not file_path.exists():
                    self._send(HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", _json_bytes({"error": "File not found"}))
                    return
                self._send(HTTPStatus.OK, ctype, file_path.read_bytes())
                return
            if path.startswith("/api/files/invoices/"):
                name = path.removeprefix("/api/files/invoices/")
                if "/" not in name and "\\" not in name and (name.endswith(".json") or name.endswith(".txt")):
                    file_path = state.out_dir / "invoices" / name
                    if file_path.exists():
                        ctype = "application/json; charset=utf-8" if name.endswith(".json") else "text/plain; charset=utf-8"
                        self._send(HTTPStatus.OK, ctype, file_path.read_bytes())
                        return
                self._send(HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", _json_bytes({"error": "Invoice file not found"}))
                return
            self._send(HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", _json_bytes({"error": "Not found"}))

        def do_POST(self) -> None:
            path = urlparse(self.path).path
            if path == "/api/run":
                snapshot = state.reload_batch()
                status = HTTPStatus.INTERNAL_SERVER_ERROR if snapshot.get("error") else HTTPStatus.OK
                self._send(status, "application/json; charset=utf-8", _json_bytes(snapshot))
                return
            if path == "/api/command":
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(length)
                    payload = json.loads(raw.decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise ValueError("Command payload must be a JSON object")
                except Exception as exc:
                    self._send(HTTPStatus.BAD_REQUEST, "application/json; charset=utf-8", _json_bytes({"ok": False, "error": str(exc)}))
                    return
                ok, outcome = state.run_command(payload)
                if ok:
                    status = HTTPStatus.OK
                elif outcome.get("status") == "ERROR":
                    status = HTTPStatus.INTERNAL_SERVER_ERROR
                else:
                    status = HTTPStatus.UNPROCESSABLE_ENTITY
                self._send(status, "application/json; charset=utf-8", _json_bytes(outcome))
                return
            self._send(HTTPStatus.NOT_FOUND, "application/json; charset=utf-8", _json_bytes({"error": "Not found"}))

    return BillingHTTPHandler


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def create_server(
    data_dir: str | Path,
    commands_path: str | Path,
    out_dir: str | Path,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> tuple[ReusableThreadingHTTPServer, BillingWebState]:
    state = BillingWebState(data_dir, commands_path, out_dir)
    server = ReusableThreadingHTTPServer((host, port), make_handler(state))
    return server, state


def serve(
    data_dir: str | Path,
    commands_path: str | Path,
    out_dir: str | Path,
    host: str = "127.0.0.1",
    port: int = 8000,
) -> None:
    server, state = create_server(data_dir, commands_path, out_dir, host=host, port=port)
    snap = state.snapshot()
    actual_host, actual_port = server.server_address
    print(f"Jewellery Billing Engine UI running at http://{actual_host}:{actual_port}", flush=True)
    if snap.get("error"):
        print(f"Warning: {snap['error']}", flush=True)
    else:
        summary = snap["summary"]
        print(
            f"Loaded batch outputs -> Accepted: {summary['accepted_count']} | "
            f"Rejected: {summary['rejected_count']} | Returns: {summary['returns_count']}",
            flush=True,
        )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server.")
    finally:
        server.server_close()
