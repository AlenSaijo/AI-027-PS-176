import re
from decimal import Decimal
from .models import CatalogueItem

HUID_RE = re.compile(r"^[A-Z0-9]{6}$")
CASH_LIMIT = Decimal("200000")

def validate_catalogue_item(item: CatalogueItem):
    if item.gross_weight <= 0:
        raise ValueError(f"{item.tag_id}: gross weight must be positive")
    if item.stone_weight < 0 or item.stone_weight > item.gross_weight:
        raise ValueError(f"{item.tag_id}: stone weight must be between zero and gross weight")
    if item.net_weight <= 0:
        raise ValueError(f"{item.tag_id}: net weight must be positive")
    if item.making_type not in {"PER_GRAM", "PERCENT"}:
        raise ValueError(f"{item.tag_id}: making_type must be PER_GRAM or PERCENT")
    if item.making_value < 0 or item.wastage_percent < 0 or item.stone_value < 0:
        raise ValueError(f"{item.tag_id}: charges, wastage and stone value cannot be negative")
    if item.metal == "GOLD" and item.gross_weight >= Decimal("2.000"):
        if not HUID_RE.fullmatch(item.huid):
            raise ValueError(f"{item.tag_id}: gold item >= 2 g requires a valid 6-character alphanumeric HUID")

def validate_pan(customer, invoice_value):
    pan = str(customer.get("pan", "")).strip().upper()
    if invoice_value >= CASH_LIMIT and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan):
        raise ValueError("PAN is mandatory for invoice value >= Rs 2,00,000")

def validate_cash_payments(payments, customer_id, prior_cash_by_customer_date, invoice_date):
    cash = sum((Decimal(str(p["amount"])) for p in payments if p["mode"].upper() == "CASH"), Decimal("0"))
    already = prior_cash_by_customer_date.get((customer_id, invoice_date), Decimal("0"))
    if cash >= CASH_LIMIT or already + cash >= CASH_LIMIT:
        raise ValueError("Cash receipt >= Rs 2,00,000 per invoice or per customer per day is refused")
    return cash
