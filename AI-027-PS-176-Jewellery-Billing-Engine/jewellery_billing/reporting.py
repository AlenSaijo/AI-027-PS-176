import csv, json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

def build_daily_report(invoices, exchanges):
    report = defaultdict(lambda: {"metal_sales_value": Decimal("0"), "metal_net_weight": Decimal("0"),
                                   "exchange_value": Decimal("0"), "invoice_count": 0})
    for inv in invoices:
        day = inv["timestamp"][:10]
        for line in inv["lines"]:
            key = (day, line["metal"])
            report[key]["metal_sales_value"] += line["metal_value"]
            report[key]["metal_net_weight"] += line["net_weight"]
            report[key]["invoice_count"] += 1
        for old in inv.get("old_gold", []):
            key = (day, "GOLD_EXCHANGE")
            report[key]["exchange_value"] += old["exchange_value"]
    rows = []
    for (day, metal), vals in sorted(report.items()):
        rows.append({"date": day, "metal": metal,
                     "metal_sales_value": str(vals["metal_sales_value"]),
                     "metal_net_weight": str(vals["metal_net_weight"]),
                     "exchange_value": str(vals["exchange_value"]),
                     "invoice_line_count": vals["invoice_count"]})
    return rows

def write_outputs(out_dir, invoices, rejections, returns):
    out = Path(out_dir)
    (out / "invoices").mkdir(parents=True, exist_ok=True)
    for inv in invoices:
        path = out / "invoices" / f"{inv['invoice_id']}.json"
        path.write_text(json.dumps(inv, indent=2, default=str), encoding="utf-8")
        lines = [f"JEWELLERY TAX INVOICE: {inv['invoice_id']}", f"Timestamp: {inv['timestamp']}",
                 f"Customer: {inv['customer_id']}", "-" * 60]
        for line in inv["lines"]:
            lines.append(f"{line['tag_id']} | {line['metal']} {line['purity']} | net {line['net_weight']} g | "
                         f"metal {line['metal_value']} | making {line['making']} | wastage {line['wastage']} | "
                         f"stones {line['stone_value']}")
        lines += ["-" * 60, f"GST: {inv['totals']['gst']}",
                  f"Old-gold exchange: {inv['totals']['exchange_value']}",
                  f"Scheme discount: {inv['totals']['scheme_discount']}",
                  f"Round off: {inv['totals']['round_off']}", f"PAYABLE: Rs {inv['totals']['payable']}"]
        (out / "invoices" / f"{inv['invoice_id']}.txt").write_text("\n".join(lines), encoding="utf-8")
    (out / "rejections.json").write_text(json.dumps(rejections, indent=2), encoding="utf-8")
    (out / "returns.json").write_text(json.dumps(returns, indent=2, default=str), encoding="utf-8")
    report = build_daily_report(invoices, [])
    (out / "daily_metal_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if report:
        with open(out / "daily_metal_report.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(report[0].keys()))
            writer.writeheader()
            writer.writerows(report)
    else:
        (out / "daily_metal_report.csv").write_text("date,metal,metal_sales_value,metal_net_weight,exchange_value,invoice_line_count\n", encoding="utf-8")
