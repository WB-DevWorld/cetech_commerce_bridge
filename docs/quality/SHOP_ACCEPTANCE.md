# Shop acceptance cases

The 25 storefront tests (T01 to T25) and 38 delivery cases (C1 to C14, S1 to S12, X01 to X12) from the two shop plans of 22 December 2026, as one list. Each names who owns it and what the Bridge does for it today. The contract is `docs/SHOP_CONTRACT.md`.

State is `verified`, `failed`, `unverified` or `n/a`, as in the quality gate (`QUALITY-GATE.md`). A case the Bridge has no part in is `n/a` here and is kept by its owner. A case moves to `verified` only with evidence: a test name or a staging record.

`cetech_commerce_bridge/tests/test_shop_contract.py` checks that all 63 cases are here once, each with a known state.

| ID | Case | Owner | What the Bridge does today | State |
| --- | --- | --- | --- | --- |
| T01 | Public address | Shop team | None | n/a |
| T02 | Site isolation between shops and buyers | Shop team | None; private prices are never sent to a shop today | unverified |
| T03 | One identity in two languages and two markets, one stock deduction per sale | PIM and Bridge | Words per place (D37); one variant per Item; stock from ERPNext | unverified |
| T04 | Withdrawing a variant or translation | PIM and Bridge | Product out of every channel when no longer listed | unverified |
| T05 | Field definitions per family | PIM | None | n/a |
| T06 | Editing, preview and approval | PIM | None | n/a |
| T07 | Private forms and attachments | Shop team | None | n/a |
| T08 | Five designs | Shop team | None | n/a |
| T09 | Starter matches the Medusa version | Shop team | Contract test of the Bridge against the same Medusa version | unverified |
| T10 | Retail prices and promotions | Shop team and ERPNext | Price list price only | unverified |
| T11 | Business buyers and contracts | ERPNext and Bridge | Not yet: group prices | unverified |
| T12 | Bulk order from a file | Shop team | None | n/a |
| T13 | Changing market | Shop team | Not yet: other currencies | unverified |
| T14 | Reconciliation of currency, tax, fees, refunds | Bridge and ERPNext | Tax lines by code; other currency goes to a person once | unverified |
| T15 | Split shipments from two warehouses | Bridge and delivery | Not yet: more than one address; lines by stock location work | unverified |
| T16 | Late Mobile Money payment | Shop team and Bridge | Manual Mobile Money waits until captured | unverified |
| T17 | Last unit, till against shop | Bridge | Stock within about two minutes; 2 kept back | unverified |
| T18 | Delivery Note and carrier messages in any order | Bridge and delivery | Fulfilment sent once per Delivery Note | unverified |
| T19 | Affiliates | Shop team | None | n/a |
| T20 | New customer | Shop team and Bridge | Customer found by email, else made | unverified |
| T21 | Rewards at till and shop | ERPNext | Loyalty Program (assumed) | unverified |
| T22 | Partial refunds | Bridge and ERPNext | Refund at the store goes to a person | unverified |
| T23 | Public discovery matches the shop | Shop team and Bridge | Comparison with the store | unverified |
| T24 | Pausing one brand | Bridge | Each connection has its own switches | unverified |
| T25 | Recovery from a tagged version | CETECH-ERPNext | Release route and backups | unverified |
| C1 | Prepaid and deferred payment | Shop team and delivery | Payment rules on import | unverified |
| C2 | Pickup | Shop team and delivery | None | n/a |
| C3 | Mixed basket of pickup and delivery | Delivery and Bridge | Not yet: per-line delivery | unverified |
| C4 | No coverage | Delivery | None | n/a |
| C5 | Changing variant after choosing a service | Shop team | None | n/a |
| C6 | Mobile and accessibility | Shop team | None | n/a |
| C7 | Grouping stability | Delivery | None | n/a |
| C8 | Valid choices | Delivery | None | n/a |
| C9 | Compact summary | Shop team | None | n/a |
| C10 | Branch switched off before payment | Delivery | None | n/a |
| C11 | Explicit and default addresses | Bridge and delivery | Not yet: more than one address | unverified |
| C12 | Change in one save | Shop team | None | n/a |
| C13 | Replacement pickup site | Delivery | None | n/a |
| C14 | Who may read the receipt | Shop team | None | n/a |
| S1 | Administer and test delivery rates | Delivery | None | n/a |
| S2 | Valid and invalid settings | Delivery | None | n/a |
| S3 | Who may start dispatch | Bridge and delivery | Draft Sales Order only once paid | unverified |
| S4 | Status and tracking together | Bridge and delivery | Fulfilment sent as one change | unverified |
| S5 | History after edits | Delivery | None | n/a |
| S6 | Needs attention count | Bridge | Send and incoming lists | unverified |
| S7 | Upgrade and rollback | CETECH-ERPNext | Release route | unverified |
| S8 | Protected rollback | Delivery | None | n/a |
| S9 | Bulk changes | Delivery | None | n/a |
| S10 | Inheritance and readiness | Delivery | None | n/a |
| S11 | Beyond the first page | Bridge and delivery | Lists filter and page | unverified |
| S12 | Invalid later line | Bridge | A line with no Item stops the part for a person | unverified |
| X01 | Station for an out-of-region destination | Delivery | None | n/a |
| X02 | Quantity split and partial receipt | Bridge and delivery | Not yet | unverified |
| X03 | Company and account switch | Shop team and ERPNext | Not yet: group prices | unverified |
| X04 | Quote expires during Mobile Money | Shop team and Bridge | Payment checked before the draft | unverified |
| X05 | Duplicate events | Bridge | Reading is idempotent; fulfilment never twice | unverified |
| X06 | Concurrent till sale | Bridge | Stock within about two minutes | unverified |
| X07 | Policy and money | Bridge and ERPNext | Tax inside the price; rounding off; delivery as a charge | unverified |
| X08 | Outage and offline shop | Shop team | None | n/a |
| X09 | Freight and storage | Delivery | None | n/a |
| X10 | Isolation and stop switch | Bridge | Each connection has its own switches | unverified |
| X11 | Five themes and channels agree | Shop team and Bridge | Channel lines tag orders by shop | unverified |
| X12 | Incompatible delivery methods | Delivery and Bridge | Not yet | unverified |
