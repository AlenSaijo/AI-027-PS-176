from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, date
from .models import dec, money
from .validation import validate_catalogue_item, validate_pan, validate_cash_payments

ZERO = Decimal("0")
ONE = Decimal("1")

class BillingEngine:
    def __init__(self, rates, catalogue, customers, schemes):
        self.rates = sorted(rates, key=lambda r: r.effective_at)
        self.catalogue = catalogue
        self.customers = customers
        self.schemes = schemes
        self.used_huids = set()
        self.cash_by_customer_date = {}
        self.accepted_invoices = []
        self.returns = []

    def rate_at(self, metal, purity, timestamp):
        metal, purity = metal.upper(), purity.upper()
        eligible = [r for r in self.rates if r.metal == metal and r.purity == purity and r.effective_at <= timestamp]
        if eligible:
            return eligible[-1].rate_per_gram
        if metal == "GOLD" and purity in {"18K", "14K"}:
            base = self.rate_at("GOLD", "24K", timestamp)
            return base * (Decimal("0.75") if purity == "18K" else Decimal("0.585"))
        raise ValueError(f"No {metal} {purity} rate effective at {timestamp}")

    def _rate_for_item(self, item, timestamp, lock=None, requested_weight=None):
        today = self.rate_at(item.metal, item.purity, timestamp)
        if not lock:
            return today
        advance = dec(lock.get("advance_paid", 0))
        booking_weight = dec(lock.get("booked_weight", 0))
        if advance < dec(lock.get("booking_value", 0)) * Decimal("0.10"):
            return today
        lock_rate = dec(lock["lock_rate"])
        if requested_weight is None:
            return min(lock_rate, today)
        # Apply lock rate only to booked weight; callers split metal value by weight.
        return (min(lock_rate, today), min(booking_weight, requested_weight), today)

    def _line(self, tag_id, timestamp, making_discount_percent=ZERO, rate_lock=None):
        if tag_id not in self.catalogue:
            raise ValueError(f"Unknown catalogue tag: {tag_id}")
        item = self.catalogue[tag_id]
        validate_catalogue_item(item)
        if item.huid and item.huid in self.used_huids:
            raise ValueError(f"Duplicate HUID {item.huid}; sale blocked")
        rate = self.rate_at(item.metal, item.purity, timestamp)
        if rate_lock and item.metal == "GOLD":
            lock_result = self._rate_for_item(item, timestamp, rate_lock, item.net_weight)
            if isinstance(lock_result, tuple):
                lock_rate, locked_weight, today_rate = lock_result
                metal_value = locked_weight * lock_rate + (item.net_weight - locked_weight) * today_rate
                rate_display = today_rate
            else:
                metal_value = item.net_weight * lock_result
                rate_display = lock_result
        else:
            metal_value = item.net_weight * rate
            rate_display = rate

        if item.making_type == "PER_GRAM":
            making_before_discount = item.making_value * item.net_weight
        else:
            making_before_discount = metal_value * item.making_value / Decimal("100")
        making_before_discount = max(making_before_discount, Decimal("500"))
        discount_pct = min(max(dec(making_discount_percent), ZERO), Decimal("50"))
        making = making_before_discount * (ONE - discount_pct / Decimal("100"))

        wastage = ZERO
        if item.metal == "GOLD" and item.purity == "22K" and item.handcrafted:
            wastage = item.wastage_percent / Decimal("100") * item.net_weight * rate

        line_subtotal = metal_value + making + wastage + item.stone_value
        return {
            "tag_id": tag_id, "metal": item.metal, "purity": item.purity,
            "gross_weight": money(item.gross_weight), "stone_weight": money(item.stone_weight),
            "net_weight": money(item.net_weight), "rate_per_gram": money(rate_display),
            "metal_value": money(metal_value), "making_before_discount": money(making_before_discount),
            "making_discount_percent": money(discount_pct), "making": money(making),
            "wastage": money(wastage), "stone_value": money(item.stone_value),
            "subtotal_before_gst": money(line_subtotal), "huid": item.huid,
        }

    def _scheme_discount(self, invoice, making_total, metal_total):
        scheme_id = invoice.get("scheme_id")
        if not scheme_id:
            return ZERO, None
        if scheme_id not in self.schemes:
            raise ValueError(f"Unknown scheme account: {scheme_id}")
        scheme = self.schemes[scheme_id]
        paid_months = int(scheme.get("paid_months", 0))
        instalment = dec(scheme.get("monthly_instalment", 0))
        if paid_months < 11:
            raise ValueError("Scheme cannot be redeemed before 11 monthly instalments")
        bonus = instalment if paid_months >= 12 else ZERO
        if paid_months == 11:
            bonus = ZERO
        available = instalment * paid_months + bonus
        if paid_months < 12:
            available = instalment * paid_months
        # Scheme can be used only against metal value + making, never GST.
        redemption = min(available, metal_total + making_total)
        return money(redemption), {"scheme_id": scheme_id, "paid_months": paid_months,
                                   "bonus": money(bonus), "redeemed": money(redemption)}

    def create_invoice(self, invoice):
        invoice_id = str(invoice["invoice_id"])
        timestamp = str(invoice["timestamp"])
        invoice_date = timestamp[:10]
        customer_id = str(invoice["customer_id"])
        if customer_id not in self.customers:
            raise ValueError(f"Unknown customer: {customer_id}")
        customer = self.customers[customer_id]
        if not invoice.get("items"):
            raise ValueError("Invoice must contain at least one item")

        # Validate payment totals and daily cash limit before committing any HUID/cash state.
        payments = invoice.get("payments", [])
        cash = validate_cash_payments(payments, customer_id, self.cash_by_customer_date, invoice_date)

        lines = []
        pending_huids = []
        for entry in invoice["items"]:
            line = self._line(entry["tag_id"], timestamp,
                              invoice.get("making_discount_percent", 0),
                              invoice.get("rate_lock"))
            if line["huid"]:
                pending_huids.append(line["huid"])
            lines.append(line)
        if len(set(pending_huids)) != len(pending_huids):
            raise ValueError("Duplicate HUID within invoice; sale blocked")

        metal_total = sum((x["metal_value"] for x in lines), ZERO)
        making_total = sum((x["making"] for x in lines), ZERO)
        wastage_total = sum((x["wastage"] for x in lines), ZERO)
        stone_total = sum((x["stone_value"] for x in lines), ZERO)
        job_work = bool(invoice.get("customer_gold_job_work", False))
        taxable_base = metal_total + making_total + wastage_total + stone_total
        gst_rate = Decimal("5") if job_work else Decimal("3")
        # Assignment: 5% on making only for customer-provided gold job work.
        if job_work:
            gst = making_total * Decimal("0.05")
        else:
            gst = taxable_base * Decimal("0.03")

        scheme_discount, scheme_info = self._scheme_discount(invoice, making_total, metal_total)
        # Scheme redemption reduces payable, not GST base.
        exchange_total = ZERO
        exchange_rows = []
        for old in invoice.get("old_gold", []):
            purity_fraction = dec(old["tested_purity_fraction"])
            weight = dec(old["weight"])
            if not (ZERO < purity_fraction <= ONE) or weight <= ZERO:
                raise ValueError("Old-gold weight and tested purity must be positive; purity fraction <= 1")
            buy_rate = self.rate_at("GOLD", "24K", timestamp)
            loss = Decimal("0.03") if old.get("cash_buyback", False) else Decimal("0.02")
            gross_exchange = weight * purity_fraction * buy_rate
            net_exchange = gross_exchange * (ONE - loss)
            exchange_total += net_exchange
            exchange_rows.append({"weight": money(weight), "tested_purity_fraction": purity_fraction,
                                  "buy_rate_24k": money(buy_rate), "melting_loss_percent": loss * 100,
                                  "gross_value": money(gross_exchange), "exchange_value": money(net_exchange)})
        exchange_total = money(exchange_total)
        new_purchase_value = metal_total + making_total + wastage_total + stone_total
        excess_exchange = max(ZERO, exchange_total - new_purchase_value)
        if excess_exchange > ZERO:
            non_cash = sum((dec(p["amount"]) for p in payments if p["mode"].upper() in {"CHEQUE", "BANK", "UPI", "CARD"}), ZERO)
            if non_cash < excess_exchange:
                raise ValueError("Exchange value exceeds new purchase value; excess must be paid/settled by cheque or bank only")

        # Scheme and exchange reduce payable after GST. Scheme amount is capped at metal + making.
        before_round = taxable_base + gst - scheme_discount - exchange_total
        rounded_total = before_round.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        round_off = rounded_total - before_round
        payable = rounded_total

        invoice_value_for_pan = taxable_base + gst
        validate_pan(customer, invoice_value_for_pan)
        paid_total = sum((dec(p["amount"]) for p in payments), ZERO)
        if payments and paid_total < payable:
            raise ValueError(f"Insufficient payment: payable {payable}, received {paid_total}")

        # Commit state only after all validations pass.
        for huid in pending_huids:
            self.used_huids.add(huid)
        key = (customer_id, invoice_date)
        self.cash_by_customer_date[key] = self.cash_by_customer_date.get(key, ZERO) + cash

        result = {
            "invoice_id": invoice_id, "timestamp": timestamp, "customer_id": customer_id,
            "lines": lines, "totals": {
                "metal_value": money(metal_total), "making": money(making_total),
                "wastage": money(wastage_total), "stone_value": money(stone_total),
                "taxable_base": money(taxable_base), "gst_rate_percent": gst_rate,
                "gst": money(gst), "scheme_discount": money(scheme_discount),
                "exchange_value": money(exchange_total), "round_off": money(round_off),
                "payable": money(payable),
            },
            "scheme": scheme_info, "old_gold": exchange_rows, "payments": payments,
            "status": "ACCEPTED",
        }
        self.accepted_invoices.append(result)
        return result

    def process_return(self, command):
        invoice_id = str(command["invoice_id"])
        original = next((x for x in self.accepted_invoices if x["invoice_id"] == invoice_id), None)
        if not original:
            raise ValueError(f"Cannot return unknown invoice: {invoice_id}")
        returned_at = datetime.fromisoformat(command["return_timestamp"])
        sold_at = datetime.fromisoformat(original["timestamp"])
        days = (returned_at.date() - sold_at.date()).days
        if days < 0:
            raise ValueError("Return date cannot precede invoice date")
        if days > 7:
            result = {"invoice_id": invoice_id, "return_timestamp": command["return_timestamp"],
                      "days_since_sale": days, "type": "EXCHANGE_ONLY",
                      "refund": money(ZERO), "note": "After 7 days: exchange at current rate minus making"}
        else:
            t = original["totals"]
            refund = max(ZERO, t["payable"] - t["making"] - t["metal_value"] * Decimal("0.03"))
            result = {"invoice_id": invoice_id, "return_timestamp": command["return_timestamp"],
                      "days_since_sale": days, "type": "REFUND",
                      "refund": money(refund), "note": "Within 7 days: invoice value - making - 3% of metal value"}
        self.returns.append(result)
        return result
