# Order tags, and each business seeing its own online orders

Frank, 20 Dec 2026: "is it clear which storefront and commerce platform each order is coming from? its vital that you mark or tag them well", then "I think your suggestion is good ... use CETECH Woo ... there will be several other woocommerce storefront connected later" and "yes go ahead". ADR-0011 in CETECH-ERPNext: the shop (Consolidated Businesses) sells everything; the businesses supply it.

## Three tags on every order

| Tag | Field | Values | Filled by |
| --- | --- | --- | --- |
| Storefront | **Sales Channel** (accounting dimension, `channels.py`) | Shop till, Desk, CETECH web store, Matlao app, CETECH Woo, and one per WooCommerce or Medusa storefront added later | the till's POS Profile; each WooCommerce connection's Sales Channel; each Medusa sales channel's line on its connection |
| Commerce platform | **Commerce platform** (`commerce_platform`) | ERPNext till, ERPNext desk, Medusa, WooCommerce | the store app: Medusa or WooCommerce on the drafts it makes; on anything else ERPNext till for a till sale, ERPNext desk otherwise (`order_tags.fill_platform`) |
| Store order number | **Store order number** (`store_order_number`) | the platform's own number (Medusa's display number, WooCommerce's order number) | the store app, on its drafts |

On Sales Order, Delivery Note, Sales Invoice, POS Invoice, Payment Entry, Purchase Order, Purchase Receipt and Purchase Invoice. ERPNext copies both fields when it makes one document from another; a Payment Entry takes them from the first document it pays. Both fields, and the Company box below, are made by the site's set-up (CETECH-ERPNext `erpnext/bridge/order_tags.py`); until then nothing is written. A new storefront needs no code: a Sales Channel record and its line on the connection.

## Each business and its online orders

The shop sells every online order as one Sales Order. Each supplying business chooses, on its **Company** form, the box **Supplies the shop per online order** (off). The help text under the box says the same:

- **Ticked**: the business keeps the stock for its online sales and delivers to the shop itself. When the shop's Sales Order is submitted, the store app (`supply_orders.py`) makes, for that business's lines only: the shop's **Purchase Order** to the business's internal Supplier, priced from "Shop transfer (before VAT)", with the shop's input VAT from the internal Tax Rule, submitted; and from it, by ERPNext's inter-company step, a **draft Sales Order** in the business's company with the same tags. The business checks and submits it, delivers to the shop and invoices it; the shop's Purchase Invoice follows from that invoice.
- **Not ticked**: the shop sells the goods from its own shelf (goods it has already bought). No order is sent.

Either way a sale is invoiced to the shop only once. The shop's Sales Order says which it was, for every business on it, in its activity: "KingSales supplies this order ...: the shop's Purchase Order ...; KingSales's draft Sales Order ... waits for KingSales to check, submit, deliver to the shop and invoice", or "KingSales's goods on this order come from the shop's own shelf: ... is not ticked on KingSales. KingSales is not sent an order; it sees this sale in its report Shop Sales of Our Goods." A business already ordered from for a Sales Order is not ordered from again. Nothing here stops a submit: a failure is noted on the Sales Order and in the Error Log.

## Report: Shop Sales of Our Goods

For a business, from its own company: every submitted Sales Invoice line of another company whose Item's Owning business is this business, at the till and online, returns negative; with storefront, platform, store order number, the shop's price before VAT and "due to us" at today's "Shop transfer (before VAT)" price. A line above the report says whether the business's box is ticked and what that means. Only that business's lines; no customer. Someone may read it only for a company they may open (User Permissions on Company); roles Accounts User or Manager, Sales User or Manager, System Manager. For reading only: the invoices between the business and the shop are what is owed.

## Tried

Throwaway ERPNext 16 site, 20 Dec 2026, with Consolidated Businesses and KingSales (PAINT TIN owned by KingSales, transfer price 194.00): a Medusa-tagged shop Sales Order for 2 tins and a shop box, submitted, made the shop's Purchase Order (388.00 + 77.60 = 465.60, submitted) and KingSales's draft Sales Order (2 × 194.00, Stores of KingSales, 465.60), both tagged Medusa and the order number; the same submit again made nothing more; the shop's Delivery Note, Sales Invoice and Payment Entry kept both tags; a desk invoice said ERPNext desk. Box not ticked: no order, the note says why. The report showed KingSales's lines and its line on top; a clerk limited to FLAIROC was refused KingSales's report. Tests: `test_order_tags`.
