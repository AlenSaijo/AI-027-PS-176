You are working inside the existing project AI-027-PS-176 Jewellery Retail Billing Engine.

GOAL
Complete and verify this command-file-driven Python 3.10+ capstone according to DESIGN_DOCUMENT.md and the original assignment requirements. This is NOT a web app and NOT a GUI project.

STRICT RULES
1. Inspect the entire repository before editing.
2. Preserve the current module structure and CLI unless a change is necessary.
3. Do not invent official sample data or claim synthetic data is from the provider.
4. Keep all money calculations in Decimal; never use float for currency.
5. Keep rate selection deterministic using effective timestamps.
6. Every business rule must have a named test. Every edge case in DESIGN_DOCUMENT.md must have a test.
7. Never silently change a business rule. If the assignment is ambiguous, document the assumption in DECISION_LOG.md and flag it for team/provider confirmation.
8. Do not add a UI, database, external API or dependency unless the team explicitly approves it. The brief says command-file driven, no UI.
9. Run `python -m unittest discover -s tests -v` after every meaningful change.
10. Do not remove existing tests to make the suite pass.

TASKS
- Audit BR-01 through BR-12 against the code and tests.
- Fix bugs and add missing tests.
- Validate malformed files, missing rate events, invalid weights, duplicate HUIDs, unknown tags/customers, invalid scheme redemption and invalid payments.
- Ensure rejected invoices produce a useful refusal reason and do not corrupt later commands.
- Ensure reports aggregate accepted sales and exchanges by metal and date.
- Improve documentation and add a sample run transcript.
- Keep output deterministic and JSON serializable.
- At the end, report: files changed, rules implemented, tests run/results, unresolved ambiguities, and what must be replaced with official sample data.

Do not claim the capstone is officially complete until the official visible expected outputs have been compared successfully.
