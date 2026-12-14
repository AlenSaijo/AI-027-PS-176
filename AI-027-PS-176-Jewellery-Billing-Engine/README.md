# AI-027 – PS-176: Jewellery Retail Billing Engine

A command-file-driven Python 3.10+ capstone implementation for jewellery retail billing.

## What is included
- Historical gold/silver rate-board loading and timestamp-based rate selection.
- CSV item catalogue with gross/stone/net weights and HUID validation.
- Invoice calculation: metal, making, eligible wastage, stones, discounts, scheme, GST, exchange and round-off.
- Old-gold exchange with tested purity and melting loss.
- Savings scheme redemption.
- Cash/PAN compliance checks, duplicate HUID protection and daily cash aggregation.
- Returns, itemised invoice output and daily metal-wise reports.
- Unit tests and synthetic sample input files.

> **Important:** The supplied PDFs specify the requirements but do not contain the promised Week 2 sample CSV/JSON data or visible expected-output files. The `data/` files in this project are clearly labelled synthetic demonstration data. Replace them with the official files when your team receives them. Do not present synthetic outputs as official expected outputs.

## Technology
- Python 3.10+
- Standard library only (no external packages required)
- One language assumption: Python. Your assignment allows either Java 17+ or Python 3.10+, but the team must agree on one language. Confirm Python with both teammates before submission.

## Run
Open this folder in VS Code / Antigravity.

### Windows
```powershell
py -3.10 -m venv .venv
.venv\Scripts\activate
python -m jewellery_billing --data data --commands data/invoice_commands.json --out output
```

### Localhost Web Dashboard
Run the built-in web UI on `http://127.0.0.1:8000`:
```powershell
python -m jewellery_billing --data data --commands data/invoice_commands.json --out output --serve
```

### macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
python -m jewellery_billing --data data --commands data/invoice_commands.json --out output
```

No third-party dependencies are required.

## Run tests
```bash
python -m unittest discover -s tests -v
```

## Input files
- `data/rate_board.json`: rate events, each with metal, purity, rate per gram and effective timestamp.
- `data/catalogue.csv`: tagged jewellery catalogue.
- `data/customers.json`: customer identity and PAN details.
- `data/schemes.json`: savings scheme account records.
- `data/invoice_commands.json`: invoice and return commands.

The command format and fields are documented in `docs/INPUT_FORMAT.md`.

## Outputs
The application creates:
- `output/invoices/<invoice_id>.json`
- `output/invoices/<invoice_id>.txt`
- `output/rejections.json`
- `output/daily_metal_report.json`
- `output/daily_metal_report.csv`

## Project structure
```text
AI-027-PS-176-Jewellery-Billing-Engine/
├── jewellery_billing/
│   ├── __init__.py
│   ├── __main__.py
│   ├── cli.py
│   ├── engine.py
│   ├── io.py
│   ├── models.py
│   ├── reporting.py
│   └── validation.py
├── data/
├── docs/
├── tests/
├── output/
├── README.md
├── DECISION_LOG.md
├── DESIGN_DOCUMENT.md
└── pyproject.toml
```

## Before final submission
1. Confirm Python as the team's language choice.
2. Replace synthetic data with the official Week 2 data from 10 SECONDS.
3. Compare all 60 visible expected invoices exactly; investigate any mismatch.
4. Add tests for every BR and edge case using official expected values.
5. Review assumptions in `DECISION_LOG.md` with the team and ask the project provider to clarify ambiguous cases.
6. Each teammate must own, commit and explain their module in the viva.
7. Add your Git repository link, 5-minute demo video link and final design PDF as required by the assignment email.

## Antigravity instruction
Paste the contents of `ANTIGRAVITY_PROMPT.md` into Antigravity after opening this folder. Ask it to inspect the existing implementation first, preserve the command-file interface, run the tests, and only then propose changes. Do not let it replace working business logic without tests.
