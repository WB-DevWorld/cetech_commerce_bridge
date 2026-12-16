# Jobs of the store app

What the source documents ask of this app, and where each part stands. Moved from CLAUDE.md on 16 Dec 2026; keep the State column current.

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

| # | Job | What the documents ask for | State |
|---|-----|----------------------------|-------|
| 1 | Store connections | Address, keys held safely, a connection test, what may be done; several stores from the start | **Started on `feat/0.4-incoming` (18 Nov)**: one connection per store, the key in Password fields, a test that reads. Not tried against staging: no key exists there yet |
| 2 | The store's ids | Which store product, variation, order and customer belongs to which PIM or ERPNext record, per store | **For PIM records: released in 0.2.0 (14 Nov).** The send list reads the PIM's table before a change goes and fills it when one arrives (`sending/store_ids.py`). Nothing sends yet, so nothing fills it on a real site. For orders, customers, payments and deliveries: not built; they come with those steps |
| 3 | Bring in existing products | The store's products copied in as they are, matched to PIM products, SEO text and translations kept | **First half built on `feat/0.4-incoming` (18 Nov)**: every product and variation read into a holding list (`Bridge Store Product`), matched to the PIM, with what to tidy. Read only; creates nothing. Not yet: taking a product into the PIM, Yoast SEO text, categories and attributes matched |
| 4 | Send approved products | Hidden drafts to staging, read back, result told to the PIM, pictures and categories | Plan only (0.1.0) |
| 5 | Stock | ERPNext to the store, one way; what may be sold, not the raw count | Not built |
| 6 | Prices and terms | Price lists, wholesale group prices, quantity discounts, B2BKing's behaviour kept | Not built |
| 7 | Orders | Store order to ERPNext Sales Order; every state handled; the accepted total never recalculated | Not built |
| 8 | Customers | Store customers and companies matched to ERPNext, with wholesale groups | Not built |
| 9 | Payments | Paystack references checked, nothing recorded twice, refunds | Not built |
| 10 | Delivery | Requests to the Delivery Engine; dispatch, tracking, proof of delivery back | Not built. Rule 2 says not to touch that plugin |
| 11 | Messages from the store | Received, checked as genuine, repeats dropped | **Started on `feat/0.4-incoming` (18 Nov)**: the door, the check as a receiver's job, repeats dropped. No receiver. Staging sends no webhooks (its safety plugin), so the first messages will be fetched |
| 12 | The engine underneath | A lasting list of what goes out and what came in, every attempt logged, retries, a stop for a person, order kept | **Outgoing half released in 0.2.0 (14 Nov).** Incoming half built on `feat/0.4-incoming` (18 Nov), not released |
| 13 | Reconciliation | Regular comparison of both sides, a list of differences with an owner | **Built on `feat/0.5-watching` (19 Nov)**: daily Changes Only reading, Differences with Seen/Resolved and Assign To. Not yet: deleted products and variation-only changes (a full reading catches them) |
| 14 | Monitoring | One screen of history, errors and alerts | **Overview released in 0.3.0 (17 Nov).** Alerts built on `feat/0.5-watching` (19 Nov): hourly, every PIM Manager told in the bell when a count goes up |
| 15 | Markets | Ghana, Nigeria, Togo, Benin, Côte d'Ivoire; a market is not a store or a currency | Not built. Recommended in the documents, not adopted by Frank |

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
