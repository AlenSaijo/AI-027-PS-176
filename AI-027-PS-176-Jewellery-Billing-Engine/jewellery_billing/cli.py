import argparse, json, sys
from pathlib import Path
from .io import load_rates, load_catalogue, read_json
from .engine import BillingEngine
from .reporting import write_outputs

def main():
    parser = argparse.ArgumentParser(description="AI-027 PS-176 Jewellery Retail Billing Engine")
    parser.add_argument("--data", default="data", help="Directory containing rate_board.json, catalogue.csv, customers.json, schemes.json")
    parser.add_argument("--commands", default="data/invoice_commands.json", help="Invoice/return command JSON")
    parser.add_argument("--out", default="output", help="Output directory")
    parser.add_argument("--serve", action="store_true", help="Start local web UI server on localhost")
    parser.add_argument("--host", default="127.0.0.1", help="Host address for --serve (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port for --serve (default: 8000)")
    args = parser.parse_args()
    if args.serve:
        from .web import serve

        serve(args.data, args.commands, args.out, host=args.host, port=args.port)
        return
    data = Path(args.data)
    engine = BillingEngine(
        load_rates(data / "rate_board.json"),
        load_catalogue(data / "catalogue.csv"),
        read_json(data / "customers.json"),
        read_json(data / "schemes.json"),
    )
    commands = read_json(args.commands)
    rejected, returns = [], []
    for command in commands:
        kind = command.get("type", "INVOICE").upper()
        try:
            if kind == "INVOICE":
                result = engine.create_invoice(command)
                print(f"ACCEPTED {result['invoice_id']}: Rs {result['totals']['payable']}")
            elif kind == "RETURN":
                result = engine.process_return(command)
                returns.append(result)
                print(f"{result['type']} {result['invoice_id']}: Rs {result['refund']}")
            else:
                raise ValueError(f"Unknown command type: {kind}")
        except Exception as exc:
            rejected.append({"command_id": command.get("invoice_id", command.get("invoice_id", "UNKNOWN")),
                             "reason": str(exc), "command": command})
            print(f"REJECTED {command.get('invoice_id', 'UNKNOWN')}: {exc}", file=sys.stderr)
    write_outputs(args.out, engine.accepted_invoices, rejected, returns)
    print(f"\nFinished. Accepted: {len(engine.accepted_invoices)} | Rejected: {len(rejected)} | Returns: {len(returns)}")
