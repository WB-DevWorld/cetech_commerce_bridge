# CETECH Commerce Bridge

The link between CETECH PIM and the stores and sales channels outside it. A Frappe app that depends on `cetech_pim`.

## Status

Version 0.18.0, released on 21 December 2026 (tag `v0.18.0`), beside cetech_pim 0.24.0. The first slice was 0.1.0, on 13 November. It holds: the WooCommerce plan (what a store would be given for approved listings); the send list and the incoming list, the lasting lists of what goes out and what comes in (`docs/SEND_LIST.md`, `docs/INCOMING_LIST.md`); the overview the app's tile opens; a store's connection, which only reads (`docs/STORE_CONNECTION.md`); bringing a store's products into a holding list (`docs/IMPORTING_PRODUCTS.md`); and the intake towards the PIM: the map, suggestions, and approved batches that confirm matches or take products in as new (`docs/INTAKE.md`). Since 0.6.0 it can send a product to a WooCommerce store, as a hidden draft or as a change to one the store has, only where the store is Live and its connection allows sending (`docs/SENDING_PRODUCTS.md`); since 0.7.0 with its pictures (by a 30-minute link the store fetches) and its missing categories, and the daily comparison finds products deleted at the store. Since 0.5.0 it also watches: a daily comparison with each store that asks for it, listing differences for a person, and hourly alerts to PIM Managers in the bell (`docs/WATCHING.md`). Since 0.8.0 it sends stock figures (what may be sold) and reads a store's orders into draft Sales Orders, each only when a person turns it on (`docs/STOCK.md`, `docs/ORDERS.md`). Since 0.9.0 it sends prices from one price list (`docs/PRICES.md`), checks orders' payment references and brings in their addresses, and the daily comparison also looks at the choices of matched products. Since 0.10.0 it sends sale prices with their dates from a second price list, can read a store's orders every hour once a person ticks it, and shows orders waiting for a person on the overview and in the alerts, to Sales Managers too. Since 0.11.0 drafts are made only of orders placed from a day a person chooses; an order in a state the app does not know waits for a person, who can try it again or mark it Dealt With by Hand (one or many at once); each store customer keeps one ERPNext Customer by the store's customer number; the delivery method and the customer's note reach the draft; and customers' details could be cleared after a number of days a person set (taken out again after 0.13.3: Frank chose erasing on request instead, `docs/PERSONAL_DATA.md`). Since 0.12.0, each switched off until a person turns it on: the Delivery Engine's details on store orders and their drafts, a draft Delivery Note from a submitted Sales Order, and telling the store an order is completed (`docs/ORDERS.md`, `docs/DELIVERY_ENGINE_FIELDS.md`); B2BKing groups paired with ERPNext customer groups and price lists, group prices sent, customers' groups read, the store's price rules listed beside ERPNext's (`docs/WHOLESALE.md`); WoodMart's quantity discounts compared (`docs/QUANTITY_PRICES.md`); Markets, which decide a store's company, currency, price lists, warehouses and tax (`docs/MARKETS.md`); and the sending test sheet run against the staging shop (`docs/test_sheets/SENDING_TEST_SHEET.md`). Since 0.12.1: a Google-format product feed made as a file (`docs/GOOGLE_FEED.md`), prices waiting to go taken back when ERPNext no longer gives them, and a staff guide by role (`docs/STAFF_GUIDE.md`). Since 0.13.0: Take in as imported, which makes every product of a store's holding list a draft PIM product as the store has it, in batches that can be undone, listing what it could not read in Intake Exceptions (`docs/INTAKE.md`, part 5), and the report Codes That Say Something. Since 0.13.1: one line in the PIM's Sync Log for each product or choice a store confirmed (from cetech_pim 0.20.2), and the fixes of the re-run of test sheets 2 to 5. Since 0.13.2: the fixes of an independent review of 0.13.1, of an upgrade rehearsal from 0.12.1 and of a check of every screen by role. Since 0.13.3: Take in as imported takes in only the products a store has published, with their names whole, after a take-in of the staging shop's real catalogue; a store's orders are read only from the day in Only Orders Placed From; quantity and wholesale prices are compared with ERPNext's only in one currency; B2BKing groups, price lines and map lines are read without the site's defaults; and a set-up script for the Ghana market (`dev/go_live/`). Until 0.14.2 no message from a store was acted on; since then only signed order webhooks are, once a secret is typed. The one client that talks to a store never deletes anything there. Since 0.14.0 it can send a product's search title and description into the shop's SEO plugin once a System Manager chooses one on the connection, ends at the shop a sale it sent once the sale list no longer holds it, puts a market's Sales Region on its draft orders once the market names one, and no longer clears customers' details after a number of days. Since 0.14.1 the stock figure leaves out what web orders and till sales have sold but not yet booked, and a change reaches the shop within about a minute (`docs/STOCK.md`). Since 0.14.2, each off until a person turns it on: signed order webhooks from a WooCommerce store (`docs/INCOMING_LIST.md`), a Medusa store, units kept back by family, orders every five minutes, alerts by email, draft Payment Entries for paid online orders and a cost centre on draft Sales Orders. Since 0.15.0, each off until a person turns it on: products, prices and sales channels sent from the PIM to a Medusa store, what ERPNext delivered sent back to Medusa as fulfilments, and Medusa orders with their paid date, draft Payment Entries and addresses (`docs/MEDUSA.md`). Since 0.15.2, each off until a person turns it on: signed order messages from a Medusa store (`docs/MEDUSA_WEBHOOKS.md`) and each company's tax lines sent from ERPNext to Medusa, with VAT, NHIL and GETFund booked one by one on its orders; a store's draft never takes a default tax template, and a cashier-only login cannot make a desk Sales Invoice. Since 0.15.3 each store order line takes its Item's shop or business as its cost centre, and orders carry their Sales Channel once the site's set-up makes that tag (`docs/SALES_CHANNELS.md`). Since 0.16.0 every order carries its commerce platform and store order number, a business whose Company box Supplies the Shop per Online Order is ticked gets a draft Sales Order from the shop's Purchase Order for each online order with its goods, and the report Shop Sales of Our Goods shows each business what the shop sold of its goods (`docs/ORDER_TAGS.md`). Since 0.17.0 (which carries the untagged 0.16.1) invoices and orders between our own companies are exact to the pesewa (no rounded total; till and customer documents still round); every Medusa product and order line names the business that owns its goods; and a Medusa sales channel whose line names a PIM sales surface gets only the products the PIM does not keep off that surface (PIM D33, `docs/MEDUSA.md`). Since 0.18.0 a Medusa store's stock figures, like WooCommerce's, follow a stock change within about a minute (`docs/MEDUSA.md`).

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
| Send list | `cetech_commerce_bridge/sending/` | Keeps every change meant for a store until the store has confirmed it: order, retries, a stop for a person. `docs/SEND_LIST.md` |
| Sending products | `woocommerce/publishing.py`, `woocommerce/sender.py` | Send to the store on a store plan: a new product is created as a hidden draft and read back, one the store has is changed (never its status, price or stock; prices and stock go as changes of their own). Only where the store is Live and its connection allows sending. `docs/SENDING_PRODUCTS.md` |
| Incoming list | `cetech_commerce_bridge/receiving/` | Keeps every message from a store until it has been dealt with: repeats dropped, order kept, all-or-nothing handling, a stop for a person. Has no receiver and no handler, so nothing comes in. `docs/INCOMING_LIST.md`. |
| Store connection | `woocommerce/client.py`, `woocommerce/connection.py` | Holds one store's key, encrypted, and tests it by reading. The only code that talks to a store; it reads, and creates and changes only where sending is allowed. It never deletes. `docs/STORE_CONNECTION.md`. |
| Bringing products in | `woocommerce/catalogue_import.py` | Reads a store's products and variations into a holding list and matches each to the PIM; lists what to tidy. Creates nothing anywhere. `docs/IMPORTING_PRODUCTS.md`. |
| Intake towards the PIM | `woocommerce/intake.py` | The map of a store's categories, attributes and brands to the PIM's; suggested PIM products for each store product; confirmed, or taken in as new, in approved batches that can be undone (`woocommerce/take_in.py`; the PIM makes the ERPNext Items, its D14). `docs/INTAKE.md`. |
| Stock | `woocommerce/stock.py` | What may be sold, from the warehouses chosen per store, sent every hour like a product. Reads ERPNext only. `docs/STOCK.md` |
| Prices | `woocommerce/prices.py` | Each product's normal price from the price list chosen per store, and its sale price with its dates from a second list when one is chosen, sent every hour like a product. Reads ERPNext only. `docs/PRICES.md` |
| Orders | `woocommerce/orders.py` | The store's orders read into Store Orders, and made into draft Sales Orders at the store's prices, with the customer's addresses; a different total, a payment reference on two orders, or a refund waits for a person. Every hour when ticked, for orders placed from then on. `docs/ORDERS.md` |
| Watching | `woocommerce/comparison.py`, `monitoring.py` | The regular comparison with a store (Differences) and hourly alerts to PIM Managers in the bell. Reads only. `docs/WATCHING.md` |
| Public picture store | `picture_store/` | Copies approved pictures, in the sizes shops need, to an S3 store such as Cloudflare R2, and gives shops those addresses. Off until a System Manager switches it on; never deletes. `docs/PICTURE_STORE.md` |
| Product feeds | `google_feed/`, `commands.py` | A file in Google's format (XML and tab-separated) of one sales surface's approved listings, with price and stock read from ERPNext, checked against Google's format rules, to download; also `bench make-product-feed`. Nothing is sent to Google. Not released. `docs/GOOGLE_FEED.md` |
| Overview and menu | `commerce_bridge/workspace/`, `number_card/`, `sidebar/` | The home page the tile opens: counts of what needs a person (eight from the incoming list on), and a menu in words |
| Record types | `commerce_bridge/doctype/` | `PIM WooCommerce Publication Profile`, `PIM WooCommerce Profile Listing`, `PIM WooCommerce Plan Snapshot`, `PIM WooCommerce Plan Snapshot Source`, `Bridge Outgoing Change`, `Bridge Send Attempt`, `Bridge Incoming Message`, `Bridge Handling Attempt`, `Bridge Store Connection`, `Bridge Store Product`, `Bridge Import Run`, `Bridge Map Line`, `Bridge Intake Batch`, `Bridge Difference`, `Bridge Alerts`, `Bridge Product Feed`, `Bridge Product Feed Line` |
| Screens | `public/js/` | The Capture button on a profile and the review screen of a captured plan |

The record types keep the names they had inside the PIM, so a site that used them there keeps its records. Renaming them is a later, separate step.

A Medusa store has its own folder, `medusa/` (since 0.14.2: stock, orders; then fulfilment back and products from the PIM, each off by default; `docs/MEDUSA.md`). Other kinds of store (Shopify) and other plugins of a WooCommerce store (WPML, a currency plugin) get their own folders here when they are built.

## Requirements

Frappe 16.60.2 and ERPNext 16.60.0 (from 0.4.1, 19 November 2026; before that Frappe 16.52.0 and ERPNext 16.53.0), Python 3.14, Node 24, MariaDB 11.8, Redis 8.6, and `cetech_pim` 0.16.0 or later.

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

- Nothing in this app writes an ERPNext Item, stock, price or ledger record. From 0.8.0 it makes draft Sales Orders, Customers and Contacts from a store's orders when a person asks (or every hour, once a person has ticked it), and from 0.9.0 their Addresses; it never submits one, and records no payment.
- Nothing is sent to a store unless its External Instance is Live and a System Manager has allowed sending on its Store Connection, with a key made for Read and Write. Nothing is ever deleted at a store. `tests/test_bridge_app.py` fails if another web client, a way to delete, or a credential field outside the connection appears.
- No credential in the repository.

## License

MIT. See `license.txt`.
