# The send list

Every change meant for a store goes onto one list first, and stays there until the store has confirmed it. This is the part of the store app that everything that sends will stand on: products, pictures, stock, prices, messages about an order.

From 0.6.0 there is a sender for WooCommerce stores, and **Send to the store** on a product's store plan puts the product on the list (`docs/SENDING_PRODUCTS.md`). Nothing goes until the store is Live and its connection allows sending; until then a change waits and says why.

## What it promises

| Promise | How |
| --- | --- |
| A change is not lost | It is a saved record (`Bridge Outgoing Change`) before anything is tried |
| The same change is not listed twice | Asking twice for the same content, for the same thing at the same store, gives the same record back (the Repeat Guard) |
| A change is not sent twice by two workers | A worker takes a change in one statement and saves that before sending. Tried with six workers at once |
| What matters most goes first | At one store: taking a product off sale, then sold-out figures, then other stock figures, then everything else in the order it was listed (box Turn, under Technical). The rest is never reordered: a product and a price can carry the same fact |
| A figure that keeps changing does not lose its place | A newer stock figure, or a stop, takes over the place in line of the waiting one it replaces |
| One store does not hold up another | The stores take turns of a few seconds in each round. The one that has had the least time comes next, and a store where ten attempts in a row came to nothing is left alone until the next round |
| Changes to one thing arrive in order | A later change to the same thing waits until the earlier one has finished |
| Old news never overwrites new | A newer change takes the place of older ones that have not gone out. An older one that turns up late is marked Replaced and never goes |
| A failure is tried again, not for ever | After a failed attempt it waits 1, 5, 15, 60, then 240 minutes. After five failed attempts it stops and needs a person |
| Nothing is sent twice on a guess | When it is not known whether the store received a change, it becomes Not Confirmed and waits for a person to look at the store |
| Every attempt leaves a record | One `Bridge Send Attempt` for each attempt: when, how long, what came of it. Never changed; an old one goes only with its own old record (Old records, below) |
| No key or password is kept | A change that carries a credential is refused. An error text that looks like one is not stored |
| The store's record is changed, not made twice | The sender is told the store's reference the PIM already holds for the record. When the store confirms a change and names its reference, that reference is kept in the PIM |
| A reference is never written over | When the store's answer does not agree with what the PIM holds, both are left as they are and the change asks for a person |

## The stages of a change

| Status | Meaning | What a PIM Manager can do |
| --- | --- | --- |
| Waiting | Not sent yet. Held Because says why, when something holds it | Cancel this change |
| Sending | On its way at this moment | Nothing; load the page again |
| Sent | It reached the store: the store confirmed it, or a PIM Manager looked and said so | Nothing, unless it shows a reference problem: then Reference checked |
| Will Retry | The last attempt failed; the next is made after the time shown | Try again now, Cancel this change |
| Needs Attention | It failed as often as allowed, or the store refused it | Try again now, Cancel this change |
| Not Confirmed | Sent, but the store's answer did not come back | Look at the store, then It arrived or It did not arrive |
| Replaced | A newer change to the same thing took its place. Not sent | Nothing |
| Cancelled | Stopped before it was sent: by a PIM Manager or a System Manager (Decided By names them), or taken back by the store app itself, for example when the price it carried is gone or a Delivery Note was cancelled (Decided By is empty; the Note starts "Taken back") | Nothing |

The page shows Kind of Change in words (Product, Choice of a product, Category, New category, Stock figure, Price, Sale price, Group price, Order status); the list keeps the sending code (`order.status.save`) for filtering. The key that keeps changes to one thing in order (`order-status:8107`) is under Technical, as Key of What It Changes.

What can hold a waiting change:

| Held Because | What ends it |
| --- | --- |
| No Sender Installed | A later version of this app that can talk to that kind of store |
| Store Switched Off | Enabled ticked on the store's External Instance and on its External System |
| Store Not Live | Outbound Mode set to Live on the store's External Instance. Disabled and Dry Run both hold |
| An Earlier Change Is Not Finished | The earlier change to the same thing is sent, cancelled or settled |
| Its Main Record Is Not at the Store Yet | The record it belongs to, such as the main product of a choice, is at the store and the PIM holds its number |
| No Connection to This Store | A System Manager adds the store's Store Connection |
| Sending Not Allowed for This Store | A System Manager enters a key made for Read and Write and ticks Sending to This Store Is Allowed |
| No Delivery Set-up for This Shop Yet | A PIM Manager checks a delivery set-up for the country the shop sells in. Only a product the shop does not have yet, and only where Hold New Products Until Delivery Is Set Up is ticked on the Store Connection (`docs/DELIVERY_SETUP.md`) |
| No Pick-up Choice at This Shop Yet | The product's delivery wish says customers collect it: a checked set-up of the shop gets a pick-up choice, or the wish is changed |

A held change comes after the changes that can go, so thousands of them do not use up a round. Each is still looked at in every round that gets through the others, and one page of held stops and stock figures comes before the rest.

The two reasons about delivery are about one change, like an earlier change that is not finished: they are looked at last, after the store's own reasons, and only for a product's own change (`catalogue.product.save`). A stock figure, a price or a stop is never held for them, and neither is a product the shop has. When a set-up is checked, a wish changes or the box is unticked, the changes that waited get their place in line back and go at the next round.

A change held for a store that is not live is not thrown away. It goes out when the store is set to Live, stops and stock figures first. A PIM Manager who does not want that cancels it first.

## The store's reference

A store gives each record it holds a reference of its own, such as a product number. The PIM keeps these in one table for all stores, `PIM External Entity Mapping`: one line for one PIM record, at one store, as one kind of thing (product, variation, category, media), in one language or none. The WooCommerce plan already reads that table. This app keeps no second table. It writes to the PIM's one only through the PIM's own function, which refuses a second reference for the same record and the same reference for a second record.

| When | What happens |
| --- | --- |
| A change is about to go | The sender is handed the reference the PIM holds for that record at that store, in the change's language first, then one kept without a language. None means the store does not have the record yet |
| The store confirms and names its reference | It is kept in the PIM. The change shows Reference Kept in the PIM. The PIM's Sync Log gets its usual "Identity Recorded" line and, for a product or a choice, a "Sent to Store" line (`docs/SENDING_PRODUCTS.md`, The PIM's Sync Log) |
| The store names the reference the PIM already holds | Nothing changes |
| The store names a different reference, or one another record has | Nothing is overwritten. The change stays Sent, shows Sent, Reference Problem in the list, and says in Reference Problem which two do not agree |
| A PIM Manager settles with It arrived and types the store's reference | The same as when the store names it |

A reference problem is for a PIM Manager: find out which reference is right, correct the External Entity Mapping in the PIM if that is the wrong one, then press **Reference checked** on the change and leave a note. The button does not change the PIM's line; it records that a person looked.

Not kept here yet: the store's references for orders, customers, payments and deliveries. Those are not PIM records and get record types of their own in this app, with the steps that bring them in.

## Who sees it

PIM Manager and System Manager may read the list and the attempts, and use the buttons. Nobody may create, change or delete a line by hand. PIM Editor, Reviewer and Viewer do not see the list.

## How long it takes

A round starts every minute and goes on until nothing is due, for at most about 50 seconds; then the next one starts from the top. So a stock figure or a stop usually goes within a minute of being listed, also while thousands of other changes wait. On a test bench with 6,500 products waiting and a stand-in shop that answered in 0.05 seconds, 100 stock figures went within 14 seconds each, and about 600 changes went in a round (25 Dec 2026). A real shop answers more slowly: at half a second for each change it is fewer than 100 a round, so 6,500 products take more than an hour, with the stock going in between. These are bench figures, not a promise: the report below gives the real ones. ("Every minute" holds where the site's common config has `scheduler_tick_interval` set to 60. Frappe looks for due jobs every 240 seconds unless told otherwise, and a round then starts every four minutes: measured on staging on 26 Dec 2026, three changes each waited over three minutes. `check_send_list.py` in CETECH-ERPNext prints the value.)

**How Fast Changes Reach the Shops** (menu, Sending) gives, for each shop and kind of change, the usual time from the send list to the shop's yes, the time 9 of 10 went within, the longest, and what still waits. Products and prices are looked at once an hour before they reach the list, so add up to an hour from the approval. What the shop itself takes to show a change, such as a page cache, is not in it.

## The overview

The store app's tile opens the overview (`Store App Overview`, from 0.3.0). It counts what needs a person; clicking a number opens exactly those changes.

| Count | What it counts |
| --- | --- |
| Changes Needing Attention | Changes that stopped: refused by the store, or failed as often as allowed |
| Changes Not Confirmed | Changes sent whose answer did not come back; someone has to look at the store |
| Store Reference Problems | Changes that reached the store but whose reference there does not agree with the PIM's |
| Changes Waiting to Go | Changes Waiting or Will Retry |
| Changes Sent Today | Changes that reached the store today |
| Store Profiles | Store plan profiles; the one count every catalogue role sees |

A count is shown only to someone who may read what it counts, so an Editor sees Store Profiles alone. The menu names things in words: Store App (Overview); Sending (Outgoing Changes, Send Attempts, How Fast Changes Reach the Shops); Store plans (Store Profiles, Captured Plans).

## For whoever builds on it

Code: `cetech_commerce_bridge/sending/`.

Put a change on the list:

```python
from cetech_commerce_bridge.sending.outbox import enqueue_change

enqueue_change(
	external_instance="example_store",       # the PIM External Instance
	operation="catalogue.product.save",      # the kind of change: dotted, lower-case
	business_key="product:PIM-PM-00012",     # the one thing at the store it is about
	payload={...},                           # what to send; never a key or password
	title="Azar Vinyl Matt Emulsion Paint",  # what a person reads in the list
	revision=7,                              # higher is newer; leave out if there is none
	subject_doctype="PIM Product Model",     # with the next two: keep the store's reference
	subject_name="PIM-PM-00012",             # for this PIM record when the change arrives
	store_entity_type="product",             # the kind of record as the store has it
	takes_off_sale=False,                    # true when it takes a product off sale: it goes first
)
```

Use `replaces_older=False` for changes that must each arrive, such as a message about an order. They are sent one after another and none is replaced.

Write a sender, in the folder of its kind of store:

```python
from cetech_commerce_bridge.sending.senders import SendResult

class Sender:
	def send(self, change: dict) -> SendResult:
		...
```

and register it in `hooks.py` under `commerce_bridge_senders`, keyed by the System Code of the store's PIM External System. `sending/senders.py` says when to answer Sent, Failed, Refused or Not Confirmed. A sender writes nothing to the database; the worker records the result. Registering the first sender is the step that needs the owner's word and a named staging store, and the guard in `tests/test_bridge_app.py` has to be changed with it, on purpose.

The worker (`sending/worker.py`, `process_due`) runs from the scheduler every minute (`TIME_BUDGET_SECONDS`, `STORE_TURN_SECONDS`, `MOST_WITHOUT_LUCK`). Frappe does not start a round while the last one is running, and the claim on each change keeps two rounds apart anyway. While the list is long one background worker is busy most of the time. A site without a running scheduler works the list only when `process_due` is called.

## Not built yet

- A sender for any kind of store other than WooCommerce. WooCommerce's sender takes products, choices, categories, stock and prices, and from 28 Nov 2026 (not released) one thing about an order: its status becomes completed once ERPNext has delivered it (`order.status.save`, `docs/ORDERS.md` part 5). Nothing else about an order.
- Telling the PIM what became of a product's change (its Sync Log).

Built since this list was first written: the incoming list (`docs/INCOMING_LIST.md`), the regular comparison and the alerts (`docs/WATCHING.md`), the WooCommerce sender (`docs/SENDING_PRODUCTS.md`).
- Sending a change at once when it is listed; today it waits for the next round, a minute at most.

## Old records

Every stock figure and price sent leaves a record. On a Store Connection, under Messages, **Remove Old Stock and Price Records** (off to start with) has the store app remove the old ones every day (`old_send_records.py`). **Keep Records for This Many Days** is 180 unless another number is typed, and never fewer than 90.

A record goes only when a newer one about the same product at the same store was sent after it. So the last figure and price each product was sent, and the next change's number, are read as before (`tests/test_old_send_records.py` compares every reader before and after). What is not finished, has a reference problem or was decided by a person stays. Product changes stay, because the picture store's clean-up reads all of them; so do orders and incoming messages, which can hold customers' details (`docs/PERSONAL_DATA.md`).
