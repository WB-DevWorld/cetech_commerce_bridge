# What the Delivery Engine keeps on a web order

Read on 28 November 2026 from the code of the CETECH WooCommerce Delivery Engine, over SSH, reading only. Nothing in the plugin was changed. No real order's values were read: only the plugin's code, WooCommerce's code, and counts of orders that hold each field.

- **Staging shop**: 1.0.0-m2.6 was read at 15:29 UTC. At 15:31 UTC someone replaced it with **1.0.0-m3.0-dev.2** (schema 12), so that was read too. What follows holds for both unless it says otherwise.
- **Training shop** (`training.cetechbpa.com`): 1.0.0-m2.4, counts only.
- WooCommerce 11.3.1 on staging, with orders kept in WooCommerce's own order tables (HPOS).
- **Read again at 20:47 UTC**: staging still runs 1.0.0-m3.0-dev.2 (schema 12); its folder is dated 15:31 UTC, and every one of its 1,151 files of code, schema and notes is the same, byte for byte, as the copy read at 15:34 UTC.

## Which version the store app was built against

Against both shapes: the one 1.0.0-m2.6 writes (record versions 1 and 2) and the one 1.0.0-m3.0-dev.2 writes (versions 2 and 3; it reads a version 4 but writes none yet). The tests hold made-up orders of each.

What m3.0-dev.2 changed in what the store app relies on: **nothing it reads was renamed or taken away.** The order fields `_cetech_de_delivery_quote_snapshot`, `_cetech_de_order_delivery_snapshot_version`, `_cetech_de_shipment_creation_state`, `_cetech_de_shipment_creation_error_code`, `_cetech_de_shipment_creation_attempted_at` and `_cetech_de_cod_awaiting_shipment`, and the line field `_cetech_de_delivery_snapshot`, have the same names; the code that writes the shipment fields and the cash-on-delivery mark is unchanged, and so is the builder of the m2.6 record. What it added:

- record version `3` (with a delivery promise), besides `2`, written by a new price-quote path, and a version `4` (with a fixed promotion) that it can read but does not write yet; the record's keys are the same, with one more, `delivery_quote` (the price quote);
- on that path each line's record has no price card (`rate_card_id`, `rate_card_code` empty), and its estimate is the promise's wording;
- new hidden fields the store app does not read: on the order `_cetech_de_delivery_quote_format`, `_cetech_de_quote_native_draft`, `_cetech_de_quote_reference`, `_cetech_de_quote_native_tax_source`; on each line `_cetech_de_delivery_quote_format`, `_cetech_de_quote_line_key`; on the delivery line `_cetech_de_quote_id`, `_cetech_de_quote_component_handle`, `_cetech_de_quote_generation`;
- new tables of its own (quotes, promises, promotions), out of reach like its shipments;
- when an order is paid or completed it now also works out its delivery promise; it still makes its shipments then, as before.

No order placed on staging since 15:31 UTC has been read, so it is not yet seen whether that shop's checkout takes the new path.

## In short

1. The Delivery Engine writes its record into **hidden fields on the order** (their names start `_cetech_de_`), into a hidden field on **each order line**, and onto the order's **delivery line**. The record is written once, at checkout, and not changed afterwards.
2. **WooCommerce's REST answer for an order carries all of them.** WooCommerce leaves out only its own internal fields; a hidden name (starting `_`) is not left out. Read in WooCommerce 11.3.1's code: the order's `meta_data` is everything the order holds less WooCommerce's internal keys (`filter_raw_meta_data`, `exclude_internal_meta_keys`, and `filter_internal_meta_keys` in the orders controller); each line's `meta_data` comes from `get_data()['meta_data']`, which is all of the line's fields. The Delivery Engine hides its fields only from screens and emails (`woocommerce_hidden_order_itemmeta`, `woocommerce_order_item_get_formatted_meta_data`); those filters change only `display_key` and `display_value`, not what `meta_data` holds. It adds no filter of its own on the REST answer. **So the read-only key the store app already uses gets them, with nothing installed.** This still has to be seen on a real staging order (the list at the end).
3. **Out of date for later versions (24 Dec 2026, issue 96):** the engine team has since built REST routes `cetech-de/v1` (read shipments, change a shipment's status) and signed events, on its `master` since 24 Dec 2026 (its PR 287), off by default; see "Dispatch, tracking and proof of delivery" below. In the version read here, its **shipments** (made, dispatched, in transit, delivered, tracking number, dates) are kept in **tables of its own** and have **no REST route** (the plugin registers none; its own health check says so). The store app cannot read them.
4. It **registers no order states and never changes an order's status.** The states `wc-driver-assigned`, `wc-out-for-delivery` and `wc-failed-delivery` seen on training come from a different plugin, **Local Delivery Drivers for WooCommerce 3.0.2**: active on training, installed but not active on staging.

## Fields on the order

| Field | What it holds | Orders holding it (28 Nov 15:12) |
| --- | --- | --- |
| `_cetech_de_delivery_quote_snapshot` | The order's delivery record, as text in JSON (below) | staging 2, training 12 |
| `_cetech_de_order_delivery_snapshot_version` | Which shape the record has: `1` or `2` (m2.6); `2` or `3` (m3.0-dev.2, which also reads a `4`) | staging 2, training 12 |
| `_cetech_de_shipment_creation_state` | Whether the plugin made its shipment for the order: `succeeded` or `failed` | staging 1, training 5 |
| `_cetech_de_shipment_creation_error_code` | Only when it failed: `missing_snapshot`, `malformed_group_snapshot`, `missing_order_item`, `group_item_mismatch`, `shipping_amount_mismatch`, `repository_write_failed`, `aggregate_incomplete`. The Store Order says each in words, such as "the delivery charge does not match what it quoted" | staging 0, training 0 |
| `_cetech_de_shipment_creation_attempted_at` | When it last tried (UTC) | staging 1, training 5 |
| `_cetech_de_cod_awaiting_shipment` | `awaiting`: a cash-on-delivery order not paid yet, whose shipment staff have to make by hand in the plugin. Removed once that is done | staging 0, training 6 |
| `_cetech_de_delivery_quote_format` | m3.0 only: `1`, `2` or `3`, the shape of the price quote inside the record | none yet |
| `_cetech_de_quote_native_draft`, `_cetech_de_quote_reference`, `_cetech_de_quote_native_tax_source` | m3.0 only: the plugin's own evidence for its price quote | none yet |

### The order's delivery record (`_cetech_de_delivery_quote_snapshot`)

| Key | What it is |
| --- | --- |
| `snapshot_version` | As the version field above |
| `shipping_method_id` | `delivery_engine_selected_offer` when the plugin priced the delivery, else empty |
| `shipping_method_label` | The delivery line's name, such as "Delivery", or "Multiple deliveries" when the order goes in more than one group |
| `package_total_delivery_amount` | The delivery charge it quoted for the whole order, four decimals, as text; empty when it priced nothing |
| `currency_code` | Such as `GHS` or `USD` |
| `destination_zone_id` | The number of the plugin's own delivery zone the address fell in (a number only; the zone's name is in the plugin's tables) |
| `quote_status` | `success`, or `not_applicable` when no line was priced by the plugin |
| `snapshotted_at` | When it was written, UTC |
| `groups` | One per delivery or pickup group: `group_id`, `shipping_method_id`, `shipping_method_label`, `package_total_delivery_amount`, `fulfilment_choice` (`delivery` or `store_pickup`), `is_pickup`, `display_index` |
| `delivery_quote` | m3.0 only: the price quote (its number, times, and for each group the customer's label and the price before and after tax) |

### The promised days (`_cetech_de_promise_snapshot`)

Text in JSON on the order, as WooCommerce's order answer gives it (from the engine's change of 31 Dec 2026):

```json
{"format": 1, "groups": [{"fulfilment_choice": "delivery", "from": "2027-02-02", "to": "2027-02-03", "timezone": "Africa/Accra"}]}
```

- One entry for each delivery that promises days: `from` is the first day and `to` the last; the same day twice is one day. They are days in the shop's own time zone, so nothing is worked out again.
- `format` says which shape it is. Another number than 1 is left alone until it is read here, because its days could stand for something else. Where only one of `from` and `to` is there, that day stands for both.
- The field is optional. A pick-up without a fixed day has no entry, and an order placed before the engine wrote the field, or whose delivery promises nothing, has no field or an empty list. Such an order is as it always was here.
- The shop may write other days afterwards, for example where the customer paid late. So the days are taken from the newest reading, never kept beside it (`woocommerce/promise.py`).

## Field on each order line (`_cetech_de_delivery_snapshot`)

With `_cetech_de_delivery_snapshot_version` beside it (and in m3.0 `_cetech_de_delivery_quote_format` and `_cetech_de_quote_line_key`). A JSON text with:

| Key | What it is |
| --- | --- |
| `fulfilment_choice` | `delivery` or `store_pickup` |
| `fulfilment_availability` | Where the item ships from: `in_store`, `in_warehouse` or `international_fulfilment` |
| `delivery_offer_id`, `delivery_offer_public_label`, `delivery_offer_public_description` | The delivery option the customer chose, such as "Standard Delivery" |
| `estimate_text` | The estimate shown to the customer, such as "1 to 2 working days" |
| `destination_zone_id`, `rule_id` | The plugin's zone and rule numbers |
| `quantity`, `currency_code`, `quoted_amount`, `quote_status` | What it quoted for that line (`quoted`, `selection_only` or `skipped`) |
| `rate_card_id`, `rate_card_code` | The plugin's price card. The plugin's own design calls the card's number private to staff; the store app does not show it |
| `pickup_location_label`, `pickup_address`, `pickup_instructions`, `pickup_location_id` | For a pickup: the shop it is collected from |
| `matching_location` (version 2 and up) | The country, region, town and postcode the delivery was priced for; from the plugin's dev.54.8 (31 Dec 2026) also `area`, the part of the town the customer chose. The same words stand in the second line of the order's delivery address |
| `delivery_address` (version 2 and up) | The address with the recipient's name, company and phone. **Personal data**: the store app copies none of it into its own fields |
| `delivery_group_id`, `snapshotted_at`, `contract_version`, `customer_context_version`, `matching_identity`, `delivery_location_identity` | The plugin's own bookkeeping |

## The order's delivery line

A WooCommerce delivery line (`shipping_lines` in the REST answer) with `method_id` `delivery_engine_selected_offer`, `method_title` the name the customer saw, `total` the charge, and a field `cetech_de_group_id`. In m3.0 also `_cetech_de_quote_id`, `_cetech_de_quote_component_handle` and `_cetech_de_quote_generation`. The store app has read `method_title` as the Delivery Method since 0.11.

## The plugin's own tables

Not reachable from outside: `delivery_engine_shipments` (one row for each group: status, delivery option, zone, the charge the customer paid, an internal cost, estimates, tracking number and address, dispatched and delivered times, notes), `delivery_engine_shipment_items` and `delivery_engine_shipment_events` (each status change). A shipment's status is one of `awaiting_fulfilment`, `processing`, `dispatched`, `in_transit`, `delayed`, `delivered`, `cancelled`. Besides these, its set-up tables (zones, options, price cards, rules, places) and, from m3.0, tables for quotes, promises and promotions.

## What it does when an order's status changes

This matters for telling the shop an order is completed (`docs/ORDERS.md`, part 5).

- When an order becomes **processing** or **completed** and has a paid date, the plugin makes its shipment rows for it, if it has its record and none exist yet. WooCommerce gives an order a paid date when it is completed, if it had none (`maybe_set_date_paid`). So **completing a cash-on-delivery order that the plugin has not made a shipment for makes one**, in the state `awaiting_fulfilment`, after the goods have gone. Its "waits for staff" mark is cleared at the same moment.
- When an order is **cancelled** or **refunded**, it updates its shipments.
- WooCommerce itself **emails the customer** its Completed order email when an order becomes completed (on staging that email is switched on, 28 Nov).

## What the store app takes

Built on branch `cb/orders-and-delivery` (28 Nov 2026, not released), and only when **Keep the Delivery Engine's Details** is ticked on the store's connection (`docs/ORDERS.md`, part 4):

| On the Store Order | From |
| --- | --- |
| Delivery Engine Record | The order field's version, or "None for this order" |
| Delivery or Pickup | `fulfilment_choice` of the groups, else of the lines |
| Delivery Option | `delivery_offer_public_label` of the lines, else the groups' `shipping_method_label` |
| Delivery Estimate | `estimate_text` of the lines |
| Delivery Date of the draft Sales Order, and When on the order's page | `to`, and `from` with it, of `_cetech_de_promise_snapshot` |
| Delivery Area | `matching_location`: area, town and region (a customer's detail, `docs/PERSONAL_DATA.md`). An area with the town's own name is not said twice |
| Delivery Engine Zone | `destination_zone_id` |
| Delivery Charge Quoted | `package_total_delivery_amount` |
| Cash on Delivery | The order's payment method is WooCommerce's cash on delivery (`cod`) |
| Pickup Location | `pickup_location_label` and `pickup_address` |
| Shipment in the Delivery Engine | `_cetech_de_shipment_creation_state`, its error code, and `_cetech_de_cod_awaiting_shipment` |

The whole record also stays in The Store's Record, as before. Nothing clears either by a clock (`docs/PERSONAL_DATA.md`).

## To check on the staging shop with a real order

Once the session may read orders there (it reads with the key; nothing is written):

1. One order placed through the Delivery Engine: that its REST answer holds `_cetech_de_delivery_quote_snapshot` in `meta_data` and `_cetech_de_delivery_snapshot` in each line's `meta_data`, and that no other plugin on staging takes them out. Look at the names and kinds only, or the store app's Store Order fields.
2. That the shapes match the tables above, for 1.0.0-m3.0-dev.2 as now installed (its records may carry the `delivery_quote` part).
3. A pickup order and a cash-on-delivery order, for Delivery or Pickup, Pickup Location and Cash on Delivery.
4. That Delivery Charge Quoted equals the order's delivery total.

## Dispatch, tracking and proof of delivery (after the launch; issue 96, 24 Dec 2026)

The engine team's description, not yet read in its code: routes and events on its `master` since 24 Dec 2026 11:30 UTC (its PR 287); the tracking call (PR 292) and `occurred_at` (PR 295) on its integration branch `batch/m3-m8-2026-11` only; not on staging or the live shop; no real request with a WooCommerce key tried yet; switches `enable_rest_api` and `enable_webhooks` off, WooCommerce keys on its routes not proven, staging runs dev.7 with both off. Routes `cetech-de/v1`: `GET /orders/{id}/delivery`, `GET /shipments?changed_since=`, `GET /shipments/{id}`, `POST /shipments/{id}/status` (with `Idempotency-Key`, `expected_status`, `reason`), `POST /orders/{id}/shipments` (pay on delivery). Events: `shipment.created`, `shipment.status_changed`, `shipment.tracking_updated`, `shipment.estimate_updated`, `order.delivery_frozen`; Standard Webhooks signatures, keep the highest `sequence`.

What ERPNext and the Bridge record (Bridge main since 24 Dec 2026, PRs 79 and 87, all off until ticked; `docs/DISPATCH.md`):

| What | Where | |
|---|---|---|
| Rider, vehicle, when the run leaves | Delivery Trip (`driver`, `vehicle`, `departure_time`), one stop per Delivery Note | |
| Delivered, and when | Delivery Stop `visited`; Bridge Dispatch Run Stop `delivered_on` | |
| Delivery code checked | Bridge Dispatch Run Stop `delivery_code` (4 digits, when asked for), 5 wrong tries per drop | the code never leaves ERPNext except to the customer |
| Cash collected | `cash_collected`, a draft Payment Entry | stays in ERPNext |
| Carrier, tracking number and link | Shipment (`carrier`, `awb_number`, `tracking_url`, `tracking_status`) | sent to Medusa since PR 79 |
| Photo, signature, receiver's name | **not recorded** | |
| Failed attempt | Bridge Dispatch Run Stop `failed_on` and `failed_why` (27 Dec 2026); not told to a shop | |

What the Bridge needs, and which way (most needed first; posted on issue 96, 24 Dec 2026):

1. **Bridge to shop: tracking (missing).** A call to set carrier, tracking number and link, with `Idempotency-Key`, for courier deliveries (Yango, Bolt, Uber). Confirmed: there is none.
2. **Shop to Bridge: which shipment is which Delivery Note.** The shipment id for each delivery group, from `GET /orders/{id}/delivery` or `shipment.created`, with the group id the order's lines carry.
3. **Bridge to shop: status.** `POST /shipments/{id}/status` (it takes `status`, `expected_status` and `reason`; the Bridge always sends `expected_status`): Shipment submitted or the Delivery Trip submitted gives `dispatched`, then `out_for_delivery`; a stop Visited gives `delivered`. Asked for: an optional time on the call, such as `occurred_at`, so `delivered_at` is when the rider marked it, not when the call arrived. `failed_attempt` once the rider page has it. `ready_for_collection` and `collected`: since D79 (26 Dec 2026, CETECH-ERPNext issue 205) the Bridge sends them for an order a person made ready to collect; a pick-up nobody made ready stays with the shop.
4. **Bridge to shop: proof of delivery (missing).** Only `proof_method` (`delivery_code` or `none`) on the `delivered` status, room for a receiver's name later; no photo or signature for now. The code itself and cash never go to the shop as proof.
5. **Bridge to shop: the customer's delivery code (missing).** When codes are asked for, the customer must see their code: a field on the shipment that is **write-only** at the shop, shown only to the customer (order page and email), never in a REST answer or event.
6. **Shop to Bridge: events** `shipment.status_changed` and `shipment.tracking_updated` for what staff change in WordPress; one writer each: when ERPNext dispatches an order, staff do not change it in WordPress.

### The engine team's answer (issue 96, 24 Dec 2026, 10:39 UTC), for the build after the launch

- **Tracking is built** (their PR 292, merged 24 Dec 12:20 UTC into `batch/m3-m8-2026-11`, not yet on `master`): `POST /shipments/{id}/tracking` with `Idempotency-Key`, only the fields that change, and optional `expected_carrier`, `expected_tracking_number`, `expected_tracking_url`. Needs the capability `manage_shipments`; the status call needs `update_shipment_status`. The Bridge's login needs both.
- **Order of calls:** tracking before the status `dispatched`, because the customer's email goes out then. The delivery code (its own write-only call, designed, not built) also before the status.
- **Steps cannot be skipped:** `awaiting_fulfilment`, `processing`, `dispatched`, `out_for_delivery` or `in_transit`, `delivered`. Where staff have not set `processing`, the Bridge sends it first; otherwise `dispatched` is refused with 409.
- **`occurred_at`** is merged (their PR 295, 24 Dec 14:15 UTC, same branch) on `POST /shipments/{id}/status`, only with `delivered`, with a time-zone offset, not in the future and not over 30 days old. If staff already marked it delivered, their stored time stays. `delivered_at` is now stored for every new delivery; older ones stay empty.
- **Designed, not built**, waiting for their owner's approval: `proof_method` and the delivery code.

### Built in the Bridge (24 Dec 2026, `woocommerce/engine_progress.py`)

Off until **Tell the Delivery Engine How Deliveries Go** is ticked on a WooCommerce shop's connection. A submitted Delivery Note gives `processing`; a submitted Shipment sets carrier, tracking number and link, then `dispatched`; a submitted Delivery Trip gives `out_for_delivery`; a Visited stop or a Shipment's Tracking Status Delivered gives `delivered`, with `occurred_at` from the rider page. Each change reads `GET /orders/{id}/delivery` and each shipment, then walks the steps one by one with `expected_status` and a fixed Idempotency-Key per step, so a try again never runs twice; it never goes back. A pick-up is left to the shop until a person presses Ready to Collect on its store order (D79, `collection.py`): the press gives `ready_for_collection`, and the Delivery Note that hands over the last of it gives `collected`, walked as awaiting_fulfilment, processing, ready_for_collection, collected (as the engine's team confirmed them on 26 Dec 2026, issue 205: `processing` goes first where the shipment has not had it, since a skipped step answers 409; not tried at a shop). The last day to collect is the engine's: it cannot be set through the API, so none is sent, and the Bridge reads `collect_by` from the answer to `ready_for_collection` (or from the shipment as read, when it is ready already) and keeps it as the store order's Last Day to Collect. A shop that does not record pick-ups (the engine's own switch) has no shipment for a pick-up order: nothing is sent, and the change stops for a person and says so. Where an order goes both ways (`both_ways.py`, 31 Dec 2026) each Delivery Note moves only its own part: the parcel's moves the delivery, and that of the collected goods the pick-up. Delayed, failed, returned or cancelled shipments, and an order with several deliveries that ERPNext delivered only in part, stop for a person. Not yet tried on the staging shop: it needs the engine's REST API on there and a key of a user with both capabilities (Frank).

