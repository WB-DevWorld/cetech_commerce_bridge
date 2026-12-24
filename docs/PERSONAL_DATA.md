# Customers' details in the store app

## What the store app keeps

- **Store Orders** (`Bridge Store Order`): for each order read from a store, the customer's name, email and phone, the note the customer wrote at checkout, and the store's whole record of the order, which holds names, addresses, emails and phones as well. When a draft Sales Order is made, the customer, a Contact and the addresses also go into ERPNext, and the customer's note goes on the Sales Order as a comment; those are ERPNext's own records.
- From 28 Nov 2026, when Keep the Delivery Engine's Details is ticked: the town and region the CETECH Delivery Engine priced the delivery for (Delivery Area). The recipient's name, phone and street the plugin keeps on each line stay only in the store's record.
- **Store Customers** (`Bridge Store Customer`): which ERPNext Customer each store customer number belongs to (`docs/ORDERS.md`).
- **Incoming Messages** (`Bridge Incoming Message`): the content of each message from a store, which can hold the same kind of details.

Left out from the start: the customer's IP address and browser, the payment page address, and any field shaped like a key or password.

Not read: a store's orders placed before the day in the connection's Only Orders Placed From, at any reading, also when the store changes them later; and no order at all while that day is not chosen (`docs/ORDERS.md`, part 1).

## Staff

With AccessLobby sign-in (`docs/SIGN_IN.md`), the store app keeps for each connected member of staff AccessLobby's number for them, and a list of their sessions that is cleared after 30 days. No customer's details are in either, so the rule below does not concern them.

## Nothing is cleared by a clock

Frank, 5 Dec 2026 (answer 35): customers' details are never cleared after a number of days. They are erased only when a customer asks, or when CETECH chooses to, by a person pressing a button for one customer or for a chosen list, in every system that holds them. That button is not built yet.

So the store app keeps what it reads until then. Up to 0.13.3 a Store Connection had a box **Clear Customers' Details After (Days)**, 0 (never) on every site, and a daily job that cleared old orders and messages once a number was set. Both are taken out, so that no one can switch clearing by days on. A number a site may still hold in that box's column is no longer read: nothing is cleared, and nothing is deleted by the change itself. Frappe keeps the columns of removed boxes in the database; `bench trim-tables` would remove them, and is not needed.

The store app never changes or removes an ERPNext Customer, Contact, Address or Sales Order, nor the comment with the customer's note on a Sales Order.

## Erasing on request (planned)

The plan is in `Claude outputs/commerce_bridge_plan_2026-12-03/08_FRANK_ANSWERS_5_DEC_PLAN.md`, section 4: one erasure request in ERPNext, which finds every record holding the person in every connected system (the store app, ERPNext, the CRM, Chatwoot, each shop, the Delivery Engine) and erases them when a person presses it. What tax law makes CETECH keep for 6 years (Revenue Administration Act 2016, s.27) is kept locked until then. Where it lives and how it is built are Frank's to decide.

## For whoever builds on it

The clearing by days was `cetech_commerce_bridge/keeping.py` with `tests/test_keeping.py`, removed after 0.13.3; the history keeps them, should the erasure on request reuse a part. `tests/test_no_clearing_by_days.py` holds that nothing clears by days.
