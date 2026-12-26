# Jobs of the store app

What the source documents ask of this app, and where each part stands. Moved from CLAUDE.md on 16 Dec 2026; keep the State column current. The first table below is the early history (to 18 Nov); the second is the state of each job today.

## State of the slices

| # | Item | State |
|---|------|-------|
| 1 | The app itself: installs next to the PIM, own tile and menu, tests, lint | Done, released in 0.1.0 |
| 2 | The WooCommerce plan moved from `cetech_pim` 0.13.0 (code, four record types, screens, tests) | Done, released in 0.1.0. Records on two laptop sites kept, in both install orders |
| 3 | Laptop stack with both apps | Done (`dev/laptop/`), in use |
| 4 | Image with this app added | Done. The workflow `Suite image` ran for the first time on tag `v0.1.0` and published `bridge-0.1.0-on-8c582e7a`: thirteen apps, only this app's folder different from its base |
| 5 | GitHub check | Done on both remotes: lint, JS tests and the Python suite, with a read-only key to `cetech_pim` on each account |
| 6 | Rehearsal and upgrade scripts for a site with two apps | Done (`dev/practice_site/`). Both have run: the rehearsal on a copy, the upgrade on the site |
| 7 | Release 0.1.0, together with cetech_pim 0.14.0 | Done 13 Nov: `main` and tag `v0.1.0` on both remotes at `22d0725` |
| 8 | The practice site | Done 13 Nov on Frank's Deploy and word, twice: 0.1.0 at 17:59 UTC, and 0.1.1 next to cetech_pim 0.14.1 at 19:13 UTC |
| 9 | The send list (job 12 below, outgoing half) and the store's reference for a PIM record (job 2 below) | Done, released in 0.2.0 on 14 Nov on Frank's "Yes, release 0.2.0". No sender exists; nothing is sent |
| 10 | The overview: the page the tile opens, six counts, a menu in words (job 14 below, started) | Done, released in 0.3.0 on 17 Nov on Frank's "Yes, release 0.3.0" |
| 11 | Read-only audit of the staging shop (step 3 of the order below) | Done 18 Nov, first pass: `../Claude outputs/staging_shop_audit_2026-11-18/00_READ_ME_FIRST.md` |
| 12 | The incoming list (job 12, incoming half; job 11 started) and a store's connection that only reads (job 1, started) | Built on `feat/0.4-incoming`, 18 Nov. Not released. No receiver, no handler, no sender |
| 13 | Bringing the staging shop's products in, read only (job 3, first half) | Built on `feat/0.4-incoming`, 18 Nov, and run against staging from the laptop. Not released |

Open with Frank: whether the "Pack size" choice stays on a store plan (D22). The move changed nothing about it.

## What the source documents ask of this app (read 14 Nov 2026)

Frank, 14 Nov: "my concern is the commerce bridge... there is more work to be done on it to be complete as per all the discussions in the source docs". Read for this: the reading notes of 10 Nov (`../CETECH_reading_notes_2026-11-10.zip`, all 24 files searched for the bridge) and the original wording of the main discussion (`01_LATEST_CHATS_AND_ASSESSMENTS/ERPNext Chats CETECHGH account pt7(2).txt`, about lines 8960 to 10610). The eleven chat files were not re-read in full.

| # | Job | What the documents ask for | State (16 Dec 2026, release 0.14.1) |
|---|-----|----------------------------|-------|
| 1 | Store connections | Address, keys held safely, a connection test, what may be done; several stores from the start | **Done.** One Store Connection per store, keys in Password fields, a connection test, three locks before anything is sent (0.4.0 to 0.6.0). Several WooCommerce stores; other kinds of shop: see "Still to build" |
| 2 | The store's ids | Which store product, variation, order and customer belongs to which PIM or ERPNext record, per store | **Done** for products, choices, categories and pictures (written through the PIM's `record_external_identity`), orders (Store Order) and customers (Store Customer, 0.11.0) |
| 3 | Bring in existing products | The store's products copied in as they are, matched to PIM products, SEO text and translations kept | **Done.** Holding list, matching, Take in as imported with undo (0.13.0 to 0.13.3), rehearsed on the staging shop's whole catalogue. Translations: see "Still to build" |
| 4 | Send approved products | Hidden drafts to staging, read back, result told to the PIM, pictures and categories | **Done.** Sender (0.6.0), pictures and categories (0.7.0), the PIM's Sync Log told (0.13.1), SEO plugin fields (0.14.0, off). Test sheet run on the staging shop 30 Nov |
| 5 | Stock | ERPNext to the store, one way; what may be sold, not the raw count | **Done.** 0.8.0; open web orders and open till sales left out, sent within about two minutes (0.14.1), before products and prices since 25 Dec. Units kept back by family (17 Dec) |
| 6 | Prices and terms | Price lists, wholesale group prices, quantity discounts, B2BKing's behaviour kept | **Done** for normal and sale prices (0.9.0, 0.10.0) and B2BKing group prices (0.12.0). Quantity discounts are read and compared, not written |
| 7 | Orders | Store order to ERPNext Sales Order; every state handled; the accepted total never recalculated | **Done.** Draft Sales Orders at the store's accepted total (0.8.0), hourly reading (0.10.0), unknown states wait for a person (0.11.0), Completed told to the store (0.12.0), signed webhooks (0.14.2). Medusa orders as draft Sales Orders per company (0.14.2) |
| 8 | Customers | Store customers and companies matched to ERPNext, with wholesale groups | **Done.** Customer by store number or email, addresses (0.9.0), Store Customers (0.11.0), wholesale groups (0.12.0) |
| 9 | Payments | Paystack references checked, nothing recorded twice, refunds | **References checked by a person** (0.9.0). **Draft Payment Entries** for paid orders, made when a person submits the Sales Order and submitted by a person, off by default (Frank, 17 Dec; 0.14.2). **Checked with Paystack** by reference, off by default (24 Dec; ORDERS.md): needs Frank to type the key. Refund credit notes are made in ERPNext by a person (STAFF_GUIDE.md, 23 Dec) |
| 10 | Delivery | Requests to the Delivery Engine; dispatch, tracking, proof of delivery back | **Partly done** (0.12.0): the engine's details kept, a draft Delivery Note, Completed told to the store. B1 to B9 of the integration plan: see "Still to build". Built 26 Dec, not released, off by default: a shop's delivery set-ups in words, a product's delivery wish, and new products held until a set-up is checked (`docs/DELIVERY_SETUP.md`) |
| 11 | Messages from the store | Received, checked as genuine, repeats dropped | **Done**: fetching (incoming list, 0.4.0) and signed webhooks from WooCommerce (0.14.2) |
| 12 | The engine underneath | A lasting list of what goes out and what came in, every attempt logged, retries, a stop for a person, order kept | **Done** (0.2.0, 0.4.0) |
| 13 | Reconciliation | Regular comparison of both sides, a list of differences with an owner | **Done** (0.5.0, 0.7.0, 0.9.0): daily reading, deleted products and choices found |
| 14 | Monitoring | One screen of history, errors and alerts | **Done** (0.3.0, 0.5.0, 0.10.0): overview and bell alerts; email as well (17 Dec, off by default) |
| 15 | Markets | Ghana, Nigeria, Togo, Benin, Côte d'Ivoire; a market is not a store or a currency | **Started**: markets and Sales Region (0.14.0). Markets in other currencies: see "Still to build" |

## Still to build (brought up to date 24 December 2026)

First listed on 17 Dec 2026 from the plans of 3, 4 and 5 December. What waits on whom is said on each line.

- **Delivery Engine, B1 to B4 (at go-live):** read the engine's delivery block, one delivery line and one draft Delivery Note per delivery group. B5 to B7 (after the launch): the engine now has REST routes for shipments and their status, and signed events, on its `master` since 24 Dec 2026 (its PR 287), off by default, not on staging or the live shop, not proven on a real site (issue 96). The tracking call and a delivery time (`occurred_at`) are on its integration branch `batch/m3-m8-2026-11`. Still missing on its side: proof of delivery and the customer's delivery code (wait for its owner). What the Bridge needs is in `docs/DELIVERY_ENGINE_FIELDS.md`, "Dispatch, tracking and proof of delivery". Rule 2 holds: the plugin itself is never changed.
- **Delivery set-ups (section 8 of the owner's description of the product stages):** built 26 Dec, off by default: one set-up for a shop and a country or place, in words; a wish for one product at one shop; a new product held until a set-up is checked; a Medusa shop's choices read for a country, with a stand-in only, not yet against a real Medusa. Still to build, each waiting on the answers asked for in `docs/DELIVERY_SETUP.md`: reading the Delivery Engine's offers (it has no address for them), the promise read from the shop, a wish sent to the delivery system so that it follows it, and a shop that sells in several countries. To try on staging: the reading at the staging Medusa, then the box on one shop of each kind with one new product.
- **Order statuses** other than Completed are not told to the store: the integration plan's fence keeps the store app to Completed only (17 Dec 2026).
- **After go-live (plan of 5 Dec):** erasing a customer's details on request in every system (`PERSONAL_DATA.md`; the store app's own records are done); wholesale at a glance and wholesale approval; markets in other currencies; ERPNext taking over the shop's sale prices; French through WPML (after the PIM's text per language); a clean boundary for other kinds of shop, then Shopify; quantity discounts written to WoodMart.
- **From the plan of 3 Dec:** a Paystack check: built 24 Dec, off by default, waits for Frank to type the key; wholesale and retail stock kept apart; feed audiences; renaming the old `PIM WooCommerce` record types (only the names, and a risk to the records, so last). Refund credit notes are dropped: ERPNext's own **Create > Return / Credit Note** does it, and the store app only tells a person that money went back.
- **What customers ask for and we do not have** (the retail workflow, 26 Dec 2026): built 26 Dec, unreleased (`CUSTOMER_REQUESTS.md`): Customer Requests, one draft Material Request for each company, arrival, the report, and a door for the shops that is off by default. The second part the same day (D75, the shop teams' CETECH-ERPNext issues 202 and 206): a line a shop adds up and answers for itself, with no name; new numbers for such a line while its Material Request is a draft; where it stands with the Material Request and its day; the Erase button reaches a customer's requests; stock and buying staff have the tile and a menu of requests only. Still to do: a walk of the form and the page on staging with real staff; the door tried over HTTP by a shop's team; requests asked again by themselves when a buyer cancels what covered them.
- **Medusa:** a store kind since 0.14.2 (stock, draft Sales Orders). Fulfilment back to Medusa for each Delivery Note: built 17 Dec, off by default. Products, prices and sales channels from the PIM's approved listings, one sales surface per company: built 18 Dec, off by default. Built since, to 23 Dec: signed webhooks (off until the owner types the address and secret on both sides), addresses, draft Payment Entries, refunds and changed totals told to a person, a five-minute reading, the promised delivery day, the daily comparison with the store, and products no longer listed taken off sale. Still to build:
  - packs of several units, and packed sizes: built 23 Dec, off by default. To be tried on the staging store before a box is ticked: a kit's stock, an order of a pack, its fulfilment. **First, on every store,** Medusa must refuse a basket whose pack and single pieces together ask for more than the stock (CETECH_Medusa issue 63; MEDUSA.md);
  - categories: built 24 Dec, off by default. The store's key may not reach them yet (asked of the Medusa team, CETECH_Medusa issue 53);
  - key features, sale prices and product page details: built 24 Dec, each off by default, to be tried on staging. Sale prices wait for the store's key (CETECH_Medusa issue 64);
  - prices per customer group: built as trade prices, off by default; the store's key may not reach them yet (Medusa team);
  - pictures kept in private files: done, the picture store (PICTURE_STORE.md, 0.22.0).

Settled by Frank in the documents: two apps; this app does the sending, order import, availability, id records and reconciliation; three flows (catalogue out, stock and prices out, orders and payments in); several stores from the beginning; ERPNext is the authority for stock. Recommended only: the market model, Medusa and Shopify, the detailed lists of record types.

Order put to Frank on 14 Nov, as a recommendation. He said "Yes, start foundation", which is step 1 and nothing after it:

1. The engine underneath (job 12), with 13 and 14 started.
2. The store's ids (job 2).
3. The read-only audit of the staging store, once he names it.
4. One approved product to staging as a hidden draft, read back, with its picture (jobs 1 and 4).
5. Existing products brought in, a small batch first (job 3).
6. Stock out (job 5).
7. Orders, payments and customers in (jobs 7, 8, 9, 11).
8. Prices and wholesale terms (job 6).
9. Delivery (job 10).
10. Markets and other stores (job 15).

Rule 2 stays as written. The send list has no sender, no web client and no field for a key; `tests/test_bridge_app.py` fails if one appears.
