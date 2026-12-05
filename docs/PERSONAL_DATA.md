# Customers' details in the store app

## What the store app keeps

- **Store Orders** (`Bridge Store Order`): for each order read from a store, the customer's name, email and phone, the note the customer wrote at checkout, and the store's whole record of the order, which holds names, addresses, emails and phones as well. When a draft Sales Order is made, the customer, a Contact and the addresses also go into ERPNext, and the customer's note goes on the Sales Order as a comment; those are ERPNext's own records.
- From 28 Nov 2026 (not released), when Keep the Delivery Engine's Details is ticked: the town and region the CETECH Delivery Engine priced the delivery for (Delivery Area). The recipient's name, phone and street the plugin keeps on each line stay only in the store's record.
- **Incoming Messages** (`Bridge Incoming Message`): the content of each message from a store, which can hold the same kind of details.

Left out from the start: the customer's IP address and browser, the payment page address, and any field shaped like a key or password.

Not read: a store's orders placed before the connection's Drafts Only for Orders Placed From day, at any reading, also when the store changes them later; and no order at all while that day is not chosen (`docs/ORDERS.md`, part 1).

## What can be cleared, and when

**Off until someone sets the days.** On a **Store Connection**, under Orders, **Clear Customers' Details After (Days)** is 0, which means never. Set it to a number of days, and once a day the store app clears, for that store:

| What | Which ones | What is cleared | What stays |
| --- | --- | --- | --- |
| Store Orders | A draft Sales Order was made (Made), a person dealt with it by hand, or Not for ERPNext, and not read or changed for that many days | The store's record, the customer's name, email, phone and note, and the Delivery Area (also on the order's title and in its change history) | Order number, state, dates, money, payment method and reference, refunds, the delivery method and the Delivery Engine's other details, the links to the ERPNext Customer, Sales Order and Delivery Note |
| Incoming Messages | Handled or Set Aside, and nothing happened to them for that many days | The content | What it was about, its kind, when, its history, and its fingerprint, so that a repeat is still dropped |

Orders that wait, or wait for a person, and messages that wait or failed, are never cleared: someone still needs them.

A cleared order shows **Details Cleared On**; a cleared message shows **Content Cleared On**. The connection's **What Was Last Cleared** says how many, the last day there were any.

A made order's customer is in ERPNext already. The store app clears its own copy too, so the details live in one place only, ERPNext, where they are kept, corrected or removed under ERPNext's own rules. The store app never changes or removes an ERPNext Customer, Contact, Address or Sales Order, nor the comment with the customer's note on a Sales Order.

If a store changes a cleared order later (it is cancelled, refunded or put back), the next reading brings the store's record and the customer's details in again, and the order goes on as usual.

The counts on the overview and the payment checks do not use what is cleared, so they are the same before and after.

## How many days

The owner decides. Nothing is cleared until someone sets a number.

## For whoever builds on it

`cetech_commerce_bridge/keeping.py` (`clear_due_stores`, daily; `clear_store`). Tests: `tests/test_keeping.py`.
