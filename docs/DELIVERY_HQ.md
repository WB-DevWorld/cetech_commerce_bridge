# Delivery HQ (connected mode), first part

Delivery HQ is the one delivery authority for every shop: it decides delivery prices and promises (CETECH-ERPNext ADR-0012, approved by Frank on 23 Dec 2026). This app never prices a delivery. Its part is to tell HQ the places and product facts that ERPNext holds, to check each order's delivery charge against HQ's frozen record, and to carry dispatch status and real cost back. The calls are in CETECH-ERPNext `docs/contracts/delivery-hq/` (proposed, version 0.1).

## What this part does

- **Delivery HQ Settings** (System Manager only, at `/app/delivery-hq-settings`): the warehouses HQ should know as places goods leave from, with Pickup Point, opening hours and GPS point for each. The **Preview** menu shows what would be sent: warehouses, pickup points, holidays or products (the first 20). It reads only and sends nothing.
- `delivery_hq/masters.py` builds the four master sets in the contract's shape: origins and pickup points from the listed warehouses; holidays from today on, from each listed warehouse's company Default Holiday List; products as each enabled stock Item's code and weight in kilograms.
- `delivery_hq/quote_check.py` compares a charged delivery amount with HQ's frozen record and names the mismatch in the contract's words (`amount_differs`, `currency_differs`, `quote_unknown`). Amounts are compared as decimals in the currency's minor digits.

## What it does not do yet

- **Nothing is sent to HQ.** There is no client, no key and no scheduled job. **Send to Delivery HQ** is off and changes nothing in this version. A test fails if anything outside the folder calls it.
- Order reading does not call the charge check yet. That hook goes into order intake after the 26 December launch, agreed with the fulfilment work.
- Packed size, delivery class and handling flags come from the PIM later, through a new function in `cetech_pim.api`.

## Next parts

1. The HQ client (signed calls, 3-second limit, contract errors), once HQ exists. It needs a line in `tests/test_bridge_app.py`, which Frank merges.
2. Sending the master sets, behind **Send to Delivery HQ**, with a row in CETECH-ERPNext `docs/CONNECTIONS.md` first.
3. The charge check at order intake (Needs Attention, draft Sales Order kept a draft), and status and real cost back to HQ.
