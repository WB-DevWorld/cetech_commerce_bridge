# A Medusa store

First slice, 14 December 2026, on branch `feat/medusa-adapter`. A draft for Frank's word: rule 2 says a sender needs it. Nothing here is switched on by itself.

A Medusa store is a second kind of store next to WooCommerce, in its own folder, `cetech_commerce_bridge/medusa/`. It does four things:

1. **Test the connection**: reads only.
2. **Stock figures**: what ERPNext says may be sold goes, through the send list, as the stock at each Medusa stock location.
3. **Orders**: paid Medusa orders are read into Store Orders and made into **draft** Sales Orders, one for each ERPNext company.

4. **Products** (18 December 2026, off by default): what the PIM approved for the store's sales surfaces, with ERPNext's prices, in the right company and sales channels. See "Products" below.

5. **Comparison** (23 December 2026): what customers see at the store, held against what was sent. See "Comparing with the store" below.

It does not take products in: that stays WooCommerce's for now.

## Setting a store up

1. **PIM External System.** Choose the kind **Medusa** (offered through the hook `pim_store_systems`).
2. **PIM External Instance.** Base URL is the Medusa server's address, such as `https://shop-api.example.com`. The store app takes only an https address, with one exception: `http://localhost`, `http://127.0.0.1` or `http://[::1]`, for a Medusa on the same machine, where the key never leaves it. Outbound Mode stays Disabled until stock may go.
3. **Bridge Store Connection** for that instance. **Kind of Store** fills itself in (`medusa`). A System Manager pastes a Medusa **secret API key** into **Medusa Secret API Key**: in Medusa's admin, Settings, Secret API Keys. It starts `sk_`. A publishable key (`pk_`) is refused. The WooCommerce key boxes are hidden for a Medusa store.
4. **Test the connection.** It reads the regions (their currency), the number of products and the stock locations, and says how many locations name an ERPNext company and warehouse that can be used. It changes nothing at the store.
5. **One line for each Medusa sales channel**, under **Sales Channel for Each Medusa Sales Channel**, in every environment: today "Matlao shop" and "CETECH Next.js shop". The `sc_...` ids differ between staging and production, so each connection gets its own. Without a line, an order takes the connection's own Sales Channel and both storefronts are tagged the same (the Medusa team's reply of 21 Dec 2026). On the Matlao shop line, **What May Be Sold Here** names the PIM sales surface "Matlao app" (kind Marketplace, on this store's External Instance), so the channel holds only what the PIM allows there. Medusa's Matlao cart then refuses a product taken out of the channel ("Not sold in this shop", CETECH_Medusa PR 18). It does not check again once the customer has paid, so for those few minutes Matlao's own hide switch covers it.

The key is sent as HTTP Basic: the key is the user name, and the password is empty. Medusa 2.24 accepted it like that and also raw. The key is kept in Frappe's encrypted password store and read at the moment of each request. It never goes into a log, an error or a record.

## Which company each stock location is

This is decided by each Medusa stock location's own **metadata**, which the shop's administrator keeps at Medusa:

| Key | What it is |
|-----|------------|
| `erpnext_company` | The ERPNext Company that sells from this location |
| `erpnext_warehouse` | The ERPNext Warehouse whose stock it shows and its order lines come from |
| `erpnext_cost_center` | The fallback Cost Center: on a line whose Item has no Selling Cost Center for that company, and on the delivery and tax rows. Each other line takes its Item's shop or business (`docs/SALES_CHANNELS.md`) |
| `erpnext_tax_account` | Optional: the account for the tax charge on that company's drafts |
| `erpnext_delivery_account` | Optional: the account for the delivery charge |
| `company` | A short word (`cetech`, `consolidated`), the same as a product's own `company` metadata |

A location is used only when the company exists, and when its warehouse, its cost centre and its accounts belong to that company. A location that fails this is left aside, and the connection test and the stock note say why.

## Stock

- Every hour, for each Medusa store that has **Send Stock Figures to This Store** ticked, the store app reads Medusa's inventory items with their stock levels. **Send stock figures now** on the connection does the same at once.
- **Within about two minutes** (risk R2 of the 21 Dec 2026 review: an hourly figure lets the shop sell what the till sold in the meantime). The round of every minute that works out WooCommerce figures for the Items whose stock moved or were sold (`docs/STOCK.md`) does the same for every Medusa store that sends stock. It reads from Medusa only those Items' inventory items, one by one (`GET /admin/inventory-items/<id>`), at most 100 a minute for each store; the rest wait for the next minute. Which inventory item is which Item is kept for half an hour from the last full reading; when it is not kept, the round reads the store whole once. A minute's round writes no note on the connection unless the store could not be read. Should a note be lost, the hourly round finds the change anyway.
- **The figure** (Frank, 17 December 2026: "the figure with its own orders added back, buffer 2 per item"), for each level at a usable location, in the location's warehouse:
  on hand, less what submitted Sales Orders reserve, less batches past their expiry date, less what is sold but not yet booked in ERPNext (open web orders of every store, this Medusa store's included, and open till sales, as for WooCommerce), plus what Medusa itself holds for its own orders at that location (the level's `reserved_quantity`), less 2, never below nought. A family named in **Units Kept Back by Family** on the connection keeps that many back instead of 2; 0 keeps none back.
  Medusa takes its own reservations off the figure by itself, so a customer can buy what ERPNext has free, less the 2, and no order is counted twice.
- **Medusa's orders count for every store.** A Medusa order whose Sales Order is not submitted yet (none, or a draft) holds its units in its part's warehouse, while Medusa has not cancelled, archived, refunded or sent it all (`medusa/orders.py`, `open_orders`). A WooCommerce store selling from the same warehouse sees less by that much.
- An item is the ERPNext Item whose code is the Medusa SKU, or the Item of the PIM SKU whose PIM code it is.
- Only a figure that differs from the last one, or from what the store holds, goes on the send list (`stock.level.save`, one line for each item and location). A newer figure takes the place of one that has not gone yet.
- The sender sets the level's `stocked_quantity`. Medusa takes its own online reservations off that figure by itself (`available_quantity`). The answer is read back, and the attempt says what the store now holds.
- **Locks.** Nothing goes unless three things hold, the same as for WooCommerce: the instance is Live, the key is Read and Write, and a System Manager ticked Sending to This Store Is Allowed. The send list says which one is missing. All three are off by default.
- The store app never creates a stock level, an item or a product at Medusa, and never deletes anything. A level Medusa does not have is refused, and the attempt says that the shop's administrator adds it.

**Delivered goes back as a fulfilment** (17 December 2026, off by default). With **Tell the Store When an Order Is Delivered** ticked on the Medusa store's connection, each Delivery Note a person submits against a Sales Order made from a Medusa store order puts one change on the send list (`order.fulfillment.create`): the Delivery Note's items, as the order's lines (in turn, up to what each still has to send), fulfilled at the stock location the part was sold from. Medusa then lets go of its reservation, so the figure above no longer adds it back. The Delivery Note's name goes in the fulfilment's metadata, and the sender reads the order first: a second try never fulfils twice. Items the order's lines do not account for are left out, with a comment on the store order. A Delivery Note cancelled before its change has gone takes it back; after, a comment asks a person to cancel the fulfilment in Medusa. Nothing is ever cancelled or deleted at Medusa by the store app. Medusa may email the customer about the fulfilment, as its own settings say.

**A part of a line, with the rest of the stock promised.** Medusa 2.24 lowers the stock before it lets go of the order's hold, so it answers 400 "not enough stock" to a part delivery when less unsold stock is left than was delivered, also to a person at its own screen (tried 24 Dec 2026; 2.24.3 has the same code). After that refusal only, the store app raises the level by what was delivered, fulfils the order, and puts the level to what is left, or back as it was when anything goes wrong. For that moment the shop could sell the raised units (`_fulfil_part` in `medusa/sender.py`).

Until that tick is on, mark orders fulfilled in Medusa by hand once they are delivered: an order delivered in ERPNext but not fulfilled at Medusa is added back while ERPNext no longer holds it.

## Orders

- **Bring in orders (read only)** and the hourly reading (**Read Orders Every Hour**) read the orders placed from the connection's **Only Orders Placed From** day, as for WooCommerce. Without that day, nothing is read. With **Read Orders Every Five Minutes** ticked as well, the orders of the last three days are read every five minutes, and every order since that day once an hour. On the connection, **Orders Last Looked At** moves with each of these readings; **Orders Read Until** only with the one of every hour.
- **One Store Order for each company.** Each line belongs to the company of the stock location Medusa reserved it at. A line with no reservation goes to the company its product names in its metadata (`company`), at that company's location. Delivery goes with the company whose location the shipping option sends from. When that cannot be told and the order has one company, it goes to that company. A Store Order is named `<store>-o-<Medusa order id>-<company abbreviation>`. Reading again brings it up to date and never makes a second one.
- **Make draft Sales Orders** makes one draft for each waiting Store Order:
  - Only a paid order is made: payment status `captured`, or `authorized` with Medusa's manual payment (`pp_system_default`), which leaves an order authorized. Any other payment only authorized waits, and its units stay held: manual Mobile Money (`pp_momo_momo`, titled "Momo") is authorized when the order is placed and captured when the shop's staff have seen the money. While it waits the order is on the list **Orders that wait for their money** of Orders and Shops (`waiting_money.py`), which says to look for the money and to confirm or refuse it in the store's own admin. Once Medusa says it is captured, the next reading makes the draft; once it is refused or runs out, the order is Not for ERPNext and nothing says any more that it waits.
  - An order of services only (no stock item, no bundle, no delivery), such as a Matlao plan, gets a draft with **Skip Delivery Note** ticked: once invoiced it is Completed and waits for no Delivery Note. Its product names the selling company (`metadata.company`); it needs no stock location, sales surface or address.
  - An unpaid order waits.
  - A cancelled or refunded order is not for ERPNext.
  - An order cancelled after its draft was made waits for a person. So does one Medusa refunded in part, or whose total Medusa changed, after its draft was made: the Store Order says what changed, and waits until a person presses **The payment is right**.
  - Each line keeps the price the store accepted, before tax, with the location's warehouse and its Item's shop or business cost centre (the location's only when the Item names none). The order, each line and each row get the Sales Channel of the order's Medusa sales channel (`docs/SALES_CHANNELS.md`).
  - The Delivery Date is the day the delivery choice promised, worked out from when the order was paid (`medusa/promise.py`, Frank's rules of 23 Dec 2026): a choice whose name starts "Same-day", paid before 3 pm (before 1 pm when delivery was free), that day, else the next day with delivery; "Next-day", paid by 5 pm (the whole minute: 5:00:59 pm is in time), the day after, else the one after that, and where that day has no delivery the next day that has. Days with delivery are Monday to Saturday, without the closed days. The closed days are those of the company's Default Holiday List in ERPNext and those of the shop's own holiday list, which Medusa copies onto each Same-day and Next-day choice of the order (`metadata.cetech_delivery.closed`, agreed by all teams on 25 Dec 2026; each day as `{"date", "name"}` or as the plain date). A day is closed when either list closes it: for a shop connected to ERPNext the ERPNext admins have the final say (the owner, 26 Dec 2026), so "deliveries available: yes" at Medusa does not open a day that ERPNext's list closes; such a day is kept open on the page Company Settings. An order without the shop's list is counted with ERPNext's alone. The three times, the days of the week and closed days for one place are the company's settings, which a storefront, a location, a market or a country may keep differently (`docs/COMPANY_SETTINGS.md`); until a person writes one there, they are as said here. A day closed at the warehouse the goods leave from stays closed whatever a storefront says. Where ERPNext counts a later day than the shop's fixed words gave the customer, the draft's comment says so, with the day the customer read. Any other choice keeps the order's own day. None of this ever refuses or delays an order or a payment: it decides the Delivery Date and nothing else.
  - Tax and delivery go in as charges, to the location's accounts, or to the connection's when they belong to that company. With neither, the order waits for a person. The delivery charge takes the connection's **Delivery Cost Centre** when it is one of that company's (for the shop, "Fulfilment and delivery"); left empty, the location's cost centre, as every other charge.
  - Each tax is its own charge when the order carries Medusa's tax lines (see Tax lines below): VAT, NHIL and GETFund, each from the lines and delivery of that company's part by its `code`, summed and rounded once to the pesewa, half up, as Medusa shows the customer. Each goes to the account of the same row of the company's tax-inside-the-price template; a code the template does not have goes to the tax account above. An order read before it carried tax lines keeps one tax charge.
  - ERPNext rounds each line's net on its own. The pesewa or so between those nets and Medusa's rounded taxes goes on the company's Round Off account ("Rounding, to the total the customer paid"), so the draft's total is what the customer paid and each tax is what Medusa showed. More than five pesewas waits for a person.
  - The customer is found by email, or a new one is made with a contact.
  - The order's billing and delivery addresses (Medusa's `billing_address` and `shipping_address`: first line, town and country needed) become the customer's Addresses and go on the draft. An address the customer already has is used again when it is the same in everything a driver reads (`docs/ORDERS.md`). With a delivery address only (Matlao's checkout sends no billing address), it serves for both.
  - A payment that needs checking waits for a person, who presses **The payment is right**, as for WooCommerce: less captured than the order's total, part of it refunded, Paystack with no reference, a reference already on another order, or one payment paying the parts of two companies (unless one company takes the payments of that shop: One payment for several companies, below).
  - The reference is "Medusa order N, ABBR". One Medusa order can make two Sales Orders for the same customer, and ERPNext refuses two with the same reference.
  - If the draft's total differs from the store's, it waits for a person. The store's total is never changed.
  - **Whose goods each line is.** One Matlao basket is one Medusa order and one draft for the shop, whoever owns its goods (Frank, 21 Dec 2026). Matlao copies each product's owner onto the cart line (`metadata.owner`). The Item's **Owning business** stays the record: the orders to supplying businesses, the weekly settlement and the report Shop Sales of Our Goods follow it. A line that names another owner than its Item is noted on the draft (a comment), for a person to check the Item or the product at Medusa; the draft is still made.
- Nothing is submitted, paid, delivered or posted. The one exception, off until ticked: with **Submit a Paid Order by Itself**, a captured order whose draft is exactly the shop's order is submitted by the store app (`docs/ORDERS.md`, part 7). No payment is ever booked.

### Shipped and delivered

With **Tell the Store When an Order Is Delivered** ticked, each submitted Delivery Note becomes a fulfilment at Medusa (`medusa/fulfilment.py`). With **Tell the Store When an Order Ships and Arrives** ticked as well (`medusa/shipping_news.py`):

- a submitted ERPNext **Shipment** naming the Delivery Note marks that fulfilment shipped (`POST /admin/orders/<order>/fulfillments/<fulfilment>/shipments`), with a label when the Shipment has an AWB number and a web tracking address;
- the Shipment's **Tracking Status** set to Delivered, or a **Delivery Trip** stop for the note marked Visited, marks it delivered (`.../mark-as-delivered`).

Medusa itself sends the customer no message for any of this: it has no part that sends messages (Delivery Engine issue 285, 25 Dec 2026). A shop shows the status it reads. A Delivery Trip marks a fulfilment delivered only; it never marks it shipped, so "on its way" comes only from an ERPNext Shipment. The order is read first: what the store already shows is not sent again; a fulfilment not at the store yet is tried again in five minutes. A fulfilment cancelled at the store stops for a person. Nothing is cancelled at Medusa.

### Ready to collect and collected

With **Tell the Store When an Order Is Ready to Collect** ticked (D79, off by default; `medusa/collection.py`, `docs/ORDERS.md` part 6), for an order whose delivery choice is a pick-up, by the shop's own word or by a checked delivery set-up of the shop:

- a person's press of **Ready to Collect** on the store order makes one fulfilment of what is still to hand over (`POST /admin/orders/<order>/fulfillments`), at the location the part was sold from. Its metadata carries `cetech_ready_to_collect` (the store app's own mark, by which a second try sees it) and, when the shop keeps a last day, `cetech_collect_by` as YYYY-MM-DD (CETECH-ERPNext issue 204);
- the Delivery Note that hands the goods over makes no second fulfilment for them. When the Sales Order is then delivered in full, that fulfilment is marked delivered (`.../mark-as-delivered`), which Medusa shows as picked up.

The press is only offered for a submitted Sales Order, so that ERPNext holds the goods while Medusa lets go of them: what a customer can buy at Medusa stays what ERPNext has free less the buffer (the reasons are at the top of `medusa/collection.py`). A key that may not mark a fulfilment delivered (CETECH_Medusa answered 403 on 26 Dec 2026) leaves a plain refusal on the send list, saying to mark it picked up in Medusa by hand and then to press **Try again now**: the store app reads the order first, sees that it is done and sends nothing twice (tried at a real Medusa 2.24.3, 26 Dec 2026). The Delivery Note is never stopped. A fulfilment that a person makes in Medusa by hand is another matter: it does not carry the store app's mark, so the store app cannot know it, and a refusal at Ready to Collect says not to make one. Should it happen all the same: cancel the change on the send list, and mark the hand-over in Medusa by hand as well (not tried at a store). The send list keeps 240 characters of a refusal, so these lines are short. Medusa does not let a picked-up fulfilment be cancelled, so a Delivery Note cancelled afterwards leaves a comment for a person. Nothing is cancelled at Medusa.

## Payments

- A Medusa order has no date paid of its own. The store app reads the order's payments (`payment_collections.payments`, with their refunds) and keeps, on the Store Order: **Paid On**, when Medusa captured the payment (`captured_at`), once what was captured covers the order's total; **Paid By**, the provider as people name it (`pp_matlao-paystack_paystack` is "Paystack", `pp_system_default` is "Manual payment"), with the provider's id under Payment Method at the Store; **Payment Reference**, Paystack's reference; and **Refunded at the Store**.
- Only the amount, times, provider, reference and refunds of a payment are kept. Paystack's own data (card, IP address) is not.
- An order only authorized (Medusa's manual payment, staging only) has no Paid On.
- With **Make Draft Payment Entries for Paid Orders** ticked on the connection, submitting the Sales Order makes a draft Payment Entry for that company's part, dated Paid On, exactly as in `docs/ORDERS.md` (ADR-0010 in CETECH-ERPNext). A person submits it. List the method under **Accounts for Payment Methods** as "Paystack" once for each company, with that company's bank account: the row whose account is of the Sales Order's company is taken. A method listed twice for the same company is refused. The **Company for Orders** on a Medusa connection (it is there for customer requests and trade prices; the orders take their company from the stock locations) does not stand in the way of that: accounts of several companies are saved beside it, also for a company that sells from its stock location alone, such as the one that sells plans. On a Medusa store an account of another company is never refused. Until 26 December 2026 it was, where the connection's own lines named the Company for Orders as the one company that sells there; the staging store, whose sales surfaces all sell for one company while two more are paid there, could not be saved, and the advice in the refusal could not be followed. Only the store knows who sells from a stock location, so nothing here can tell such a company from a slip. Whatever is saved, a Payment Entry never goes into an account of another company than its Sales Order's, and a row of a company that never sells at the store is never taken. **Customers' requests** of a store that holds several shops need no Company for Orders at all: each shop's line names its own login and its shop or store (`docs/CUSTOMER_REQUESTS.md`, A store that holds several shops).
- No Payment Entry, and a note on the Sales Order says why, when the order has no Paid On, was refunded in part, still has a payment to check, or has no account for its method and company.

### One payment for several companies

Frank, 24 December 2026: a Matlao customer pays once for a basket with goods of two companies, into Consolidated Businesses' account; it then owes CETECH Ghana its share (`medusa/shared_payments.py`). **Off while the table One Payment for Several Companies on the connection is empty**: such a payment then waits for a person, as before. Not yet tried on a real Medusa.

One line for each other seller of a shop: the Medusa sales channel, the company that is paid, the seller, and two accounts. **Seller's Account for It** is a bank or cash account in the seller's books for the money the other company holds. **Account Where It Is Owed** is a liability account in the books of the company that is paid, one that needs no party. Draft Payment Entries must be ticked, and the payment method listed with an account of the company that is paid. The script that makes the accounts and the lines is `erpnext/companies/one_payment.py` in CETECH-ERPNext.

What a person then finds, for a basket of 930 from Consolidated Businesses and 120 from CETECH Ghana:

| When this Sales Order is submitted | Draft made | Books |
|---|---|---|
| Consolidated Businesses, 930 | Payment Entry, into its Paystack account | its own |
| CETECH Ghana, 120 | Payment Entry, into "Online payments held by" the shop | CETECH Ghana |
| the same one | Journal Entry: into the Paystack account, owed to CETECH Ghana | Consolidated Businesses |

Check and submit the last two together. The Store Order links both (Draft Entry of What Is Owed). A basket with only CETECH Ghana's goods is booked the same way, because the money still goes to Consolidated Businesses. **What is kept** is set on each line, and is 0 unless a person fills it in, so the seller is owed the full price of its goods and their delivery. **Share Kept (%)** is taken from the goods before VAT, without delivery. **Payment Fee the Seller Bears (%)** is taken from everything the customer paid for the seller's part; it is the rate typed there, not the fee Paystack really took. Each needs an account in both companies' books. With 3% and 2%, the 120 above (no VAT or delivery in it) becomes 114 held and owed, 3.60 share and 2.40 fee; the customer's order still counts as paid in full. Whether VAT is due on the share is for the accountant: the store app adds none. This is not the shop's 3% on goods it buys to resell, which is in the transfer prices. A change counts for orders booked after it.

**Delivery** goes with the company whose stock location sends it, when that company sells something in the basket. In a basket with only the other seller's goods, the delivery charge is on that seller's Sales Order, and so is owed to it, whoever delivers.

Still for a person: parts that do not come to what was paid, a refund, a card charged in another currency, and accounts in another currency than the order. A deleted Payment Entry or Journal Entry is not made again: make it by hand. A company with no line, such as Intl Buyers Company in dollars, is booked as without this table.

Not in this slice: signed webhooks, refunds, and price lists from Medusa. The Medusa store itself is built elsewhere: this app reads it, sets stock levels, and sends products (below). Sending stays off until Frank allows it on the connection.

## Products

Frank's "yes" of 18 December 2026. Off until a System Manager ticks **Send Products to This Store** under Products on the connection; then, as for stock, nothing leaves until the store is Live, its key is Read and Write and Sending to This Store Is Allowed is ticked. Built to the contract in CETECH_Medusa `docs/handover/` (the Medusa team's handover): ERPNext and the PIM are where products, prices and stock are entered; Medusa only gets copies.

**Setting it up**

1. In the PIM, make one **Sales Surface** of the Medusa store for each company that sells there (for example "Medusa, CETECH" and "Medusa, Consolidated Businesses"), and list each product's items on the surface of the company that sells them. Listings are approved and prepared as for any store.
2. On the Store Connection, under Products, add a line to **Which Company Each Sales Surface Sells For** for each surface, with its ERPNext Company. A surface of another store, or one named twice, is refused. **While the shop sells everything (ADR-0011), every line names Consolidated Businesses**, whoever owns the goods: the owner goes separately in `metadata.owner`. A line naming another company (for example CETECH Ghana) sends its products with that company's word (`cetech`) as the seller, and Medusa orders holding them become two Sales Orders, one for each seller (the Medusa team's warning of 21 Dec 2026).
3. Choose the store's price list (on its market, or under Prices on the connection). Prices go in the store's currency, as the price list holds them: Medusa's Ghana region shows prices with tax included, so the price list should hold what the customer pays.
4. Leave **New Products Are Published at Once** off to have new products made as drafts at Medusa, for the shop's administrator to publish there; tick it to have them made published.
5. Tick **Send Products to This Store**. Every hour, or with **Send products now** (under Sending), the products are worked out. What Was Found says how many, and what was left out and why. **Send products now** asks for a product: choose one to send it alone, or leave it empty for every listed product.

An item listed on two surfaces of one company (the web store's and the app's) is one variant at Medusa; the words and pictures come from the surface named first on the connection.

**Quantity prices** (24 December 2026, off by default). With **Quantity Prices** ticked on a shop's line under Sales Channel for Each Medusa Sales Channel, each variant of a product sold only in ticked shops carries, after its price of one, a line for each quantity step: `{currency_code, amount, min_quantity, max_quantity}`; `max_quantity` is null on the last step when it has no end. Medusa charges the step in the basket. The steps are ERPNext's selling **Pricing Rules** on the Item itself (Apply On: Item Code) with a **Min Qty**, for everyone and valid today. To add one: the item, Min Qty and Max Qty, the store's currency, and under Rate or Discount a Rate, a Discount Percentage or a Discount Amount. With a Rate or an amount, also choose the store's price list under For Price List: the figure must be what the customer pays, tax inside, as in that list. A rule in another unit or currency, with a coupon, a warehouse, an amount spent, a condition or added-up quantities, or not below the price of one, is left out and counted in What Was Found. Two rules that start at the same quantity with different prices leave out all of that Item's steps. Rules on an Item Group, a Brand or a template Item are not read. Medusa keeps the steps on the variant for every sales channel, so a product also sold in a shop that is not ticked (or has no line) gets none in either. Code: `medusa/quantity_prices.py`.

**Where wholesale begins** (26 December 2026, PIM D80, off by default). The owner's rule: above the last bulk price a customer may still buy, at the price of that last step, and the shop says that wholesale prices begin there. Medusa does otherwise by itself: where the last step ends at 30, 31 pieces go back to the price of one. With **Say Where Wholesale Begins** ticked on the connection (Products, Each Shop's Words, Each Company's SKU and Wholesale), and only where quantity prices are sent:

- when the last step of an Item has an end in ERPNext (Max Qty 30), that step is sent with `max_quantity` null, so 31 pieces and more keep its price;
- the variant's metadata carries `cetech_wholesale_from`: the end plus one (`31`), a whole number of pieces. The storefront says from there that wholesale prices apply, and how to get them;
- a pack follows as it follows every step: four boxes of 10 cost what 40 pieces cost. A pack's variant carries the same number, in pieces: multiply the packs in the basket by `cetech_units_in_pack`.

Since 27 December 2026 the same is said for an Item whose last step was let go on in ERPNext (the pair of rules of `docs/QUANTITY_PRICES.md`, up to 30 and from 31 on at the same price): its price has no end anyway, and with the tick the shop is told `31`.

An Item whose last step has no end and no such pair is sent exactly as without the tick, and so is one sold in two currencies whose last steps end at different quantities: one number cannot be true of both. When the end is taken away in ERPNext, or the box is unticked, `cetech_wholesale_from` goes once more as null and the step has its end again. Unticked, nothing is added to any product. Tests: `test_medusa_wholesale_from`.

**Orders in another currency** (24 December 2026). An order becomes a draft when it is in the currency its company keeps its books in; a company that keeps them in US dollars takes dollar orders. The draft uses the connection's Selling Price List when that is in the order's currency, else the only enabled selling price list that is; with none, or several, the order waits for a person. The payment must be recorded at Medusa in the order's own currency. One captured in another waits for a person, because 100 cedis never cover 12 dollars. If the card is charged in cedis for a dollar order, the payment at Medusa therefore stays in dollars and carries the cedi amount, the rate and its time in its data. It does so as `payment.data.cetech_charge`: `{"currency": "ghs", "amount": "135.00", "rate": "11.25", "rate_date": "2026-12-24"}`. The order keeps both, the draft Payment Entry books the cedis received where the account is in cedis, and a charge that does not agree with the order waits for a person. Dollar prices are not sent to Medusa yet. Code: `medusa/orders.py`. Tests: `test_medusa_dollar_orders`.

**Specifications, search words and handling** (24 December 2026, off by default). With **Send Specifications, Search Words and Handling** ticked, a product's metadata also carries `cetech_specifications` (`[{"code", "name", "value", "unit", "group", "group_order"}]`, in the PIM's order; `group` is the heading it stands under, such as "Electrical", and `group_order` that heading's place among the others, both null for none, PIM D50), `cetech_search` (`{"en-GH": {"title", "description"}}`) and `cetech_handling` (`{"fragile", "contains_battery", "flammable", "sent_abroad"}`), all from the PIM. The first three are true when ticked and null when not, never false, because an empty box may mean that nobody looked. `sent_abroad` is "yes", "ask_first", "no" or null, the strictest answer of the packs listed (PIM D49); null means not decided, so not sold abroad. Code: `medusa/product_facts.py`. Tests: `test_medusa_product_facts`.

**Key features** (24 December 2026, off by default). With **Send Key Features** ticked, a product's metadata also carries `cetech_key_features`: `{"en-GH": ["...", "..."]}`, the PIM's key features in its order, plain text, one entry for each language that has them; `{}` when there are none. Asked for with the new CETECH shop design. Matlao's product list reads all of a product's metadata, so ask its team before ticking it on a store that sells there too. Code: `medusa/product_facts.py`. Tests: `test_medusa_product_facts`.

**The seller's delivery wish** (26 December 2026; nothing is sent until a person writes a wish). A product whose delivery wish at this store is not the usual one carries `metadata.cetech_delivery_wish`, whatever **Hold New Products Until Delivery Is Set Up** says (issue 206): one word, `pick_up_only`, `not_delivered` or `ask_first`, when its only wish is for the whole store, and an object by sales channel id once a wish names one sales channel (`{"sc_...": "pick_up_only"}`; a wish for the whole store beside it fills the other channels of the connection, and a channel with no wish is not in it). No wish, or "As the shop's set-up": the field is not there, or is sent as null once it was. A wish goes at once, with the product's last change. It is a wish for a storefront to show; the shop's own delivery choices still decide what a customer is offered, and the store app changes none of them. The box holds a product the store does not have yet until a delivery set-up for the shop has been checked, and nothing else, and **Read the delivery choices from the shop** on a set-up reads the store's choices for one country: `GET /admin/stock-locations` with their fulfilment sets, service zones, areas and options in `fields`, nothing else, and no price. Not tried against a real Medusa. `docs/DELIVERY_SETUP.md`. Code: `delivery_setup.py`, `medusa/delivery_choices.py`. Tests: `test_delivery_setup`.

**Product page details** (24 December 2026, off by default). With **Send Product Page Details** ticked, a product also carries, from the PIM's approved copy:

- Medusa's own `subtitle`: the short description, in the leading language; the description stays the long one. Empty when the product has only a short text, which is its description already;
- `cetech_model`: the manufacturer's model number, or null;
- `cetech_applications`: `["...", "..."]`, the names of what it is used for, in the leading language;
- `cetech_related`: `{"needs": ["PIM-PM-00005"]}`, the products a person picked in the PIM as going with it (PIM D51), in their order, by `external_id`. A code may name a product the shop does not have: leave it out;
- `cetech_picture_words`: `{picture address: words}`, only while the public picture store is off (with it, `cetech_pictures` has them as `alt`);
- each variant's own `barcode`: the GTIN from ERPNext's Item Barcode, or null, in place of one typed at the store. Medusa takes a barcode once in the whole store, so a pack has one only when its own unit has one in ERPNext. A barcode another variant at the store holds is left out, and the change says which; everything else goes;
- each variant's `metadata.cetech_unit`: the unit it is sold in, as ERPNext names it ("Yard", "Pair"), or null. How many are in a pack stays in `cetech_units_in_pack`.

Matlao shows the subtitle and its product list reads all of a product's metadata, so ask its team first here too. Code: `medusa/product_facts.py`. Tests: `test_medusa_product_facts`.

**Sale prices: was and now** (24 December 2026, off by default). The sales are the item prices in the connection's **Price List for Sale Prices**, as for WooCommerce: the one that runs today, else the next to start. With **Send Sale Prices to This Store** ticked, every hour (or **Send sale prices now**) each shop and pair of first and last day becomes one Medusa price list of type `sale` with those days and one rule, `sales_channel_id` (a **Bridge Medusa Sale** keeps its number at the store). A shop reads `calculated_price`: `original_amount` is the price before, `calculated_amount` the price now, and `calculated_price.price_list_type` is `sale`. Medusa ends it by itself after the last day.

- Only a shop whose line has **Sale Prices** ticked gets the sale. A list without that rule would lower the price in every shop of the server, so Medusa's team refuses one.
- Left out, and named on the connection: a sale without a first or a last day (Medusa's team refuses it), one not below the normal price, and one below the item's price floor (before tax) that no approved Price Floor Exception allows.
- A pack costs the sale price times its units. The lower of a sale price and a quantity price is charged.
- One price for each variant, no quantity steps, in one currency. With several sellers on, a shop where another price list is used in that currency gets no sale.
- A trade customer pays the lower of the group's price and the sale, because both lists have one rule. A list with more rules would come first, so keep it one on each.
- Each variant's metadata carries `cetech_sale_ends`, the last moment of that sale with its offset (`2026-12-31T23:59:59+00:00`), or null. It goes with the product (**Send Products**), so it may name a sale that starts later, or one that is over: show it only while `calculated_price` is a sale and the moment is still to come. Without **Send Sale Prices** nothing is added.
- To take sales off, untick the shops' lines and leave Send Sale Prices ticked until they have gone.
- If the store's answer is lost while it makes a list, the change stops for a person: look in Medusa and type the list's number on the Bridge Medusa Sale.

Tried on 24 December on a Medusa 2.24.0 run locally, with an admin login for the price lists: the ticked shop's basket took the sale price, a pack's too, while its product page still showed the old one, 20 pieces took the lower quantity price, a basket filled during a sale that then ended was paid at the sale price and made its order, a trade customer paid the lower of the two prices, and a sale taken out left the list. **First, on every store:** Medusa's team has to let the Bridge's key make such a list, and have product pages look at the sales channel: until then a page shows the old price and only the basket the sale (CETECH_Medusa issue 64). A new list can take up to a minute to show. Tick nothing before they write that both are live. Code: `medusa/sale_prices.py`. Tests: `test_medusa_sale_prices`.

**The day's exchange rate** (24 December 2026, off by default). With **Send the Day's Exchange Rate to This Store** ticked, ERPNext's newest selling rate up to today, from each currency of the store's regions to that of the connection's Selling Price List, goes to CETECH_Medusa's own address for it, `POST /admin/bridge/exchange-rate` (its PR 54), which keeps it as `metadata.cetech_rate` of the dollar region: `{"from": "usd", "to": "ghs", "rate": "11.25", "date": "2026-12-24", "valid_until": "2026-12-27", "source": "ERPNext"}`. A person enters the rate each day under **Currency Exchange**, from the foreign currency, with For Selling ticked; ERPNext's free rate service has no cedi rate. It goes every hour and soon after the rate is saved. A day without a new rate leaves the last one at the store with its own day, and **Exchange Rate Found** on the connection says that today's is missing; whoever charges by it must look at `valid_until`, the last day it may be used: its own day and **Days a Rate May Be Used After Its Own Day** (3, so that Friday's serves through Monday). The store's key needs `/admin/bridge/exchange-rate`, and only reads `/admin/regions`. Tick the box once their release has the address and the store has a dollar region: until then it answers 404 and the change stops for a person. Code: `medusa/exchange_rate.py`. Tests: `test_medusa_exchange_rate`.

**Each company's delivery days and times** (26 December 2026, off by default). The owner decided that for a shop connected to ERPNext the ERPNext admins have the final say, so a Medusa store is sent what the page Company Settings holds, already worked out for each of its shops. With **Send the Company's Delivery Days and Times to This Store** ticked (Delivery and Payments, The Company's Delivery Days and Times), one document for each company that sells in the store goes to CETECH_Medusa's own address for it, `POST /admin/bridge/delivery-settings`, with the key the store app already uses: the closed days, the days ERPNext keeps open, the days of the week without delivery and the cut-off times, for each Medusa sales channel and under `"*"` for any other. `company` is the company's short word at Medusa (`cb`, `cetech`), as for tax lines. It goes every hour when something differs, once a day in any case, soon after Company Settings or a Holiday List is saved, and with **Send delivery days and times now**. Medusa keeps the document with the newest `as_of`; when it says no (a company it does not know, a key that may not use the address, a server without the address) the change stops for a person on the send list and Medusa keeps what it had. None of it ever stops a customer ordering or paying. Tick the box only once Medusa's team says that its server takes the documents (it builds that side after the launch): until then the server answers 403 or 404, and the change stops for a person. The address is among those the store app may write to by the owner's word (the list below). The form, the answers and what comes first: [`COMPANY_SETTINGS_FOR_SHOPS.md`](COMPANY_SETTINGS_FOR_SHOPS.md). Code: `medusa/delivery_settings.py`. Tests: `test_medusa_delivery_settings`.

**What a product carries**

| At Medusa | From |
|---|---|
| Title, description, handle | The listing's prepared copy: title, long description (else the short one), web path |
| Pictures and thumbnail | What the PIM chose for this shop, the main picture first: the copy in the public picture store when that is on (`docs/PICTURE_STORE.md`), an https address the PIM holds, or a public file of this site. A private file with no copy is left out and counted. So is an address that is not https; the site must know its own (`host_name` in its settings), because the hourly run has no browser to take it from |
| `metadata.cetech_pictures` | With the picture store on: for each copied picture its `url`, its `jpeg`, its `sizes` (`url`, `width`, `height`, smallest first), and `alt` when the PIM describes it |
| `metadata.cetech_documents`, `metadata.cetech_videos` | Manuals, datasheets and videos: `title`, `kind` (the PIM's media role) and `url`. A private document only with the picture store on. Only there when the product has any, or had some before (then an empty list) |
| `metadata.cetech_media_by_channel` | Where the PIM chose other pictures, videos or documents for a storefront (PIM D42): `{sales channel id: {"cetech_pictures", "cetech_documents", "cetech_videos"}}`, each only when it differs from the product's own. Needs the channel's line to name a PIM sales surface. An empty object once there is no difference any more |
| A variant's `thumbnail` and `metadata.cetech_variant_pictures` | The pictures marked with its version in the PIM (PIM D43), the first one as the thumbnail; a list of addresses. An empty list: none is marked for it, and the product's own are shown. Neither is there while no picture of the product is marked |
| `external_id` | The PIM product's code, so the store app finds its own product again after a lost answer |
| `metadata.company`, `metadata.company_name` | The short word of the company's stock location at Medusa (its `company` metadata), and the ERPNext Company's name |
| `metadata.owner`, `metadata.owner_name` | The business that owns the goods (the Item's **Owning business**), beside the company that sells them: its ERPNext abbreviation in small letters (`kingsales`) and its Company name. Goods whose Item names no owner, or names the seller, are the seller's own (the location's short word, `cb`). Each variant's metadata names its own Item's owner too; a product holding the goods of two businesses names the first variant's, and What Was Found says so (Frank, 21 Dec 2026: Matlao is one marketplace, `medusa/owners.py`) |
| `metadata.cetech_local_texts` | The PIM's approved words for a country, region or city, or for this sales surface alone (PIM D37). Only there when the product has any, or had some before (then an empty list). See below |
| `metadata.cetech_words_by_channel` | With **Send Each Shop's Own Words** ticked (off): each shop's own words for everywhere, by sales channel and language (PIM D80). Only there when a shop has some, or had some before (then an empty object). See below |
| Sales channels | Each channel whose line in the store's `metadata.channel_companies` lists that word. The product is taken out of the others. A channel whose line under **Sales Channel for Each Medusa Sales Channel** names a PIM sales surface (What May Be Sold Here) gets only the products the PIM does not keep off that surface (PIM D33 and D64: Not Sold Online, Not Sold On, Discontinued, Archived, or an owning business kept off it). A stop saved on the product goes on the send list at once, without waiting for the hour or for the store to answer, and so does its end (`medusa/stops.py`); a surface switched off lets nothing in. A product the PIM keeps out of every channel, or off its company's own surface, is taken out of them all (when it is listed on two surfaces and kept off one, only the channel whose line names that surface is closed to it); one the store does not have yet is not made |
| Shipping profile | The store's default one |
| Variants | One for each enabled single-unit listing: its SKU (the PIM's store SKU), its choices (the family's variant dimensions; Medusa's own "Default option" when it has none) and its price |
| Stock level | Nought at the company's location, for each variant, when it has none; the stock figures then go as before |

**Words for the customer's place**

`metadata.cetech_local_texts` is a list. Each row holds only the words that differ:

```json
{"place": "togo-lome", "place_name": "Lomé", "kind": "city", "inside": "togo", "country": "TG",
 "only_here": false, "locale": "fr", "text": {"title": "...", "short_description": "..."}}
```

`kind` is `country`, `region`, `city`, or `everywhere` (no place: words for this shop alone). `text` may hold `title`, `short_description`, `long_description`, `seo_title` and `meta_description`. Without the tick below, the rows are those of one sales surface: the one named first for the product under Which Company Each Sales Surface Sells For, in every sales channel alike.

The storefront fills each box on its own, in the customer's language only: the row of the customer's place (`only_here` first), then the place named by `inside`, and so on up, then the `everywhere` row, then the product's own words. A place with no row shows the product's own words, so nothing is needed for the rest of the world. A storefront that does not read the field goes on as before. Do not make a web page for each city: Google counts near-identical city pages as spam, and its language tags know only languages and countries.

**Each shop's own words** (26 December 2026, PIM D74 and D80, off by default). One Medusa product stands in several shops, and the PIM can hold words for one shop alone, with search phrases that were checked with them. With **Send Each Shop's Own Words** ticked on the connection (Products, Each Shop's Words, Each Company's SKU and Wholesale):

- `metadata.cetech_local_texts` also holds the rows of every PIM sales surface that a line under **Sales Channel for Each Medusa Sales Channel** names, not only the first surface's. A row for one shop alone (`only_here` true) carries `channels`: the Medusa sales channel ids whose line names that row's surface. Show such a row only in those channels. An empty list means that no line names the surface, so no shop is told to show the row; What Was Found counts those products, and choosing the surface on the shop's line puts it right. A row for every shop has no `channels` and goes once.
- A row with approved search phrases carries `search_words`, a list, beside `text`. They are for the shop's search and its tags, not for staff only. Words approved before the PIM checked phrases have none.
- `metadata.cetech_words_by_channel` gives each shop its own words for everywhere, ready to use, from the rows for that shop alone that name no place:

```json
{"sc_...": {"en-GH": {"title": "...", "short_description": "...", "long_description": "...",
                      "seo_title": "...", "meta_description": "...", "search_words": ["...", "..."]}}}
```

Only the boxes that differ from the product's own words are there, and `search_words` only when the shop has some. A sales channel whose shop has no words of its own is left out; so is one whose line names no surface. The same words are also in `cetech_local_texts`, as the rows with `kind` `everywhere`.

Ticking the box sends each product that has words for one shop once more; a product without any is not sent again. Unticked, the rows go back to what they were and an empty `cetech_words_by_channel` goes once. Code: `shop_words.py`. Tests: `test_medusa_shop_words`.

**Only the words for the shop's country** (off by default; a WooCommerce store has the box too). With **Send Only the Words for This Shop's Country** ticked, the words for places of every other country than the one of the connection's **Market** stay behind: a store that sells in Ghana does not carry the words for Lomé. Words for a shop alone that name no place always go. The box needs a market with a country, and the save says so. One connection has one market, so every shop of a Medusa store gets the same country's words.

**At the store**

- A product the PIM holds no store number for is looked for by its PIM code (`external_id`). If the store has none, but has a product holding one of its SKUs, that product was not made by the store app: nothing is made, and the change stops for a person.
- A new product is made with its choices and variants, as a draft or published. A product the store has gets its words, pictures, channels and metadata changed; its status is never sent. A value missing from one of its choices is added; a variant it lacks is made; a variant it has is changed (title, choices, price). A variant at the store that the PIM no longer lists is left as it is and counted: the store app never deletes.
- The store's numbers for the product and its variants are kept in the PIM, against the PIM product and each PIM SKU.

**No longer listed.** A product that was sent, and that the PIM lists on no sales surface of this store any more, is taken out of every sales channel at the next round, so no one can put it in a cart (Frank, 21 Dec 2026: only upstream can say yes). It stays at the store, and goes back in its channels once it is listed again. A sales surface switched off, or a listing only out of date, takes nothing down.

**A price does not wait for the PIM.** A product the store has, whose approval is out of date because someone opened it for changes, goes again at the hourly round (and with **Send products now**) when its price changed in ERPNext: exactly what was sent last, with today's price, quantity prices, pack prices and sale end worked out as for an approved product. Its words and pictures stay as they were last sent until it is approved again. Nothing is added: no variant, no sales channel. With several sellers it is taken out of a shop as an approved product would be, and its approval brings it back. A product stopped in the PIM or in no sales channel gets no price this way. An item with no price, or a price of nought, keeps the price the store has. The product waits for its approval as before when another company sells it now, when several sellers were switched on or off since, or when it shows a file that was taken down. What Was Found counts these products. No switch: it is part of **Send Products to This Store** (`_prices_without_working_out` in `medusa/products.py`).

**Left out, and said:** a listing with no current prepared copy (but see above for its price), an item with no price (or a price of nought), a pack of several units (unless **Send Packs of Several Units** is ticked, below), a product listed on surfaces of two companies (unless several sellers are switched on, below; a surface on the product's Not Sold On list does not count, where a line under Sales Channel for Each Medusa Sales Channel names that surface, so its own company goes on selling it), a surface whose company has no usable stock location or no sales channel. A new kind of choice on a product the store already has stops for a person.

**Packs of several units** (`medusa/packs.py`; off until **Send Packs of Several Units** is ticked). A box of 50 goes as a choice, **Pack size**, of the product its single unit is sold as, with the pack's own code and the price of that many units. The variant is named with its size, because that name is all a customer sees of it in the basket and on the order. It has no stock of its own: Medusa counts it from the unit's stock (an inventory kit: the unit's inventory item, 50 required). A pack goes only beside its own single unit, and only with a whole number of units. An order line of a pack becomes its units on the Sales Order, at the line's own total; a Delivery Note is told back in whole packs first, then units. Where the store counts a pack from anything else, the change stops for a person. A product the store already has without the choice Pack size keeps going without its packs, and the attempt says so: the store app adds no new kind of choice, so the shop's administrator adds Pack size in Medusa, and the product is sent again with Send Even If Nothing Changed.

**What a pack costs** (Frank, 24 December 2026): what the same number of single pieces costs, quantity price included. Where the product carries quantity prices, a box of 50 takes the piece's price at 50, and two boxes the price at 100 (`pack_prices` in `medusa/packs.py`); in a shop without them it is the single price times the pieces, which is also what the pieces cost there.

**Keep that box unticked on every store until this is settled** (24 December 2026):

- **A basket can sell more than the stock.** Medusa 2.24 checks each basket line alone (`confirm-inventory` in its core flows), so a pack and its single pieces, which share one stock, are never added up. The storefront team put 2 boxes of 50 and 30 pieces in one basket with 120 in stock, on a local copy: the order for 130 was made and paid (CETECH_Medusa issue 63). The step was read here; their test was not repeated.

The storefront reads the choice's name, **Pack size**, and `cetech_units_in_pack`: tell its team before either changes.

**Packed sizes and weights** (`package_sizes.py`; off until **Send Packed Sizes and Weights** is ticked). A variant's `weight`, `length`, `width` and `height` are set, in grams and millimetres, from what staff entered in the PIM. Medusa's own fields have no unit, so the variant's metadata holds them again with theirs: `cetech_package` = `{weight_g, length_mm, width_mm, height_mm}`. What nobody entered is left out.

**Categories** (`medusa/categories.py`; off until **Send Categories** is ticked). A product goes in Medusa's own product categories, which follow the PIM's tree: its main category and any others, not the headings above them, so a storefront that shows a heading asks for the categories below it as well. A category is known by its `external_id`, the PIM's category code. One the store lacks is made, the heading first, and customers can see it; a category made by hand with the same web path, at the same place and with no `external_id`, is taken over. Its name, description and place follow the PIM; its web path and whether customers see it are never changed after it is made. Nothing is deleted. The product's `metadata.cetech_category` holds the code of its main category, because Medusa's list has no first one. The store's key must be allowed to read and write `product-categories` (asked of the Medusa team, CETECH_Medusa issue 53); until then a product goes without them, and its attempt says so.

**Not yet:** prices per customer group, text in a second language.

## Several companies selling the same product

Frank, 24 December 2026 (CETECH-ERPNext ADR-0014; `medusa/sellers.py`). Off until a System Manager ticks **Several Companies May Sell the Same Product** under Products on the connection. While it is off, nothing sent, read or counted is any different. **Walked on the practice system with a real Medusa 2.24.3 on 26 December 2026** (the journey `two_companies_sell_one_product_each_under_its_own_sku` in CETECH-ERPNext's `sites/journeys`): the lines and what is refused, who sells in each shop, each company's own SKU, an order from each shop in its seller's books, one stock count, the hand-over, the goods passing to a seller whose own shelf is empty (both ways under When the goods stand with another company, below), and the box unticked again. That Medusa did not have CETECH_Medusa's own half yet (its pull request 54), so nothing was proven of what a shopper is shown. **Staging first, then production.**

**Who Sells in Each Shop** has one line for each shop, seller and currency: the Medusa sales channel, the company, the PIM sales surface whose products it sells there, and its price list. The price list's currency is the currency it sells in. When two companies could sell the same item in one shop and currency, **the line nearest the top sells it**. Example (names of channels and price lists are yours):

| Shop | Seller | Sells what is listed on | Price list |
|---|---|---|---|
| Matlao | CETECH Ghana | CETECH Ghana on Matlao | cedis |
| Matlao | Consolidated Businesses | Matlao | cedis |
| Matlao | Intl Buyers Company | Matlao | US dollars |
| CETECH shop | CETECH Ghana | CETECH shop | cedis |
| CETECH shop | Intl Buyers Company | CETECH shop | US dollars |

So CETECH Ghana sells a product on Matlao itself once the product is listed on its own surface there, and Consolidated Businesses sells the rest. To give it back, take the product off that surface. A product only on CETECH Ghana's surface has no dollar seller in this example: list it on Matlao too, or add a line for Intl Buyers Company and that surface.

**Matlao for now (24 December 2026): Consolidated Businesses first.** The table above is where this is meant to end up. Until One payment for several companies (above) runs on production and the Matlao team shows every cedi seller, Matlao hides an item whose cedi seller is another company. So for Matlao's sales channel:

- in Who Sells in Each Shop, the Consolidated Businesses line in cedis stands above CETECH Ghana's;
- under Which Company Each Sales Surface Sells For, Consolidated Businesses' surface comes first. Otherwise `metadata.company` names another company and the item disappears from Matlao;
- an item meant for Matlao is listed on Consolidated Businesses' surface, also when it is on CETECH Ghana's.

**Setting it up.** Each surface also needs its line under Which Company Each Sales Surface Sells For, and each seller needs its own stock location at Medusa (company, warehouse, cost centre and accounts in its metadata) and its short word in the store's `channel_companies` for each channel it sells in. What Was Found names a line that cannot be used, and why.

**One price in each currency.** Medusa keeps one price in a currency for a variant, for every sales channel. If two sellers ask different prices in one currency, the line nearest the top keeps its price and the product stays out of the other shop. It also stays out of a shop where nobody sells it in a currency it has a price in. What Was Found counts both. Quantity prices, when they are sent, go only where every seller in that currency has the same ones.

**What the store gets.** `metadata.cetech_sellers` on each variant, and on the product (its first variant's; use the variant's):

```json
{"sc_...": {"ghs": {"company": "cetech", "company_name": "CETECH Ghana"},
            "usd": {"company": "intl", "company_name": "Intl Buyers Company"}}}
```

With **Send Each Company's SKU** ticked as well (26 December 2026, PIM D73 and D80, off by default), a seller whose company has its own SKU for the item in the PIM carries it as `sku`:

```json
{"sc_...": {"ghs": {"company": "cetech", "company_name": "CETECH Ghana", "sku": "PIM-000457"},
            "usd": {"company": "intl", "company_name": "Intl Buyers Company"}}}
```

A company without a code is named as before, and so is every seller of a pack: the code stands for one unit of the item. The variant's own `sku` at Medusa does not change, and stock, prices and orders go on using it. The box does nothing while Several Companies May Sell the Same Product is unticked. Code: `company_skus.py`, `told` in `medusa/sellers.py`. Tests: `test_company_skus`.

**The first step, where one company sells everything.** Both boxes can go on before a second company sells anything (31 December 2026). Give Who Sells in Each Shop one line for **each shop and each surface together**, all of that company and with the connection's own price list, so two shops and two surfaces make four lines. Then every product stays in the shops it is in, at the same price, stock and SKU, and only gains who sells it and that company's SKU (`test_one_seller_everywhere_adds_who_sells_and_its_sku_and_moves_nothing_else`). With only a line for each shop's own surface, a product listed on one surface leaves the other shop. CETECH_Medusa reads the field and the `sku` since its release of 28 December 2026 and copies them to the basket's line; since then a sales channel or currency without an entry is one where nobody sells the product, and Medusa refuses it there. A second seller is a line more, above.

**The codes come first.** The PIM gives a company's SKU at the press General details are done, and then to the owner of the goods only. `erpnext/pim/shop_company_skus.py` in CETECH-ERPNext gives the missing ones for every shop, dry by default.

`metadata.company` stays one company, that of the first surface listing the product, for a shop that does not know the new field. The whole value goes each time. An empty `cetech_sellers` means the sellers were taken back (the switch went off): read it as absent and use `metadata.company`. CETECH_Medusa reads it so from its pull request 54 at 9473ccd on; do not switch several sellers off again on a store with an older version, which would stop selling those products. An order of such a product is read as before, by its stock location; when the product is no longer in that shop at all, the order waits for a person.

**One stock figure.** Medusa adds up the stock of every location a shop may sell from. So an item gets its figure at one location only: what all its sellers have free together, less the buffer. At any other location it gets only what Medusa already holds there for orders. A WooCommerce shop that sells from one of those warehouses leaves out what another seller sold from it. A supply order between two sellers is not counted as a second sale. While goods travel from one seller to another the figure is too low, never too high.

**Orders.** A line belongs to the seller named on its variant for the order's sales channel and currency. The Sales Order is in that company's books; the fulfilment is told to the location that holds the goods. An order once kept stays with its company, whatever changes later, also after the switch is off. A line with no seller in that currency, or whose product is gone from the store, waits for a person. A basket with goods of two sellers becomes two Sales Orders, and its payment waits for a person, unless the shop has One payment for several companies set up.

**When the goods stand with another company.** A Sales Order draws on its own company's warehouse. Where a line's goods belong to another company (the Item's Owning business) and stand in that company's warehouse, the seller can submit its order but cannot hand the goods over until they have passed to it: ERPNext refuses the Delivery Note and names the warehouse that has none. There are two ways, both described in `docs/ORDER_TAGS.md` and both walked on the practice system on 26 December 2026:

- **Supplies the shop per online order is unticked on the owning company**, as on every company today. The order says in its activity that the goods are to come from the seller's own shelf, and nothing else is done. People pass the goods: the owning company makes a Sales Invoice to the selling company that takes them out of its stock, at the price on "Shop transfer (before VAT)", and the selling company makes the Purchase Invoice from it (Create, Inter Company Purchase Invoice) into its own warehouse. The steps are in `erpnext/companies/README.md` of CETECH-ERPNext. From 28 December 2026 the order's page leads through them, one press at a time, for the goods of one order (`guided/between.py`, `docs/ORDERS.md`).
- **It is ticked.** Submitting the Sales Order makes the selling company's Purchase Order to the owning company and a draft Sales Order in the owning company's books (`supply_orders.py`), and the order names both. The owning company submits and invoices its order; the Purchase Invoice made from that invoice finds the Purchase Order by itself.

Both need the two companies set up as each other's internal customer and supplier, and a price on "Shop transfer (before VAT)". The suite's scripts make that for goods a business supplies to the shop company (`business_companies.py`, `transfer_prices.py`). The other direction, the shop company's goods sold by another company, is not set up and was not walked. The stock figure at the store is the same before and after the goods change company.

**A line that carries a company's SKU.** Where a line's SKU is no Item, no PIM code and no pack's code, the PIM is asked whether it is a company's own SKU (`cetech_pim.api.company_sku_owner`). If so, the line stands for one unit of that company's item, also when the code was switched off in the PIM since. No switch: it only finds an Item where none was found, and a line that found its Item before finds it the same way, without the PIM being asked. Who sold the line is still read as above, from the variant's own SKU or the stock location. When that company is not the one the code belongs to, the order waits for a person and says whose SKU it is. A WooCommerce shop sells for one company, so there the code only finds the Item (`medusa/packs.py`, `woocommerce/orders.py`).

**Before ticking it for a production shop:**

- The Matlao team has written that their shop reads `cetech_sellers` in production (promised to them on 24 December 2026), and the lines stand as under Matlao for now, above. The same goes for any other shop on that store.
- One product with both currencies has gone through on staging, with an order from each seller, and the other teams have been told that the fields are final.
- `metadata.company` goes on being sent, also with the switch on: a shop may rely on it.

**What the shop's side has to do** (the Medusa team and each storefront), before the switch goes on:

1. Show the seller from `cetech_sellers` for the shop's sales channel and the basket's currency.
2. Write the seller on each order line as `metadata.cetech_seller`, as the short word alone or as `{"company", "company_name"}`, on the server, since a browser can change a line's metadata. It is optional. When it differs from what the store app finds, the order waits for a person.
3. Work out each line's tax for its seller, not for the product's `metadata.company`.
4. Keep one linked stock location for each shop for now (agreed with the Medusa team, 24 December 2026). Medusa can sell from two in one order, but then offers the customer both locations' delivery choices, all marked as short of stock, so the shop first has to choose whose to show. An item's stock shows at the location of the first company, in the order of Which Company Each Sales Surface Sells For, whose surface lists it. So goods listed only for a company whose location is not linked to a shop cannot be bought there, and What Was Found names them. List them on the linked company's surface as well, above the other; who sells them is still decided by Who Sells in Each Shop.
5. Let a customer choose the currency where a shop offers both to everyone (Matlao). Medusa 2.24 takes the currency from the region, allows a country in one region only, and refuses a delivery address outside the basket's region (read in its code, `core-flows` 2.24.0 `update-cart`, and `region` 2.24.0). A shop where the country sets the currency needs nothing here.

## Comparing with the store

"Sent" says that Medusa took a change on that day, not what customers see now. With **Compare Every Day** ticked on the connection, or with **Compare with the store now** (under Sending), the store app reads every product at the store and holds it against the last change sent for it. **What the Comparison Found** gives the counts, and each difference is a line in **Differences**, for a PIM Manager (`medusa/comparison.py`). It only reads.

| Kind | What to do |
|---|---|
| Price Differs at the Store | **Send products now** for that product, with **Send Even If Nothing Changed** ticked. A price that belongs to a promotion's price list, a customer group or a larger quantity is not counted |
| Words or Pictures Differ at the Store, Sales Channels Differ at the Store | The same |
| Choice Missing at the Store | The same: the choice is made again |
| Not Published at the Store | The product is a draft at Medusa. The shop's administrator publishes it there |
| Sells Without Stock at the Store | In Medusa, turn on Manage inventory and turn off Allow backorders for the variant |
| Still on Sale, Not Listed in the PIM | **Send products now** takes it out of its sales channels |
| Choice Not Listed in the PIM | The store app never deletes a choice. Remove it in Medusa, or list it again in the PIM |
| Gone from the Store | If it should be sold, a PIM Manager removes its store number in the PIM, then sends it again |
| New at the Store | On sale there with a SKU ERPNext does not know: an order holding it would wait for a person. Matlao's plans are not counted |

A product with an unfinished change on the send list is left for the next comparison. A line not found again becomes No Longer True; one marked Resolved that is found again is Open again. Stock figures are not compared here: the hourly round reads what the store holds and sends the right figure again.

## Tax lines

ERPNext is the one source of tax (Frank, 18 Dec 2026). Medusa shows each company's tax lines inside the price and keeps no switch of its own (CETECH_Medusa `docs/handover/GHANA-TAX.md`, PR 11). Off by default: **Send Tax Lines to This Store**, under Products on a Medusa store's connection.

- **Which template.** For each company of the store's stock locations (their `company` word, such as `cetech` and `cb`): its Sales Taxes and Charges Template whose every row is "On Net Total" with the tax included in the rate. On CETECH's set-up that is "Inclusive - Ghana Standard Sales 2026", the tills' template (CETECH-ERPNext `erpnext/tax/company_tax.py`).
  - One enabled: its rows go, one line each with a rate above nought. The name is the row's account without "Output" and "Payable" (`Output VAT Payable` gives "VAT"); the code is that name in capitals (`VAT`, `NHIL`, `GETFUND`); the rate is a percentage of the net, not compounded.
  - None enabled, but one switched off (VAT off disables it): `enabled: false`, so Medusa charges no tax for that company.
  - None, or two enabled: nothing goes for that company, and **Tax Lines Found** says why. Until the Bridge sends a company's lines, Medusa uses VAT 15, NHIL 2.5 and GETFund 2.5.
- **When.** Every hour, with **Send tax lines now**, and soon after any sales template is saved. Every hour and after a template is saved, a company's lines go on the send list (`tax.lines.save`) when they differ from the last. **Send tax lines now** sends every company's again: press it after the shop's administrator adds delivery options at Medusa, which take up the lines only when they are sent again. The sender posts them to `POST /admin/bridge/tax-lines`; sending the same lines again changes nothing at Medusa, so a lost answer is simply tried again.
- Only while the store is Live, its key is Read and Write and sending is allowed, as for everything sent.

## Guard

`tests/test_bridge_app.py` holds the client to this:

- `medusa/client.py` is the only file in `medusa/` that talks HTTP.
- It has one `requests.request(` and only the methods GET and POST.
- Its POSTs go only to these address shapes: a stock level (`inventory-items/iitem_.../location-levels/sloc_...`), an order's fulfilments (`orders/order_.../fulfillments`), a product (`products`, `products/prod_...`), its variants (`products/prod_.../variants`, `.../variants/variant_...`), one of its choices (`products/prod_.../options/opt_...`), a new stock level (`inventory-items/iitem_.../location-levels`), a company's tax lines (`bridge/tax-lines`), the day's exchange rate (`bridge/exchange-rate`) and a company's delivery days and times (`bridge/delivery-settings`). Deletes, batches, cancels and refunds are refused, and so are Medusa's own tax regions and rates.
- A product's change never carries its variants (Medusa would delete those left out) or a status.
- `medusa_secret_key` is a Password field, named only in the client and in the connection.
- The send list has exactly two senders, `woocommerce` and `medusa`.
