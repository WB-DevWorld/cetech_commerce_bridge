# Orders from the store

From 0.8.0, on Frank's choice of 20 November 2026: a store's orders become **draft** Sales Orders, which a person checks and submits. The store's total is kept as the store accepted it.

**Reading a store's real orders brings its customers' names, emails, phones and addresses into ERPNext.** On the staging shop that waits for Frank's word. The code was built and tested with made-up orders only.

## 1. Bring in orders (read only)

On a **Store Connection**, under Orders, a System Manager presses **Bring in orders (read only)**; with Read Orders Every Hour ticked it happens by itself, every hour. Orders are a Sales and System Manager matter: a PIM Manager may open a connection, but its Orders menu is not offered to them and the store app refuses them; a Sales Manager may not open a connection at all, since it holds the store's key. Sales Managers work from the **Store Orders** list. In the background the store app reads the store's orders into **Store Orders** (`Bridge Store Order`). It only reads from the store.

- **Every reading** asks only for the orders **placed** on or after the day in the connection's **Only Orders Placed From** (WooCommerce's "placed after", in GMT, from the last second before that day began in the site's time zone). Orders placed before that day are never wanted (Frank's answer B14), so an older order is never read, not even when the store changes it later (completed or refunded, say), and its customer's details are not brought in.
- **Each reading after the first** also asks only for those orders changed since the last reading (WooCommerce's "changed after", in GMT, with 15 minutes to spare). The store answers the orders for which both hold.

**Until that day is chosen, no orders are read** (from 0.13.3; found by the swap-day run sheet on 5 December 2026). Before, a store's first reading sent no date, so it asked for every order the store ever had, each with its customer's name, email, phone and address, and a reading that long might not finish in its time. The day (then called Drafts Only for Orders Placed From) limited only which orders became drafts, not which were read. Now **Bring in orders (read only)** refuses at once and starts nothing, and the hourly reading asks the store nothing and makes no draft. Both say: "No orders were read: no day is chosen in Only Orders Placed From on the Store Connection. The store app reads only the orders placed from that day, so that the store's older orders and their customers' details are not brought in. A System Manager chooses the day under Orders on the Store Connection and saves, then presses Bring in orders (read only)." The button says it on screen; the hour writes it in What the Last Reading Found. Choose the day before the first reading. Moved earlier afterwards, it brings in the orders placed between the two days only once the store changes them. Moved later, it stops the readings from seeing the orders placed before the new day, so that a change the store makes to one of those (a cancel, a refund) is no longer noticed.

Kept for each order: its number and status at the store, when it was ordered and paid, the customer's name, email and phone, the money as the store accepted it (total, delivery, tax, discounts), how it was paid and the payment reference, and the store's whole record. From 0.11 also the **Delivery Method** the customer chose at checkout (the names of the order's delivery lines at the store, such as Local pickup or Flat rate, joined with commas) and the **Customer's Note**, what the customer wrote at checkout (trimmed, at most 1,000 characters). Left out: the customer's IP address and browser, links, the payment page address, and any field shaped like a key or password.

**A sale at the shop's own till is left out** (26 Dec 2026). A WooCommerce shop can sell at a till of its own: WooCommerce's Point of Sale, the till in its phone and tablet app. Each till sale is written among the shop's orders, and the customer walks out with the goods. It is not a web order, and nobody has to pack or deliver it. WooCommerce marks such an order as made by `pos-rest-api`, and its own list of orders has a box for it (All sales channels, Point of Sale). A till that is a plugin inside the shop marks its sales in its own way: Vitepos leaves `created_via` empty and writes a hidden field of the order, `_is_vitepos` with the value Y, which WooCommerce gives with the order. The store app knows both marks. When orders are read, by the button, by the clock or from a message of the shop, a till sale is left out: no Store Order, nothing of the customer kept, no Sales Order. The connection's note says how many ("4 orders read: 2 new, 0 changed. 2 of them are sales at the shop's till and were left out: ...").

Under Orders on the connection, **Make Draft Sales Orders for Till Sales Too** (off) changes that: from the next reading a till sale is kept and becomes a draft Sales Order like a web order, and the draft's comment says "sold at the shop's till, so the customer already has the goods". The box counts from the reading after it is ticked: a till sale left out before is brought in only when the shop changes it later, or when it falls in the quarter of an hour that every reading asks for again. One kept while the box was ticked is followed to its end, also after the box is unticked. Tick it before the shop's stock figures come from ERPNext, because a till sale takes goods off the shelf that ERPNext counts; whether a shop's till sales are booked in ERPNext is the owner's decision for each shop. Another till plugin marks its sales with a word or a field of its own: it is added to `TILL_MARKS` (a word in `created_via`) or `TILL_FIELDS` (a hidden field of the order) in `woocommerce/orders.py` once it has been read in the plugin's code or on a shop, and until then its sales are read like web orders. From a shop message about a till sale only the order's number, its state and the till's mark are kept.

A Store Order is filled by the store app only: nobody changes or deletes one by hand.

Each Store Order, Store Customer and Store Price Line keeps its store's name (**Store Name**), so that Sales staff, who may not read a store's External Instance, see the store by its name and can filter by it: the **Store Name** box above the list. Filtering on the store's link itself answered them "Insufficient Permission for PIM External Instance" (the staff guide's walk, 30 Nov 2026). Records made before have it filled in by the upgrade.

The connection's note on the last reading says how many orders were read ("1 order read: 1 new, 0 changed."), or why the reading stopped, in words and with who acts ("The reading stopped. No key has been entered on this store's connection yet, ... A System Manager enters the store's key under The Store's Key on the Store Connection and saves ... What was read is kept.").

A settled order keeps its customer's details: nothing clears them by a clock (Frank, 5 Dec 2026). A System Manager erases them when the customer asks: `docs/PERSONAL_DATA.md`.

## Every hour, when ticked

On Frank's choice of 23 November 2026. Under Orders on the connection, **Read Orders Every Hour** (off until someone ticks it; it needs the Company for Orders, the Warehouse for Order Lines and a day in Only Orders Placed From first: a connection with it ticked and one of them missing is not saved, and says which to choose. Ticked on a connection saved before the day was needed, it reads nothing until the day is chosen, 1 above). Then every hour the store app does what the two buttons do:

1. it reads the store's new and changed orders (step 1 below);
2. it makes draft Sales Orders (step 2 below), **but only of waiting orders placed from the moment the tick was set** (shown as Hourly Drafts for Orders Placed From). Older orders are kept as Store Orders and left to a person, so that a shop's years of old orders never all become drafts at once.

An order that waits for a person is not tried again by the hour: a person settles it. An order the store has not been paid for yet is looked at again each hour, and becomes a draft once it is paid. The connection's note says what the last hour read and made.

**Read Orders Every Five Minutes** (from 17 Dec 2026, plan of 11 Dec, 4.5), below it and off by default: with both ticked the same reading runs every five minutes instead of every hour, so web orders reach ERPNext sooner; one reading at a time for a store. Unticking Read Orders Every Hour unticks it too.

Ticking it means reading the store's real orders every hour: for the staging shop, as for the button, that waits for Frank's word.

## 2. Make draft Sales Orders

Under Orders, **Make draft Sales Orders** goes through the store's waiting orders placed on or after the day in **Only Orders Placed From**, chosen on the connection (from 0.11; called Drafts Only for Orders Placed From up to 0.13.2). Until that day is chosen the button makes no draft and says so, so that a shop's years of old orders never all become drafts at once; older orders stay as Store Orders, and the button says how many it left. From 27 Dec 2026 an order that waits for a person is read from a WooCommerce shop once more before that press makes its draft (`orders.read_again`): the shop names an order only when the order itself changed, so a product's corrected code never came. One order can also be made from its own page with **Make its draft Sales Order**, whatever its day: an order still waiting, or one that waited for a person once what it waited for is put right (a missing product matched, an account chosen). Not while its payment waits to be checked. Every hour, when ticked, also starts no earlier than that day.

Under Orders, **Make draft Sales Orders** sorts the orders like this:

| The order at the store | What happens |
| --- | --- |
| Processing, completed, or on hold with a day paid | A draft Sales Order is made, if every line is recognised |
| On hold with no day paid | It waits: the shop has not seen the money yet (see below) |
| Pending, failed, checkout draft | It waits: the store has not been paid yet |
| Cancelled, refunded, in the bin | Not for ERPNext |
| Any other state (one another plugin added, such as a till's "in the kitchen") | It waits for a person, saying the state. It is never dropped unseen. When the store moves it on (to processing, say), the next reading puts it back to waiting |

**An order the shop holds for its money** (from 26 Dec 2026). A WooCommerce shop puts an order on hold when the customer chose a payment that a person confirms by hand: a transfer, or Mobile Money. The shop takes its pieces from its own stock at once, and gives the order no day paid until its staff have seen the money and say so, which makes it Processing. The store app reads such an order and makes no draft Sales Order for it: the order stays at Waiting and says "The shop is waiting for this order's money (...): the order is on hold there. Pack nothing for it yet. Its draft Sales Order is made once the shop's staff have seen the money and set the order to Processing." On Orders and Shops the line **Orders that wait for their money** counts these orders, a Medusa store's too, for whoever sees orders, and opens their list; each order's page says **Waits for its money** and what to do. The payment is confirmed or refused in the shop's own admin, never here. At a WooCommerce shop, whoever starts web orders has one button on that page, **Open this order in the shop**.

**One press to the shop's own admin** (from 27 Dec 2026, WooCommerce only; `woocommerce/admin_pages.py`). The order's page opens the same order at the shop (**This order in the shop**, among its records, for whoever may open the page), and an order that stops on a product opens that product there (**Open the product in the shop**). The address is the shop's own from its Store Connection with WordPress's page for that number; where WooCommerce keeps orders in tables of its own, it leads that address on to the order. The shop's login decides who sees or changes anything there. A Medusa store has no such button: its admin may stand at another address or be switched off, and nothing the store app reads says so.

- The rule looks at two things only: the order is on hold, and it has no day paid. It never looks at what the payment method is called, so it holds for WooCommerce's own bank transfer under any name and for a payment plugin of its own.
- A paid order that a person at the shop put on hold keeps its day paid: its draft is made as before.
- While it waits, its pieces count as taken in the stock figures the shop is told (docs/STOCK.md): no customer is sold a piece twice.
- When the shop says it is paid, the next reading makes the draft from the order as it then stands, so a piece added while it waited is on the draft. When the shop cancels it because the money never came, it becomes Not for ERPNext: no Sales Order was ever made, and nobody has anything to undo.
- Up to 0.33.0 such an order got its draft at once. A draft made then stays, and what is said under "changed after its Sales Order was made" holds for it.
- It is the rule a Medusa store's manual Mobile Money already followed (docs/MEDUSA.md): the order waits until the shop's staff have seen the money.
- The customer's transaction number may be missing while the order waits: a payment plugin may write it into the order's `transaction_id` only when somebody confirms the payment (seen on a staging shop, 27 Dec 2026). So the money is compared at the shop, and the reference reaches the draft payment with the reading after the confirmation.

**A payment the shop did not take as in order** (from 27 Dec 2026). Paystack's plugin for WooCommerce puts an order on hold when less was paid than its total, or in another currency: no day paid, but with the reference of that payment. The store app keeps that reference on the order (**Payment the Shop Held**) and says what happened in place of "waiting for this order's money".

- Set to Processing at the shop later, such an order looks like any paid one. It then waits for a person under Payments to check, who compares what Paystack took with the order's total and presses **The payment is right**; only then is its draft made. So a Sales Order never says the full total was paid because somebody at the shop moved the order on.
- A later payment with a reference of its own, in full, asks for nobody.
- It is told by the order having been read while it was on hold. An order moved on between two readings is not caught by this; **Check Payments with Paystack** below compares every payment's amount and catches it.

**How it was paid, on the draft** (from 26 Dec 2026). The comment "From the store: ..." on a draft Sales Order ends with the payment method as the shop names it and the payment reference the shop holds (`transaction_id`): "payment method Paystack, payment reference T123", or "payment method Mobile Money (manual), no payment reference". For money a person confirmed, the reference is the one the shop keeps for it; a second order that carries the same reference waits for a person, who is told to look where the money came in.

For each draft Sales Order:

- **The company and warehouse** come from the Store Connection: Company for Orders, Warehouse for Order Lines (and Selling Price List, used only to fill the form).
  **The cost centre** (17 Dec 2026, optional): with a **Cost Center for Orders** chosen on the connection (or on its market), the draft carries it on the order, on each line and on each delivery and tax row. It has to be a cost centre of the company for orders, not a group. Without one, ERPNext's own default is used, as before. The real names are Frank's to give; until then a placeholder of the staging company does.

  **The shop's cost centre on each line** (19 Dec 2026): each line takes the Selling Cost Center of its Item (Item Defaults, for the company for orders), the shop or business that earns the sale, the same as at the till. The Cost Center for Orders is only the fallback, for a line whose Item names none, and the cost centre of the order and its delivery and tax rows. **The Sales Channel** (19 Dec 2026, optional): with a Sales Channel chosen on the connection, the draft carries it on the order, each line and each delivery and tax row, once ERPNext's Sales Channel tag is set up. See `docs/SALES_CHANNELS.md`.
  From the markets slice (28 Nov 2026, off until a market is chosen): for a store whose connection names a **Market**, they come from the market, with its delivery and tax accounts and its tax template, and the order waits for a person when its currency is not the market's (`docs/MARKETS.md`).
- **The Sales Region** (6 Dec 2026, off until a market names one): for a store whose market names a **Sales Region**, the draft carries it on the order, on each line, and on each delivery and tax row, once the Sales Region tag is set up in ERPNext. Without a market, without a region on the market, or without the tag, nothing is put there and the draft is made as before. ERPNext copies it from the draft to a Delivery Note or Sales Invoice made from it (`docs/MARKETS.md`, Sales Region).
- **Each line's product** is found through the store number the PIM keeps, or an ERPNext Item whose code is the line's SKU. A pack offer counts in units (2 boxes of 50 is 100). Where neither finds one, the line's SKU may be a company's own SKU for an item (PIM D73): it then stands for one unit of that item (26 Dec 2026; `company_skus.py`). A line with no product: the order waits for a person.
- **Each line keeps the price the store accepted** (after its discounts). Pricing rules are off; rounding is off.
- **Delivery and tax** go as charges to the Account for Delivery Charges and the Account for Tax chosen on the connection. Without the account, an order with that charge waits for a person. Fees: the order waits for a person.
- **The customer** is found by email (an ERPNext Contact linked to a Customer). If none, a Customer is made (a company if the order names one) with a Contact holding the email and phone.

  From 0.11: a customer with an account at the store has a customer number there, which each Store Order keeps (Store's Customer Number). The first time a draft Sales Order is made for that number, the store app keeps which ERPNext Customer it went to, in **Store Customers** (`Bridge Store Customer`, one line per store and number, with when it was first and last used). From then on that customer's orders go to the same Customer, even after they change their email at the store; when the number and the email point to different Customers, the number wins and the order goes on. If that Customer has been deleted, the order is found by email again (or a Customer is made) and the line is brought up to date. A guest, who has no number, is found by email only, as before. Store Customers are filled by the store app only: nobody makes, changes or deletes one by hand. Sales and PIM Managers, Sales Users and System Managers may read them.

  From 0.12.0 (off by default): with **Set Customers' Groups from the Store** ticked on the connection, a wholesale order puts the Customer in the ERPNext Customer Group paired with the customer's B2BKing group, unless a person chose another group for that Customer in ERPNext. The Store Customer keeps the store's group number and what was done. `docs/WHOLESALE.md`.
- The store's order number goes in the Sales Order's Customer's Purchase Order box.
- **The delivery method and the customer's note** (from 0.11) go on the draft as a comment, in its activity at the foot of the form, for example `From the store: delivery method Local pickup; the customer's note "Please call before you come".` Only what the store says is written, and no comment when it says neither. A comment changes nothing in the Sales Order's lines, prices, totals or taxes, and needs no new field in ERPNext; the delivery charge itself goes as before, as a charge. An order read before 0.11 takes both from the store's record kept with it.
- **The Delivery Engine's details**, when the connection keeps them (4 below), go on the draft as a second comment.
- **Nothing is submitted.** A person opens the draft, checks it, and submits it.

**The store's total is never changed.** When the Sales Order's total is not the store's (a price that does not divide into whole pennies, a charge left out), the draft is kept and the order waits for a person, saying both totals.

## Payments

Each order keeps how it was paid (the method and its name at the store), the payment reference, and what the store refunded.

**Draft Payment Entries** (Frank, 17 December 2026, replacing "check references only" of 20 November; ADR-0010 in CETECH-ERPNext). Off by default, per Store Connection: under Payments, tick **Make Draft Payment Entries for Paid Orders** and list, in **Accounts for Payment Methods**, each payment method the store takes online (as the store names it, `paystack` or `Paystack`; capitals do not matter), the bank or cash account of the company for orders it is paid into, and optionally its Mode of Payment. Each method once. An account of another company is refused when the connection is saved; with a Market, the company is the market's, from the first save on (until 26 Dec 2026 a market's company was first asked at the second save). A Medusa store, which sells for several companies, lists a method once for each (`docs/MEDUSA.md`, Payments).

When a person **submits** a Sales Order the store app made from a paid store order, the store app makes a **draft** Payment Entry against it: received from the customer, into the method's account, for what the store was paid (never more than is left to pay on the Sales Order), dated the day the store was paid, with the payment reference as its Reference No and the Sales Order's cost centre. The Store Order shows it under Draft Payment Entry, and a note on the Sales Order says it was made. **A person checks it and submits it**: the store app never submits a Payment Entry. ERPNext takes a payment against a Sales Order only once the order is submitted, which is why the draft comes then.

No draft is made, and a note on the Sales Order says why, when: the store has no date paid (cash on delivery); the store refunded part of the order; its payment still needs checking; no account is listed for its method; the account belongs to another company; the order, the accounts and the company are not all in one currency (nothing is converted); or nothing is left to pay. A Payment Entry already against the Sales Order (draft or submitted) means no second one. Whatever goes wrong goes to the Error Log and a note: it never stops the Sales Order being submitted. A draft can be deleted as usual; its Store Order forgets it.

Before a draft Sales Order is made, the order waits for a person, with Payment Needs Checking ticked, when:

- its payment reference is also on another store order (read together, both wait: neither is taken for the true one);
- the store refunded part of it;
- it says it was paid by Paystack, but holds no payment reference.

Cash on delivery and other ways that leave no reference do not wait for that.

A Sales Manager checks the payment in Paystack, opens the Store Order, and presses **The payment is right**, saying in a few words what was checked. The next Make draft Sales Orders goes on with it. Who checked, when, and the note are kept on the order.

### Checked with Paystack

Off by default, per Store Connection: under Check with Paystack, tick **Check Payments with Paystack** and type the **Paystack Secret Key** of the account the store is paid into. From then on, every five minutes, each new paid order whose method is Paystack is looked up once at Paystack by its payment reference (`paystack/check.py`).

| Paystack says | The order |
| --- | --- |
| Successful, same amount and currency | **Paystack: Agrees**, and nothing else changes. A payment the customer also paid Paystack's fee on agrees too |
| No such payment, not successful, or another amount or currency | Waits for a person with Payment Needs Checking ticked and the reason, also when its Sales Order is made already. No draft Payment Entry is made meanwhile; one already made must not be submitted |
| Nothing usable (not reached, key refused) | Nothing changes. It is asked again in five minutes, and the connection says why |

- A person's **The payment is right** stands above Paystack's answer. Paystack's answer never clears what a person has to look at.
- An order older than the tick is checked with **Check the payment with Paystack** on its Store Order. So is one to be asked about again.
- Until Paystack has found a first payment of this store, payments it does not find stop no order: the key may be of another account, and the connection says so.
- A dollar order charged in cedis is compared in cedis; a basket of two companies with the whole payment.
- A payment made in Paystack's test mode is named as such.
- One key for each store: leave it off for a store paid into two Paystack accounts.
- Kept: whether it agrees, when it was asked, and a sentence. Who paid, the card and the address are not kept.
- **The key.** Paystack has no key that may only look: whoever holds it can also refund and pay out. The store app's one file that calls Paystack only looks, and the tests hold it to that. If the key may have been seen by someone else, make a new one in Paystack.

A refund the store makes after the draft Sales Order was made: the order waits for a person, who says whether the customer still gets all the goods (`guided/came_back.before_all_is_sent`) and changes the Sales Order where they do not; nothing in it is changed by the store app. Once the submitted Sales Order asks for no more than the shop kept (`guided/lowered.taken_off`), the page asks only for the check, and accounts can write down the money that went back before there is an invoice. A draft Payment Entry that still names the whole amount is refused by ERPNext then ("Allocated Amount cannot be greater than outstanding amount"): **Fit the payment to the Sales Order** (`guided/lowered.fit`) names no more than ERPNext counts as open, and the amount that came in stays the same.

## Addresses

The order's billing address, and its delivery address when it has one of its own, become ERPNext **Addresses** of the customer, and the draft Sales Order names them. An address the customer already has, with the same first line, town and postcode, is used again. An address without a first line, a town or a country is left out; the order goes on without it.

## 3. Afterwards

When a later reading finds an order cancelled or refunded at the store after its draft Sales Order was made, the order waits for a person, who cancels or changes the Sales Order.

So does an order the store's staff changed after its Sales Order was made (from 26 Dec 2026 for a WooCommerce shop, as a Medusa store's already did). A shop lets its staff change an order that is on hold or pending: a piece more, another product, another delivery charge. (An order that is on hold because nobody has seen its money has no draft yet, so this is about a paid order that a person put on hold, and about drafts made up to 0.33.0.) Each reading holds the order's total, its lines and its delivery charge against those of the reading before. When they differ, the order says "The store changed this order after its Sales Order ... was made: its total was ... and is now ...", or that its lines changed for the same total, and Payment Needs Checking is ticked, so no draft Payment Entry is made for the old amount. Nothing of the Sales Order is changed by the store app: a Sales Manager changes it and presses **The payment is right**. An order that only moved on at the store (processing to completed) asks nothing, and one a person marked Dealt With by Hand is not brought back.

**The line at the top of a Store Order** says where it stands and what to do next, naming only the buttons its reader has. A System Manager is also told about Make draft Sales Orders on the Store Connection; a Sales Manager, who may not open the connection, is told to press Make its draft Sales Order; a Sales User or a PIM Manager, who have none of the buttons, is told what a Sales Manager does ("a Sales Manager makes its draft Sales Order"). For the draft Delivery Note it names both rights the button needs: "a Sales Manager whose login also has the Sales User or Stock User role makes its draft Delivery Note here" (a Sales Manager alone may not make Delivery Notes in ERPNext).

**Make its draft Sales Order needs ERPNext's Sales User role as well.** Filling in a draft's lines goes through ERPNext's item details, which only a login that may read Items gets; ERPNext gives that to Sales User, not to Sales Manager. A login with Sales Manager alone is told so when it presses the button, and nothing is made. Give Sales Managers the Sales User role too.

**Dealt With by Hand.** Once a Sales Manager has done what an order waiting for a person needs, by hand in ERPNext or at the store, they open the Store Order, press **Dealt With by Hand** and say in a few words what they did. The order leaves the count of Store Orders Needing a Person (and Payments to Check), nothing more is made from it, and who, when and what was done are kept on it with what it had waited for. A later reading that finds it cancelled at the store marks it Not for ERPNext. A later reading that finds nothing new does not ask again: what its payment shows at a Medusa store (a refund, say) was there when the person dealt with it, so the order's page does not go back to **Check the payment**, and **The payment is right** is refused for it. Something new at the store, such as one more refund, asks for a person again. Many orders that wait for the same reason (a till plugin's old states, say) can be marked at once: on the Store Orders list, tick them, choose Actions, Dealt With by Hand, and say once what was done; at most 500 at a time, and a ticked order that does not wait for a person is left as it was and counted.

| State | Meaning |
| --- | --- |
| Waiting | Not made yet: Make its draft Sales Order on the order (a Sales Manager), or Make draft Sales Orders on the connection (a System Manager). Or not paid yet at the store |
| Made | A draft Sales Order exists, with the store's total |
| Needs a Person | What Needs a Person says why |
| Dealt With by Hand | A person has dealt with it; What Was Done says how |
| Not for ERPNext | Cancelled, refunded or deleted at the store before anything was made |

## 4. Delivery: the CETECH Delivery Engine's details and the Delivery Note

From Frank's brief of 28 November 2026. **Off until a System Manager ticks Keep the Delivery Engine's Details** on the Store Connection, under Delivery. What the plugin writes on an order, and why the store app's key can read it, is in `docs/DELIVERY_ENGINE_FIELDS.md`. Nothing in the plugin is changed, and nothing more than the order itself is asked of the store.

With it ticked:

- **Each order read keeps the Delivery Engine's details**, shown on the Store Order under Delivery, as the Delivery Engine Recorded It: Delivery or Pickup, the Delivery Option, the Delivery Estimate, the Delivery Area and the Delivery Engine Zone the delivery was priced for, the Delivery Charge Quoted, Cash on Delivery, the Pickup Location, and whether the plugin has made its own shipment. For an order the plugin did not handle the section is not shown (its Delivery Engine Record holds None for this order). The recipient's name, phone and street, which the plugin also keeps, are copied into no field of the store app: they stay only in the store's record. The area is cleared with the customer's details (`docs/PERSONAL_DATA.md`).
- **The draft Sales Order says them in a second comment**, for example `From the Delivery Engine: Delivery, Standard Delivery; to Accra, Greater Accra; zone 3 in the Delivery Engine; delivery charge quoted 25.00 GHS; estimate 1 to 2 working days; cash on delivery: collect 275.00 GHS.` As for the delivery method in 0.11, no new ERPNext field: a comment changes nothing in the Sales Order's lines, prices, totals or taxes. An order read before the tick takes them from the store's record it keeps.
- **Make its draft Delivery Note**, on the page of a store order whose Sales Order a person has submitted, for a Sales Manager or System Manager. It is ERPNext's own mapping (the same as Create, Delivery Note on the Sales Order), with the delivery details, the delivery method and what the customer wrote in the Delivery Note's **Instructions** box, an ERPNext field. **It is a draft: a person checks it and submits it.** Pressed again while that draft exists, it opens the same draft. ERPNext's own permissions hold: a login that may not make Delivery Notes (it needs ERPNext's Sales User or Stock User role; Sales Manager or System Manager alone is not enough) is not offered the button, and its page says to ask someone with the Sales User or Stock User role to make the Delivery Note (the page is told with ERPNext's own check, `frappe.has_permission("Delivery Note", "create")`). Pressed from a page opened before, it is told so in one message, none is made, and the page stays on the Store Order. Not for an order that waits for a person, nor for a Sales Order that is cancelled, delivered in full, closed or on hold; the button is not offered where the Sales Order is cancelled or there is none, and each answer says why and what to do. An order dealt with by hand whose Sales Order is submitted still has it: staff mark an order Dealt With by Hand after putting its Sales Order right themselves, and only this button brings the delivery details into the Delivery Note. Its line at the top then says what comes next, as for a Made order; a dealt-with order whose Sales Order is cancelled, or that has none, says nothing more is made from it (Status, Resume or Status, Re-open on the Sales Order; nothing to do when all of it is delivered). The on hold and closed answers depend on the reader: ERPNext offers Status, Resume and Re-open only to a login that may submit Sales Orders (`frm.has_perm("submit")` in its `sales_order.js`, and its `update_status` checks the same); of the pilot's roles Sales User and Sales Manager have it, System Manager and PIM Manager do not. A reader who may is told how; one who may not is told whom to ask. Neither is told to press the button again unless the login may make Delivery Notes. Once all of it is delivered the button is no longer offered. The message that the draft is made says where its details are: in the Instructions box, under More Info, Additional Info, a section ERPNext keeps folded. A draft made this way can be deleted as usual; the Store Order then forgets it.

  Why the store app makes it, and does not only check the one staff make: the delivery details reach the Sales Order as a comment, and ERPNext's Create, Delivery Note does not copy comments, so a Delivery Note made that way would not carry them. A Delivery Note staff make by hand still counts for telling the store (5 below).

## 5. Telling the store an order is delivered

From Frank's brief of 28 November 2026. **Off until a System Manager ticks Tell the Store When an Order Is Delivered** on the Store Connection, under Delivery.

Then, when a person submits a Delivery Note and the Sales Order of a store order is delivered in full (by that Delivery Note alone or with earlier ones), one change goes on the send list (`docs/SEND_LIST.md`): **the order's status at the store becomes completed.** Nothing else about the order is sent, and nothing is ever deleted at the store. A part delivery sends nothing; the Delivery Note that delivers the rest does.

- It is sent like every other change: at the send list's next round, only while the store is Live and its connection allows sending with a key made for Read and Write. Until then it waits on the send list and says why.
- The sender reads the order at the store first. Already completed: nothing is changed. Processing or on hold: it becomes completed. Any other status (cancelled, refunded, pending, or another plugin's, such as out for delivery): nothing is changed, and the change waits for a person on the send list, saying the status.
- **WooCommerce emails the customer its Completed order email** when an order becomes completed, as when staff complete an order by hand.
- If the store's Delivery Engine has not made its own shipment for the order yet, it makes one when the order becomes completed (`docs/DELIVERY_ENGINE_FIELDS.md`).
- A Delivery Note cancelled while the change has not gone: the change is taken back (Cancelled, saying which Delivery Note). Once it has gone, nothing is sent again on a guess: a comment on the Store Order says to change the status at the store by hand if the order is not delivered.
- The Store Order shows the change under Telling the Store It Is Completed.
- Nothing about this can stop a Delivery Note being submitted or cancelled. Should it go wrong, the Delivery Note goes on and the cause is in the Error Log.

## 6. An order the customer collects: Ready to Collect

Decision D79 (26 Dec 2026; CETECH-ERPNext issues 202, 204 and 205). The press needs no switch: it changes nothing until a person uses it. Telling a shop is behind a tick, off.

**Which orders.** Only an order whose own record at the shop says the customer collects all of it:

- a WooCommerce order for which the Delivery Engine recorded `store_pickup` for every group; or, for an order the engine did not handle, one whose every shipping line is one of WooCommerce's own pick-up methods (`local_pickup`, `legacy_local_pickup`, `pickup_location`);
- a Medusa order whose every delivery choice is one that customers collect. A Medusa order names only the choice; what kind it is, the shop itself says (it keeps each choice in a set for pick-up or in one for delivery), and the store app reads that together with the order. Where a delivery set-up of that shop that a person has checked names the choice (`docs/DELIVERY_SETUP.md`), what the person wrote there stands before what the shop says. A shop that refuses to say leaves the order a delivery.

An order that does not say, or that goes in part each way, is never guessed at: Ready to Collect is not offered, and the order is delivered as usual.

**The press.** On the store order, and on Orders and Shops, once the goods are packed and set aside: **Ready to Collect**. It asks once more first, because a shop that is told may tell the customer. It is offered only while the order's Sales Order is submitted, not on hold or closed, and not handed over in full. A draft holds no goods for the customer, so nothing is promised from it. A second press is refused.

**Who.** Whoever sells the order, and whoever packs it (the owner's decision of 26 Dec 2026, PIM D79 point 7: "any of them should be able to do it"; `collection.may_press`):

- *Whoever sells it* reads the store order and may write its Sales Order in ERPNext: with ERPNext's own rights, a Sales User or a Sales Manager.
- *Whoever packs it* may make Delivery Notes in ERPNext and reads the order's Sales Order (`collection.packs`): a Stock User, a Stock Manager. The person who set the goods aside is the one who knows that they are.

A storekeeper still may not read the store order: its customer's details and its payment stay closed to them. They press on the order's Sales Order or on its Delivery Note, where the order's line stands, and the press names the Sales Order (`ready_to_collect(sales_order=...)`); the store order's name is never given to them. No right in ERPNext is changed by this, and nothing is switched: it is a rule of the store app. A login that does neither (a PIM Manager, accounts) is not offered the button and is told "someone with the Sales User or the Stock User role presses Ready to Collect".

**What it writes.** On the store order, under Delivery: Ready to Collect Since, Made Ready By and the **Last Day to Collect**. The customer is to hear one last day only, so who names it depends on the shop:

| The order | Its last day to collect |
| --- | --- |
| A WooCommerce order that the Delivery Engine handles | **The engine's.** The shop keeps a pick-up for a number of days that is set at the engine, and its email names the day. The store app counts none of its own: when the engine is told that the order is ready, its answer says the day (`collect_by`, for example `2027-01-31`), and that day is kept on the store order, with a comment. Until the engine has answered the order shows none, and where the engine is not told at all the order's page says the day is not known here. Days Kept for Collection is not used |
| Any other order: a Medusa store, or a WooCommerce shop without the engine | The day the order was made ready plus **Days Kept for Collection** on the shop's connection. That box starts empty. Empty, or 0, means the shop keeps no last day: none is written and none is told to anyone. A day already written does not move when the box is changed later |

The engine's day is read once, with its answer. If staff at the shop later agree to keep the goods longer, the day on the store order is not moved: look at the shipment in WordPress. The engine's team wrote on 26 Dec 2026 (CETECH-ERPNext issue 205) that the day only ever moves later, that the customer sees the new day at the shop at once, and that the store app tells the customer nothing about it, so the customer never hears two dates. For staff here the day can then be too early. So an order that is past a day the engine named says, on its page, on the store order and in the list: **ask the shop before putting the goods back**. An order whose day the store app counted itself does not say it: that day cannot have moved. Following a moved day (the engine's `GET /shipments?changed_since=…`, then the shipment's `collect_by`) is not built.

**The hand-over** is the Delivery Note, submitted at the counter, as for every order. An order nobody made ready is handed over the same way.

**Telling the shop**, through the send list, like every change (`docs/SEND_LIST.md`):

| Shop | Tick on the connection | At the press | At the Delivery Note that hands over the last of it |
| --- | --- | --- | --- |
| Medusa | **Tell the Store When an Order Is Ready to Collect** (new, off) | A fulfilment of what is still to hand over, at the location it was sold from, with `metadata.cetech_collect_by` (YYYY-MM-DD) when there is a last day | No second fulfilment for those goods; the first one is marked delivered, which Medusa shows as picked up |
| WooCommerce with the Delivery Engine | **Tell the Delivery Engine How Deliveries Go** (the tick there was) | Its pick-up shipments go to `ready_for_collection`, with `processing` first where a shipment has not had it; the answer's `collect_by` is kept as the Last Day to Collect | They go to `collected` |

- The store app sends the customer no message. The shop does, from what it is told.
- Marking delivered at Medusa needs a right the store app's key does not have at every Medusa. A refusal stays on the send list and says what to press in Medusa. The Delivery Note is submitted before anything is sent and is never stopped.
- The Delivery Engine's team confirmed its side on 26 Dec 2026 (CETECH-ERPNext issue 205): the word for a pick-up is `store_pickup`; the steps are `awaiting_fulfilment`, `processing`, `ready_for_collection`, `collected`, and a skipped step is refused (409), so each shipment is read first and walked up one step at a time. The last day cannot be set through its API, so none is sent. None of this has been tried at a shop yet.
- **A shop that does not record pick-ups.** Recording pick-ups is a switch of its own at the Delivery Engine. Without it a pick-up order has no shipment there. Nothing is then sent: the change stops on the send list at once, is not tried again by itself, and says "Nothing was sent. The Delivery Engine has no shipment for the pick-up of order ..."; the store order gets one comment, and its page says "The shop was not told that this order is ready ... Tell the customer yourself that the order is ready." The order stays ready here and is handed over with its Delivery Note as usual; that Delivery Note then has nothing to tell either.
- A pick-up nobody made ready here stays with the shop, as before.
- The Medusa stock figure stays right whichever comes first, the fulfilment, the stock round or the Delivery Note: the reasons are at the top of `medusa/collection.py`, and `test_medusa_collection` proves them with real stock.

**On Orders and Shops**: one group, **Waiting to be collected**, with its count. The orders past their last day come first and say so. **Nothing is done by a clock**: no order is cancelled and nothing goes back into stock until a person does it.

**Not ready after all.** Pressed for the wrong order, or the goods turn out not to be ready: **Not Ready After All**, on the store order and on its page in Orders and Shops, takes the press back. It asks once more first. Who: whoever may press Ready to Collect, so whoever sells the order and whoever packs it. When: while not all of the order is handed over. On the order's line it is never the dark button, also where it is the only one a person has: taking back is the rarer press.

- *No shop was told* (telling is off, or the change still waited on the send list): the order is no longer marked ready, its last day is emptied, and a comment says so. A change that waited is taken back from the send list and never goes. The order can be made ready again later, and that press lists a change of its own.
- *The shop was already told, or may have been*: nothing is taken back, here or at the shop. The shop may have told the customer, the store app cannot undo that, and nothing is cancelled at a shop on a guess. The answer says so and what to do: "Tell the customer that the order is not ready yet. Once it is ready, nothing more needs doing here. If it will not be collected at all, cancel its Sales Order: the store order then says what to do" at the shop. The order stays among those waiting to be collected, which is what the customer was told.
- A try at telling a WooCommerce shop's Delivery Engine that failed half way may have moved its shipment as far as `processing`. The press is then taken back and the answer adds: look at the order in WordPress.

It changes no Sales Order, no stock and no payment.

**When it is not collected after all.** A Sales Order cancelled after the press, or a Delivery Note cancelled after the hand-over: what the shop has not been told yet is taken back from the send list, and what it has been told is never cancelled there on a guess. A comment on the store order says what to do at the shop. Once the order is cancelled at the shop too, the next reading finds it cancelled there, and the store order then asks only for what is left: "Its Sales Order … is already cancelled, so nothing is left to cancel here. If a Payment Entry was made for this order, delete its draft or book the refund. Then press Dealt With by Hand."

Code: `collection.py`, `medusa/collection.py`, `woocommerce/engine_progress.py`. Tests: `test_collection`, `test_medusa_collection`.

## 7. A paid order that submits itself

Decision D79 (26 Dec 2026). **Off until a System Manager ticks Submit a Paid Order by Itself** on the Store Connection, under Paid Orders. The tick writes the moment it was set (**Only Orders Placed From**, beside it): an order placed before that moment is never touched. Unticked, everything is as before: every draft waits for a person.

With it ticked, every five minutes, a draft Sales Order the store app made is submitted by the store app only when **all** of these hold:

1. The store order stands at **Made**: the store app wrote no warning on it (a line without an Item, a total that differs, a draft ERPNext refused, a company that is not known, a payment to check).
2. The shop says it is **paid in full**, through a payment nobody took by hand. A WooCommerce order has a day paid, stands at processing or completed, carries a payment reference, is not cash on delivery, and was paid through a payment service the store app knows (Paystack; the list is `PAYMENT_SERVICES` in `paid_orders.py`, one line for another service). A Medusa order's payment is captured, not through Medusa's manual payment, in the order's own currency, and what was captured is the order's total to the cent.
3. Where **Check Payments with Paystack** is on for the shop, Paystack itself has agreed with the payment. While Paystack has not answered, the order waits for the next round.
4. Nothing was refunded, and nobody had to press The payment is right for it.
5. Every line of the shop's order found its Item, and the draft still holds exactly those Items and quantities. A draft a person changed is theirs to submit.
6. The draft's total is what the customer paid, to the cent, in the same currency.
7. The goods are there: each warehouse on the draft holds as many of each stock Item as the order needs, not counting what submitted orders have already asked for. ERPNext itself submits a Sales Order whatever the shelf holds and refuses only the Delivery Note, so without this rule an order whose last piece the till sold meanwhile would look ready to pack. Such an order is left for a person, who decides whether the customer waits for goods or gets the money back.
8. For a Medusa order: it is not an order in parts (goods of two companies with one payment), and the shop names no other owner for a line than its Item has.

**An unpaid order is never submitted.** Cash on delivery has no day paid: it is not looked at and stays a draft for a person. A transfer or Mobile Money nobody has confirmed has no draft at all (above). **Money the shop's staff confirmed by hand is left for a person too**, with or without a payment reference: from 26 Dec 2026 a reference alone is not enough, because a payment method for Mobile Money confirmed by hand keeps the reference a person typed.

**Once, then a person.** When a rule does not hold, the store order says so under Submitted by the Store App (Its Sales Order: Left for a Person, with the reason), one comment goes on the draft, and the store app never tries that order again. The same when ERPNext refuses the submit: the draft stays a draft, with ERPNext's reason. A database that was busy for a moment is no refusal: that order is looked at again five minutes later.

**Money stays as it is** (CETECH-ERPNext ADR-0010). Submitting a Sales Order books no money. With Make Draft Payment Entries for Paid Orders ticked, the submit makes a **draft** Payment Entry, as it does when a person submits; a person in Accounts checks that draft and submits it. Without that tick no Payment Entry is made at all. The store app never submits a Payment Entry or an invoice.

Code: `paid_orders.py`. Tests: `test_paid_orders`.

## 8. The guided way: each person's part of an order

An order of a shop passes through several hands: sales staff check its Sales Order, accounts book its payment, a storekeeper packs it, and somebody hands it over or sends it out. Each of them is shown the same five things wherever the order appears: which order it is, of which shop and business; its named steps, each saying in words where it stands; the one action that comes next, named by what it brings about, with a sentence on what the press does; who acts when it is somebody else; and the way back. One function decides all of it (`guided/orders.py`, `path`), so the list, the order's page and the line over ERPNext's forms cannot disagree.

**No rule and no status is new.** What may be pressed, and by whom, is decided where it was: parts 2 to 7 above, and ERPNext's own rights for its documents. The guided way reads those answers and the records and puts them in order. Looking is safe: opening a step, going back and drawing the page again never save, submit or send.

The steps:

| Step | Done when |
| --- | --- |
| Order from the shop | It is read and its draft Sales Order is made (parts 1 and 2) |
| Sales Order checked | The Sales Order is submitted, by a person or by the store app (part 7) |
| Payment booked | Its Payment Entry is submitted. The step is there only when a Payment Entry stands against the Sales Order, or the shop's connection makes draft Payment Entries (Payments, above). The store app never submits one |
| Packed and set aside, then Handed over | For an order the customer collects (part 6): a person pressed Ready to Collect; then its Delivery Note is submitted, once |
| Packed, then Sent out | For an order that is delivered: its draft Delivery Note is made; then that note is submitted when the goods leave |
| Arrived | Only for a delivered order whose Delivery Note is named by a rider's run (a Delivery Trip; the rider marks the stop), by an ERPNext Shipment (its Tracking Status says Delivered), or that waits on the Dispatch Board where that is on. A rider who could not deliver it, or a Shipment that says Returned or Lost, with none after it, is a failed delivery: the step is blocked and the order says to send the goods again with a new Shipment or book them back with a return. An order that none of these names has no such step: nothing then says whether the customer has the goods |
| Invoiced | The customer's invoice, for every order: booked, and paid. Until then the step says what it waits for: its payment to be booked, the goods to leave, accounts, or its money |

Payment and packing do not wait for each other: no rule orders them. Only one step says "You are here", the one shown as present: for somebody who may book the payment and pack, that is their step of the goods on the order's page (the payment reads "To do: its draft waits for you too") and the payment on the draft Payment Entry's own form; for accounts, who have nothing to do for the goods, it is the payment, and **Book the payment** leads. An order the shop cancelled or refunded in full after its Sales Order was made says **Cancelled or refunded at the shop** and leads each person to their end of it (An order the shop took back, below), never to The payment is right; its steps still to come are "Blocked: the shop cancelled or refunded this order". An order that goes no further (cancelled at the shop, or its Sales Order cancelled) says "Not done: the order was cancelled" on every step that was still to come, and offers nothing to press.

Where it shows:

- **Orders and Shops** (`/desk/store-home`). Each row of a list of orders says what comes next on it: "Next: Check and submit the Sales Order" when it is this person's, else where it stands and who acts. The order's page names the order once, in its heading, and shows the whole way with Fulfilment marked, the steps, who did what, the one next action with what it does, "Back to" the step before and "Return to" the list it was opened from, by that list's name.
- **The next one of the list.** A form or an order's page that was opened from a list of work asks `simple.next_in(group, record, following)` once it stands: None while the record still waits there, else the next row and how many wait. The browser keeps which rows stood after the one that was pressed (`store-guided-queue`), so the person goes on from where they were; it decides nothing. The button is dark unless the order's own next action is the same kind of work as the list (`next.work` against `WORK_OF_LIST`), or waits for something nobody can do today (`next.waits`: a customer's money). Lists of work are ordered by the day of the order, oldest first (`LONGEST_WAIT_FIRST`).
- **Accounts** see two groups there: **Payments to book**, the draft Payment Entries the store app made, and **Customers' invoices** (below), each row opened in one press. They see no order, no customer and no shop there. Whoever may write and submit Sales Invoices in ERPNext and read Delivery Notes is let in once a shop's order has a Sales Order; a cashier, whose right is for the till, is not.
- **A storekeeper** (Stock User), who may not read store orders, sees **Orders to pack** (each opens its Sales Order) and **Delivery Notes to hand over or send out** (each opens its draft). Neither names a customer.
- **Over ERPNext's own forms** (Sales Order, Delivery Note, Payment Entry, Sales Invoice, Shipment) of an order of a shop: the same line. Its main button is the form's own action named by its outcome: Submit the Sales Order, Make its Delivery Note (ERPNext's Create, Delivery Note, in one press from the order's page and from every one of these forms), Save the draft Delivery Note, Hand it over or Send it out (the Delivery Note's Submit), Book the payment (the Payment Entry's Submit). Before a submit the person is asked in the button's own words ("Submit the Sales Order? After this, Sales Order SAL-ORD-… cannot be changed, only cancelled."), where ERPNext's own Submit button asks "Permanently Submit?"; the checks are ERPNext's, as always. A press of the order's own page (Ready to Collect, The payment is right) can be made from the form by whoever has it. Somebody who may read the document but not the store order is shown the steps without the customer's name and the total. A document of no shop's order shows nothing.

A draft Delivery Note that already stands against the Sales Order is the one offered for the hand-over; no second one is made.

**One dark button on a form** (`public/js/store_guided_lead.js`, loaded by these forms and by the buying forms with a banner). ERPNext draws its own main button at the top of a form, Submit, Save or Create, beside the line's. Only one is dark: ERPNext's Save or Update while something on the form was changed, else the line's action; and none on a submitted document whose line says that somebody else has it, because Create is not a task. The other button keeps its place, its words and what it does. A form without a line of ours is ERPNext's as it always was.

**Goods that came back** (`guided/came_back.py`). ERPNext takes a return off what was delivered, so a Sales Order whose goods came back says To Deliver again. Where all that is not delivered was delivered once and came back, the order leaves Orders to deliver, Orders to pack and Waiting to be collected, and stands under **Goods that came back** for whoever may submit Sales Orders. **Nothing more is sent** is ERPNext's own Close, with what was agreed as a comment on the Sales Order; Re-open there takes it back, and the question is asked again. **Send it again** opens a new Delivery Note, and from its draft on the order goes its usual way. While something the customer kept is not invoiced, the first is not offered: ERPNext takes no invoice for a closed Sales Order. A return after a delivery that the courier's Shipment calls failed is not asked about: its order leads to a second try. Nothing is stored for this.

Where somebody wrote down what the customer wants (next paragraph), nobody is asked that question: goods for the same again lead to **Send it again**; goods for their money say **Give the money back at** the shop until the store app has read a refund there that is newer than the customer's word, and then **Nothing more is sent** closes the order in one press with the refund as its note.

**What a customer wants after buying** (`guided/after_sale.py`, `public/js/store_guided_after_sale.js`). The order's page and the line over its Sales Order and Delivery Notes ask **Write down what the customer wants**: cancel the order (while nothing left), bring goods back for the same again, for the money or for something else, a warranty, part of the money for goods that stay, or a question or complaint. There is no record for it: it is a Comment on the Sales Order, whose `subject` holds what was wanted, how many pieces of which Delivery Note line, and how much the shop had given back by then. What is still open is worked out from ERPNext's own records each time (`still_open`): goods named here whose return is not booked since, money the shop has not given back since, an order to cancel that has not left. So nothing has to be ticked off, and a return or a refund made without this page ends it as well.

- **Cancel**: ERPNext's own On Hold by whoever may submit Sales Orders, which makes ERPNext refuse the Delivery Note. The order is cancelled at the shop, by a person. Meanwhile nobody is asked to pack it or to book its payment.
- **Goods back**: ERPNext's return with only the pieces that were named. **Some are broken** gives those a row of their own into the company's one warehouse for damaged goods.
- **Warranty**: ERPNext's Warranty Claim, for whoever may make one, with the serial number where one piece with one number went out. **Say that it is settled** asks what was done and writes it into Resolution Details. A claim moves no stock.
- **Part of the money**: on the list of sales staff until the shop's refund is read.

Nobody is notified by any of this, and the window says so where nobody's list holds it. Linking a complaint with the Helpdesk is not built.

**A refund that is explained already.** The shop's refund still waits for whoever checks payments (**The payment is right**). Where nothing of the order is left to be sent, the card no longer says to change the Sales Order: it says how much went back and when, what came back into stock, and what the customer wanted (`came_back.after_a_refund`).

**An order the shop took back** (`guided/withdrawn.py`): cancelled, or refunded in full, after its Sales Order was made.

- **Sales staff** have one press, `finish`: delete the draft Sales Order, cancel it, or close it where goods went out and came back. It uses ERPNext's rights, takes a draft payment off the order first, and marks the store order Dealt With by Hand with what was done. Goods still with the customer are asked for first.
- **A storekeeper** has **Parcels that stay here**: the draft Delivery Note of an order that is not sent after all, or that a customer wants cancelled.
- **Accounts** book the draft payment and then **Write down the money that went back**: a Payment Entry that is kept on the store order (`refund_entry`, Payment Entry of the Money That Went Back). ERPNext lets no Pay entry name the Receive entry it undoes, so on its submit the store app runs ERPNext's own Payment Reconciliation for the two; if that is refused the booking stands and the two wait there for a person. Did no money come in, the draft is deleted. Payments that one payment shares between companies are named only (`medusa/shared_payments.py`).

**The customer's invoice** (`guided/invoices.py`). The store app books no invoice: it lists what is missing, opens ERPNext's own document filled in, and says over its form what to do with it. Nothing is stored for this. In the list, each only while it is so:

- **A draft invoice or credit note** to check and book.
- **Goods that came back and an invoice still counts.** ERPNext's own credit note from the return, named against its invoice row by row. Where the invoice is not paid the credit note makes it lower; where it is paid, the customer is owed the money.
- **Money the shop gave back without goods.** A credit note over exactly that amount, whether the refund came before the invoice or after it: what the invoices count beyond what the customer paid less what went back, and never more than the refunds less what is credited already. Goods that came back before the invoice, and a Sales Order that was lowered for the refund, ask for nothing. Not once somebody pressed Dealt With by Hand. Its goods, delivery fee and VAT in the same part. It stands on a row without a product, because ERPNext counts every product on a credit note as brought back and would refuse the credit note for goods that do come back later. After such a credit note the next ones follow the money and not the goods: goods that come back afterwards are stock again and nothing is given back twice.
- **Money that went back**, once the shop says so and the order's payment is in the books: a Payment Entry against the credit note, out of the account the payment came into.
- **A delivery that no invoice counts**, or an order with nothing to deliver. Not while its payment is a draft, because ERPNext takes a payment off an invoice only when it was booked first, and not while the order waits for a person. Goods that came back before the invoice are not invoiced.
- **A booked invoice with money still to come in**: paid at the door, or paid in a way that the store app makes no payment for.

A payment that was not booked before the invoice is refused by ERPNext ("has already been fully paid"). Its line then has **Put it on the invoice**, which makes the draft name the invoice and books nothing.

**A courier's Shipment** (`guided/courier.py`, `_courier_group`). Whoever may change Shipments in ERPNext (Stock Manager) has the group **Parcels with a courier** on the first page: finish its Shipment, say whether it arrived, the delivery failed. On the Shipment's form the line names what ERPNext asks for, then **Say it is with the courier** (its Submit), then **The customer has the goods** and **The delivery failed**, each of which sets ERPNext's Tracking Status after a question. A failed delivery has two ways on:

- **Send it again** asks for the day and keeps the same Shipment, with that day as its pick-up date and Tracking Status "In Progress". ERPNext refuses a second Shipment for a Delivery Note that is in one already. "Everything so far" tells both tries from ERPNext's own record of the changes.
- **Book the goods back into stock** opens ERPNext's own return of the Delivery Note, filled in; the line asks to check and save it, and then to submit it. Once it is submitted the order is no longer "sent out": it reads **Send it again**, asks for a word with the customer first, and leads to a new Delivery Note.

**The goods are not on the shelf** (`guided/shelf.py`). Read from ERPNext's own counts (Bin) for every line that is kept in stock and not brought by its supplier. For a draft Sales Order the pieces that submitted orders asked for are taken off, as the shops are told their stock; a submitted one looks at its own shelf as it is. The card's title and reason change, the buttons stay (after the Sales Order is submitted none is dark), and a list says "The goods are not on the shelf" in place of the usual next action. It is a warning: ERPNext refuses the Delivery Note, not the store app, and only where negative stock is not allowed. Goods that their owner supplies order by order (`supply_orders.py`) are left out while the Sales Order is a draft, since submitting it is what orders them. A payment to check, a question of the shop or an order on hold is said first.

**Counting them from the order** (`guided/counting.py`, from 27 Dec 2026). Whoever ERPNext lets create and submit a Stock Reconciliation gets **They are there: count them** on that card: first once the Sales Order is submitted, beside the submitting before that. It counts only the goods that this order needs and the books do not have, in the warehouse of the order's line. ERPNext's own Stock Reconciliation is made and submitted as that person: with the purpose Opening Stock and ERPNext's temporary opening account for goods without a stock entry in that warehouse, with the purpose Stock Reconciliation and the company's Stock Adjustment account for any other. The cost ERPNext has in that warehouse is kept. Without one the window offers, in this order: the cost in another warehouse of the company, the cost on the Item, what it was last bought for, and an estimate from the selling price, which is offered only where the Store Connection says how (**Estimated Cost: Selling Price Divided By**, empty by default). A comment on the document names the Sales Order, and says so where the cost is an estimate. When the books changed between opening the window and booking, nothing is booked.

**Which pieces are in the parcel** (`guided/numbers.py`). ERPNext books the oldest serial numbers out by itself, whatever was packed, and the customer's guarantee and a return then go by a piece that somebody else has. On a draft Delivery Note with such goods **Write which pieces you packed** comes before **Send it out** or **Hand it over**. It refuses a number that is not this product's, stands in another warehouse or was sold already. For goods with a batch the card names the batches that ERPNext will book ("Pack these: ..."), in the order Stock Settings says (Pick Serial / Batch Based On; Expiry for goods that expire). On a return of which only some pieces came back, **Tick the pieces that came back** comes before it is booked. A login that may not create a Serial and Batch Bundle is not asked, and ERPNext picks as before.

**What happened last.** The line "Last:" names the last thing that happened, by ERPNext's own times: a payment booked after the goods left, a person's check of a payment, **Dealt With by Hand**. A refund at the shop is told with its time where the shop's record holds one (a Medusa store's does). Where it does not, the refund is the last thing told while the order waits for a person over it, and stands right before the person's answer afterwards.

**Once the goods have left.** The card says it in the words of the order's own steps: **Handed over** for an order the customer collected, **Sent out** for one that is brought. **Delivered** is said only where a rider's run or a Shipment records that the customer has the goods; nothing else knows it. "Nothing more needs doing" is said only when that is so. While the order's draft Payment Entry waits, the card reads "Nothing more needs doing for the goods. Its payment is still to book." and is not shown as finished; where the shop was paid and no draft was made it says so and points to the Sales Order's comments, which say why. The line **Last:** names what happened last by ERPNext's own times, so a payment booked after the goods left is the last thing told.

**With one of our own riders** (`docs/DISPATCH.md`; only where the Dispatch Board is on). An order whose goods left waits on the board: **Send it with a rider or a courier** opens it with this order ticked. On a run the card says so and has a light **Open the rider's run**, because the rider acts. Could the rider not deliver it, the card says who, when and why, and **Send it again** leads back to the board; **Book the goods back into stock** opens a return, as after a courier. A run that brought it or gave it up is told by "Last:".

**No button that ends in ERPNext's refusal** (`guided/addresses.py`). ERPNext fills the customer's addresses into a Delivery Note each time one is made, saved or submitted, and reads each with the rights of whoever is signed in. Stock staff may make Delivery Notes; whether they may read an Address is each site's own rule (the suite's `erpnext/staff/read_addresses.py`, the owner's decision for each site). On a site where a login may make the note and may not read the customer's address, a press on **Make its Delivery Note**, **Send it out** or **Hand it over** would end in "Not permitted ... Address". The line asks first: such a login is not offered those buttons and reads "Someone with the Sales User role makes and submits the Delivery Note. ERPNext does not let your login read this customer's address, and it refuses a Delivery Note without that. A System Manager can let your role read addresses." What needs no address stays theirs: Ready to Collect. The same holds for receiving: a login that may not read the supplier's address is not offered **Receive the goods** or **Put the goods into stock**, in the lists, on a request's page and on the forms, and reads who does it. The question reads only and grants nothing; ERPNext asks again when the document is made.

Who may do what in ERPNext is unchanged. Two things follow that the owner may want to decide:

- **A cashier** whose only role is the till's (`tills.py`) can open neither Orders and Shops nor a Delivery Note. The hand-over at the counter is made by a login with Sales User, Stock User or a delivery role.
- **Accounts** are not shown store orders. Their line over a Payment Entry holds the order's number, shop and steps, not the customer.

Who did what is read from the store order (who checked a payment, who pressed Ready to Collect, what the store app submitted) and from ERPNext's own record of a document's changes (who submitted the Sales Order, the Payment Entry, the Delivery Note). Where that record does not tell, the sentence names nobody.

## An order sent, invoiced or taken back in parts

A store order's taxes, delivery fee and rounding are fixed amounts in its Sales Order. Each Delivery Note, invoice and credit note takes its share of them, by the value of its goods before tax, and the last one takes what is left, so that the parts add up to what the customer paid (`order_parts.py`). The share does not look at each line's own tax. The delivery fee is shared too: a person who does not give the fee back on a return types 0 in that row, and it stays. A document that also holds other goods is left as ERPNext makes it.

A Sales Order that staff make at a quantity price keeps that price when it is sent in parts (`agreed_prices.py`).

## Not yet

- Payment Entries submitted by the store app (also for a paid order that submits itself, 7 above), refunds as credit notes, and Payment Entries for amended Sales Orders whose first one was already paid: a person does these.
- Telling a WooCommerce store any other status of an order than completed. A Medusa store and the Delivery Engine are told more: shipped and arrived (`docs/MEDUSA.md`, `docs/DELIVERY_ENGINE_FIELDS.md`), and ready to collect and collected (6 above).
- Reading the Delivery Engine's shipments (dispatched, in transit, delivered, tracking): they are in its own tables, which the store can not be asked for (`docs/DELIVERY_ENGINE_FIELDS.md`).
- Webhooks: orders are read when a person asks, or every hour (or five minutes) when ticked. The staging shop sends no webhooks.

## For whoever builds on it

`woocommerce/orders.py`: `bring_in_orders`, `read_due_stores` (hourly), `read_and_make`, `read_orders` (every reading with WooCommerce's `after`, those after the first also with `modified_after`, none without the day: `no_day_words`), `keep_order`, `make_sales_orders`, `make_sales_order`, `payment_problem`, `accept_payment`. Tests: `tests/test_orders.py`, with made-up orders and the tests' own company (`tests/erp.py`).

`guided/orders.py` (part 8): `path(order, lines=(), here=None)` is the one function; `for_document(doctype, name=None, sales_order=None)` (whitelisted) gives it for an ERPNext form; `todo`, `todo_of` for a row; `home_groups` for the groups of accounts and a storekeeper, twenty rows of each, and `whole_group` for one of them with every row at `store-home/tasks/<group>` (a new group goes into `_group_makers`; whose work it is into `WORK_OF_LIST` of the script); `order_of` finds the store order of a document. It calls `simple.next_step` for what was already decided and adds nothing to it but names and sentences. The line is drawn by `public/js/store_guided_orders.js` (`window.storeGuided`, loaded by Orders and Shops and by the six forms that carry the line, never by other pages) with `public/css/store_guided.css`; `public/js/store_guided_form.js` puts it over those forms. Where the PIM's `window.pimJourney` is loaded it draws the whole way and the steps; without it the steps are a plain list. Tests: `tests/test_guided_orders.py`, `tests/test_guided_after_sale.py`, `tests/test_guided_withdrawn.py`, `tests/js/test_store_guided_orders.js`, `tests/js/test_store_guided_after_sale.js`. A window with Frappe's `depends_on` writes its boxes afresh a tenth of a second after one was left, and the first letters typed into the next are lost: show and hide boxes with `set_df_property` instead.

`payments.py`: `on_sales_order_submit` (a Sales Order's `on_submit`), `make_draft_payment_entry`, `account_for`, `check_payment_accounts` (the Store Connection's save), `forget_payment_entry` (a Payment Entry's `on_trash`). Tests: `tests/test_payments.py`, also for the cost centre.

`woocommerce/delivery.py`: `details` (one order's REST answer to the Store Order's delivery fields), `tell_sales_order`, `make_delivery_note`, `forget_delivery_note` (a Delivery Note's `on_trash`). Tests: `tests/test_delivery.py`, with made-up orders in the shapes the plugin's code writes.

`woocommerce/order_progress.py`: `on_delivery_note_submit` and `on_delivery_note_cancel` (`doc_events` in `hooks.py`), `tell_store_delivered`, `take_back`. The sender's part is `_order_status` in `woocommerce/sender.py` (kind of change `order.status.save`). Tests: `tests/test_order_progress.py`, with a stand-in for the store.
