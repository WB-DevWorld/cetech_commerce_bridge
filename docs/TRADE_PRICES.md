# Trade prices for business customers

Asked for by the CETECH shop's team, 24 Dec 2026 (CETECH-ERPNext issue 129; Bridge issue 92). Built
switched off. To be tried on the staging store after the launch.

## Who gets them

CETECH's sales team approves a business in ERPNext by putting its Customer in a Customer Group that
is named under **Trade Groups** on the Store Connection (the storefront team's report of Frank's
decision; a working basis that is easy to change). Each such group has a selling price list,
usually written before VAT ("<group> (before VAT)", as `erpnext/bridge/ghana_setup.py` makes them).

## What the Bridge does (T2, T3: `medusa/trade_prices.py`)

Off until a System Manager ticks **Send Trade Prices to This Store**. Every hour, and with **Send
trade prices now**:

1. Reads the store's products and their variants. A pack of several units gets no trade price:
   ERPNext's rules count single units.
2. For each trade group, works out each item's price from the group's price list, with the company's
   VAT, NHIL and GETFund added when **Prices in This List Include VAT** is unticked (the shop shows
   every price with tax), and the group's own quantity prices (its selling Pricing Rules on the
   item, read as everyone's are; see `docs/QUANTITY_PRICES.md`).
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

## What the store's side has to do first

- Let the Bridge's key reach `POST /admin/customer-groups`, `POST /admin/price-lists`,
  `GET /admin/price-lists/<id>` and `POST /admin/price-lists/<id>/prices/batch`
  (CETECH_Medusa issue 64). Until then the store answers 401 or 403 and the change stops.
- Show a signed-in member of the group the price Medusa calculates for them.

## Still to build

- T4: put a business customer in their Medusa customer group when ERPNext's group changes, linked
  only through a Bridge Store Customer row set from a signed-in trade request or by staff.
- T9: receive the shop's trade account requests in ERPNext.
