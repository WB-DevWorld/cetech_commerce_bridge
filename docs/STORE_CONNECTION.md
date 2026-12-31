# A store's connection

How the store app reaches one store. From 18 November 2026, when Frank named the staging shop (`staging.cetechbpa.com`, decision D13). It reads, and from 0.6.0 it can create and change products, but only where a System Manager has allowed sending on the connection, with a key made for Read and Write (`docs/SENDING_PRODUCTS.md`). Nothing in the store app can delete anything at a store.

## Setting one up

1. In the store's WordPress, as an administrator: WooCommerce, Settings, Advanced, REST API, **Add key**. Give it a plain description ("CETECH store app, read only"), a user who manages the shop, and **Read** permission. WooCommerce shows the Consumer Key and Consumer Secret once.
2. In the PIM, as a System Manager: open the store's **PIM External Instance** and check that its Base URL is the store's address with https.
3. Open **Store Connections** and add one for that store. Paste the Consumer Key and the Consumer Secret into their boxes, and save. The person who made the key types it; it is never sent by chat or kept in a file.
4. Press **Test the connection**. Works means the store answered and accepted the key. The page then shows the store's WooCommerce version, its currency and how many products it has.

For sending, the key is made with **Read/Write** permission instead, What the Key May Do is set to Read and Write, and **Sending to This Store Is Allowed** is ticked. Both are a System Manager's, on the owner's word. Untick it to stop sending at once; changes then wait on the send list.

The key is kept encrypted by Frappe and is never shown again. To change it, paste a new one; the connection then shows Not Tested until it is tried. To stop the store app reaching the store at all, revoke the key in WooCommerce.

## What is on, and the ready-made set-ups

The connection has over 100 boxes. **What Is On**, at the top of its page, says in plain words whether anything goes to the store now, and if not why; what goes there, or is ready to go once sending is open; and what the store app does here. A box that is ticked and does nothing for this kind of store is not named.

**Use a ready-made set-up** (a System Manager, on a new connection, or under **Set up** on an existing one) offers the set-ups for the store's kind. The window lists each box that would change, with its value now and the new one, the boxes a person still has to fill in, and what is left out on purpose with the reason. **Put these on the form** ticks them on the form. Nothing is saved until the person presses Save, and the save checks everything as always.

| Set-up | Switches on |
| --- | --- |
| WooCommerce shop | Send Stock Figures, Send Prices, Take Stopped Products off Sale, Compare Every Day, Read Orders Every Hour and Every Five Minutes, Make Draft Payment Entries, Keep the Delivery Engine's Details |
| Medusa shop | Send Products (new ones arrive as drafts), Send Stock Figures, Send Tax Lines, Compare Every Day, Read Orders Every Hour and Every Five Minutes, Make Draft Payment Entries, Tell the Store When an Order Is Delivered |
| Practice shop | At WooCommerce: Send Stock Figures, Send Prices, Take Stopped Products off Sale, Compare Every Day. At Medusa: Send Products, Send Stock Figures, Send Tax Lines, Compare Every Day. No orders: a practice shop is often a copy of the real one, with real customers |

A set-up never ticks Sending to This Store Is Allowed, never types or changes a key or what it may do, never makes a store Live, and never switches a box off. What needs somebody else first, such as Send Packs of Several Units, is left out with the reason. Where sending is open already, the window says that what is switched on starts to go soon after the save. The lists are in `public/js/store_connection_set_ups.js`; a new switch gets its words there too (`tests/js/test_store_connection_set_ups.js` asks for them).

## New and approved products

For a WooCommerce shop, on the Products tab: **Send Approved Products by Themselves**, **Follow Approvals From**, **New Products Arrive As** and **Put New Products on Sale by Themselves**. Off, or as before, until a System Manager changes them; an upgrade changes nothing. Try them on a staging shop first. What each does: `docs/SENDING_PRODUCTS.md`, "By themselves".

## Delivery

At the end of the connection's page, two ticks, both off until a System Manager ticks them (from 28 Nov 2026, not released; `docs/ORDERS.md`, parts 4 and 5):

- **Keep the Delivery Engine's Details**: each store order read keeps what the CETECH Delivery Engine recorded at checkout, shows it on the Store Order, says it on the draft Sales Order in a comment, and offers Make its draft Delivery Note on the Store Order. It only reads. The Delivery Note is made only for a login that may make Delivery Notes in ERPNext: a Sales Manager or System Manager who also has ERPNext's **Sales User** or **Stock User** role.
- **Tell the Store When an Order Is Delivered**: once the submitted Delivery Notes of a store order's Sales Order deliver all of it, the order's status at the store is changed to completed, through the send list, and nothing else about the order. WooCommerce then emails the customer its Completed order email. It needs sending allowed, as above, and the store set to Live.

## Orders the customer collects, and paid orders

On the same tab, from decision D79 (26 Dec 2026, not released; `docs/ORDERS.md`, parts 6 and 7). One box that starts empty and two ticks that start off:

- **Days Kept for Collection**: a whole number. The last day to collect is the day a person pressed Ready to Collect plus these days. Empty, or 0, means the shop keeps no last day: none is written and none is told to anyone. It is used only where the shop's delivery system names no last day of its own (a Medusa store, or a WooCommerce shop without the Delivery Engine). For a WooCommerce order that the Delivery Engine handles, the engine's own day is read from its answer and kept on the order, and this number is not used (`docs/ORDERS.md`, part 6).
- **Tell the Store When an Order Is Ready to Collect** (shown for a Medusa store): at the press, a fulfilment of the order at Medusa, with `cetech_collect_by` in its metadata when there is a last day; at the Delivery Note that hands it over, that fulfilment marked delivered. The shop may then tell the customer. It needs sending allowed and the store set to Live.
- **Make Draft Sales Orders for Till Sales Too** (WooCommerce shops, under Orders): off, a sale at the shop's own till is left out when orders are read; on, it becomes a draft Sales Order that says the customer has the goods. `docs/ORDERS.md`, part 1.
- **Submit a Paid Order by Itself**: a paid order whose draft Sales Order is exactly the shop's order is submitted by the store app, every five minutes. **Only Orders Placed From**, beside it, is the moment the tick was set, written by the store app; unticking clears it. No Payment Entry and no invoice is ever submitted.

## Delivery set-ups, and the hold on new products

Under **Delivery Set-ups**, on the tab Delivery and Payments (26 Dec 2026, not released; `docs/DELIVERY_SETUP.md`):

- **Hold New Products Until Delivery Is Set Up**: off until a System Manager ticks it. Then a product this shop does not have yet waits on the send list, Held Because "No Delivery Set-up for This Shop Yet", until a person has checked a delivery set-up for the country the shop sells in: the country of the connection's **Market**, and for a shop with no market any checked set-up of the shop. A product whose delivery wish says customers collect it waits until a checked set-up has a pick-up choice ("No Pick-up Choice at This Shop Yet"). It goes by itself afterwards. A product the shop has is never held, taken off or frozen, and stock figures, prices and stops are never held. Unticked, nothing is asked and nothing waits. The box holds new products and nothing else: a Medusa shop is told a product's delivery wish (`metadata.cetech_delivery_wish`) whenever a person wrote one, ticked or not.
- **This Shop's Delivery Set-ups**: one line for each set-up of the shop, with its country and place, how many choices it holds, and whether it counts or what is missing; how many new products wait; and, while the box is ticked and no set-up counts, the country one is needed for. **Add a delivery set-up**, under **Set up** top right, opens a new one for this shop, with the market's country filled in. The button is for a PIM Manager and a System Manager.

A set-up is words: which choices the customer has, and the promise of each. The store app prices no delivery and writes nothing to the Delivery Engine or to a Medusa shop's delivery choices. Ticking the box before the shop has a checked set-up makes every new product wait, which is what it is for; changing the Market, or unticking the box, gives the waiting products their place in line back at once.

## Each shop's words, each company's SKU and wholesale

Under **Each Shop's Words, Each Company's SKU and Wholesale**, on the tab Products (26 Dec 2026, not released; PIM D80). Four ticks, all off until a System Manager ticks them; with all off a shop gets exactly what it got before. `docs/MEDUSA.md` says what the shop is sent.

- **Send Each Shop's Own Words** (a Medusa store): each shop whose line under Sales Channel for Each Medusa Sales Channel names its PIM sales surface gets the words and search phrases approved for it alone.
- **Send Only the Words for This Shop's Country** (any store): of the words for places, only those for the country of the connection's Market. The save asks for a market.
- **Send Each Company's SKU** (any store). A WooCommerce shop belongs to one company, so each product, choice and pack is sent with the SKU the PIM gave the company in **Company for Orders** (or in the connection's market), in place of the item's PIM code; the save asks for that company. `docs/SENDING_PRODUCTS.md`, "Whose SKU a product has at the shop", says when and what stays. At a Medusa store: beside each seller of an item, that company's SKU, used only while Several Companies May Sell the Same Product is ticked.
- **Say Where Wholesale Begins** (a Medusa store): where quantity prices are sent, a last quantity price that ends in ERPNext goes without its end, and the shop is told from how many pieces wholesale begins.

The two for a Medusa store alone are refused on any other store. Each is said in What Is On, and a ready-made set-up leaves all four out, with the reason.

## Search title and description

Under **Search Title and Description** on the connection's page, one choice, **Send the Search Title and Description To**: None (the default), Yoast SEO or Rank Math. Not released (branch `cb/seo-fields`, 6 December 2026). A System Manager sets it, on the owner's word, to the SEO plugin the store uses; a PIM Manager sees it. With a plugin chosen, each product sent to the store carries its listing's approved Search Title and Search Description in that plugin's own fields, and only those the listing has: an empty one is never sent as a blank. It needs sending allowed, as above. What goes, and how a product already at the store gets them: `docs/SENDING_PRODUCTS.md`, "Search title and description".

On the staging shop, on 6 December 2026, both plugins were switched on (Yoast SEO 29.0 and Rank Math 1.0.283), and each warns in the shop's admin to keep only one. Which one a shop uses is the owner's to say for each shop.

## Which warehouses a shop sells from

**Warehouse for Order Lines** (Orders) and **Warehouses Whose Stock the Store Shows** (Stock and Prices) are the shop's own shelves. A warehouse for goods that were turned down, for goods on the road, or for goods that still wait to be checked, is refused when it is newly chosen in either box, with words that say why (`shop_shelves.py`, 26 Dec 2026):

| The warehouse | How ERPNext marks it | On a connection |
|---|---|---|
| Damaged on Arrival, Returns Quarantine | **Is Rejected Warehouse** is ticked | Refused when newly chosen |
| In Transit | **Warehouse Type** is Transit | Refused when newly chosen |
| Goods Received, To Check | **Warehouse Type** is Receiving, a type the suite's buying set-up makes and gives it | Refused when newly chosen: "... is a warehouse for goods that have arrived and still wait to be counted and checked" |
| The same, on a site where it has no type yet, or where a person gave it another | No mark | Not refused: only its name tells it apart, and a name is no rule. Do not choose it; run the buying set-up's step `warehouses`, which gives it the type |

A connection that named such a warehouse before the rule is saved as before, whatever else is changed on it. Only changing Warehouse for Order Lines to one, or adding one to the stock warehouses, is refused. A market's warehouses are not looked at here. Tests: `test_shop_shelves`.

## What the test does

Three requests, all reading: the store's status (`system_status`), one product (`products`, to learn how many there are) and, from 28 Nov 2026, the store's own currency setting (`settings/general/woocommerce_currency`). It keeps only the WooCommerce version, the currency the status reports, the number of products and **the store's main currency**, and nothing else of what the store sent. The two currencies can differ: a currency switcher at the store (WOOCS on the staging shop) makes the status report the currency it shows the asker, while the setting is the one the store keeps its prices in. A market is checked against the main currency (`docs/MARKETS.md`). A store that refuses the third reading leaves the main currency as it was known before; the test still works. A test only writes what it read: one with no key, or that could not reach the store, or that the store refused, empties nothing that was known (the staff guide's walk of 30 Nov 2026 saw a test with no key empty both currencies).

| Result | Meaning |
| --- | --- |
| Not Tested | The key it holds has not been tried. With no key held yet, the page says so instead: "No key has been entered for this store yet, so the connection has not been tested.", and what to do |
| No Key | No key has been entered yet, so nothing was asked of the store. A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection |
| Works | The store answered and accepted the key |
| Refused | The store answered no. What the Store Said gives its reason, never the key |
| Could Not Reach | No answer: wrong address, the store is down, or the line dropped. What the Store Said says which in words (no connection could be made, it did not answer in time, its security certificate was not accepted) |

## Who may do what

A System Manager enters and changes keys. A PIM Manager may open a connection and test it, and adds and checks the shop's delivery set-ups from it (the box that holds new products is a System Manager's). Nobody else sees connections: a Sales Manager or Sales User cannot open one, because it holds the store's key. What waits on a connection or a market therefore says, on the Store Order or price note, who acts.

**ERPNext's own permissions.** A System Manager alone cannot pick a price list, a Customer Group, a warehouse, an account or a tax template in a connection's boxes (Company for Orders, Warehouse for Order Lines, the stock warehouses, the two accounts, the price lists, and the Customer Groups and price lists of the B2BKing groups): ERPNext lets only some of its own roles read or pick those records, and System Manager is not one of them (the box answers "Insufficient Permission for Price List", say). The person who sets them up also needs ERPNext's **Sales User** role, which covers all five; **Accounts User** also does. Read in ERPNext's own permissions (16.51.1, on the laptop) on 30 November 2026.

## For whoever builds on it

All talk with a store goes through `woocommerce/client.py`: `ReadOnlyClient(connection).get(path, params)` to read, and `StoreWriter(connection).create(path, body)` or `.change(path, body)` to write, which refuses a connection that does not allow sending. Both read the key at the moment of the request, send it only over https, follow no redirect, stay inside the store's `/wp-json/wc/v3/`, and raise `StoreUnreachable` (it certainly did not reach the store), `AnswerLost` (it may have) or `StoreRefused`. The guard in `tests/test_bridge_app.py` fails if anything else opens a web connection, if the client gains a way to delete, or if a key field appears outside `Bridge Store Connection`.
