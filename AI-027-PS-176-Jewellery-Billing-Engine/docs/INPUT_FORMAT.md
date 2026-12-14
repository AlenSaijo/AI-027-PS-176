# Input file format

All sample data is synthetic. Use the provider's Week 2 files when received.

## `rate_board.json`
JSON array:
```json
{"metal":"GOLD","purity":"22K","rate_per_gram":"6900","effective_at":"2026-12-01T09:00:00"}
```
`effective_at` uses ISO local datetime text. For deterministic comparisons, all events and invoice timestamps must use the same timezone convention. A rate event is effective at its exact timestamp (`effective_at <= invoice timestamp`).

Supported purity labels: gold `24K`, `22K`, `18K`, `14K`; silver `999`, `925`. If no explicit 18K/14K gold rate exists, derive from 24K using 0.75 / 0.585.

## `catalogue.csv`
Required columns:
`tag_id,metal,purity,gross_weight,stone_weight,making_type,making_value,wastage_percent,stone_value,huid,handcrafted`

- `making_type`: `PER_GRAM` or `PERCENT`.
- `making_value`: rupees per gram or percentage according to type.
- `stone_value`: total rupee value for the tagged item's stones.
- `handcrafted`: `true` or `false`.
- HUID is required for gold gross weight >= 2.000 g and must be 6 alphanumeric characters.

## `customers.json`
Object keyed by customer ID. Each record includes `name` and `pan`.

## `schemes.json`
Object keyed by scheme account ID. Fields: `customer_id`, `monthly_instalment`, `paid_months`.

## `invoice_commands.json`
JSON array. Invoice example:
```json
{
  "type":"INVOICE",
  "invoice_id":"INV-100",
  "timestamp":"2026-12-06T11:30:00",
  "customer_id":"C-001",
  "items":[{"tag_id":"G-1001"}],
  "making_discount_percent":10,
  "scheme_id":"SCH-001",
  "rate_lock":{"advance_paid":"10000","booking_value":"90000","booked_weight":"5","lock_rate":"6800"},
  "old_gold":[{"weight":"2","tested_purity_fraction":"0.9167","cash_buyback":false}],
  "payments":[{"mode":"UPI","amount":"50000"}]
}
```
- `tested_purity_fraction` is decimal fraction: 22K-like purity must be represented as tested fraction e.g. `0.9167`, not the text `22K`.
- Payment modes: CASH, CHEQUE, BANK, UPI, CARD.
- `customer_gold_job_work: true` selects job-work GST treatment.

Return example:
```json
{"type":"RETURN","invoice_id":"INV-100","return_timestamp":"2026-12-10T12:00:00"}
```
