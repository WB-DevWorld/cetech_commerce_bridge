# CETECH Commerce Bridge

The link between CETECH and its web shops. Products, stock and prices go out; orders, customers and payments come in as drafts that a person confirms. A Frappe app that stands on [CETECH PIM](https://github.com/WB-DevWorld/cetech_pim) and ERPNext.

It is one of three repositories. **Everything the project knows is found from the [project knowledge index](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/PROJECT_KNOWLEDGE_INDEX.md).**

**This repository is public.** No addresses, keys, names of staff or business figures.

## Status

The version is in [`cetech_commerce_bridge/__init__.py`](cetech_commerce_bridge/__init__.py) and what each one changed is in the [changelog](CHANGELOG.md). What is still to build, and whom it waits for, is in the [job list](docs/JOBS.md). Which version runs on staging and production is in the [release manifests](https://github.com/WB-DevWorld/CETECH-ERPNext/tree/main/release/manifests).

Two kinds of shop are supported: **WooCommerce** (`woocommerce/`) and **Medusa** (`medusa/`). Everything that sends, reads by itself or makes a record starts switched off: [all switches](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/reference/SWITCHES.md).

## Why two apps

| App | Owns | Knows about stores |
| --- | --- | --- |
| `cetech_pim` | Products, items, offers, listings, review and approval, the sealed publication snapshot, sales surfaces, the table of store ids | No. It names no store in its code |
| `cetech_commerce_bridge` | Everything about one kind of store: what it is given, the sending, pictures, prices, stock, orders and delivery | Yes. One folder for each kind of store |

The PIM never imports this app. This app uses the PIM only through [`cetech_pim.api`](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/reference/INTERFACES.md) and two hooks the PIM offers ([ADR-0005](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/adr/0005-pim-public-surface.md)). `tests/test_pim_public_surface.py` fails on anything else.

ERPNext stays the authority for Items, stock, prices and accounts. Neither app writes stock or ledger records.

## What is in it

| Part | Where | What it does |
| --- | --- | --- |
| WooCommerce plan builder | `cetech_commerce_bridge/woocommerce/transform.py` | Pure: approved snapshots in, a desired catalogue document out. Reads no record and opens no connection. Adapter contract 1.3 |
| Plan from records | `woocommerce/plan.py` | Loads the snapshots and local store ids for one profile and builds the plan. Writes nothing |
| Sealed plan for review | `woocommerce/plan_snapshots.py` | Captures one plan with the inputs that produced it, and says later whether it is still current |
| Profile rules | `woocommerce/profile.py` | One product on one sales surface in one language: Simple or Variable, and which listings take part |
| Send list | `cetech_commerce_bridge/sending/` | Keeps every change meant for a store until the store has confirmed it: order, retries, a stop for a person. `docs/SEND_LIST.md` |
| Sending products | `woocommerce/publishing.py`, `woocommerce/sender.py` | Send to the store on a store plan: a new product is created as a hidden draft and read back, one the store has is changed (never its status, price or stock; prices and stock go as changes of their own). Only where the store is Live and its connection allows sending. `docs/SENDING_PRODUCTS.md` |
| Incoming list | `cetech_commerce_bridge/receiving/` | Keeps every message from a store until it has been dealt with: repeats dropped, order kept, all-or-nothing handling, a stop for a person. Shops' signed messages are taken since 0.14.1, once a secret is typed. `docs/INCOMING_LIST.md`. |
| Store connection | `woocommerce/client.py`, `woocommerce/connection.py` | Holds one store's key, encrypted, and tests it by reading. The only code that talks to a WooCommerce store; it reads, and creates and changes only where sending is allowed. It never deletes. `docs/STORE_CONNECTION.md`. |
| Bringing products in | `woocommerce/catalogue_import.py` | Reads a store's products and variations into a holding list and matches each to the PIM; lists what to tidy. Creates nothing anywhere. `docs/IMPORTING_PRODUCTS.md`. |
| Intake towards the PIM | `woocommerce/intake.py` | The map of a store's categories, attributes and brands to the PIM's; suggested PIM products for each store product; confirmed, or taken in as new, in approved batches that can be undone (`woocommerce/take_in.py`; the PIM makes the ERPNext Items, its D14). `docs/INTAKE.md`. |
| Stock | `woocommerce/stock.py` | What may be sold, from the warehouses chosen per store, changed items within about two minutes, all figures every hour. Reads ERPNext only. `docs/STOCK.md` |
| Prices | `woocommerce/prices.py` | Each product's normal price from the price list chosen per store, and its sale price with its dates from a second list when one is chosen, sent every hour like a product. Reads ERPNext only. `docs/PRICES.md` |
| Orders | `woocommerce/orders.py` | The store's orders read into Store Orders, and made into draft Sales Orders at the store's prices, with the customer's addresses; a different total, a payment reference on two orders, or a refund waits for a person. Every hour when ticked, for orders placed from then on. `docs/ORDERS.md` |
| Watching | `woocommerce/comparison.py`, `monitoring.py` | The regular comparison with a store (Differences) and hourly alerts to PIM Managers in the bell. Reads only. `docs/WATCHING.md` |
| Public picture store | `picture_store/` | Copies approved pictures, in the sizes shops need, to an S3 store such as Cloudflare R2, and gives shops those addresses. Off until a System Manager switches it on. Deletes files nothing has used for 30 days, never one a shop still shows. `docs/PICTURE_STORE.md` |
| Product feeds | `google_feed/`, `commands.py` | A file in Google's format (XML and tab-separated) of one sales surface's approved listings, with price and stock read from ERPNext, checked against Google's format rules, to download; also `bench make-product-feed`. Nothing is sent to Google. `docs/GOOGLE_FEED.md` |
| Overview and menu | `commerce_bridge/workspace/`, `number_card/`, `sidebar/` | The home page the tile opens (`page/store_home`): what waits for each person, and a menu in words |
| Record types | `commerce_bridge/doctype/` | See the list made from the code, below |
| Screens | `public/js/` | Scripts of the forms, lists and pages, on the shared layout the PIM provides (D44) |
| Medusa | `medusa/` | Products, prices, stock, tax lines, orders, payments, deliveries and a daily comparison for a Medusa shop. [`docs/MEDUSA.md`](docs/MEDUSA.md), [`docs/MEDUSA_WEBHOOKS.md`](docs/MEDUSA_WEBHOOKS.md) |
| Wholesale and quantity prices | `woocommerce/b2bking.py`, `woocommerce/woodmart.py`, `medusa/quantity_prices.py` | [`docs/WHOLESALE.md`](docs/WHOLESALE.md), [`docs/QUANTITY_PRICES.md`](docs/QUANTITY_PRICES.md) |
| Markets | `markets.py` | Country, currency and warehouses of a shop. [`docs/MARKETS.md`](docs/MARKETS.md) |
| Company settings | `company_settings/`, `page/company_settings` | Each company's own settings, and what a storefront, a location, a market or a country keeps differently. They decide the promised day, never whether a customer can order or pay. [`docs/COMPANY_SETTINGS.md`](docs/COMPANY_SETTINGS.md). What a shop that follows ERPNext is given, the door a WooCommerce shop reads at and the sending to a Medusa store (`medusa/delivery_settings.py`): [`docs/COMPANY_SETTINGS_FOR_SHOPS.md`](docs/COMPANY_SETTINGS_FOR_SHOPS.md) |
| Packing and delivery | `dispatch/`, `delivery_hq/` | Plan of an order, dispatch board, rider page; Delivery HQ, a preview only. [`docs/DISPATCH.md`](docs/DISPATCH.md), [`docs/DELIVERY_HQ.md`](docs/DELIVERY_HQ.md) |
| Delivery set-ups | `delivery_setup.py`, `medusa/delivery_choices.py` | What a shop offers in a country, in words and with no price; a product's delivery wish; new products held until a set-up is checked, off by default. [`docs/DELIVERY_SETUP.md`](docs/DELIVERY_SETUP.md) |
| Where a sale came from | `order_tags.py` | Storefront, platform and store order number. [`docs/ORDER_TAGS.md`](docs/ORDER_TAGS.md), [`docs/SALES_CHANNELS.md`](docs/SALES_CHANNELS.md) |
| What customers ask for | `customer_requests.py` | Who asked for goods we do not have, the company's one draft Material Request for them, and who is to be told when they arrive. A shop may send requests too, off by default. [`docs/CUSTOMER_REQUESTS.md`](docs/CUSTOMER_REQUESTS.md) |
| Helpers inside a shop | `shop_helpers/` | WordPress plugins for things WooCommerce cannot do alone. [`shop_helpers/README.md`](shop_helpers/README.md) |
| For any new shop | | What a shop must do, with its acceptance cases. [`docs/SHOP_CONTRACT.md`](docs/SHOP_CONTRACT.md) |

The record types keep the names they had inside the PIM, so a site that used them there keeps its records. Renaming them is a later, separate step.

All record types: [made from the code](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/reference/DATA_MODEL.md).

## Requirements

Frappe 16.60.2, ERPNext 16.60.0, Python 3.14, Node 24, MariaDB 11.8 and Redis 8.6: the versions CI tests ([`ci.yml`](.github/workflows/ci.yml)). Which version of `cetech_pim` a release needs is at its heading in the [changelog](CHANGELOG.md).

## Install

In a bench that already has `erpnext` and `cetech_pim`:

```bash
bench get-app https://github.com/WB-DevWorld/cetech_commerce_bridge --branch main
bench --site <site> install-app cetech_commerce_bridge
```

The laptop stack that runs both apps: [`dev/laptop/README.md`](dev/laptop/README.md).

## Testing

```bash
bench --site <site> run-tests --app cetech_commerce_bridge
node --test cetech_commerce_bridge/tests/js/*.js
ruff check . && ruff format --check .
python3 scripts/check_public_safe.py
```

## Boundaries that do not bend

- Nothing in this app writes ERPNext stock, prices or ledger records. On an Item it writes one thing only, its main picture, when that is switched on.
- From a store's orders it makes drafts: Sales Orders, Customers, Contacts, Addresses, Delivery Notes and, when switched on, Payment Entries ([ADR-0010](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/adr/0010-payment-records-for-paid-online-orders.md)). A person submits them. One exception: when a person submits a customer's Sales Order and supply orders are switched on, the Purchase Order to our own supplying company is submitted with it (`supply_orders.py`).
- Nothing is sent to a store unless its External Instance is Live and a System Manager has allowed sending on its Store Connection, with a key made for Read and Write. Nothing is ever deleted at a store. `tests/test_bridge_app.py` fails if another web client, a way to delete, or a credential field outside the connection appears.
- No credential in the repository.

## Documents

| Document | Answers |
|---|---|
| [AGENTS.md](AGENTS.md) | The rules, for people and agents |
| [docs/JOBS.md](docs/JOBS.md) | What was asked of this app, and the state of each part |
| [docs/STAFF_GUIDE.md](docs/STAFF_GUIDE.md) | What staff are told |
| [docs/ENGINEERING_NOTES.md](docs/ENGINEERING_NOTES.md) | What was learned about Frappe while building |
| [docs/WATCHING.md](docs/WATCHING.md), [docs/PERSONAL_DATA.md](docs/PERSONAL_DATA.md) | Alerts and comparison; customers' details |
| [docs/PICTURE_STORE.md](docs/PICTURE_STORE.md) | Pictures on a public store |
| [docs/DELIVERY_ENGINE_FIELDS.md](docs/DELIVERY_ENGINE_FIELDS.md) | What the delivery plugin records on an order |
| [docs/DELIVERY_SETUP.md](docs/DELIVERY_SETUP.md) | A shop's delivery set-ups, and the hold on new products |
| [docs/DELIVERY.md](docs/DELIVERY.md) | How a change reaches staging and production |
| [docs/quality/](docs/quality/STANDARD.md) | The standard, the [gate](docs/quality/QUALITY-GATE.md) and the [audit](docs/quality/EXPERIENCE-AUDIT.md) |
| [docs/test_sheets/](docs/test_sheets/README.md) | Sheets for a person who tests by hand |
| [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) | How to take part; how to report a weakness |

## License

MIT. See [`license.txt`](license.txt).
