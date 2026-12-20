# Sales channels and the shop's cost centre

Frank's decision of 19 December 2026 (Claude Doc "Sales channel vs shop: how to track both in ERPNext"; agreed by the Medusa and Matlao teams).

Every sale line answers four questions, each in its own ERPNext field:

| Question | Field | From |
|---|---|---|
| Which legal business sells? | Company | The order |
| Which shop or business earns it? | **Cost Center** | The Item's Selling Cost Center (Item Defaults) for that company |
| Where did the customer place the order? | **Sales Channel** (accounting dimension) | The till's POS Profile, the store's connection, or staff at the desk |
| Where did the goods come from? | Warehouse | The till or the store location |

A paint tin is Paint Shop income on every channel. The channel is never a cost centre. "Matlao app" the channel and Matlao the business (a cost centre of Consolidated Businesses) are different: a paint tin bought in the Matlao app is Paint Shop income tagged "Matlao app". Fees Matlao charges CETECH are a CETECH cost tagged "Matlao app".

The channels: **Shop till, Desk, CETECH web store, Matlao app, CETECH Woo**. A channel is a storefront, never a platform (Frank, 20 Dec 2026): the first WooCommerce shop is CETECH Woo, and each WooCommerce or Medusa storefront added later gets a channel of its own. The site's set-up renames a "WooCommerce" channel of the first run to CETECH Woo. A name cannot otherwise be changed once used. The platform and the platform's order number are separate fields: `docs/ORDER_TAGS.md`.

## What the store app does

- **Cost centre** (`channels.py`, `line_cost_centres`, `item_cost_centres`): each line of a draft Sales Order takes its Item's Selling Cost Center for the order's company, when that is a cost centre of the company and not a group. The connection's Cost Center for Orders (WooCommerce) or the Medusa location's `erpnext_cost_center` is only the fallback, for a line whose Item names none, and goes on the order and its delivery and tax rows, which belong to no one shop. Until the Items have their Selling Cost Center, lines fall back as before.
- **Sales Channel** (`channels.py`, `tag_draft`): new record type **Sales Channel**. On the Store Connection, **Sales Channel** (the store's channel) and, for a Medusa store, **Sales Channel for Each Medusa Sales Channel** (child record type Bridge Medusa Channel: Medusa's sales channel id `sc_...`, and the Sales Channel). A Medusa order takes the line for its own `sales_channel_id`, else the connection's Sales Channel. The draft carries it on the order, each line and each delivery and tax row; ERPNext carries it on to the Delivery Note, Sales Invoice and ledger.
- Nothing is written until ERPNext's accounting dimension on Sales Channel is made and switched on. The store app never makes it: the site's set-up does (CETECH-ERPNext `erpnext/bridge/sales_channels.py`), as for Sales Region.

## What the site's set-up does (CETECH-ERPNext)

The Sales Channel records, the accounting dimension, "Shop till" on each till's POS Profile, and, only after a one-week trial on staging (Frank, 19 Dec), an Accounting Dimension Filter that makes the tag mandatory on the sales income accounts.

## Reports

Profit and Loss Statement, "Group by Dimension" Sales Channel, for a column per channel; filtered on a cost centre for one shop. Profitability Analysis "Based On" Accounting Dimension. Gross Profit groups by Cost Center (per shop), not by a custom dimension.

Tests: `tests/test_sales_channel.py`.
