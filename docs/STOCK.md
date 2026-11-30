# Stock to the store

From 0.8.0, on Frank's choice of 20 November 2026: the store shows **what may be sold**. One way only, from ERPNext to the store. ERPNext is read, never changed.

## The figure

For each product the store has (the PIM keeps the store's number for it):

- the stock on hand in the warehouses chosen on the store's connection,
- less what Sales Orders have reserved (ERPNext's Bin: actual less reserved),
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

1. choose the **Warehouses Whose Stock the Store Shows**;
2. tick **Send Stock Figures to This Store**.

Every hour the figures are worked out; one that differs from the last one listed goes on the send list (`stock.level.save`). A newer figure takes the place of one that has not gone yet. **Sending stock figures now**, under Sending on the connection, works them out at once. The connection shows when they were last worked out, and what was found.

The figures go only while sending to the store is allowed, like a product: the store Live, a key made for Read and Write, and Sending to This Store Is Allowed (`docs/SENDING_PRODUCTS.md`). Until then they wait on the send list, and only the newest for each product will go.

## What the store is told

`manage_stock: true` and `stock_quantity`, for that product or choice, and nothing else. The answer is read: the change says what the store shows. A product the store no longer has stops for a person.

## For whoever builds on it

`woocommerce/stock.py`: `queue_due_stores` (hourly), `send_stock_now`, `queue_stock`, `may_be_sold`, `store_records`, `item_of`. Tests: `tests/test_stock.py`; the tests make their own company (`tests/erp.py`).
