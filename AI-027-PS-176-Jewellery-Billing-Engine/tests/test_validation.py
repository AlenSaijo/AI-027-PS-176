import unittest
from decimal import Decimal
from jewellery_billing.models import CatalogueItem
from jewellery_billing.validation import validate_catalogue_item, validate_pan, validate_cash_payments

class ValidationTests(unittest.TestCase):
    def test_exact_two_gram_requires_huid(self):
        item = CatalogueItem("T","GOLD","22K",Decimal("2.000"),Decimal("0"),"PER_GRAM",
                             Decimal("100"),Decimal("0"),Decimal("0"),"",False)
        with self.assertRaisesRegex(ValueError, "HUID"):
            validate_catalogue_item(item)
    def test_pan_required_at_two_lakh(self):
        with self.assertRaisesRegex(ValueError, "PAN"):
            validate_pan({"pan":""}, Decimal("200000"))
    def test_cash_per_invoice_threshold(self):
        with self.assertRaisesRegex(ValueError, "Cash receipt"):
            validate_cash_payments([{"mode":"CASH","amount":"200000"}], "C", {}, "2026-12-01")

if __name__ == "__main__":
    unittest.main()
