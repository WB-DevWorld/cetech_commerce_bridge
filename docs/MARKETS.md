# Markets

A **market** is the country and the currency stores sell in, with what those stores use in ERPNext: the company whose draft Sales Orders their orders become, the warehouses, the price lists and the tax. Several stores can belong to one market. A market is not a store and not a currency: the source documents name Ghana, Nigeria, Togo, Benin and Côte d'Ivoire.

Built on 28 November 2026 for feature 5 of the Commerce Bridge brief. **Switched off until a person chooses a market on a Store Connection.** A store with no market goes on exactly as before, with the choices on its own connection.

## A market

**Markets** (`Bridge Market`), made by a System Manager. PIM Managers and Sales Managers may read them.

**ERPNext's own permissions.** A System Manager alone cannot pick a price list, a warehouse, an account or a tax template in these boxes: ERPNext lets only some of its own roles read or pick those records, and System Manager is not one of them (the box answers "Insufficient Permission for Price List", say). The person who sets them up also needs ERPNext's **Sales User** role, which covers all five; **Accounts User** also does. Read in ERPNext's own permissions (16.51.1, on the laptop) on 30 November 2026.

| Box | What it is |
| --- | --- |
| Market Name | For example Ghana |
| Country | The market's country |
| Sales Region | Optional: where the market's sales are made, for revenue, cost and profit per place in ERPNext's accounts (see Sales Region below). Empty by default |
| Currency | What its stores sell in. The store's main currency, the company's accounts and the price lists have to be in it too. A new market's Currency starts empty, so that a person chooses it (the site's own default currency is not filled in) |
| Language | English or French (kept as Frappe's codes `en` and `fr`; the page shows the names): what the market's stores show their customers. Kept for sending products; nothing uses it yet |
| Company for Orders | The company whose draft Sales Orders the stores' orders become. Its accounts have to be kept in the market's currency |
| Warehouse for Order Lines | A warehouse of that company |
| Sales Tax Template | A template of that company (see Tax below). Optional |
| Account for Delivery Charges, Account for Other Charges, Account for Tax | Accounts of that company, for a delivery charge, a fee that a WooCommerce shop's plugin added, and a tax the store charged. Optional; without one, an order with that charge waits for a person |
| Item for a Charge on Its Own | An Item that is sold and not kept in stock, such as Delivery fee: an order of a WooCommerce shop that holds a charge and no goods is booked under it. Optional; without one, such an order waits for a person |
| Warehouses Whose Stock the Stores Show | Warehouses of that company |
| Price List for the Store's Prices | A selling price list in the market's currency. It also fills the Selling Price List of the draft Sales Orders |
| Price List for Sale Prices | Optional: a second selling price list in the market's currency, as on a Store Connection (`docs/PRICES.md`) |

When a market is saved, it is refused, with what to do, if: its company's accounts are kept in another currency; a price list is not for selling, or in another currency; the sale list is the same as the normal one; a warehouse, account or template is not of its company; or its currency is changed while a store of it sells in another. While a store of the market has another main currency (a connection test can find that after the store was given the market), any save of the market is refused (unless the store is only read), naming the store and saying what to do: a System Manager chooses a market in that currency for the store on its Store Connection, or empties its Market box. Messages name a store by its name, not its code.

What an order or a price waits for names who acts: Sales staff can neither open a Store Connection nor change a market, so the message says a System Manager chooses the market, the company or the price list, and a System Manager or PIM Manager presses Test the connection.

The stores that belong to a market are listed under Connections on its form (Stores): the Store Connections that name it.

## A store in a market

On the store's **Store Connection**, in the section **Market** at the end, a System Manager chooses the **Market**. From then on the store uses the market's company, warehouses, accounts, price lists and tax, and **none of the connection's own** choices for these, which are kept but not used. Leave Market empty to go back to them.

**The Store's Main Currency**, beside it, is read each time the connection is tested, from the store's own settings: the currency its prices are kept in. A currency switcher at a store shows prices, and takes payment, in other currencies too. On the staging shop (WOOCS 1.5.7.1, USD main, GHS beside it) the switcher also changes the currency the store's status reports to the store app, to GHS, while the shop keeps its prices in USD. That is why the market is checked against the main currency and not the reported one. The connection's Store Currency still shows the reported one. Read on 28 and 30 November: `training.cetechbpa.com` sells in GHS only; `training.flairoc.com` is GHS main with USD beside it, so its status and its setting both say GHS, and an order paid there in USD would wait.

A connection can name a market only in its store's main currency, when that is known. **A store that is only read is the exception** (Sending to This Store Is Allowed is unticked; since 27 December 2026): it may keep its prices in one currency and have a market in another, for a shop that keeps its prices in dollars and lets customers in Ghana pay in cedis. An order says in which currency it was paid, on every amount, so the orders paid in the market's currency become draft Sales Orders with the market's company and tax, and any other waits for a person. A price does not say its currency, so nothing is worked out for such a store, and sending cannot be allowed while it has that market.

## The currencies must agree

Nothing is converted. A store with a market is used only while these are one currency: the store's main currency, the market's currency, its company's currency, and its price lists' currency. When they are not, the store stops for a person, saying why:

| What does not agree | What happens |
| --- | --- |
| The store's main currency is not yet known | Its orders wait for a person, and no stock figure or price is worked out: "Press Test the connection" |
| The store's main currency is not the market's (a USD store in a GHS market) | The same, saying both currencies: choose a market in the store's currency. For a store that is only read, only an order paid in another currency than the market's waits |
| The market's company, or one of its price lists, is in another currency (changed after the market was saved) | The same, naming the company or the list |
| An order paid in another currency than the market's (a customer who paid in GHS through the switcher, at a USD store in a USD market) | That order waits for a person: check it at the store, make its Sales Order by hand if it is a sale for ERPNext, then press Dealt With by Hand |

An order that waited can be tried again from its page (Make its draft Sales Order) once its cause is put right. The stock and price notes on the connection say what stopped them.

How an order paid in the second currency arrives, read in the switcher's code on the staging shop: its `currency` is the one paid in, every amount (each line, delivery, tax, the total) is in that currency, converted by the switcher at checkout, and `meta_data` holds the switcher's `_woocs_order_rate`, `_woocs_order_base_currency` and `_woocs_order_currency_changed_mannualy`. On 28 November no order on the staging shop was in USD or carried those fields: all 14,823 are in GHS, from before the switcher.

## Tax

When the store charged tax itself, it goes to the market's Account for Tax as the store charged it, as before. When the store charged none and the market names a **Sales Tax Template**, the draft Sales Order names the template and takes its rows, and ERPNext works out the tax from them. The store's total is never changed: with a template whose tax is included in the price, the total stays the store's; with one that adds tax on top, the draft is kept and the order waits for a person, saying both totals. Which template a market uses, and whether its tax is included in the price, is for the owner and the ERPNext set-up to decide.

Three more cases (31 December 2026):

| The shop | What its orders get |
| --- | --- |
| A connection without a market | The one template of its company that has the tax inside the price, the same that the company's tills use. None, or more than one: no tax |
| A market whose Sales Tax Template is empty | No tax. Saving the market says so, and names the company's template with the tax inside the price |
| The template is switched off | No tax, and the order gets its draft as usual. This is how a company's sales tax is switched off (CETECH-ERPNext `erpnext/tax/README.md`) |

The **Tax** box on the store's order holds only a tax that the shop charged on top of its prices. It says 0.00 when the prices hold the tax already: look under Taxes on the Sales Order. The delivery charge and other charges stand on the draft as the shop charged them, and no tax is taken out of them.

## The Ghana market at go-live

Frank answered on 5 December 2026 (question 16 of the store app's questions, input lines B12 and B13): the company the ERPNext set-up made, in GHS; Standard Selling; the shop's dispatch warehouse for order lines and its selling warehouses for stock; the Ghana tax template with tax included in the price; a new Delivery Income account. `dev/go_live/ghana_setup.py` makes the market Ghana from these on the new site, with the account when it is missing, of ERPNext's Account Type Chargeable so that staff are offered it for a delivery charge added by hand to a Sales Order (question 43). It also makes the Sales Region Ghana, names it on the market, and makes the Sales Region tag in ERPNext's accounts (question 19, Sales Region above). Of what exists it changes only that account's Account Type, a wholesale group's Default Price List and the market's Sales Region, each only when it is empty; it is run on the server, dry run first. Which warehouses is not decided: they wait for Frank's answers to questions 37 to 42, and `--apply` refuses until both are named on the command line. Its README lists the names, the ones still to confirm (the warehouses, the Account for Tax, the sale price list), and the steps for the day of the swap.

## Sales Region: revenue, cost and profit for each place

Frank's answer to question 19 (5 December 2026): one ERPNext company for each country where CETECH registers a business; and for the Ghana company that sells everywhere, a way to see revenue, cost and profit for each place a sale is made. The plan of that day (`Claude outputs/commerce_bridge_plan_2026-12-03/08_FRANK_ANSWERS_5_DEC_PLAN.md`, section 1): keep one company, keep the cost centres as the shops, and add one ERPNext **accounting dimension** for the place, a tag ERPNext writes on every ledger line beside the cost centre. Built on 6 December 2026. **Switched off until a market names a region.**

- **Sales Regions** (`Sales Region`, Shops > Sales Regions in the menu): one record for each place a sale is made, such as Ghana, Nigeria or Togo. A region is not where the goods are kept (that is the warehouse) and not the shop that earns the sale (that is the cost centre). Its name cannot be changed once saved, because ERPNext keeps it on every entry that carries it. A System Manager adds and changes them. PIM Managers and Sales Managers, who open the markets, may read them. Sales Users, Accounts Managers, Accounts Users, Purchase Users and Stock Users may pick one in a box, without opening the list: reading them would give accountants the store app's tile (`permissions.MENU_RECORD_TYPES`), and a Sales User's menu would change. Its markets are listed under Connections on its form.
- **The tag in ERPNext's accounts** is an accounting dimension on Sales Region, named Sales Region. Making it adds a Sales Region box to ERPNext's record types that carry dimensions (53 in ERPNext 16.51.1 alone, 66 with the apps of the suite's image: Sales Order and its lines, Sales Taxes and Charges, Delivery Note, Sales Invoice, Purchase Invoice, Journal Entry, Payment Entry, the ledger and others; its hook `accounting_dimension_doctypes`). That is the site's set-up, so the store app never makes it on install or migrate: the go-live set-up does it, on purpose (`dev/go_live/README.md`). It is required on no entry and has no default: a till sale, a purchase or a cost is tagged only when staff choose a region. Whether it becomes required for profit and loss entries is Frank's choice, once the till and purchase entries have been tried with it.
- **On each market**, the **Sales Region** box names its region. A System Manager chooses it.
- **What the store app writes.** For a store whose market names a region, every draft Sales Order the store app makes carries it: on the order, on each line, and on each delivery and tax row (the store's own delivery and tax charges, and the rows of the market's tax template). ERPNext fills a dimension's default only on its own screen, never on a record made by code, so the store app fills it itself.
- **Switched off.** Nothing is written, and nothing fails, for a store with no market, for a market with no Sales Region, while the tag is not made on the site or is switched off in ERPNext, and on a table ERPNext has not given the box yet (it adds them one by one, in the background, after the tag is made).
- **No ledger record.** The store app fills the tag only on the drafts it already makes. From the draft ERPNext carries it itself: its own mapping copies it to a Delivery Note or a Sales Invoice made from the order (tested), and their ledger lines take it from them. The store app makes a draft Delivery Note only through that mapping (`docs/DELIVERY.md`), and no invoice or payment.
- A region named on a market later tags only the drafts made after it; drafts already made keep what they have.

For profit per place ERPNext's Profit and Loss report then has a column per Sales Region ("Group by" the dimension), and its Profitability Analysis can be based on it. The cost of the goods follows the Delivery Note lines; direct costs (couriers abroad, customs, payment fees, advertising for one country) are tagged by staff when they enter them; shared costs stay untagged. That report, other currencies and the export tax template are not part of this (the plan's section 1, steps 2 to 4).

## Not yet

- Language does nothing yet: sending products in French needs a store plan in French.
- A market whose currency is not its company's (a store in another country booked by one company) is refused: the store app converts nothing.
- A store with no market is not checked for currency: an order in another currency than the store's still becomes a draft in that currency, as before.

## For whoever builds on it

`markets.py`: `store_values(store, fields=None, as_dict=False)` gives a store's settings in the shape of `frappe.db.get_value` on its connection, from its market when it has one (its `sales_region` too, None for a store with no market); `market_problem(store)` says why a store's market cannot be used; `order_problem(order)` adds the order's own currency; `market_tax(settings, order, taxes)` gives what the market adds to a draft Sales Order's taxes. `woocommerce/orders.py`, `stock.py` and `prices.py` call them. `regions.py`: `tag_field()` names the box of the accounting dimension on Sales Region, or None when it is not made or is switched off; `tag_draft(sales_order, region)` puts the region on a draft Sales Order before it is first saved, on each table ERPNext has given the box. Tests: `tests/test_markets.py`, two markets in two test companies, stand-in stores and orders; `tests/test_sales_region.py`, with and without the tag, a market with and without a region.
