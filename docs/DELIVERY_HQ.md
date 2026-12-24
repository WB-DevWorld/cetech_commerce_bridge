# Delivery HQ (connected mode), first part

Delivery HQ is the one delivery authority for every shop: it decides delivery prices and promises (CETECH-ERPNext ADR-0012, approved by Frank on 23 Dec 2026). This app never prices a delivery. Its part is to tell HQ the places and product facts that ERPNext holds, to check each order's delivery charge against HQ's frozen record, and to carry dispatch status and real cost back. The calls are in the Delivery Engine team's contract 0.2 (`hq/contract/delivery-hq-v1.openapi.json` in their repository), which CETECH-ERPNext `docs/contracts/delivery-hq/` points at.

## What this part does

- **Delivery HQ Settings** (System Manager only, at `/app/delivery-hq-settings`): the warehouses HQ should know as places goods leave from, with Pickup Point, opening hours and GPS point for each. The **Preview** menu shows what would be sent: warehouses, pickup points, holidays or products (the first 20). It reads only and sends nothing.
- `delivery_hq/masters.py` builds the four master sets in the contract's shape: origins and pickup points from the listed warehouses; holidays from today on, from each listed warehouse's company Default Holiday List; products as each piece or pack with an enabled, approved PIM listing, under the code the shops sell it by, with what its sealed copy says about it: packed weight and size, the family's logistics profile as the delivery class (`motorbike_parcel`, `car`, `bulky_truck_load`; `collection_only` for a pack marked Pickup Only), and the battery, flammable and fragile flags, only those that are ticked. `origin_id` is the Item's default warehouse for a company when that warehouse is listed here. A fact nobody entered is left out. `generated_at` is UTC with its `Z`, as contract 0.2 requires.
- `delivery_hq/quote_check.py` compares a charged delivery amount with HQ's frozen record and names the mismatch in the contract's words (`amount_differs`, `currency_differs`, `not_fully_priced`; `record_missing` is the Bridge's own word for an order HQ has no record of). Amounts are compared as decimals in the currency's minor digits.

## What it does not do yet

- **Nothing is sent to HQ.** There is no client, no key and no scheduled job. **Send to Delivery HQ** is off and changes nothing in this version. A test fails if anything outside the folder calls it.
- Order reading does not call the charge check yet. That hook goes into order intake after the 26 December launch, agreed with the fulfilment work.
- HQ refuses an empty set of places or products once it holds some. The sending part must send a place that is no longer listed with `disabled: true` rather than leave the whole set empty.

## Next parts

1. The HQ client (signed calls, 3-second limit, contract errors), once HQ exists. It needs a line in `tests/test_bridge_app.py`, which Frank merges.
2. Sending the master sets, behind **Send to Delivery HQ**, with a row in CETECH-ERPNext `docs/CONNECTIONS.md` first.
3. The charge check at order intake (Needs Attention, draft Sales Order kept a draft), and status and real cost back to HQ.
