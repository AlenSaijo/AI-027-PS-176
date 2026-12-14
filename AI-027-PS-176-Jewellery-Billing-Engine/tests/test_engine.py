import unittest
from decimal import Decimal
from jewellery_billing.engine import BillingEngine
from jewellery_billing.models import RateEvent, CatalogueItem

class EngineTests(unittest.TestCase):
    def setUp(self):
        rates = [
            RateEvent("GOLD","24K",Decimal("7500"),"2026-12-01T09:00:00"),
            RateEvent("GOLD","22K",Decimal("6875"),"2026-12-01T09:00:00"),
            RateEvent("GOLD","22K",Decimal("7000"),"2026-12-05T10:00:00"),
            RateEvent("SILVER","925",Decimal("90"),"2026-12-01T09:00:00"),
        ]
        catalogue = {
            "A": CatalogueItem("A","GOLD","22K",Decimal("3"),Decimal("0"),"PER_GRAM",Decimal("100"),Decimal("0"),Decimal("0"),"AB12CD",False),
            "B": CatalogueItem("B","GOLD","22K",Decimal("2"),Decimal("0"),"PERCENT",Decimal("2"),Decimal("0"),Decimal("0"),"",False),
            "M": CatalogueItem("M","GOLD","22K",Decimal("2"),Decimal("0"),"PERCENT",Decimal("2"),Decimal("0"),Decimal("0"),"CD34EF",False),
        }
        self.engine = BillingEngine(rates,catalogue,{"C":{"pan":"ABCDE1234F"}},{})
    def invoice(self, **kwargs):
        base = {"invoice_id":"I1","timestamp":"2026-12-05T10:00:00","customer_id":"C",
                "items":[{"tag_id":"A"}],"payments":[{"mode":"UPI","amount":"30000"}]}
        base.update(kwargs)
        return self.engine.create_invoice(base)
    def test_exact_second_rate_event_is_used(self):
        inv = self.invoice()
        self.assertEqual(inv["lines"][0]["rate_per_gram"], Decimal("7000.00"))
    def test_minimum_making_charge(self):
        inv = self.invoice(items=[{"tag_id":"M"}])
        self.assertEqual(inv["lines"][0]["making_before_discount"], Decimal("500.00"))
    def test_huid_duplicate_blocks_second_sale(self):
        self.invoice()
        with self.assertRaisesRegex(ValueError, "Duplicate HUID"):
            self.invoice(invoice_id="I2")
    def test_rate_lock_caps_booked_weight(self):
        inv = self.invoice(rate_lock={"advance_paid":"10000","booking_value":"90000",
                                      "booked_weight":"2","lock_rate":"6500"})
        self.assertEqual(inv["lines"][0]["metal_value"], Decimal("20000.00"))
    def test_invalid_huid_at_exact_two_grams(self):
        with self.assertRaisesRegex(ValueError, "valid 6-character"):
            self.invoice(items=[{"tag_id":"B"}])
    def test_cash_daily_limit(self):
        from jewellery_billing.validation import validate_cash_payments
        prior = {("C","2026-12-05"): Decimal("199999")}
        with self.assertRaisesRegex(ValueError, "Cash receipt"):
            validate_cash_payments([{"mode":"CASH","amount":"5000"}], "C", prior, "2026-12-05")

    def test_scheme_month_11_no_bonus_month_12_bonus(self):
        self.engine.schemes = {
            "S11":{"monthly_instalment":"1000","paid_months":11},
            "S12":{"monthly_instalment":"1000","paid_months":12},
        }
        inv11 = self.invoice(invoice_id="I11", scheme_id="S11")
        self.assertEqual(inv11["scheme"]["bonus"], Decimal("0.00"))
        # A new engine avoids duplicate HUID state.
        self.setUp()
        self.engine.schemes = {"S12":{"monthly_instalment":"1000","paid_months":12}}
        inv12 = self.invoice(invoice_id="I12", scheme_id="S12")
        self.assertEqual(inv12["scheme"]["bonus"], Decimal("1000.00"))

    def test_return_day_seven_and_eight(self):
        inv = self.invoice()
        day7 = self.engine.process_return({"invoice_id":"I1","return_timestamp":"2026-12-12T10:00:00"})
        day8 = self.engine.process_return({"invoice_id":"I1","return_timestamp":"2026-12-13T10:00:00"})
        self.assertEqual(day7["type"], "REFUND")
        self.assertEqual(day8["type"], "EXCHANGE_ONLY")
