# Stock to the store

From 0.8.0, on Frank's choice of 20 November 2026: the store shows **what may be sold**. One way only, from ERPNext to the store. ERPNext is read, never changed.

## The figure

For each product the store has (the PIM keeps the store's number for it):

- the stock on hand in the warehouses chosen on the store's connection,
- less what Sales Orders have reserved (ERPNext's Bin: actual less reserved),
- less the units of batches past their **expiry date** (from the release after 0.28.0): ERPNext counts them as stock until a person writes them off, but refuses to sell them. A batch still counts on its last day. Only Items with batches that have an expiry date are touched,
- less what is sold but **not yet booked in ERPNext** (from 0.14.1, so that the shop never sells it a second time):
  - **open web orders**: store orders the shop holds as pending, on hold, processing or completed, whose Sales Order is still a draft or not made yet. ERPNext reserves stock only when a Sales Order is submitted, and web orders stay drafts for a trust period. A draft's own lines count (a person may have changed them); an order with no Sales Order yet counts its store lines, when the warehouse its orders go to is one of the store's warehouses (or none is chosen yet). Cancelled, failed and refunded orders do not count, nor do orders a person marked Dealt With by Hand or Not for ERPNext. Web orders of every store count, since they all draw on the same ERPNext stock;
  - **open till sales**: POS Invoices submitted and not yet consolidated at the POS closing. ERPNext moves their stock only at the closing. A product bundle counts its parts, as ERPNext does;
- in whole packs for a pack offer (a box of 50 with 120 on hand is 2),
- never below nought.

| What the store has | Which ERPNext Item |
| --- | --- |
| A simple product matched to a PIM product with one SKU | That SKU's Item |
| A product sent from a listing | The listing's offer: its SKU's Item, in packs of the offer's quantity |
| A choice (variation) matched to a SKU | That SKU's Item; the figure goes under its main product |
| A product with choices | None of its own: each choice has its figure. This holds too for a product with only one choice at the store, whose PIM product has one SKU (put right on 28 Nov 2026: before, such a main product was given the figure and the price as well) |

A product the store does not have gets no figure, and nothing is created at the store for one.

## Turning it on

For a store whose connection names a **Market** (from 28 Nov 2026, off until one is chosen), the warehouses are the market's, and no figure is worked out while the store's currencies do not agree (`docs/MARKETS.md`). Otherwise:

On the store's **Store Connection**, section Stock (a System Manager):

1. choose the **Warehouses Whose Stock the Store Shows**: the shop's own shelves. A warehouse marked in ERPNext as a rejected warehouse, or of the Warehouse Type Transit or Receiving, is refused when it is added (`docs/STORE_CONNECTION.md`, Which warehouses a shop sells from);
2. tick **Send Stock Figures to This Store**.

Every five minutes the figures are worked out; one that differs from the last one listed goes on the send list (`stock.level.save`). A newer figure takes the place of one that has not gone yet, and keeps its place in line. **Send stock figures now**, under Sending on the connection, works them out at once. The connection shows when they were last worked out, and what was found.

**Within about two minutes.** When stock moves in ERPNext (a Stock Ledger Entry), a Sales Order or a till sale is saved, submitted or cancelled, or a store order comes in or changes, its Items are noted. A round that runs every minute works out the figures of those Items only, for every store that sends stock, Medusa stores included (`medusa/stock.py`, `queue_changed_items`; `docs/MEDUSA.md`). The list of each store's products and their Items is kept for half an hour (the hourly round reads it again), so that this round stays light. Should a note be lost, the five-minute round finds the change anyway. The figure then goes with the send list's next round, which starts every minute; stock goes before products and prices there, and sold-out figures before other stock (`docs/SEND_LIST.md`). A shop that is down or very slow takes longer. No call is made to ERPNext during a customer's checkout: the shop keeps counting its own sales, and its Hold stock setting (WooCommerce, Products > Inventory) covers unpaid orders. This holds only with `scheduler_tick_interval` 60 in the site's common config; with Frappe's own 240 seconds it is up to about five minutes (docs/SEND_LIST.md).

The figures go only while sending to the store is allowed, like a product: the store Live, a key made for Read and Write, and Sending to This Store Is Allowed (`docs/SENDING_PRODUCTS.md`). Until then they wait on the send list, and only the newest for each product will go.

## Before a figure goes: what the shop sold since

A WooCommerce shop takes a sold piece off its own count at once. ERPNext hears of the order with the next reading of the orders, some minutes later. A figure worked out in between still held that piece, and put it back on sale. So the store app looks first, for every figure above nought (from the release after 0.39.0; `woocommerce/stock_first_look.py`):

1. It asks the shop how many it shows. **The number the shop was last told?** Nothing happened there, and the figure goes.
2. **Another number?** The shop's orders are read at once, and the figure is worked out again. When it is another one now, the first is Replaced and the newer one goes.
3. **The figure is what the shop shows already**, as after an ordinary sale: nothing is sent, and the change says so.
4. **The shop has fewer, and its orders do not explain why**: somebody sold at the shop's own till (those sales are left out of ERPNext, unless Make Draft Sales Orders for Till Sales Too is ticked), typed a number there, or an order holds the product that ERPNext does not count for this Item, such as a line without an Item. A higher figure then stops for a person (Needs Attention, `fewer_at_store`). **Count the goods.** Are pieces gone? Put the stock right in ERPNext, and the right figure goes by itself. Is ERPNext right? **Try again now** sends it. Where the change names an order, put that order right first.

A lower figure and a sold-out one never wait. The first figure a product ever gets has no earlier one to be held against: the orders are read before it. Where the orders cannot be read, the figure is tried again. What is left is the second between looking and writing: a sale in it is put right with the next reading of the orders. A shop whose orders are not read (Read Orders unticked) has nothing that explains its sales, so each higher figure after a sale waits for a person: read its orders before sending it stock.

A Medusa store counts its reserved pieces beside its stock, so its figures need no such look.

## Once a day: does the shop still show it?

Every day, and with **Bringing in > Compare with the store now**, each product and choice whose figure or price arrived is held against what the shop shows (`woocommerce/numbers_compared.py`), for every WooCommerce shop that is sent stock or prices, whether Compare Every Day is ticked or not.

- **Another stock number**: ERPNext's goes on the send list again, and passes the look above. Where the shop showed more than it was told, or no longer counts the product, **Differences** has a line **Stock Differs at the Store** too: it is put right by itself; if it comes back, find out who changes the number there. An ordinary sale is no difference.
- **Another price**: see `docs/PRICES.md`.

**What the Comparison Found**, on the connection, gives the counts. A shop with many products with choices takes one short request for each: after 45 minutes the reading stops, and the next day goes on with the product after.

## What the store is told

`manage_stock: true` and `stock_quantity`, for that product or choice, and nothing else. The answer is read: the change says what the store shows. A product the store no longer has stops for a person.

## For whoever builds on it

`woocommerce/stock.py`: `queue_due_stores` (every five minutes), `refresh_due_stores` (hourly), `queue_changed_items` (every minute) with `note_changed_items` and the hooks `on_stock_ledger_entry`, `on_selling_document`, `on_store_order`; `send_stock_now`, `queue_stock`, `may_be_sold`, `not_yet_booked`, `open_web_orders`, `open_till_sales`, `store_records`, `items_of`, `on_shelf`, `expired_units`, `last_changes`. A round reads its records in groups of a thousand, so a round in which nothing changed takes about 50 queries and under a second for 6,500 products (measured on a test bench, not on production); a Medusa store's round reads the same way (`medusa/stock.py`). The payload of a figure also says how many units were left out as not yet booked (`not_yet_booked`); only `stock_quantity` is sent. The worker asks a sender's `look_first` before it takes a change (`sending/worker.py`). Tests: `tests/test_stock_first_look.py`, `tests/test_numbers_compared.py`, `tests/test_stock.py`, and `tests/test_stock_in_groups.py`, which holds the figures to those of one product at a time; the tests make their own company (`tests/erp.py`).

## Units kept back by family (from 17 Dec 2026)

Section 6 of the plan of 11 Dec 2026: an optional hold-back for each family, none by default. Under Stock on the Store Connection, **Units Kept Back by Family** names a PIM family and a number of units. For every item of that family, those units are left out of the figure, after what is reserved and not yet booked and before whole packs are counted, and never below nought. A family may be named once. A family not named keeps nothing back. `woocommerce/stock.py`: `units_kept_back`, `kept_back_for`, `may_be_sold(..., kept_back=)`. Tests: `tests/test_stock.py`, `TestUnitsKeptBack`.

## The till says when an order waits for the goods (24 Dec 2026)

The till counts the shelf and does not look at orders, so the last piece could be sold while an online order waits for it. Off by default: **Say at the Till When an Order Waits for the Goods**, in **Bridge Dispatch Settings**. Then, when the cashier goes to payment, a message names each product of the sale of which the shelf does not hold enough for the sale and for the orders that wait: submitted Sales Orders, and online orders whose Sales Order is a draft or not made yet. It is only said. The sale can go on, because the customer has the goods in hand, and a fault in the check never stops a sale.

`till_warning.py`; tests: `TestTheTillSaysWhatOrdersWaitFor` in `tests/test_stock.py`.
