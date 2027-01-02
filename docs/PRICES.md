# Prices to the store

On Frank's choice of 20 November 2026, "one price list": the store shows each product's **normal price** from one ERPNext price list. One way only, from ERPNext to the store. ERPNext is read, never changed.

## The price

For each product the store has (the PIM keeps the store's number for it; for the others see Products That Are Not in the PIM, below), the item's price in the price list chosen on the store's connection:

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

### Before the first price goes (31 December 2026)

ERPNext is the one place where a price is made, and what it sends is what the customer pays, tax inside. A shop that sold before it was connected has prices of its own, so nothing there changes unseen:

1. Press **Bring in products** on the connection. It reads only, and works with a Read key. A shop that answers slowly needs its time: a reading for each hundred products and one for each product with choices.
2. Open the report **Shop Prices Beside ERPNext Prices** (the button **Shop prices beside ERPNext's** in the same menu). It lists every product and choice on sale at the shop with its price there, ERPNext's Item and price, the difference, and what sending would do: Same price; Would change; ERPNext's price is 1.00 (often typed where no price was known); No price at the shop; No price in ERPNext; No ERPNext Item for it; A sale price made at the shop. It can be exported. Another price list can be chosen in it, so it can be read before one is set on the connection. A sale price made at the shop is named also while a price for the product waits, because customers go on paying the sale price.
3. Look at Outgoing Changes for this shop: when sending is allowed, everything that waits there goes, not only prices.
4. Tick **Send Prices to This Store**, and nothing else if only prices are to go.

**The first price waits where it differs.** Before a price goes, the store app reads what the shop shows (`woocommerce/price_first_look.py`). The same already: nothing is written, and the shop keeps the stored copies of its pages. For the very first price of a product, a Bring in products of the last 24 hours answers that without asking the shop again, so a shop of thousands of sizes is done in minutes and not in hours; bring them in on the day. Another one, and ERPNext never sent this product a price: the change stops under Needs Attention and names both. A person presses **Try again now**, for one or for many ticked at once. **So does the first price of a product that shows none, or 0.00**: nobody can buy it there, and a price could put a size on sale that is kept off it. The change says so; whoever leaves it there sends nothing. Its title names the product and the price ("Price 8245 Claw Hammer 16oz: 45.00"). Only a product or choice whose own page was sent from here gets its first price at once. After that first one, a price changed in ERPNext goes by itself.

**The way back** needs no program: keep the shop's prices of the day before in a price list of their own. Choose that list on the connection (or its market): every price that differs then waits in Outgoing Changes as a first price does, because it comes from another list. Tick them all and press **Try again now**. The same happens on the way forward again, and after a wrong list was chosen.

### Products that are not in the PIM

**Send Prices Also to Products That Are Not in the PIM** (off) is for a shop whose products came into ERPNext before the PIM had them. Each gets the price of the Item that its web orders are booked on, found in the same way: Shop Products under Another Item Code, the shop's number (Item Codes Are This Shop's Product Numbers, up to), the SKU (`woocommerce/price_records.py`). Where such a row says that the shop sells the product by the box (Sold At The Shop By), only an Item Price with that unit counts: the price of one piece times 400 is no price of a box, so without one nothing goes, and the report says what to enter. Quantity steps do not go to such a product. The products are those of the last **Bring in products**: press it again after new ones came to the shop. No price goes, and the report says why, to:

- a product without an Item, or whose Item is switched off or a template;
- a choice that only shows its main product's SKU, unless its own number finds an Item;
- a product whose SKU is another company's;
- several products of the shop that lead to one Item and show different prices.

Group prices and quantity prices (`docs/WHOLESALE.md`) go to the same products. Stock figures do not: they go only to products whose number the PIM keeps.

### A price for each currency (2 January 2027)

For a shop with WPML Multilingual & Multicurrency for WooCommerce whose company sets a price of its own for each country. Off until ticked. Tried with the real WPML on a practice copy (2 January 2027): it keeps and shows a price for each currency. What its checkout charges, and sending with the shop's own key, are not tried yet.

1. In ERPNext, one price list for each currency, with its countries under Applicable for Countries. The PIM works out the lowest price for each (its D84).
2. On the Store Connection, **Prices for Each Currency**: name those lists, then tick **Send a Price for Each Currency**.

The shop keeps one price for each **currency**, not for each country: countries that pay in the same currency have the same price there. The list in the shop's main currency gives the normal price, so Send Prices to This Store stays unticked where the table holds that currency (the connection refuses both). A product's prices go together (`price.currencies.save`); nothing is converted. The first price of each list waits for a person, also where the shop has no price of its own in that currency: it works one out then, and customers see that one. Only a product whose page went from here and is not on sale yet gets its prices at once. **The way back** is the same as above: other lists in the table, and what differs waits. Unticking sends nothing and takes back what waits; prices at the shop stay.

- **A sale with dates** in a currency holds that product's new price back, because WPML empties the dates with each new price. Once the sale is over, take its price and dates out at the shop, then **Try again now**. A sale price without dates stays; one that is not below the new price ends, and the change says so.
- **A price taken out in ERPNext** does not go any more. One that went already stays at the shop, and the note under Prices for Each Currency names the products. The note goes by what was sent and does not look at the shop, so it goes on naming a product after somebody took its price out there.
- **Not compared yet**: the daily comparison does not read these prices, so one that somebody changes at the shop is not noticed.

Before it is ticked at a shop: try one product on a practice copy as a customer of each country, look at the price shown, the amount charged and the order that is stored, and try one sale with dates before and after a change.

### A shop that works out a price of its own (gap G-20)

- **Tax on top.** Where the shop's taxes are on and its prices are entered without them, it adds tax to what ERPNext sent. **Test the connection** and the daily comparison read the two settings, and no price of any kind is worked out while it is so; what waits is taken back. The connection says what to change at the shop.
- **A sale price typed at the shop** hides ERPNext's normal price. It is left as it is and gets a line under Differences once a day, until it is taken out there or stands in the Price List for Sale Prices.
- **A normal price typed at the shop** after ERPNext sent one: Differences too, with **Send ERPNext's price again** (`woocommerce/numbers_compared.py`).
- **WoodMart's quantity discounts** can only be read (`docs/QUANTITY_PRICES.md`).

## Sale prices

On Frank's choice of 23 November 2026, "a second price list". Choose a **Price List for Sale Prices** on the connection, under Prices: a second selling price list, in the same currency as the first. Left empty, the store keeps its own sale prices.

For each product that has a normal price, the item's price in the sale list, for everyone and in the item's own unit (as above):

- the one that runs today (Valid From today or earlier, Valid Upto today or later, or none); else the next one to start;
- one that has ended is no sale;
- for a pack offer, times the pack's quantity;
- **only when it is lower than the normal price**; a higher or equal one is left out, and the connection's note counts it.

The store is told `sale_price` with `date_on_sale_from` (Valid From, from the start of the day) and `date_on_sale_to` (Valid Upto, to the end of the day), as `price.sale.save`. The store itself shows the sale only between those dates. ERPNext gives an Item Price today as its Valid From when none is entered.

**Ending a sale.** When the list holds no running or coming sale for a product any more, because it was taken out of the list or because it has ended, and the last sale the store app sent for it went to the store, the store is told to end it: an empty sale price and empty sale dates (`Sale ended: PIM-000123` on the send list). To end a sale early, set its Valid Upto to today, or delete the Item Price. Once the end has gone, nothing more is sent for that product until the list holds a new sale.

A sale that has ended is cleared too (from 6 Dec 2026, not released). WooCommerce 10.5 and later puts the normal price back when a sale's end date passes, but keeps the sale price and its two dates on the product. Read in WooCommerce 11.3.1 on the staging shop, 6 Dec 2026: at a sale's end, both the per-product timed event (`wc_product_end_scheduled_sale`, from 10.5.0) and the daily round (`wc_scheduled_sales`) call `wc_apply_sale_state_for_product`, which only sets the price back. (Earlier versions emptied them in the daily round, as the plan of 5 Dec says; their code was not read.) Before 6 Dec, the store app ended a sale only while it was still running, so an ended sale stayed stored at the store.

**Only the sale the store app sent.** The end carries the sale it ends (`ends` on the change: its price and dates, from the store app's own send list). Before the end goes, the store app reads the product at the store (one request):

- the store still shows that sale (the same sale price, ending on the same day and starting on the same day; or showing no start once the start day has come, because WooCommerce before 10.5 empties the start when a sale starts): the sale price and both dates are emptied;
- the store shows no sale price and no sale dates (WooCommerce before 10.5, or someone emptied them): nothing is changed, and the change says so;
- the store shows another sale (someone set it at the store since): nothing is changed, and the change says which sale the store shows and which it would have ended ("Nothing was changed: the store shows the sale price 10.00, from ... to ..., but this change ends the sale price 12.00, from ... to .... A sale set at the store is left as it is.").

**A sale price someone set at the store, and the store app never sent, is left as it is.** A sale that was only waiting on the send list, and never went, is not ended: it is taken back (below). It all works only where a Price List for Sale Prices is chosen on the connection and Send Prices to This Store is ticked; without them nothing is ended, and the store keeps its own sale prices.

What WooCommerce needs to clear a sale (read in its REST controllers for products and variations, 11.3.1): `sale_price`, `date_on_sale_from` and `date_on_sale_to`, each as an empty string. WooCommerce applies a field only when the request holds it with a value (`isset`), so a date sent as null would be left in place. An empty string empties the sale price and removes both dates, and WooCommerce then sets the product's price back to its normal price. After the end the store app reads the answer: if the store still shows a sale price or a sale date, the change says so ("The end of the sale was sent, but the store still shows ... Look at the product at the store.").

## Taken back

From 30 November 2026, as for group prices (`docs/WHOLESALE.md`). A price or a sale price still waiting on the send list (Waiting, Will Retry or Needs Attention) is cancelled when the next working-out no longer gives it. Before, it stayed waiting and would have gone once sending was allowed, even after the price had been removed in ERPNext. The change keeps a note saying why, and the connection's note counts them ("Waiting prices taken back: 2 (each says why on the send list)").

A waiting **price** is taken back when:

- the item has no price above nought in the list any more (removed, or set to nought): "Taken back: PIM-000123 has no price above nought in Standard Selling any more, so this price is not sent. If it should have one, enter it there: it goes on the send list within the hour.";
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

`regular_price`, for that product or choice, and nothing else; for a sale, `sale_price` and its two dates, and nothing else; for the end of a sale, the three emptied, after reading the product's sale first (above). The answer is read: the change says what the store shows. A product the store no longer has stops for a person. A product or choice sent from a store plan is still sent without a price; the price goes only as a change of its own.

**A choice whose stock is counted on its main product.** Found by the run against the staging shop on 30 November 2026: when a product's stock is counted on its main product (the main product manages stock; its choices answer "parent") and that count is 0 or empty, WooCommerce marks **every** choice out of stock as soon as one choice is saved, even choices that showed in stock before. On staging that day, 66 published products with choices were like that, with 234 choices showing in stock. So, before a price, a sale price or a group price goes to a choice, the store app reads the main product (one request: whether it manages stock, and its count). When it does, with a count of 0 or less or none, it reads the choice too; if the choice counts its stock on the main product and still shows in stock, **nothing is sent** and the change stops for a person: "Not sent: the store counts this product's stock on its main product (number ...), at 0. Sending would make the store show its choices out of stock. Check the stock at the store, then press Try again now." It goes as usual when the main product has stock, does not count stock, the choice counts its own stock, or the choice already shows out of stock. This check is always on; it only holds back. A product without choices is sent without the extra reading.

## A price changed at the shop by hand

Once a day each price that arrived is held against what the shop shows (`docs/STOCK.md`, "Once a day"). Where the shop shows another normal price, or another sale price than one the store app sent, **Differences** has a line **Price Differs at the Store**, and nothing is changed by itself: whoever changed it there may have had a reason. On the line, a PIM Manager presses **Send ERPNext's price again**, or whoever keeps the prices changes the price in ERPNext's list, which then goes to the shop. A sale the shop made itself, and a wholesale or quantity price, is not looked at.

## Wholesale and quantity prices

- **B2BKing's group prices** (28 Nov 2026): each B2BKing group's price can come from a price list of its own, chosen on the connection, and go to B2BKing's field for that group. Off by default. `docs/WHOLESALE.md`. On 23 Nov the staging shop had only B2BKing's free core plugin, switched off; by 28 Nov it had B2BKing Pro, active, with one group.
- **Quantity discounts** (WoodMart's Dynamic Discounts): read and compared only, once the shop has a small helper; not sent. `docs/QUANTITY_PRICES.md`.

## For whoever builds on it

`woocommerce/prices.py`: `queue_due_stores` (hourly), `send_prices_now`, `queue_prices`, `store_price`, `store_sale`, `rates_of`, `sales_of`, `last_sale`, `take_back`, and `take_back_when_unticked` (called by the Store Connection when it is saved). A round reads its prices and its last changes in groups of a thousand, as the stock round does (`docs/STOCK.md`). The sender's `_price` (`woocommerce/sender.py`) refuses an empty price, nought, or more than two figures after the point before anything goes; `_sale` refuses nought, more than two figures, a date that is not a whole day and time, and dates without a price; for an end, `_sale_left_at_store` reads the product first and lets only the sale in `ends` be emptied. `choices_would_go_out_of_stock` holds back a price, sale price or group price for a choice as described above. Tests: `tests/test_prices.py` (`TestChoicesCountedOnTheirMainProduct` for that check; `TestWaitingPricesTakenBack` and `TestWaitingSalesTakenBack` for taking back); `tests/test_ended_sales.py` for clearing an ended sale; `tests/test_prices_in_groups.py`, which holds the prices and sales to those of one product at a time.
