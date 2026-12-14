# Decision Log

Record every change of approach here. These are initial implementation assumptions to review with the team/provider.

| ID | Decision / assumption | Reason / confirmation needed |
|---|---|---|
| D-01 | Use Python 3.10+ for this starter. | Assignment permits Python or Java; team must confirm one language. |
| D-02 | Use Decimal for all financial values. | Avoid binary floating-point rounding errors. |
| D-03 | Timestamps are ISO local datetime strings and compared lexicographically. | Keep same timezone/format in all inputs; confirm provider timestamp timezone. |
| D-04 | Rate-lock advance threshold uses `advance_paid >= 10% of booking_value`. | Brief says advance >= 10%; input schema makes booking value explicit. |
| D-05 | Old-gold purity is represented as a fraction such as 0.9167. | Clarify provider input encoding and whether testing purity maps to a standard karat rate. |
| D-06 | Scheme bonus is added only at 12 paid instalments; 11 instalments permit redemption without bonus. | Brief says 12th instalment bonus; early redemption before month 11 forfeits bonus. Confirm whether month 11 redemption is allowed. |
| D-07 | Scheme redemption is deducted from payable after GST, capped at metal + making. | GST base is not reduced; exact order of scheme vs making discount must be confirmed. |
| D-08 | Customer gold job work GST is 5% of making only. | Brief explicitly states 5% on making only; confirm whether metal/stone components are excluded from job-work invoice. |
| D-09 | Cash threshold is >= ₹2,00,000, including cumulative cash per customer/day. | Implemented from brief. Confirm whether customer identity aggregation spans stores. |
| D-10 | Excess exchange requires non-cash payment amount at least equal to excess. | Brief says excess paid by cheque/bank only; exact settlement workflow may need clarification. |
| D-11 | Wastage eligibility uses handcrafted 22K flag. | Catalogue has no coin/bar type; add item_type when official schema clarifies coin/bar handling. |
| D-12 | Return after day 7 is marked exchange-only; exchange valuation is not fully implemented. | Brief says current rate minus making; needs returned-item identification and current-rate inputs. |
| D-13 | Return refund uses invoice payable less making less 3% of metal value. | Direct interpretation of brief; confirm whether exchange/scheme amounts affect refund basis. |
| D-14 | Line totals are rounded to 2 decimals; invoice rounded to nearest rupee with HALF_UP. | Standard deterministic interpretation; confirm expected rounding convention. |
| D-15 | Stone value is a total rupee amount stored per catalogue tag. | Brief says stones priced per carat from tag; no carat rate field in provided brief schema. Extend when official data arrives. |
| D-16 | Daily report counts invoice lines as `invoice_line_count`. | Confirm whether provider expects invoice count or item count. |
