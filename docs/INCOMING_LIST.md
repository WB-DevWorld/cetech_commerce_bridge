# The incoming list

Every message from a store goes onto one list first, and stays there until it has been dealt with. A message is news from a store: an order was placed, a payment came in, a product changed at the store. This is the other half of the engine the send list began (`docs/SEND_LIST.md`), and what orders, payments, customers and deliveries will stand on.

**What comes in today** (WooCommerce since 0.14.1, Medusa since 0.15.1; corrected here on 31 December 2026, when this page still said that nothing did): signed messages about **orders**, and nothing else.

- A *receiver* checks that a message really came from the store. There is one for a WooCommerce shop and one for a Medusa store ([MEDUSA_WEBHOOKS.md](MEDUSA_WEBHOOKS.md)).
- A *handler* acts on one kind of message. Those for orders keep the order exactly as reading the shop does.

Nothing comes in until a person types the shop's signing secret on its Store Connection. Without a receiver for a store the door turns every request away and keeps nothing of it. Without a handler, a message on the list waits and says so. `tests/test_bridge_app.py` names every receiver and handler, so none appears before the owner says so. A shop that sends no messages is read on a timer, as before.

## What it promises

| Promise | How |
| --- | --- |
| A message is not lost | It is a saved record (`Bridge Incoming Message`) before anything acts on it |
| A repeat is dropped | The same store's message number twice is one line; Times Received counts the repeats. Without a number, the same content about the same thing is one line |
| A message is not acted on twice by two workers | A worker takes a message in one statement and saves that before it acts, as on the send list |
| Messages about one thing are dealt with in order | A later message about the same order waits until the earlier one is finished. "Earlier" goes by the store's clock when both messages say when they happened |
| All or nothing | The handler's work and the message's new status are saved together. A failure, a refusal or a stop part way keeps nothing of the handler's work |
| A failure is tried again, not for ever | 1, 5, 15, 60, then 240 minutes; after five failed attempts it stops for a person |
| Every attempt leaves a record | One `Bridge Handling Attempt` for each, never deleted; only a customer's name, email and phone are taken out of its text when the customer asks |
| No key or password is kept | Any field in a message shaped like one (`password`, `consumer_secret` and the rest of the PIM's list) is kept as "(not kept)" |
| The door trusts nothing | Unknown store, switched-off store, no receiver, or a message that fails the receiver's check: 401 and nothing kept. At most 300 requests a minute from one address |

## The stages of a message

| Status | Meaning | What a PIM Manager can do |
| --- | --- | --- |
| Received | Kept, not dealt with yet. Held Because says why, when something holds it | Set aside |
| Being Handled | Being dealt with at this moment | Nothing; load the page again |
| Handled | Done. What Was Done says how | Nothing |
| Will Retry | The last attempt failed and nothing of it was kept; the next is after the time shown | Try again now, Set aside |
| Needs Attention | It failed as often as allowed, or cannot be acted on as it is | Try again now, Set aside |
| Set Aside | A PIM Manager decided to leave it alone; the Note says why | Nothing |

What can hold a received message: **Nothing Handles This Kind Yet** (no handler for its kind), **Store Switched Off** (Enabled unticked on the store's External Instance or its External System), **An Earlier Message Is Not Finished**.

## Who sees it

As with the send list: PIM Manager and System Manager may read it and use the buttons; nobody may create, change or delete a line by hand. Messages can carry customers' names and addresses, so Editors, Reviewers and Viewers do not see the list.

On the overview: Messages Needing Attention, and Messages Waiting (Received or Will Retry). In the menu: Receiving (Incoming Messages, Handling Attempts).

## For whoever builds on it

Code: `cetech_commerce_bridge/receiving/`.

Put a fetched message on the list:

```python
from cetech_commerce_bridge.receiving.inbox import record_message

record_message(
	external_instance="staging_shop",  # the PIM External Instance
	topic="order.created",             # the kind of message: dotted, lower-case
	event_id="8812",                   # the store's own number for it, when it has one
	business_key="order:1042",         # the one thing it is about; messages about it go in order
	occurred_on="2026-11-18 10:04:00", # when the store says it happened
	payload={...},                     # as the store gave it
)
```

A handler, registered in `hooks.py` under `commerce_bridge_handlers` by kind of message, takes the message as a dict and returns a `HandleResult` (`receiving/handlers.py` says when to answer Handled, Failed or Refused).

A receiver, registered under `commerce_bridge_receivers` by the System Code of the store's External System, checks the store's signature and returns `Arrival` records (`receiving/receivers.py`). The door's address is:

    POST /api/method/cetech_commerce_bridge.receiving.door.receive?store=<External Instance>

The store is taken from the address, never from the message: Frappe hands a method the JSON body in place of the address's own values, so the door reads the address itself.

It gives the same answer, 401, for every message it refuses, whatever the reason; the text names what to check: the store in the address, that the store is switched on, and the secret. A message larger than 1 MB is answered 413, by its stated length where it states one.

The round (`receiving/worker.py`, `process_due`) runs from the scheduler every minute, on its own, and goes on until every message that is due was looked at, for at most two minutes. The messages about one thing stay in order. Frappe does not start a round while the last one is running. ("Every minute" holds where the site's common config has `scheduler_tick_interval` set to 60. Frappe looks for due jobs every 240 seconds unless told otherwise, and a round then starts every four minutes: measured on staging on 26 Dec 2026, three changes each waited over three minutes. `check_send_list.py` in CETECH-ERPNext prints the value.)

## Not built yet

- Fetching messages from a store on a timer.

Nothing clears a message by a clock (Frank, 5 Dec 2026). A customer's details in it are erased when the customer asks, by a System Manager (`docs/PERSONAL_DATA.md`).

## Signed webhooks from a WooCommerce store (0.14.1)

The API rules of 14 December 2026: REST between systems, events as **signed webhooks**, and a "changed since" read for anything missed (Bring in orders and the hourly reading stay as that read).

- **Receiver** (`woocommerce/receiver.py`): WooCommerce signs each webhook's body with the webhook's secret (`X-WC-Webhook-Signature`, HMAC-SHA256 in base64). The receiver checks it against **Secret of the Store's Webhooks** on the store's connection (a Password field, typed by a System Manager). No secret typed, or a signature that does not match: 401, nothing kept. WooCommerce's unsigned test call when a webhook is saved is answered 200 whatever store it names, and nothing is kept: it does not show that the address or the secret is right.
- **Only orders**: `order.created`, `order.updated`, `order.restored` are kept; any other kind is answered and not kept. A deleted order is left to the next reading. What Bring in orders never keeps (the customer's IP address and browser, payment links, links) is not kept from a message either.
- **Repeats**: one message per version of an order (its number, when it was last changed, its status), so a webhook sent twice is kept once.
- **Handler** (`woocommerce/order_messages.py`): keeps the order with `orders.keep_order`, under the same rules: nothing without a day in Only Orders Placed From, nothing placed before it. With Read Orders Every Hour ticked, an order placed since the tick becomes a draft Sales Order at once; otherwise it waits for a person, as before. A message and a reading of the same order make one Store Order and one Sales Order.
- **Turning it on** is Frank's: at the shop (WooCommerce, Settings, Advanced, Webhooks), a webhook for each of Order created, Order updated and Order restored, with the **Delivery URL** shown on the store's connection and a secret; the same secret typed on the connection. Before that, a row for the connection in CETECH-ERPNext `docs/CONNECTIONS.md` (AGENTS.md rule 3). Until then nothing changes: every message is turned away.
