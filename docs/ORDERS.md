# Orders from the store

From 0.8.0, on Frank's choice of 20 November 2026: a store's orders become **draft** Sales Orders, which a person checks and submits. The store's total is kept as the store accepted it.

**Reading a store's real orders brings its customers' names, emails, phones and addresses into ERPNext.** On the staging shop, a copy of the live shop, that waits for Frank's word. The code was built and tested with made-up orders only.

## 1. Bring in orders (read only)

On a **Store Connection**, under Orders, a System Manager or Sales Manager presses **Bring in orders (read only)**. In the background the store app reads every order changed since the last reading (WooCommerce's "changed after", in GMT, with 15 minutes to spare) into **Store Orders** (`Bridge Store Order`). It only reads from the store.

Kept for each order: its number and status at the store, when it was ordered and paid, the customer's name, email and phone, the money as the store accepted it (total, delivery, tax, discounts), how it was paid and the payment reference, and the store's whole record. Left out: the customer's IP address and browser, links, the payment page address, and any field shaped like a key or password.

A Store Order is filled by the store app only: nobody changes or deletes one by hand.

## 2. Make draft Sales Orders

Under Orders, **Make draft Sales Orders** goes through the store's waiting orders:

| The order at the store | What happens |
| --- | --- |
| Processing, on hold, completed | A draft Sales Order is made, if every line is recognised |
| Pending, failed, checkout draft | It waits: the store has not been paid yet |
| Cancelled, refunded, in the bin | Not for ERPNext |

For each draft Sales Order:

- **The company and warehouse** come from the Store Connection: Company for Orders, Warehouse for Order Lines (and Selling Price List, used only to fill the form).
- **Each line's product** is found through the store number the PIM keeps, or an ERPNext Item whose code is the line's SKU. A pack offer counts in units (2 boxes of 50 is 100). A line with no product: the order waits for a person.
- **Each line keeps the price the store accepted** (after its discounts). Pricing rules are off; rounding is off.
- **Delivery and tax** go as charges to the Account for Delivery Charges and the Account for Tax chosen on the connection. Without the account, an order with that charge waits for a person. Fees: the order waits for a person.
- **The customer** is found by email (an ERPNext Contact linked to a Customer). If none, a Customer is made (a company if the order names one) with a Contact holding the email and phone.
- The store's order number goes in the Sales Order's Customer's Purchase Order box.
- **Nothing is submitted.** A person opens the draft, checks it, and submits it.

**The store's total is never changed.** When the Sales Order's total is not the store's (a price that does not divide into whole pennies, a charge left out), the draft is kept and the order waits for a person, saying both totals.

## 3. Afterwards

When a later reading finds an order cancelled or refunded at the store after its draft Sales Order was made, the order waits for a person, who cancels or changes the Sales Order.

| State | Meaning |
| --- | --- |
| Waiting | Not made yet: press Make draft Sales Orders. Or not paid yet at the store |
| Made | A draft Sales Order exists, with the store's total |
| Needs a Person | What Needs a Person says why |
| Not for ERPNext | Cancelled, refunded or deleted at the store before anything was made |

## Not yet

- Payments: the payment method and reference are kept; nothing is recorded as paid in ERPNext.
- Addresses: kept in the store's record; no ERPNext Address is made.
- Telling the store anything back (an order's status): nothing is written to the store.
- Webhooks: orders are read when a person asks. The staging shop sends no webhooks.

## For whoever builds on it

`woocommerce/orders.py`: `bring_in_orders`, `read_orders`, `keep_order`, `make_sales_orders`, `make_sales_order`. Tests: `tests/test_orders.py`, with made-up orders and the tests' own company (`tests/erp.py`).
