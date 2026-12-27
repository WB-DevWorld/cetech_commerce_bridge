# Trade prices for business customers

Asked for by the CETECH shop's team, 24 Dec 2026 (CETECH-ERPNext issue 129; Bridge issue 92). Built
switched off. To be tried on the staging store after the launch.

## Who gets them

CETECH's sales team approves a business in ERPNext by putting its Customer in a Customer Group that
is named under **Trade Groups** on the Store Connection (the storefront team's report of Frank's
decision; a working basis that is easy to change). Each such group has a selling price list,
usually written before VAT ("<group> (before VAT)", as `erpnext/bridge/ghana_setup.py` makes them).

**The group's name is seen by its customers.** The Medusa customer group takes the ERPNext Customer
Group's name, and a signed-in customer can read the names of their groups at the shop
(`GET /store/customers/me/groups`, CETECH_Medusa issue 64, T6). Give trade groups names a customer
may read, never an inside label.

## What the Bridge does (T2, T3: `medusa/trade_prices.py`)

Off until a System Manager ticks **Send Trade Prices to This Store**. Every hour, and with **Send
trade prices now**:

1. Reads the store's products and their variants. A pack of several units gets no trade price:
   ERPNext's rules count single units.
2. For each trade group, works out each item's price from the group's price list, with the company's
   VAT, NHIL and GETFund added when **Prices in This List Include VAT** is unticked (the shop shows
   every price with tax), and the group's own quantity prices (its selling Pricing Rules on the
   item, read as everyone's are; see `docs/QUANTITY_PRICES.md`).
   **A list before VAT waits until the VAT is known** (27 December 2026). Which VAT, NHIL and GETFund to add
   comes from the company: the connection's Company for Orders, or its market's. A store that sells for
   several companies leaves that box empty, and prices from a list before VAT then went out as they stood,
   without their VAT. Such a group is now left out, its row says why, and a preview is refused with the same
   words: choose the Company for Orders (or a Market with one), or use a list that includes VAT.
3. **Never above everyone's price.** At each quantity where either price changes, the group's price
   is held against the price everyone pays (the store's price list and everyone's quantity prices).
   An item where the group would pay more gets no group price at all, and is named on the row's
   **Last Working-Out**. Medusa charges an override list's price even where it is higher, so this
   check is what protects the trade customer.
4. Puts one change for the group on the send list when anything differs from the last.

The sender (`trade.prices.save`) makes, the first time, a Medusa **customer group** with the
ERPNext group's name and a **price list** of type `override`, with the rule
`customer.groups.id = [that group]`, and keeps both numbers on the row. Then it reads what the list
holds and adds, changes and takes off prices to match, in one request
(`POST /admin/price-lists/<id>/prices/batch`). A price removed in ERPNext is taken off at the store.
**Take These Prices Off the Store** empties the group's list.

If the answer is lost while the store makes the group or the list, the change stops for a person,
because another try could make a second one: look in Medusa and type its number on the row.

**A price that changes while a basket is open.** Medusa looks the prices up again when a payment
starts and tells the shop (`total_changed`); once a payment has started the customer keeps that
price (T7). The draft Sales Order keeps the price the store charged, so an order can carry the price
from before a change. That is intended.

## What the store's side has to do first

- Let the Bridge's key reach `POST /admin/customer-groups`, `POST /admin/price-lists`,
  `GET /admin/price-lists/<id>` and `POST /admin/price-lists/<id>/prices/batch`
  (CETECH_Medusa issue 64). Until then the store answers 401 or 403 and the change stops.
  Medusa's team built them on 24 Dec (not yet on staging or production; live only after the shop
  opens and the owner approves). Their limits, which the Bridge keeps:
  - the key reaches only the groups and price lists it made, which Medusa marks with
    `metadata.commerce_bridge`; any other answers 403, reading too. A number typed by hand on a
    trade group's row needs that mark added in Medusa by a person first;
  - a new price list has `customer.groups.id` as its only rule, with a group the Bridge made;
  - the batch changes and takes off only prices of that same list.
  The Bridge never lists groups or price lists; it reads only the list numbered on the row.
- Show a signed-in member of the group the price Medusa calculates for them.

## Business customers in their group (T4: `medusa/trade_customers.py`)

Off until **Put Trade Customers in Their Group at This Store** is ticked. When a Customer's group in
ERPNext is one of the trade groups, the customer is put in that group's Medusa customer group
(`POST /admin/customer-groups/<id>/customers`, `{"add": [...]}`), and taken out when the group
changes. Only groups the Bridge made for trade prices are touched, and only membership: a
customer's own record at the store stays closed.

Which store customer is which ERPNext Customer is known only from a **Bridge Trade Customer** row:

- made by the Bridge when the sales team makes a Customer from the Lead of a trade request (the shop
  sent it for a signed-in customer, with their `cus_` number), or
- typed by sales staff who checked it.

Never from an email alone, because anyone can type someone else's email at a checkout. The row keeps
which groups the customer was put in, so a second try does only what is left.

## Trade account requests (T9: `trade_requests.py`)

Off until **Receive Trade Account Requests from This Store** is ticked and **The Shop's Login for
Trade Requests** is filled. That login has one role only, **Trade Request Sender** (made by
`bench migrate`). Its API key goes to the shop's team privately, never in a repository.

`POST /api/method/cetech_commerce_bridge.trade_requests.receive`, JSON body:

| Field | |
|---|---|
| `business_name`, `contact_name`, `phone`, `email`, `town`, `region`, `tin` | required |
| `what_the_business_does`, `what_and_how_much` | required, up to 2,000 characters |
| `medusa_customer_id` | required, the signed-in customer, `cus_...` |
| `request_id` | required, the shop's own number: sent again, it answers the same and makes nothing new |
| `registration_number` | may be left out |

Answer: `{"message": {"received": true, "reference": "<Lead>"}}`. A missing field answers 417 with
the fields named; a login without the role, or with the switch off, answers 403.

It comes in as a **Lead** (business, contact, email, phone, town, region; Request Type Other), with
everything else in a comment on it, and a **Bridge Trade Request** that keeps all the shop sent. An
email that already has a Lead gets the request on that Lead, but is marked **Sales Staff Must Check
Who This Is**, and so is a Lead with requests from two customers at the store: anyone signed in can
type someone else's email. Such a request links nothing by itself; staff check, then type the link
under Trade Customers. **Approving** is the sales team's: make a
Customer from the Lead and put it in a trade group. That links the store's customer number (T4).

## Staging trial (after the launch; the launch thread gives the time)

Needs a release with Bridge PR 93, 103 and 111 on staging (0.27.0 or later), and Medusa staging with
the five addresses from CETECH_Medusa issue 64. Every switch stays off until its step. Take a staging
backup first.

1. **T1, an example in ERPNext.** One trade Customer Group (e.g. "Wholesale Trial") under
   "Wholesale", with its own selling price list "Wholesale Trial (before VAT)". Two launch items:
   one price below the public price before VAT, and one Pricing Rule for that group, from 10, lower
   again. One more item on purpose above the public price once VAT is added, to see it held back.
2. **Preview, nothing sent.** On the CETECH Medusa Store Connection, add the row under Trade Groups.
   Then `bench --site <staging> execute cetech_commerce_bridge.medusa.trade_prices.preview_trade_prices --kwargs "{'store': '<store>'}"`.
   Check that the prices have VAT added, the quantity step is there, and the third item is under
   `held_back`. It writes nothing and sends nothing, with the switch on or off.
3. **Send Trade Prices on.** Click Send trade prices now, then let the send list run. The change
   ends as Sent; the row shows the Medusa customer group and price list numbers. In Medusa, the
   list is type override, its only rule is that group, and it has the prices from step 2.
4. **A customer in the group.** Make a test customer at the shop. Type a Bridge Trade Customer
   row for them (store, `cus_` number, ERPNext Customer in the trial group), tick Put Trade
   Customers in Their Group. After the send list runs, Medusa shows them in the group; signed in,
   they see the trade price, and 10 or more the step price. A guest sees the public price.
5. **Sale against trade.** If a sale runs on the same item, the member pays the lower of the two.
6. **Out again.** Move the Customer to another group: they leave the Medusa group. Tick Take
   These Prices Off the Store: the list is emptied.
7. **Trade request.** With Receive Trade Account Requests ticked and a login with only Trade Request
   Sender, POST a request with a test body. A Lead and a Bridge Trade Request appear; the same
   `request_id` again makes nothing new; a known email is marked for staff to check.
8. Untick every switch again unless the trial is to stay on. Write the result in the launch thread.
