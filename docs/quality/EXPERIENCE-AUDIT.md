# Commerce Bridge experience audit (living record)

Standard: `STANDARD.md`. Severity: **S1** stops the job, or misleads about money, stock or what is published. **S2** a common task is hard or unclear. **S3** an occasional task, or a workaround exists. **S4** polish.

Status: `open`, `recheck` (an older finding that must be re-tested on the current version), `fixed (tested)`, `fixed (accepted)` (a real staff member did it unaided), `won't fix` (with the reason).

The first entries (21 Dec 2026) come from the Chameleon review records on Frank's machine (audit rows "CETECH Commerce Bridge", "CETECH Medusa" and "CETECH Ghana", and actions ACT-01 and ACT-11) and from reading the code at `main` 5f47cc5 (Bridge 0.17.0). Findings from the Chameleon records were tested on older versions, so they are `recheck`. None has been tested on 0.17.0 yet.

## Reference journeys

| ID | Journey | Roles | Where tested |
| --- | --- | --- | --- |
| J1 | Approved PIM product sent to a store, then seen as the shopper sees it (price, stock, text) | PIM Manager | not yet |
| J2 | A send fails (store down, wrong key, missing mapping), a person finds it, fixes the cause and sends again | PIM Manager | not yet |
| J3 | Shop order (WooCommerce or Medusa) becomes a draft Sales Order, is checked, submitted, delivered, and the store is told | Sales staff, stock staff | Medusa chain on staging, 18 Dec (Bridge 0.15.1) |
| J4 | A paid online line that cannot be filled (stock gone after payment) | Sales staff | not yet |
| J5 | Till sale at the shop company, then a partial return closed by a second person | Cashier, shift manager | sale and return on production, 18 Dec (ACC-SINV-2026-00007, ACC-SRET-2026-00001); second person not yet |
| J6 | Business supplies the shop: shop order, supply order, settlement statement | Accounts | rehearsal on staging, 20 Dec |

## Findings

| ID | Sev | Journey | Finding | Evidence | Status |
| --- | --- | --- | --- | --- | --- |
| EA-001 | S2 | J2 | "No mapping", "store switched off" and "store refused" must read as different states with different next steps on the send list. | Chameleon audit row APP11 (B39); `sending/outbox.py` | recheck |
| EA-002 | S2 | J2 | Sending again is one change at a time (`try_again`). After an outage a person needs "send again: only the failed ones, for this store". Now: filter the send list by Store and Status, tick, Actions, Try again now. | `sending/outbox.py` (`try_again_many`), `test_send_list`; audit row APP11 | fixed (tested) |
| EA-003 | S1 | J1 | The store accepting a change is not the same as the shopper seeing the right price and stock. WooCommerce has a daily comparison (`woocommerce/comparison.py`). Medusa now has one too, with a button (23 Dec 2026). Not yet run against a real store. | `medusa/comparison.py`, `test_medusa_comparison`; audit row APP11 | fixed (tested) |
| EA-004 | S2 | J1 | Time from approval to visible in the store had never been measured. Now the report How Fast Changes Reach the Shops gives it for each shop and kind of change, from ready here to accepted by the shop; Medusa products, prices and stock are looked at hourly before that, WooCommerce stock every minute. Not yet read with real figures, and what a shop's own page cache adds is not in it. | `report/how_fast_changes_reach_the_shops`, `test_how_fast` | fixed (tested) |
| EA-005 | S1 | J4 | No defined remedy when a paid online line cannot be filled: who decides, what the customer is told, and how the refund is recorded. How the refund is recorded in ERPNext is in STAFF_GUIDE.md since 23 Dec 2026 ("When money goes back to a customer"); who decides and what the customer is told are still open (Frank). | Audit row APP12; 19 Dec ecosystem audit | open |
| EA-006 | S1 | J3, J4 | Customer-facing status must keep "payment confirmed", "being prepared" and "ready or dispatched" apart. "Ready" only once the goods are set aside. Today the Bridge tells a WooCommerce store only "Completed", and tells Medusa about fulfilments. The words the customer reads are in the stores, so this must be agreed with the store teams. | Chameleon handover rule; `woocommerce/order_progress.py`, `medusa/fulfilment.py` | open |
| EA-007 | S1 | J5 | The public returns page gives different clocks: 72 hours from receipt, 30 days from purchase, 7 days for partial refunds. Till, receipt, support and web must give one answer. This is a business decision (Frank). | Chameleon action ACT-01; cetechbpa.com returns policy page | open |
| EA-008 | S2 | J5 | Can a second staff member find and close a partial return started by someone else, from ordinary records? | Chameleon action ACT-11 | open |
| EA-009 | S3 | J2 | Errors on the send and incoming lists must be readable with assistive technology and the keyboard, not only by colour. | Audit row APP11 | open |
| EA-010 | S2 | J6 | Ticked or unticked "Supplies the shop per online order" changes what happens. The explanation exists on the box, the notes, the report and the guide, but no accounts user has yet run a week of it unaided. | `supply_orders.py`; `docs/ORDER_TAGS.md` | open |
| EA-011 | S2 | J2, J3 | The first page showed twelve counts, seven of them nought, and no order; on a phone an order's buttons were behind "...". Now one page per person with what waits, and the buttons beside the reason. Measured on a phone as Sales Manager: 38 controls before, 9 now. No staff member has tried it yet. | `simple.py`, `page/store_home`, `test_simple` | fixed (tested) |
| EA-012 | S2 | J1 | Nobody could see whether a product had reached a shop without reading the send list. Now "Is a product in the shops?" says it for each shop, and the PIM can show it on the product. | `simple.product_in_shops` | fixed (tested) |
| EA-013 | S2 | J1, J2 | A shop's settings were one page of 67 fields: 8.2 screens and 1,716 words on a phone. Now six tabs and short help: 2.3 screens and about 320 words on the first. The other long forms have tabs too, and every list says what it is for. | `store_every_page.js`, `test_store_every_page.js` | fixed (tested) |
