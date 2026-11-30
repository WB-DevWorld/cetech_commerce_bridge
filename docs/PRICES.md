# Prices to the store

On Frank's choice of 20 November 2026, "one price list": the store shows each product's **normal price** from one ERPNext price list. One way only, from ERPNext to the store. ERPNext is read, never changed.

## The price

For each product the store has (the PIM keeps the store's number for it), the item's price in the price list chosen on the store's connection:

- the price for everyone: not a customer's or a supplier's own price, and not a batch's;
- valid today;
- in the item's own unit, or with no unit given;
- for a pack offer, the item's price times the pack's quantity (a box of 50 at 0.40 each is 20.00);
- written as WooCommerce writes a price: two figures after the point.

Which ERPNext Item a store product has is worked out as for stock (`docs/STOCK.md`). A product with choices has no price of its own: each choice has its price.

**A product with no price in the list keeps the store's price.** A price of nought is never sent: the store app never empties a price or sets it to nought. **Wholesale prices** are a separate choice, off by default (`docs/WHOLESALE.md`). Sale prices: see below.

## Turning it on

For a store whose connection names a **Market** (from 28 Nov 2026, off until one is chosen), both price lists are the market's, and no price is worked out while the store's currencies do not agree (`docs/MARKETS.md`). Otherwise:

On the store's **Store Connection**, section Prices (a System Manager):

1. choose the **Price List for the Store's Prices**: a selling price list in the store's currency;
2. tick **Send Prices to This Store**.

ERPNext lets only some roles read price lists (Sales User, Sales Master Manager, and the buying and manufacturing roles); System Manager and Sales Manager alone are not among them. A login without one of them is refused when it picks a list in these boxes ("Insufficient Permission for Price List"). Give the person who sets this up Sales User or Sales Master Manager as well. Seen on the laptop on 23 Nov 2026.

Every hour the prices are worked out; one that differs from the last one listed goes on the send list (`price.regular.save`). A newer price takes the place of one that has not gone yet. **Send prices now**, under Sending on the connection, works them out at once. The connection shows when they were last worked out, and what was found.

A price list in another currency than the store's gives no price at all, and the connection says so.

The prices go only while sending to the store is allowed, like a product: the store Live, a key made for Read and Write, and Sending to This Store Is Allowed (`docs/SENDING_PRODUCTS.md`). Until then they wait on the send list, and only the newest for each product will go; one that ERPNext no longer gives is taken back (see Taken back, below).

## Sale prices

On Frank's choice of 23 November 2026, "a second price list". Choose a **Price List for Sale Prices** on the connection, under Prices: a second selling price list, in the same currency as the first. Left empty, the store keeps its own sale prices.

For each product that has a normal price, the item's price in the sale list, for everyone and in the item's own unit (as above):

- the one that runs today (Valid From today or earlier, Valid Upto today or later, or none); else the next one to start;
- one that has ended is no sale;
- for a pack offer, times the pack's quantity;
- **only when it is lower than the normal price**; a higher or equal one is left out, and the connection's note counts it.

The store is told `sale_price` with `date_on_sale_from` (Valid From, from the start of the day) and `date_on_sale_to` (Valid Upto, to the end of the day), as `price.sale.save`. The store itself shows the sale only between those dates. ERPNext gives an Item Price today as its Valid From when none is entered.

**Ending a sale.** When the list holds no running or coming sale for a product any more, and the last sale the store app sent for it has not ended, the store is told to end it (an empty sale price and no dates). To end a sale early, set its Valid Upto to today, or delete the Item Price. **A sale price someone set at the store, and the store app never sent, is left as it is.** A sale that was only waiting on the send list, and never went, is not ended: it is taken back (below).

## Taken back

From 30 November 2026, as for group prices (`docs/WHOLESALE.md`). A price or a sale price still waiting on the send list (Waiting, Will Retry or Needs Attention) is cancelled when the next working-out no longer gives it. Before, it stayed waiting and would have gone once sending was allowed, even after the price had been removed in ERPNext. The change keeps a note saying why, and the connection's note counts them ("Waiting prices taken back: 2 (each says why on the send list)").

A waiting **price** is taken back when:

- the item has no price above nought in the list any more (removed, or set to nought): "Taken back: CT-000123 has no price above nought in Standard Selling any more, so this price is not sent. If it should have one, enter it there: it goes on the send list within the hour.";
- the store no longer has the product (as far as the PIM's store numbers go), its choices carry the prices now, or it has no ERPNext Item.

A waiting **sale price** is taken back when:

- the sale list has no sale above nought for the item that runs today or starts later (removed, set to nought, or over);
- the sale is not lower than the normal price any more;
- the item has no normal price any more (a sale price goes only with one);
- no Price List for Sale Prices is chosen any more, or it is no longer in the same currency as the list for the store's prices;
- the store no longer has the product, its choices carry the prices now, or it has no ERPNext Item.

When nothing at all can be worked out for the store (no price list, a price list in another currency than the store's, or a market that does not agree with the store), every waiting price and sale price of the store is taken back, and the note says why. Once that is put right, the next working-out lists them again.

A waiting **end of a sale** is kept while the sale the store app sent is still at the store, so that sale is still ended. It is taken back only when no sale price the store app sent is left to end: such an end would empty a sale price someone set at the store. (Up to 0.12.0, a waiting sale taken out of the list was replaced by an end of the sale, even when the sale had never gone.)

**Unticking Send Prices to This Store** takes back every price, sale price and end of a sale of that store still waiting, in the same way ("Taken back: Send Prices to This Store was unticked on the Store Connection before this change went to the store.").

A change that has gone to the store, is going, or may have arrived (Sending, Sent, Not Confirmed) is never touched. A price taken back counts for nothing: when ERPNext gives it again, the next working-out puts it on the send list again.

## What the store is told

`regular_price`, for that product or choice, and nothing else; for a sale, `sale_price` and its two dates, and nothing else. The answer is read: the change says what the store shows. A product the store no longer has stops for a person. A product or choice sent from a store plan is still sent without a price; the price goes only as a change of its own.

**A choice whose stock is counted on its main product.** Found by the run against the staging shop on 30 November 2026: when a product's stock is counted on its main product (the main product manages stock; its choices answer "parent") and that count is 0 or empty, WooCommerce marks **every** choice out of stock as soon as one choice is saved, even choices that showed in stock before. On staging that day, 66 published products with choices were like that, with 234 choices showing in stock. So, before a price, a sale price or a group price goes to a choice, the store app reads the main product (one request: whether it manages stock, and its count). When it does, with a count of 0 or less or none, it reads the choice too; if the choice counts its stock on the main product and still shows in stock, **nothing is sent** and the change stops for a person: "Not sent: the store counts this product's stock on its main product (number ...), at 0. Sending would make the store show its choices out of stock. Check the stock at the store, then press Try again now." It goes as usual when the main product has stock, does not count stock, the choice counts its own stock, or the choice already shows out of stock. This check is always on; it only holds back. A product without choices is sent without the extra reading.

## Wholesale and quantity prices

- **B2BKing's group prices** (28 Nov 2026): each B2BKing group's price can come from a price list of its own, chosen on the connection, and go to B2BKing's field for that group. Off by default. `docs/WHOLESALE.md`. On 23 Nov the staging shop had only B2BKing's free core plugin, switched off; by 28 Nov it had B2BKing Pro, active, with one group.
- **Quantity discounts** (WoodMart's Dynamic Discounts): read and compared only, once the shop has a small helper; not sent. `docs/QUANTITY_PRICES.md`.

## For whoever builds on it

`woocommerce/prices.py`: `queue_due_stores` (hourly), `send_prices_now`, `queue_prices`, `store_price`, `store_sale`, `last_sale`, `take_back`, and `take_back_when_unticked` (called by the Store Connection when it is saved). The sender's `_price` (`woocommerce/sender.py`) refuses an empty price, nought, or more than two figures after the point before anything goes; `_sale` refuses nought, more than two figures, a date that is not a whole day and time, and dates without a price. `choices_would_go_out_of_stock` holds back a price, sale price or group price for a choice as described above. Tests: `tests/test_prices.py` (`TestChoicesCountedOnTheirMainProduct` for that check; `TestWaitingPricesTakenBack` and `TestWaitingSalesTakenBack` for taking back).
