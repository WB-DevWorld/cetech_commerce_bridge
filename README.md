# CETECH Commerce Bridge

The link between CETECH PIM and the stores and sales channels outside it. A Frappe app that depends on `cetech_pim`.

## Status

Version 0.3.3, released on 18 November 2026 (tag `v0.3.3`). The first slice was 0.1.0, on 13 November. It holds three things. The WooCommerce plan, moved out of `cetech_pim` (0.13.0), says what a WooCommerce store would be given for approved listings. The send list, from 0.2.0, is the lasting list of changes meant for a store, and it reads and keeps the store's own reference for a PIM record (`docs/SEND_LIST.md`). The overview, new in 0.3.0, is what the app's tile opens: counts of what needs a person. **Nothing is sent anywhere.** The send list has nobody to hand a change to: no sender for any store exists. There is no connection to any store and no credential in this app yet.

`CLAUDE.md` holds the rules, the decisions and a dated progress log. `docs/DELIVERY.md` describes how a change gets from a branch to the practice site and what to read if the work has paused.

## Why two apps

| App | Owns | Knows about stores |
| --- | --- | --- |
| `cetech_pim` | Products, items, offers, listings, review and approval, the sealed publication snapshot, sales surfaces, the table of store ids | No. It names no store in its code |
| `cetech_commerce_bridge` | Everything about one kind of store: what it would be given, and later the sending, pictures, the store's ids, prices, stock and orders | Yes. One folder for each kind of store |

The PIM never imports this app. This app reads the PIM through three things only:

- the **publication snapshot** (`PIM Publication Snapshot`): the sealed, approved, store-neutral description of one listing, under the PIM's publication contract;
- the **read checks** in `cetech_pim.publication.access`, so that nothing is built from a snapshot the person may not read;
- the **adapter registry**: this app registers each store adapter in its `hooks.py` under `pim_publication_adapters`, and the PIM finds it there.

ERPNext stays the authority for Items, stock, prices and accounts. Neither app writes them. Prices and stock will reach a store from ERPNext through this app, never through the PIM.

## What is in it

| Part | Where | What it does |
| --- | --- | --- |
| WooCommerce plan builder | `cetech_commerce_bridge/woocommerce/transform.py` | Pure: approved snapshots in, a desired catalogue document out. Reads no record and opens no connection. Adapter contract 1.3 |
| Plan from records | `woocommerce/plan.py` | Loads the snapshots and local store ids for one profile and builds the plan. Writes nothing |
| Sealed plan for review | `woocommerce/plan_snapshots.py` | Captures one plan with the inputs that produced it, and says later whether it is still current |
| Profile rules | `woocommerce/profile.py` | One product on one sales surface in one language: Simple or Variable, and which listings take part |
| Send list | `cetech_commerce_bridge/sending/` | Keeps every change meant for a store until the store has confirmed it: order, retries, a stop for a person. Has no sender, so it sends nothing. `docs/SEND_LIST.md` |
| Incoming list | `cetech_commerce_bridge/receiving/` | Keeps every message from a store until it has been dealt with: repeats dropped, order kept, all-or-nothing handling, a stop for a person. Has no receiver and no handler, so nothing comes in. `docs/INCOMING_LIST.md`. Not released yet |
| Store connection | `woocommerce/client.py`, `woocommerce/connection.py` | Holds one store's key, encrypted, and tests it by reading. The only code that talks to a store; it can only read. `docs/STORE_CONNECTION.md`. Not released yet |
| Bringing products in | `woocommerce/catalogue_import.py` | Reads a store's products and variations into a holding list and matches each to the PIM; lists what to tidy. Creates nothing anywhere. `docs/IMPORTING_PRODUCTS.md`. Not released yet |
| Intake towards the PIM | `woocommerce/intake.py` | The map of a store's categories, attributes and brands to the PIM's; suggested PIM products for each store product; confirmed, or taken in as new, in approved batches that can be undone (`woocommerce/take_in.py`; the PIM makes the ERPNext Items, its D14). `docs/INTAKE.md`. Not released yet |
| Overview and menu | `commerce_bridge/workspace/`, `number_card/`, `sidebar/` | The home page the tile opens: counts of what needs a person (eight from the incoming list on), and a menu in words |
| Record types | `commerce_bridge/doctype/` | `PIM WooCommerce Publication Profile`, `PIM WooCommerce Profile Listing`, `PIM WooCommerce Plan Snapshot`, `PIM WooCommerce Plan Snapshot Source`, `Bridge Outgoing Change`, `Bridge Send Attempt`, `Bridge Incoming Message`, `Bridge Handling Attempt`, `Bridge Store Connection`, `Bridge Store Product`, `Bridge Import Run`, `Bridge Map Line`, `Bridge Intake Batch` |
| Screens | `public/js/` | The Capture button on a profile and the review screen of a captured plan |

The record types keep the names they had inside the PIM, so a site that used them there keeps its records. Renaming them is a later, separate step.

Other kinds of store (Shopify, Medusa) and other plugins of a WooCommerce store (WPML, a currency plugin, B2BKing) get their own folders here when they are built. None exists yet.

## Requirements

Frappe 16.52.0, ERPNext 16.53.0 (16.51.1 before 18 November 2026), Python 3.14, Node 24, MariaDB 11.8, Redis 8.6, and `cetech_pim` 0.14.0 or later.

## Install

In a bench that already has `erpnext` and `cetech_pim`:

```bash
bench --site <site> install-app cetech_commerce_bridge
```

On a site that used the WooCommerce records inside `cetech_pim` 0.13 or earlier, install this app in the same step as the upgrade of `cetech_pim` to 0.14: see `docs/DELIVERY.md`. The records are kept either way.

## Testing

```bash
bench --site <site> run-tests --app cetech_commerce_bridge
```

```bash
node --test cetech_commerce_bridge/tests/js/*.js
```

The Python tests use the PIM's own test helpers (`cetech_pim.tests`). The laptop stack that runs both apps is described in `dev/laptop/README.md`.

## Boundaries that do not bend

- Nothing in this app writes an ERPNext Item, stock, price or ledger record.
- Nothing is sent to a store until the owner names a staging store and gives the word (decision D13 in `cetech_pim/CLAUDE.md`). `tests/test_bridge_app.py` fails if a web client or a credential field appears in the code before then.
- No credential in the repository.

## License

MIT. See `license.txt`.
