# Packing and delivering customer orders (`dispatch/`)

CETECH-ERPNext ADR-0013 (24 Dec 2026). Everything is off until a System Manager ticks it on **Bridge Dispatch Settings** (`/app/bridge-dispatch-settings`). Not part of the launch: before the version after 0.37 a rider could not write down any cash, because ERPNext refuses a Payment Entry to somebody without a login.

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
| Packed Orders From | Orders packed before this day are not on the board; filled with the day the board is ticked | set up |
| Riders Collect Cash, Most Cash One Rider May Hold | The rider page asks for cash; a draft Payment Entry per drop; refused above the limit | **Frank** |
| Account for Riders' Cash | Such as Cash held by riders - CB (`erpnext/companies/fulfilment_setup.py`) | set up |

Whether VAT is charged on the delivery fee is the accountant's question and is not touched here.

## The plan of an order (`router.py`)

For each line: **shelf** when the shelf holds enough after other orders' reservations (lines of one Item share it); **supply per order** when the Item's Owning business has "Supplies the shop per online order" ticked (`supply_orders.py`); **ship direct** when the line is ticked Supplier Delivers to Customer; else **a person decides**. Only a comment: nothing is reserved, moved, ordered or priced, and it never stops a submit.

## From the shelf to the customer's hands

One way, the same words on every page (rewritten on 27 Dec 2026, after it was walked on the screens for the first time). The board and a run are pages of **Orders and Shops** (`store-home/runs`, `store-home/run/<Delivery Trip>`); the old address `/app/dispatch-board` leads there. An order's own page and the line over its Delivery Note lead to them with the order ticked already.

| Who | Does | What is kept |
|---|---|---|
| Stock staff, on the Dispatch Board | Tick the orders that go together, choose who takes them, **Make the run of …** | A **draft** Delivery Trip, one stop for each Delivery Note, and its Bridge Dispatch Run |
| Stock staff, on the run | Compare parcels and addresses, **The rider leaves now** | The Delivery Trip is submitted, and only now the rider's link exists |
| Stock staff | **Send it by WhatsApp**, or **Copy the link**. It is shown once; **Make a new link** stops the one before | A hash of the link |
| The rider, on their phone | At each door **The customer has it**, or **I could not deliver it** with why | Visited on the stop (ERPNext's own), or the day and the reason on the run |
| Stock staff, when the rider rings instead | **Say how it went** at that order | The same, and who wrote it down |
| Accounts, on their first page | **Count the cash**: type what was counted | The rider's draft Payment Entries submitted and one Journal Entry, where the amounts agree |

- **The board** lists the submitted Delivery Notes of the Company That Delivers from the day the board was switched on (**Packed Orders From**, filled with that day), the ones that came back first. Not on it: goods on an open run or with a courier, delivered, sent back, or collected by the customer. **The customer has it already** takes an order off that went another way, and **Put it back** undoes it on the same day.
- **A parcel whose order the shop cancelled or refunded in full** is not on the board while the order waits for a person: no run and no courier is offered it, and making a Shipment for it is refused (`board.orders_of`, `stays`). The storekeeper finds it under **Parcels that stay here** on Orders and Shops. It is back on the board once somebody says that the customer gets the goods all the same. One that a run or a Shipment holds already stays there, and the order's page says who has it.
- **What is left to pay** (`money.py`): nothing for an order that its shop says is paid, whatever accounts have booked so far. Otherwise what the order comes to, less every payment written down for it or its invoice, drafts too. It is read again at the door, so a customer who paid meanwhile is not asked twice.
- **An order without an address** can not go: ERPNext takes no stop without one and lets nobody write one on a submitted Delivery Note. The customer's own address is used once there is one; the board opens the customer.
- **An address that changed at the shop** while the parcel waits or a rider has it stands on the board, the run and the rider's page after the next reading (`address_changes.py`). The rider's page says "New address: the customer changed it.", and the run asks stock staff to ring the rider: nothing rings them by itself.
- **A parcel for somebody else** names that person beside the address, on the board, the run and the rider's page. The name comes from the shop's order.
- **It could not be delivered:** the Delivery Note is taken off the trip the way ERPNext does it for a removed stop, so it waits on the board again, with why, and can go on another run or with a courier. The stop stays on the old trip, not visited. Until 27 Dec 2026 such an order could go out again in no way at all.
- **Not this run after all** takes a run back while nothing is written down on it: a draft is discarded, a submitted trip cancelled.
- **A courier** is offered to whoever may make a Shipment, which in ERPNext is a Stock Manager.

Stock Users, Stock Managers and System Managers use the board. Nothing here gives a right: trips are submitted and cancelled as the person who presses. The one exception is the draft Payment Entry of cash at a door (`rider._as_the_system`): the rider has no login and stock staff may not read accounts, so it is written as ERPNext writes the payment a payment service tells it about. It stays a draft until accounts have counted.

## The rider page (`/rider?run=<link>`, `rider.py`)

No login: the link is the key. It works only while the board is on, until the link's time, and only once the rider has left. The rider sees each door's customer, address, order number, phone (tap to call) and what is left to pay, with one dark button: the next door's. **The customer has it** asks for the delivery code when the settings say so, and for the cash when riders collect it: an empty box is refused, 0 is an answer, and less than the order asks is asked about once. After the last door the page says only which parcels go back to the shop and how much cash is handed in. Visited also tells a Medusa store the order arrived when its connection asks (`medusa/shipping_news.py`). Reading is limited to 60 calls a minute and writing to 30.

## Safety of the rider page

Reviewed 24 Dec 2026, because the page has no login and shows customers' details and cash.

- **Cannot be guessed:** the link is 32 random bytes (`secrets.token_urlsafe`); only its SHA-256 is kept; every wrong or old link gets the same answer; calls are limited per address.
- **Ends with the run:** it stops at its time (1 to 72 hours), when the Delivery Trip is cancelled, and it shows no customer any more once every drop is delivered or given up, only the names of the parcels to take back. **Stop the link** on the run ends it at once (a lost phone); **Make a new link** replaces it.
- **Only its own drops:** a drop is read and marked only when it is on both this run and its Delivery Trip. A drop that is over keeps only the customer's name: no address, phone or money.
- **Wrong delivery codes:** five per drop, then only a new link from the shop opens it again (with four digits, five tries guess right 1 time in 2,000). Codes are compared in constant time and never sent to the page.
- **Cash:** never more than the order has left to pay, never above the most a rider may hold, which must be set before Riders Collect Cash can be ticked; only a draft Payment Entry. It is typed in figures with a point (1250.50); a comma is refused with a message, because 12,50 can be read in two ways.
- **The link stays out of other sites:** the page asks browsers to send no referrer, is not cached and is not indexed.

## Handing in a rider's cash (`cash.py`)

While Riders Collect Cash is ticked, with the **Account Riders Hand Cash In To** chosen (such as the till's cash). Accounts Users, Accounts Managers and System Managers have **Riders' cash to count** on their first page, one row for each run. **Count the cash** asks for the amount in hand:

- It is what the rider wrote down: that press submits the run's draft Payment Entries and one Journal Entry from the Account for Riders' Cash to the other account, all with that person's own rights.
- It is not: nothing is booked, and the box names each order with its amount and its draft Payment Entry, to be corrected with the rider. Then count again.

A rider may hand in more than once on a run. **Most Cash One Rider May Hold** counts what a rider holds now: cash that was counted makes room again. (Until 27 Dec 2026 it was a limit for a day that handing in did not free, and a run of ten orders asked for eleven documents by hand.)

## Sending by courier (`board.send_by_courier`)

The settings name the **Couriers**, one per line (Yango first, Bolt backup, Uber; Frank, 5 Dec 2026), and where they **pick up from** (an address of the Company That Delivers). On the board, tick orders, choose a courier, **Make its Shipment for …**: one **draft** ERPNext Shipment per order, with the courier's name, the pickup address, the customer and their address, what is in it, who hands it over and whom the courier phones. A window asks what a parcel weighs and how many there are, filled in as far as ERPNext knows the weight of the goods, because ERPNext submits no Shipment without it. A person books the courier in its own app, types the tracking number and link, and presses **Say it is with the courier**. The order then leaves the board. Submitting it tells a Medusa store it shipped, and a WooCommerce shop's Delivery Engine its tracking and dispatched, when their connections ask. An order already on a Shipment gets that Shipment back.

## Not yet

Booking a courier through its own API (needs each courier's business account and key). Telling the customer that the rider is on the way: whether, and in whose words, is the owner's to say.
