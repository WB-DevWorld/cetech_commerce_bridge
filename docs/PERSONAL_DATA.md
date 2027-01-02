# Customers' details in the store app

## What the store app keeps

- **Store Orders** (`Bridge Store Order`): for each order read from a store, the customer's name, email and phone, the note the customer wrote at checkout, and the store's whole record of the order, which holds names, addresses, emails and phones as well. When a draft Sales Order is made, the customer, a Contact and the addresses also go into ERPNext, and the customer's note goes on the Sales Order as a comment; those are ERPNext's own records. From 28 Dec 2026 the line over an order's Sales Order, Delivery Note and Shipment shows its phone number, place and note to whoever may open that ERPNext document; nothing is kept a second time for it.
- From 28 Nov 2026, when Keep the Delivery Engine's Details is ticked: the area, town and region the CETECH Delivery Engine priced the delivery for (Delivery Area). The recipient's name, phone and street the plugin keeps on each line stay only in the store's record.
- **Store Customers** (`Bridge Store Customer`): which ERPNext Customer each store customer number belongs to (`docs/ORDERS.md`).
- **Customer Requests** (`Bridge Customer Request`, from 26 Dec 2026): the name, phone, email and town of a customer who asked for goods we did not have, written down by staff or sent by a shop whose connection has Receive Customer Requests from This Store ticked (`docs/CUSTOMER_REQUESTS.md`). The note under the bell to whoever wrote it down names the customer. A line a shop added up for several of its customers holds how many they are, and no name, phone or email: the shop keeps those and tells its customers itself.
- **Incoming Messages** (`Bridge Incoming Message`): the content of each message from a store, which can hold the same kind of details. Of a message about an order that is not kept (a till sale, an order placed before the chosen day, or while no day is chosen) only the order's number, state and day stay. A Medusa store's message holds the order's number only.

Left out from the start: the customer's IP address and browser, the payment page address, and any field shaped like a key or password.

Not read: a store's orders placed before the day in the connection's Only Orders Placed From, at any reading, also when the store changes them later; and no order at all while that day is not chosen (`docs/ORDERS.md`, part 1).

## Staff

With AccessLobby sign-in (`docs/SIGN_IN.md`), the store app keeps for each connected member of staff AccessLobby's number for them, and a list of their sessions that is cleared after 30 days. No customer's details are in either, so the rule below does not concern them.

## Nothing is cleared by a clock

Frank, 5 Dec 2026 (answer 35): customers' details are never cleared after a number of days. They are erased only when a customer asks, or when CETECH chooses to, by a person pressing a button for one customer or for a chosen list, in every system that holds them. For the store app's own records and one customer that button is built (below).

So the store app keeps what it reads until somebody presses it. Up to 0.13.3 a Store Connection had a box **Clear Customers' Details After (Days)**, 0 (never) on every site, and a daily job that cleared old orders and messages once a number was set. Both are taken out, so that no one can switch clearing by days on. A number a site may still hold in that box's column is no longer read: nothing is cleared, and nothing is deleted by the change itself. Frappe keeps the columns of removed boxes in the database; `bench trim-tables` would remove them, and is not needed.

The daily removal of old stock and price records (`docs/SEND_LIST.md`, off to start with) touches no order, message or customer.

The store app never changes or removes an ERPNext Customer, Contact, Address or Sales Order, nor the comment with the customer's note on a Sales Order.

## Erasing on request

`cetech_commerce_bridge/erasing.py`. Nothing calls it but a person.

A **System Manager** opens one of the customer's Store Orders, their Store Customer, their Trade Account Request or one of their Customer Requests, and chooses **Erase this customer's details** in the page's menu (the three dots). The page shows what the store app holds, what is erased, what stays and what is left to do by hand. Nothing changes until the word ERASE is typed and **Erase the details** is pressed. It cannot be undone.

**Whose records.** Every record with the same customer number at the same store, and every record with one of that customer's email addresses at any store. Orders that share only a phone number or an ERPNext Customer may be somebody else's (a household, a business): they are named, and not erased with the rest. When the orders found carry different names, the page says so. Customer Requests are found the same way: those with one of the customer's emails are theirs, and those that share only a phone number or an ERPNext Customer are named and not erased with the rest.

A customer's number stays on their orders here after the shop has deleted their account, so they are still found (from 2 Jan 2027; before that, WooCommerce emptied the number and the next reading took it away here too).

**What is erased**
- Store Orders: name, email, phone, note, delivery area, and in the store's own record of the order everything but the numbers, dates, amounts, goods and payment. An email address that was mistyped, and each of two phone numbers in one box, are taken out of the notes and comments like the others.
- Incoming Messages about those orders, or with that email or customer number in them: the same.
- Trade Account Requests: everything the business wrote about itself.
- Customer Requests: name, phone, email and town, and the note under the bell that named the customer. The request says when its details were erased.
- Notes, problems, comments and kept versions of these records, and answers of the store on the send list: the customer's name, email and phone are taken out. A person reads the notes for anything else.

**What stays:** the order's number, dates, amounts, goods, payment method and reference, its links to ERPNext, and the customer's number at the store, by which the store app knows not to make a second Customer. On a customer request: what was asked for, how many, at which shop or store, and where it stands, with its Material Request.

**What it waits for.** An order that waits for its Sales Order or for a person, and a message that is not finished, are dealt with first; the page names them. An order that is not paid yet does not hold it up: if it is paid later, no Sales Order is made by itself, and it waits for a person. A customer request that is still open is finished first too: somebody tells the customer and presses Customer Told, or presses Close Without Goods. After the erasure nobody could be told.

**Afterwards.** Reading the order again, or a new message about it, does not bring the details back. **Erased Customers' Details** (`Bridge Erasure`) keeps who did it, when and how many records, and never whose.

**By hand.** The page lists the ERPNext records with this customer: Customer, Contacts, Addresses, Leads, Sales Orders, Delivery Notes, Sales Invoices, Payment Entries, attached files and emails. The store app never changes them. What tax law makes CETECH keep for 6 years (Revenue Administration Act 2016, s.27) stays until then. The shops, the CRM, Chatwoot, the Delivery Engine, the site's Error Log (which Frappe empties by itself) and backups are not reached either.

**Nothing to erase:** a line an online shop added up names nobody. It is never found by an erasure, and the menu is not offered on it.

**Still planned:** one request that finds the person in every connected system (`Claude outputs/commerce_bridge_plan_2026-12-03/08_FRANK_ANSWERS_5_DEC_PLAN.md`, section 4), and a chosen list of customers at once. Where it lives and how it is built are Frank's to decide.

## For whoever builds on it

The clearing by days was `cetech_commerce_bridge/keeping.py` with `tests/test_keeping.py`, removed after 0.13.3; the history keeps them. `tests/test_no_clearing_by_days.py` holds that nothing clears by days. `tests/test_erasing.py` holds what an erasure leaves and that no timer runs it; `tests/test_customer_request_lines.py` holds the same for Customer Requests. A new field that holds something about a customer is added to `erasing.PERSONAL` or `erasing.FREE_TEXT`.
