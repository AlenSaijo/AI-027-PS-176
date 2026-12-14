# Design Document – AI-027 / PS-176

## 1. Problem statement
Build a command-file-driven jewellery retail billing engine that prices gold/silver items from effective rate-board events, calculates making/wastage/stone charges, handles old-gold exchange and savings schemes, applies GST, enforces compliance rules, prints invoices and produces daily metal-wise reports.

## 2. Architecture
- `io.py`: reads rate board, CSV catalogue and JSON master files.
- `models.py`: typed rate/catalogue records and Decimal conversion helpers.
- `validation.py`: item, HUID, PAN and cash validations.
- `engine.py`: rate selection, line pricing, scheme, exchange, GST, rounding and returns.
- `reporting.py`: invoice text/JSON and daily report output.
- `cli.py`: sequential command-file processing and refusal capture.

## 3. Business rules register

| ID | Rule |
|---|---|
| BR-01 | Select the rate effective at invoice timestamp. Exact-second event is included. |
| BR-02 | Rate-lock requires advance >= 10%; apply the lower of lock/today rate only up to booked weight; excess weight uses today's rate. |
| BR-03 | Metal value = net weight (gross - stone weight) × purity rate. Derive 18K/14K from 24K at 0.75/0.585 if absent. |
| BR-04 | Making = per-gram × net weight OR percentage of metal value; minimum ₹500/item; making discount capped at 50%. |
| BR-05 | Wastage = wastage % × net weight × rate for handcrafted 22K items; no wastage on coins/bars (catalogue currently has no item-type field; see decision log). |
| BR-06 | Stone value billed separately; stone weight excluded from metal weight. |
| BR-07 | Old-gold value = tested purity fraction × weight × 24K buy rate; 2% melting loss for exchange, 3% cash buyback; excess exchange over new purchase value requires cheque/bank settlement. |
| BR-08 | Savings scheme: 11 monthly instalments; 12th instalment bonus equal to one instalment; bonus forfeited before month 11; redemption only against making + metal, not GST. |
| BR-09 | GST 3% on metal + making + wastage + stones; customer-provided gold job work: 5% on making only. Exchange reduces payable, not GST base. |
| BR-10 | Gold item >= 2 g requires valid 6-character alphanumeric HUID; duplicate HUID blocks sale. |
| BR-11 | Cash receipt >= ₹2,00,000 per invoice OR customer per day refused; PAN mandatory when invoice value >= ₹2,00,000 by any mode. |
| BR-12 | Round each line to 2 decimals; invoice total to nearest rupee with separate round-off. Return within 7 days: invoice value - making - 3% of metal value; after 7 days exchange only at current rate minus making. |

## 4. Processing flow
1. Load master data.
2. Read commands in file order.
3. For invoice: validate customer, catalogue tags, HUIDs, cash, rate availability and payment.
4. Calculate line values.
5. Calculate scheme and old-gold exchange.
6. Calculate GST on pre-exchange taxable base.
7. Deduct scheme and exchange from payable.
8. Apply whole-rupee rounding and record round-off.
9. Commit HUID and daily cash state only after invoice validations pass.
10. Write invoice, rejection, return and daily report files.

## 5. Data model
- RateEvent(metal, purity, rate_per_gram, effective_at)
- CatalogueItem(tag_id, metal, purity, gross_weight, stone_weight, making_type, making_value, wastage_percent, stone_value, huid, handcrafted)
- Customer(customer_id, name, PAN)
- SchemeAccount(scheme_id, customer_id, monthly_instalment, paid_months)
- Invoice(invoice_id, timestamp, customer_id, items, old_gold, scheme, payments)
- Return(invoice_id, return_timestamp)

## 6. Edge-case test plan
- Rate event at exact invoice second.
- Exactly 2.000 g gold item without HUID.
- Exchange value exceeds new purchase value by ₹1.
- ₹1,99,999 cash invoice followed by ₹5,000 cash same customer/date.
- Making percentage computes below ₹500 minimum.
- Scheme redemption at month 11 versus month 12.
- 20 g rate lock and 25 g purchase.
- Return on day 7 versus day 8.

## 7. Team module ownership (confirm with teammates)
Suggested split:
- Member 1 – Alan George Joseph: rate board, catalogue and data validation.
- Member 2 – Alen Saijo: invoice calculation, GST, schemes and old-gold exchange.
- Member 3 – Aliviya Joby: CLI, reporting, test suite and documentation.
This is a suggested allocation only; record the actual agreed ownership in the repository.

## 8. Evaluation alignment
Business-rule correctness 40, domain design 20, validation 15, tests 10, code quality 5, viva 10. Each member should understand their own module and be able to modify it live.

## 9. Known limitations
See `DECISION_LOG.md`. Official Week 2 sample data and visible expected outputs were not included in the two uploaded PDFs; therefore exact provider-output parity is not yet verified.
