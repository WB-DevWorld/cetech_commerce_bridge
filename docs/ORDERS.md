# Orders from the store

From 0.8.0, on Frank's choice of 20 November 2026: a store's orders become **draft** Sales Orders, which a person checks and submits. The store's total is kept as the store accepted it.

**Reading a store's real orders brings its customers' names, emails, phones and addresses into ERPNext.** On the staging shop, a copy of the live shop, that waits for Frank's word. The code was built and tested with made-up orders only.

## 1. Bring in orders (read only)

On a **Store Connection**, under Orders, a System Manager or Sales Manager presses **Bring in orders (read only)**. In the background the store app reads every order changed since the last reading (WooCommerce's "changed after", in GMT, with 15 minutes to spare) into **Store Orders** (`Bridge Store Order`). It only reads from the store.

Kept for each order: its number and status at the store, when it was ordered and paid, the customer's name, email and phone, the money as the store accepted it (total, delivery, tax, discounts), how it was paid and the payment reference, and the store's whole record. From 0.11 also the **Delivery Method** the customer chose at checkout (the names of the order's delivery lines at the store, such as Local pickup or Flat rate, joined with commas) and the **Customer's Note**, what the customer wrote at checkout (trimmed, at most 1,000 characters). Left out: the customer's IP address and browser, links, the payment page address, and any field shaped like a key or password.

A Store Order is filled by the store app only: nobody changes or deletes one by hand.

Once an order is settled, its customer's details can be cleared after a number of days set on the connection, off until someone sets it: `docs/PERSONAL_DATA.md`.

## Every hour, when ticked

On Frank's choice of 23 November 2026. Under Orders on the connection, **Read Orders Every Hour** (off until someone ticks it; it needs the Company for Orders and the Warehouse for Order Lines first). Then every hour the store app does what the two buttons do:

1. it reads the store's new and changed orders (step 1 below);
2. it makes draft Sales Orders (step 2 below), **but only of waiting orders placed from the moment the tick was set** (shown as Hourly Drafts for Orders Placed From). Older orders are kept as Store Orders and left to a person, so that a shop's years of old orders never all become drafts at once.

An order that waits for a person is not tried again by the hour: a person settles it. An order the store has not been paid for yet is looked at again each hour, and becomes a draft once it is paid. The connection's note says what the last hour read and made.

Ticking it means reading the store's real orders every hour: for the staging shop, as for the button, that waits for Frank's word.

## 2. Make draft Sales Orders

Under Orders, **Make draft Sales Orders** goes through the store's waiting orders placed on or after **Drafts Only for Orders Placed From**, a day chosen on the connection (from 0.11). Until that day is chosen the button makes no draft and says so, so that a shop's years of old orders never all become drafts at once; older orders stay as Store Orders, and the button says how many it left. One order can also be made from its own page with **Make its draft Sales Order**, whatever its day: an order still waiting, or one that waited for a person once what it waited for is put right (a missing product matched, an account chosen). Not while its payment waits to be checked. Every hour, when ticked, also starts no earlier than that day.

Under Orders, **Make draft Sales Orders** sorts the orders like this:

| The order at the store | What happens |
| --- | --- |
| Processing, on hold, completed | A draft Sales Order is made, if every line is recognised |
| Pending, failed, checkout draft | It waits: the store has not been paid yet |
| Cancelled, refunded, in the bin | Not for ERPNext |
| Any other state (one another plugin added, such as a till's "in the kitchen") | It waits for a person, saying the state. It is never dropped unseen. When the store moves it on (to processing, say), the next reading puts it back to waiting |

For each draft Sales Order:

- **The company and warehouse** come from the Store Connection: Company for Orders, Warehouse for Order Lines (and Selling Price List, used only to fill the form).
- **Each line's product** is found through the store number the PIM keeps, or an ERPNext Item whose code is the line's SKU. A pack offer counts in units (2 boxes of 50 is 100). A line with no product: the order waits for a person.
- **Each line keeps the price the store accepted** (after its discounts). Pricing rules are off; rounding is off.
- **Delivery and tax** go as charges to the Account for Delivery Charges and the Account for Tax chosen on the connection. Without the account, an order with that charge waits for a person. Fees: the order waits for a person.
- **The customer** is found by email (an ERPNext Contact linked to a Customer). If none, a Customer is made (a company if the order names one) with a Contact holding the email and phone.

  From 0.11: a customer with an account at the store has a customer number there, which each Store Order keeps (Store's Customer Number). The first time a draft Sales Order is made for that number, the store app keeps which ERPNext Customer it went to, in **Store Customers** (`Bridge Store Customer`, one line per store and number, with when it was first and last used). From then on that customer's orders go to the same Customer, even after they change their email at the store; when the number and the email point to different Customers, the number wins and the order goes on. If that Customer has been deleted, the order is found by email again (or a Customer is made) and the line is brought up to date. A guest, who has no number, is found by email only, as before. Store Customers are filled by the store app only: nobody makes, changes or deletes one by hand. Sales and PIM Managers, Sales Users and System Managers may read them.

  Next release (off by default): with **Set Customers' Groups from the Store** ticked on the connection, a wholesale order puts the Customer in the ERPNext Customer Group paired with the customer's B2BKing group, unless a person chose another group for that Customer in ERPNext. The Store Customer keeps the store's group number and what was done. `docs/WHOLESALE.md`.
- The store's order number goes in the Sales Order's Customer's Purchase Order box.
- **The delivery method and the customer's note** (from 0.11) go on the draft as a comment, in its activity at the foot of the form, for example `From the store: delivery method Local pickup; the customer's note "Please call before you come".` Only what the store says is written, and no comment when it says neither. A comment changes nothing in the Sales Order's lines, prices, totals or taxes, and needs no new field in ERPNext; the delivery charge itself goes as before, as a charge. An order read before 0.11 takes both from the store's record kept with it.
- **Nothing is submitted.** A person opens the draft, checks it, and submits it.

**The store's total is never changed.** When the Sales Order's total is not the store's (a price that does not divide into whole pennies, a charge left out), the draft is kept and the order waits for a person, saying both totals.

## Payments

On Frank's choice of 20 November 2026, "check references only": each order keeps how it was paid (the method and its name at the store), the payment reference, and what the store refunded. **Nothing is recorded as paid in ERPNext**: no Payment Entry, nothing in its books.

Before a draft Sales Order is made, the order waits for a person, with Payment Needs Checking ticked, when:

- its payment reference is also on another store order (read together, both wait: neither is taken for the true one);
- the store refunded part of it;
- it says it was paid by Paystack, but holds no payment reference.

Cash on delivery and other ways that leave no reference do not wait for that.

A Sales Manager checks the payment in Paystack, opens the Store Order, and presses **The payment is right**, saying in a few words what was checked. The next Make draft Sales Orders goes on with it. Who checked, when, and the note are kept on the order.

A refund the store makes after the draft Sales Order was made: the order waits for a person, who changes the Sales Order to what is still to be sent; nothing in it is changed by the store app.

## Addresses

The order's billing address, and its delivery address when it has one of its own, become ERPNext **Addresses** of the customer, and the draft Sales Order names them. An address the customer already has, with the same first line, town and postcode, is used again. An address without a first line, a town or a country is left out; the order goes on without it.

## 3. Afterwards

When a later reading finds an order cancelled or refunded at the store after its draft Sales Order was made, the order waits for a person, who cancels or changes the Sales Order.

**Dealt With by Hand.** Once a Sales Manager has done what an order waiting for a person needs, by hand in ERPNext or at the store, they open the Store Order, press **Dealt With by Hand** and say in a few words what they did. The order leaves the count of Store Orders Needing a Person (and Payments to Check), nothing more is made from it, and who, when and what was done are kept on it with what it had waited for. A later reading that finds it cancelled at the store marks it Not for ERPNext. Many orders that wait for the same reason (a till plugin's old states, say) can be marked at once: on the Store Orders list, tick them, choose Actions, Dealt With by Hand, and say once what was done; at most 500 at a time, and a ticked order that does not wait for a person is left as it was and counted.

| State | Meaning |
| --- | --- |
| Waiting | Not made yet: press Make draft Sales Orders. Or not paid yet at the store |
| Made | A draft Sales Order exists, with the store's total |
| Needs a Person | What Needs a Person says why |
| Dealt With by Hand | A person has dealt with it; What Was Done says how |
| Not for ERPNext | Cancelled, refunded or deleted at the store before anything was made |

## Not yet

- Payments recorded in ERPNext: Frank chose to check references only.
- Checking a payment with Paystack itself: the store app holds no Paystack key.
- Telling the store anything back (an order's status): nothing is written to the store.
- Webhooks: orders are read when a person asks, or every hour when ticked. The staging shop sends no webhooks.

## For whoever builds on it

`woocommerce/orders.py`: `bring_in_orders`, `read_due_stores` (hourly), `read_and_make`, `read_orders`, `keep_order`, `make_sales_orders`, `make_sales_order`, `payment_problem`, `accept_payment`. Tests: `tests/test_orders.py`, with made-up orders and the tests' own company (`tests/erp.py`).
