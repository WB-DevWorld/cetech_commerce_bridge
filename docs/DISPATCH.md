# Packing and delivering customer orders (`dispatch/`)

CETECH-ERPNext ADR-0013 (24 Dec 2026). Everything is off until a System Manager ticks it on **Bridge Dispatch Settings** (`/app/bridge-dispatch-settings`). Not part of the 26 December launch.

## The settings

| Setting | What it does | Whose choice |
|---|---|---|
| Use the Dispatch Board and the Rider Page | The board and the rider page work | System Manager |
| Plan Each Paid Order | A comment on each submitted Sales Order of the Company That Delivers: where each line comes from | System Manager |
| Company That Delivers, Shelf | Consolidated Businesses and its Stores warehouse | set up |
| Who Packs Orders | Shown on the board only | **Frank** (shop staff or Matlao WareHouse Sorter) |
| Vehicle for Runs | ERPNext asks every Delivery Trip for one; riders can share one record | set up |
| A Run's Link Works For | 1 to 72 hours, 18 by default | set up |
| Ask for the Customer's Delivery Code | Four digits per drop; the rider needs it to mark delivered | System Manager |
| Riders Collect Cash, Most Cash One Rider May Hold in a Day | The rider page asks for cash; a draft Payment Entry per drop; refused above the limit | **Frank** |
| Account for Riders' Cash | Such as Cash held by riders - CB (`erpnext/companies/fulfilment_setup.py`) | set up |

Whether VAT is charged on the delivery fee is the accountant's question and is not touched here.

## The plan of an order (`router.py`)

For each line: **shelf** when the shelf holds enough after other orders' reservations (lines of one Item share it); **supply per order** when the Item's Owning business has "Supplies the shop per online order" ticked (`supply_orders.py`); **ship direct** when the line is ticked Supplier Delivers to Customer; else **a person decides**. Only a comment: nothing is reserved, moved, ordered or priced, and it never stops a submit.

## The Dispatch Board (`/app/dispatch-board`, `board.py`)

Stock Users, Stock Managers and System Managers. It lists the submitted Delivery Notes of the Company That Delivers that are on no open Delivery Trip, with what is left to pay. Tick orders, choose a rider (a Driver), **Make a Run**: a **draft** Delivery Trip (one stop per Delivery Note, the Delivery Note's address), its **Bridge Dispatch Run**, the delivery codes when asked for, and the rider's link, shown once. A person checks the trip and submits it. **New link** on a run stops the old one.

## The rider page (`/rider?run=<link>`, `rider.py`)

No login: the link is the key. It works only while the board is on, until the link's time, and only once the Delivery Trip is submitted; only a hash of the link is kept. The rider sees each drop's customer, address, phone (tap to call) and, when riders collect cash, what is left to pay. **Delivered** ticks the stop Visited (ERPNext's own record), with the code when asked for, and the cash when riders collect it: a draft Payment Entry into the Account for Riders' Cash against the order, for a person to check against what the rider hands in. Visited also tells a Medusa store the order arrived when its connection asks (`medusa/shipping_news.py`). Both calls are limited to 60 and 30 a minute.

## Safety of the rider page

Reviewed 24 Dec 2026, because the page has no login and shows customers' details and cash.

- **Cannot be guessed:** the link is 32 random bytes (`secrets.token_urlsafe`); only its SHA-256 is kept; every wrong or old link gets the same answer; calls are limited per address.
- **Ends with the run:** it stops at its time (1 to 72 hours), when the Delivery Trip is cancelled, and once every drop is delivered. **Stop Link** on the Bridge Dispatch Run ends it at once (a lost phone); **New Link** replaces it.
- **Only its own drops:** a drop is read and marked only when it is on both this run and its Delivery Trip. A delivered drop keeps only the customer's name: no address, phone or money.
- **Wrong delivery codes:** five per drop, then only a new link from the shop opens it again (with four digits, five tries guess right 1 time in 2,000). Codes are compared in constant time and never sent to the page.
- **Cash:** never more than the order has left to pay, never above the daily limit, which must be set before Riders Collect Cash can be ticked; only a draft Payment Entry. It is typed in figures with a point (1250.50); a comma is refused with a message, because 12,50 can be read in two ways.
- **The link stays out of other sites:** the page asks browsers to send no referrer, is not cached and is not indexed.

## Handing in a rider's cash (`cash.py`)

While Riders Collect Cash is ticked, with the **Account Riders Hand Cash In To** chosen (such as the till's cash): once a person has checked and submitted the run's Payment Entries, **Cash Handed In** on the Bridge Dispatch Run makes one **draft** Journal Entry for their total, from the Account for Riders' Cash to that account, for accounts staff to count against the notes in hand and submit. A run is handed in once; Payment Entries still in draft are named and stop it. Accounts Users, Accounts Managers and System Managers.

## Sending by courier (`board.send_by_courier`)

The settings name the **Couriers**, one per line (Yango first, Bolt backup, Uber; Frank, 5 Dec 2026), and where they **pick up from** (an address of the Company That Delivers). On the board, tick orders, choose a courier, **Send by Courier**: one **draft** ERPNext Shipment per order, with the courier's name, the pickup address, the customer and their address, what is in it, and one parcel of the Delivery Note's weight when it has one. A person books the courier in its own app, types the tracking number and link, adds the parcel when there was no weight, and submits it. The order then leaves the board. Submitting it tells a Medusa store it shipped, and a WooCommerce shop's Delivery Engine its tracking and dispatched, when their connections ask. An order already on a Shipment gets that Shipment back.

## Not yet

Booking a courier through its own API (needs each courier's business account and key); a menu entry (the menu is being reworked by the page work of 23 to 25 Dec).
