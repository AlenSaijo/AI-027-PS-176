# Requirement traceability

| Assignment requirement | Implementation location | Verification |
|---|---|---|
| Load rate board events | `io.py`, `engine.py:rate_at` | exact timestamp test |
| Load item catalogue | `io.py`, `models.py` | catalogue validation tests |
| Create invoices | `engine.py:create_invoice` | sample command run |
| Old-gold exchange | `engine.py:create_invoice` | add provider-data parity tests |
| Schemes | `engine.py:_scheme_discount` | month 11/12 test |
| GST | `engine.py:create_invoice` | add GST boundary tests |
| HUID | `validation.py`, `engine.py` | exactly 2g and duplicate tests |
| Cash/PAN | `validation.py` | threshold tests |
| Invoices/reports | `reporting.py` | sample output inspection |
| Returns | `engine.py:process_return` | day 7/day 8 tests |

This is a starter implementation. The assignment's hidden evaluation and exact expected output comparison remain outstanding until official data is received.
