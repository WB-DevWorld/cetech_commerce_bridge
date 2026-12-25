# Shop contract: what a Medusa shop gets from the Bridge, and what it must give

For the team that builds a shop on Medusa (Matlao, the CETECH Next.js shop, or a later brand). This page is the short contract; the detail is in `docs/MEDUSA.md`, and the code is the final word. Acceptance cases for a new shop: `docs/quality/SHOP_ACCEPTANCE.md`.

A change to anything below is a pull request that changes this page, the code and its tests together. `cetech_commerce_bridge/tests/test_shop_contract.py` checks that every file this page names exists.

## Who decides what

| Thing | Decided in | The shop |
| --- | --- | --- |
| Product identity, codes (PIM- and older CT-), approval, words, pictures, SEO, words per place (D37) | The PIM | Shows them; never edits them |
| Where a product may be sold (D33: upstream says yes or no, a shop may only hide) | The PIM, per sales surface, through the Medusa sales channel | Keeps the channel's rule at the cart |
| Prices, price lists, quotations, customer contracts, price floors (D34) | ERPNext, with the PIM's pricing module | Shows the price it was sent; never decides a price |
| Stock | ERPNext | Shows the figure it was sent |
| Tax (VAT, NHIL, GETFund) | ERPNext company tax | Sends tax lines by code |
| Seller of record online | Consolidated Businesses (ADR-0011). Once several sellers are switched on (ADR-0014): the seller named for the shop and currency | Every order line belongs to its seller |
| Delivery price | The delivery engine (planned) | Shows the engine's quote |
| Layout, design, cart, checkout, payment page, accounts, editorial pages | The shop team | Owns them |

## What the shop receives

- **Products** from the PIM's approved listings, one Medusa product per PIM product, one variant per Item, with company, owner, channels, words, pictures, documents and words per place: `docs/MEDUSA.md`, section Products; code `cetech_commerce_bridge/medusa/products.py`.
- **Prices** in cedis from the store's price list, for the Item's own unit: same section.
- **Stock** every hour, and within about two minutes for Items that moved: `docs/MEDUSA.md`, section Stock; code `cetech_commerce_bridge/medusa/stock.py`.
- **Delivered** goes back as a fulfilment when that tick is on: code `cetech_commerce_bridge/medusa/fulfilment.py`.
- Nothing reaches a shop unless its instance is Live, its key is Read and Write, and Sending to This Store Is Allowed is ticked (AGENTS.md rule 1).

## What the shop must give

The Bridge reads orders and never writes them (code `cetech_commerce_bridge/medusa/orders.py`). For an order to become a draft Sales Order without a person, it needs:

- each line's SKU equal to an ERPNext Item code or a PIM code;
- a payment Medusa holds: captured, or authorised with Medusa's manual payment; a Paystack payment carries its reference;
- the amount captured covering the order total (less goes to a person);
- the order's currency equal to the currency its company keeps its books in (another goes to a person), and the payment recorded in the order's currency, also when the card is charged in cedis for a dollar order;
- tax lines by code (VAT, NHIL, GETFund): code `cetech_commerce_bridge/medusa/tax_lines.py`;
- a delivery choice named "Same-day ..." or "Next-day ..." when a day is promised: code `cetech_commerce_bridge/medusa/promise.py`;
- the line's owner in `metadata.owner` where the shop keeps it: code `cetech_commerce_bridge/medusa/owners.py`;
- once several sellers are switched on, the seller in the line's `metadata.cetech_seller` (its short word, or `{"company", "company_name"}`), written by the server (optional; a difference goes to a person): code `cetech_commerce_bridge/medusa/sellers.py`;
- a sales channel that has its own line on the connection, so orders are tagged by shop: code `cetech_commerce_bridge/channels.py`.

## Setting up a new shop

1. A PIM Sales Surface for the shop (kind Web Store or Marketplace) on the Medusa External Instance.
2. On the Store Connection: a line under Which Company Each Sales Surface Sells For (Consolidated Businesses), and a line under Sales Channel for Each Medusa Sales Channel naming the shop's `sc_...` id and its surface under What May Be Sold Here. Ids differ between staging and production.
3. A row in the CONNECTIONS.md of CETECH-ERPNext (its docs folder) before anything is switched on (AGENTS.md rule 3).
4. The acceptance cases in `docs/quality/SHOP_ACCEPTANCE.md` that the Bridge owns are run on staging first.

## Several sellers of one product (built, switched off)

One product, one web address, one variant for each SKU, with one price for each currency. Each variant's `metadata.cetech_sellers` names the seller by sales channel and currency; an empty object, or no field, means the product has the one seller in `metadata.company`. The form, and what a shop has to do first, are in `docs/MEDUSA.md`, section Several companies selling the same product. Off on every store until it has been tried on staging.

## Not in the contract yet

Planned after the 26 December 2026 launch, each behind its own switch that starts off. Until then the shop must not rely on them.

| Need | Today |
| --- | --- |
| Wholesale prices per customer group, with before-VAT lists raised by VAT for a shop showing prices with VAT | One price list per store |
| More than one delivery address in one order | One delivery address per order |
| Packs of several units, and packed sizes and weights | Packs are left out |
| Orders in another currency settled without a person | They go to a person |
| Delivery charge from the delivery engine's quote | The charge the shop put on the order |
| A price answer for quotations and customer contracts | Price list only |

## Assumed answers behind this page

Frank approved the 22 December 2026 assessment in general on 23 December 2026. These recommended answers are assumed until he corrects one: exceptional prices and floors stay in ERPNext with the PIM's pricing module; loyalty uses ERPNext's own Loyalty Program first; connected delivery builds on the existing delivery engine core; the shop has its own subdomain; the shop is built by a shop team outside this repository; checkout is in cedis only at first.
