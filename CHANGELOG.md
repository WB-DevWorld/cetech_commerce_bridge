# Changelog

## Unreleased

- **One line in the PIM's Sync Log for each product or choice a store confirmed** (branch `cb/sync-log`, step 3 of the 3 December plan; `docs/SENDING_PRODUCTS.md`, The PIM's Sync Log). When the send list has created or changed a product or a choice at a store and the store has answered that it is done, the PIM's Sync Log gets one Sent to Store line: the store, what the store holds and its number there, the listing when the change was about one listing, and the change's correlation id. Nothing is written for a change that failed, was refused, waits or is not confirmed, nor when a person says It arrived; categories, stock, prices and orders get no line. A line that cannot be written goes to the Error Log and never undoes or stops the sending. It needs the PIM's new kind of line (`cetech_pim` branch `feat/sync-log-store-app`, not released; `dev/PIM_REF` names it until the PIM releases it): on PIM 0.20.1 nothing is written and sending works as before. No switch: it only writes a record of what the store already confirmed, and sending itself stays switched off until a System Manager allows it. A product or choice change now names its listing in what is kept on the send list (never sent to the store), so a product listed before this version and sent again with nothing changed is listed once more, and goes as a change to the same product. Upgrading: nothing beyond `bench migrate`. New test: `test_sync_log_line`.

## 0.12.1 — 2026-11-30

On the same image base as 0.12.0 (`pim-0.19.0-on-043b0e7b`). Upgrading from 0.12.0: `bench migrate`; it adds Product Feeds (two record types and a menu line), a hidden Store Name on Store Order, Store Customer and Store Price Line (patch `v0_12.fill_store_names` fills older records without changing their dates), a result No Key on Store Connection, and Counts Last Time in words on Alerts. Nothing new is sent anywhere; a product feed is a file a person downloads.

- **Product Feeds** (`docs/GOOGLE_FEED.md`), in the menu under Channels: a feed in Google's format for the approved listings of one sales surface and language, with the ERPNext price list that gives the price, the warehouses that give availability, the currency (GHS to start with) and the shop's address that each product links to. A price list in another currency, or one not for selling, is refused when the feed is saved. Only a PIM Manager or a System Manager may see a feed, since its file carries prices.
- **The file**: made from each approved listing's current sealed copy, in both formats Google takes, XML (RSS 2.0 with Google's `g:` names) and tab-separated text. For each product: its Store SKU as id, title, plain-text description, its page on the shop (the shop's address and the product's Slug), the main picture and up to ten more, in stock or out of stock (never how many), the price from the price list valid today ("55.00 GHS"; a pack at its quantity times the item's price, with its quantity as `multipack`), brand, a GTIN when the ERPNext Item has a barcode that is one, the manufacturer model, `identifier_exists` no when there is none of these, condition new, Google's category when the sealed copy carries it (contract 1.4; a 1.3 copy simply has none), the PIM's category path, and for items of one product that differ, one item group with their colour and size. ERPNext is only read: price and stock are worked out as for the shop, so the file and the shop's page agree.
- **Left out, with the reason**: a listing that is not approved as it is now, has no sealed copy or an out-of-date one, has no price for today, no Slug, no main picture anyone may open (a private picture), or is not on the shop as far as the PIM knows (Only Products the Shop Has, ticked to start with). Nothing is made up in its place. Listings never approved are only counted.
- **The check against Google's rules**, on every file made (`docs/GOOGLE_FEED.md` lists what it covers and what it does not): the attributes Google needs, their lengths, the formats of addresses, pictures, availability, price ("120.50 GHS", the file's currency, not nought), condition, GTIN (length, check digit, no shop's own or coupon range) and the rest; no HTML or capitals for emphasis in a title or description; each Store SKU once; an item group shared by items that can be told apart; at least one product. A file that fails is still saved, with its problems on each item's line. Google's pages were read on 28 Nov 2026; nothing asks Google.
- **The feed's page** for a PIM Manager: **Make the file**, a line that says whether the last file passes Google's rules, the counts (in the file, with problems, left out, not approved yet), the two files to download, and one line for each listing with what to do. Each file made replaces the last one, under the same name, as Merchant Center wants. The same from a terminal: `bench --site <site> make-product-feed ["<name of the feed>"]`.
- **Sale prices in the file** (`sale_price`, `sale_price_effective_date`): when the sales surface's store has a Store Connection with Send Prices to This Store ticked and a Price List for Sale Prices, the sale the store app sends the shop goes into the file, lower than the normal price only, with its dates as Google writes them. Before, the file always gave the normal price, and Google refuses an item whose price differs from its page while a sale runs. A sale starting later with no end date stays out (Google needs an end), and the line says so. When the shop is sent its prices from another list than the feed's, the file says so under About the Whole File.
- **A pack the shop made up carries its item's GTIN**, as Google's gtin page asks; a pack with a barcode of its own ERPNext unit carries that one.
- **A sealed copy made by an older version of the PIM** is left out with those words (after the PIM's contract 1.3 to 1.4, every copy is), no longer as "changed or approved again"; the advice to prepare it again stays.
- Wording: the may-not-read reason no longer sends a System Manager to a System Manager; the Has Problems line also covers a file with no product.

- **Prices and sale prices waiting to go are taken back** (cancelled, with a note saying why), as group prices already were (`docs/PRICES.md`, Taken back). Before, a price removed from the price list or set to nought in ERPNext stayed waiting on the send list and would have gone once sending was switched on. Now the hourly working-out (and Send prices now) cancels a waiting normal price when the item has no price above nought in the list any more, or the store no longer has the product; and a waiting sale price when the sale list has no running or coming sale above nought for it, the sale is not lower than the normal price any more, the item has no normal price, or no sale list is chosen any more. When nothing can be worked out for the store (no price list, a list in another currency than the store's, a market that does not agree with the store), every waiting price and sale price of the store is taken back. Unticking Send Prices to This Store takes back every waiting price and sale change of that store. Group prices waiting for a store whose market does not agree with it are taken back too; before, they stayed waiting and could have gone. A change that has gone, or is going, is never touched.
- **Only a sale the store app sent is ended.** A sale that was waiting and never went is taken back, not ended. Before, it was replaced by an end of the sale, which would have emptied a sale price someone set at the store; such a waiting end, where no sale the store app sent is left to end, is now taken back too. A sale the store app sent, and the list no longer holds, is ended as before.

### Fixes from the staff guide's walk (branch `cb/guide-fixes`, 30 Nov 2026)

A helper wrote `docs/STAFF_GUIDE.md` and walked every screen as a Sales Manager, a Sales User, a PIM Manager and a System Manager (`Claude outputs/cb_lanes_2026-11-28/evidence_guide/`). Each fix has a test that failed before it (`tests/test_staff_guide_walk.py` and the JS tests). Upgrading: `bench migrate`; it adds a hidden Store Name box to Store Order, Store Customer and Store Price Line (filled for older records by the patch `v0_12.fill_store_names`, which changes no `modified`), a Counts Last Time box in words on Alerts, and the result No Key on Store Connection. Nothing new is switched on.

- **Numbers filled in.** Make draft Sales Orders answered "Draft Sales Orders made: {0}. Waiting for a person: {1} ..."; Send stock figures now and Send prices now would have done the same. Every page script's translate() now fills in the numbers it is given.
- **Sales staff have a way in.** The tile is shown to anyone who may read something the app's menu leads to, and Sales Managers and Sales Users may open the overview. Frappe shows each person only the counts and links they may open: a Sales Manager sees the two order counts and the cards Orders (Store Orders, Store Customers) and Stores and prices (Markets, Store Price Lines); a Sales User the order counts and Orders. Two cards are new on the overview for everyone: Orders, and Stores and prices (with Store Connections).
- **The store by its name, and a filter that works for Sales staff.** Store Orders, Store Customers and Store Price Lines keep the store's name (Store Name), shown in the lists in place of the store's code and used as the filter box. Filtering on the store's link answered Sales staff "Insufficient Permission for PIM External Instance"; the link is no longer a list column or a filter box. No permission on the store's External Instance or its connection was given.
- **The line at the top of a store order** names only the reader's own buttons: a Sales Manager is no longer sent to the Store Connection; a Sales User or PIM Manager is told what a Sales Manager does.
- **Test the connection with no key** gives its own result, No Key ("No key has been entered for this store yet, so the last test asked the store nothing. A System Manager enters the store's key ..."), not Refused and not "reached the store". A test writes only what it read: no key, a store that cannot be reached or one that says no empties nothing that was known (the store's currency and main currency stay).
- **The reading of orders says why it stopped in words**, once, with who acts ("The reading stopped. No key has been entered on this store's connection yet, ... What was read is kept."), not "No key has been entered for this store.." or a library's name for a timeout.
- **Alerts** shows Counts Last Time in words, one count to a line; the record the hourly check compares with is hidden.
- **Read the store's price rules** with nothing to list says why where the person is (a box on the connection, "Nothing to list") and opens no empty list; with lines, the list opens and the note shows for a while.
- **Numbers agree with their words** (rule 12): "1 order read", "1 draft Sales Order made; 1 order waits for a person", "for the store product ticked", "Put this store product back", "1 stock figure / 1 price / 1 group price put on the send list", "Map updated: 1 new line", "1 change put on the send list" (no "change(s)"), "The store says it has 1 product", "1 picture and gave it a number", "for 1 day or more". The note of Send prices now gives each count after its label ("Products the store has: 1. Prices put on the send list: 1. Unchanged: 0. ..."), so one and many always read right.
- **No batch code on screen.** "1 matched in batch 9mb0diavoa." is now "1 store product matched." with a link, "Open its intake batch, to see it or undo it.".
- **Small:** B2BKing Group is shown only on a line or store customer that has one (not "B2BKing Group 0" on a WoodMart line); a new Market's Currency starts empty, so a person chooses it; `docs/STOCK.md` names the button as the screen does, Send stock figures now.
- **Docs:** `docs/ORDERS.md` part 1 said a System Manager or PIM Manager presses Bring in orders; a System Manager does (or it runs every hour when ticked). The staff guide and the docs of the connection, orders, watching, wholesale, markets and intake follow the fixes.

## 0.12.0 — 2026-11-30

On the image base `pim-0.19.0-on-043b0e7b` (cetech_pim 0.19.0, Frappe 16.60.2, ERPNext 16.60.0). From Frank's brief of 28 Nov 2026 (the store app complete for production: sending, delivery, wholesale, quantity prices, markets). Upgrading from 0.11.x: `bench migrate`; it adds Markets (`Bridge Market`), B2BKing groups on a Store Connection (`Bridge B2BKing Group`), Store Price Lines (`Bridge Store Price Line`), and fields on Store Connection, Store Order and Store Customer. No patch, no existing record changed. **Everything new is off until a person turns it on**; the one thing always on is a guard that only holds back (a price for a choice whose stock is counted on its main product at 0).

- **Markets** (`docs/MARKETS.md`), off until a market is chosen on a Store Connection: a market (`Bridge Market`) holds a country, a currency, a language (en or fr), the company for orders, the warehouse for order lines, the stock warehouses, two price lists, a sales tax template and the delivery and tax accounts. A store whose connection names one takes all of these from it for orders, stock and prices, and only while the store's main currency, the market's, its company's and its price lists' currency are one; otherwise it stops for a person, saying why, and an order paid in another currency waits. Nothing is converted. The connection test also reads the store's main currency from its own settings, because a currency switcher changes the one its status reports. Upgrading: `bench migrate`; it adds Markets and a Market section at the end of Store Connection. No patch, no existing record changed.

### Fixes from the independent check of this round (30 Nov 2026)

An independent checker tested the round on screen from the docs alone (`Claude outputs/cb_lanes_2026-11-28/checker_round_0.12/`). Upgrading: `bench migrate` (labels, help and one section rule on Store Order, one help line on Store Connection). No patch, no new field.

- **The Market form draws again.** On Frappe 16.52 it showed headings and no boxes: a filter was set on the rows of the warehouses box, which has none (`TypeError ... get_field`).
- **A group's price list in another currency is refused** against the store's own currency (its market's, else its main currency, else the one the connection test read), not only against the list for its normal prices.
- **A WoodMart line's Up to Quantity** is read from the rule (its last tier's end; 0 when it runs on).
- **Group prices waiting to go are taken back** (cancelled, with a note) when the next working-out finds no valid price for that product and group, and when Send Group Prices is unticked. Before, a price removed from the list or set to nought stayed waiting and would have gone once sending was allowed.
- **A second reading of the B2BKing groups** marks a group gone only on a complete answer in B2BKing's own shape; any other answer changes nothing and says it could not be read.
- **A price for a choice whose stock is counted on its main product** at 0 or none, while the choice shows in stock, is not sent: the change stops for a person. Found by the run against staging the same day (line 32 of the sending sheet: WooCommerce then marks every choice out of stock; 66 products and 234 choices on staging). Always on; it only holds back (`docs/PRICES.md`).
- **Wording (rule 12)**: no key, a store that cannot be reached and a refusal said in words with who acts, without codes; a market saved for another reason names the store in another currency (by its name) and what to do; what an order waits for says who acts (Sales staff may open neither the connection nor the market); one clear message, and no jump to the desk's home, when a login may not make Delivery Notes; on hold, closed and delivered in full each say what to do; money with two figures after the point and its currency; a submitted Sales Order no longer called a draft (labels Sales Order and Delivery Note on the Store Order); no Delivery Engine section on an order the Delivery Engine did not handle; help lines that no longer send Sales staff where they may not go.
- **Docs**: Read the store's price rules is for PIM and System Managers (only they may open a Store Connection); a Sales Manager reads Store Price Lines in the menu, under Watching. The person who sets up price lists, Customer Groups, warehouses, accounts and tax templates in these boxes also needs ERPNext's Sales User role (or Accounts User): System Manager alone cannot pick them.

### Delivery and orders both ways (branch `cb/orders-and-delivery`, 28 Nov 2026)

From Frank's brief of 28 Nov 2026 (feature 2, Delivery). Upgrading: `bench migrate`; it adds a Delivery section with two ticks on Store Connection, and delivery fields, a Delivery Note link and a send-list link on Store Order. No patch, no existing record changed. **Both ticks start off**: until a System Manager ticks one, nothing new is kept, made or sent.

- **What the Delivery Engine keeps on an order** (`docs/DELIVERY_ENGINE_FIELDS.md`): read from the plugin's code on the staging and training shops, changing nothing. Its record is in hidden order and line fields, which WooCommerce's REST answer carries in `meta_data`, so the store app's read-only key gets them. Its shipments are in its own tables, out of reach.
- **Keep the Delivery Engine's Details** (`docs/ORDERS.md`, part 4): each store order read keeps delivery or pickup, the delivery option, the estimate, the area and zone, the charge quoted, cash on delivery, the pickup place and the plugin's own shipment; the draft Sales Order says them in a comment (no new ERPNext field). The area is cleared with the customer's details.
- **Make its draft Delivery Note** on a Store Order whose Sales Order is submitted, for a Sales Manager or System Manager: ERPNext's own mapping, the delivery details in its Instructions box, never submitted by the store app; ERPNext's own permissions hold. A draft made this way can be deleted as usual.
- **Tell the Store When an Order Is Delivered** (`docs/ORDERS.md`, part 5): once the submitted Delivery Notes deliver a store order's Sales Order in full, a new kind of change on the send list, `order.status.save`, makes the order completed at the store, and nothing else. The sender reads the order first and changes only one that is processing or on hold. WooCommerce emails the customer its Completed order email. A Delivery Note cancelled before the change went takes it back.

- **Wholesale through B2BKing** (`docs/WHOLESALE.md`), all off by default. On a Store Connection, a new last section, Wholesale and Quantity Prices: Read the B2BKing groups fills a table of the store's groups (number and name), each to be paired with an ERPNext Customer Group and a price list. **Send Group Prices to This Store**: every hour, each group's price from its list goes to B2BKing's field for that group on the products the store has, only when it changed, never empty or nought (`price.group.save`). **Set Customers' Groups from the Store**: a wholesale order puts its Customer in the paired Customer Group, unless a person chose another; the Store Customer keeps the store's group. Upgrading: `bench migrate`; it adds record types Bridge B2BKing Group and Bridge Store Price Line, ten fields on Store Connection, two on Store Customer, an hourly job. No patch, no existing record changed.
- **Store Price Lines**: Read the store's price rules lists B2BKing's published rules in words, the group prices, group sale prices and tiered prices the store's products hold beside ERPNext's, and WoodMart's quantity discounts when the shop can show them. It reads only; nothing is written to the store or to ERPNext.
- **Quantity prices** (`docs/QUANTITY_PRICES.md`): WoodMart 8.6.8 keeps its Dynamic Discounts where neither the store's key nor WordPress's API can read or write them. The store app reads them through a small helper's route, which is written up for Frank and not installed anywhere; until then the reading says so. A test now holds that a web order at a quantity price arrives at that price.
- The store client reads two public lists of a shop (B2BKing's groups and published rules) without the key; nothing else is read that way.

### Sending (branch `cb/sending-proof`, 28 to 30 Nov 2026)

- **A picture the PIM holds as a web address** (External URL) is fetched by the store once: the number the store gives it is kept, as for a link, and the next sending gives that number. Before, each sending made the store fetch it again and keep one more copy (`docs/SENDING_PRODUCTS.md`, Pictures). Found while writing the sending test sheet, 28 Nov 2026.
- **A product with only one choice at the store** gets no stock figure and no price of its own: only its choice does, as for any product with choices (`docs/STOCK.md`). Before, its main product was given the figure and the price as well, because its PIM product has one SKU. Found the same day.
- **A picture with no file name** goes without a name: WooCommerce 11.3.1 refuses a whole product whose picture name is null ("Invalid parameter(s): images"). Found by the first run against the staging shop, 30 Nov 2026.
- **A change at a number the store no longer has** gives the plain reason ("The store has no product at ... any more") for WooCommerce's real answer, 400 `woocommerce_rest_product_invalid_id`, as well as for 404. Found the same way.
- **The sending test sheet** (`docs/test_sheets/SENDING_TEST_SHEET.md`, 32 lines) and its runner (`dev/staging_proof/`): run against the staging shop on 30 Nov 2026 on Frank's word, 30 lines passed, line 18 not run (it needs a site the shop can reach), line 32 found that saving a choice whose stock is counted on its main product at 0 makes WooCommerce mark the choices out of stock.

## 0.11.1 — 2026-11-30

No change to what this app does. It is built on `pim-0.19.0-on-043b0e7b` (cetech_pim 0.19.0; Frappe 16.60.2 and ERPNext 16.60.0 as before), so that the image the new site runs holds the PIM release of 28 Nov 2026. Upgrading from 0.11.0: `bench migrate`; nothing of this app changes.

- Tests: two tests that named the PIM's publication contract version 1.3 now read it from the PIM (`cetech_pim.publication.CONTRACT_VERSION`), so they keep passing when the PIM moves to 1.4 (its Google category and French names).

## 0.11.0 — 2026-11-25

On the image base `pim-0.18.2-on-043b0e7b` (cetech_pim 0.18.2, Frappe 16.60.2, ERPNext 16.60.0). On Frank's "continue with completing the development of the commerce bridge... tackle multiple things at once" of 25 Nov 2026. Upgrading from 0.10.0: `bench migrate`; it adds Store Customers; a customer number, delivery method, customer's note and Dealt With by Hand on Store Order; a day count and a drafts day on Store Connection; a daily job. No patch, no existing record changed. Nothing is cleared until a person sets the days. **Make draft Sales Orders makes no draft until Drafts Only for Orders Placed From is chosen on the connection.**

- **Orders in a state the store app does not know** (`docs/ORDERS.md`): an order in another plugin's state (a till's "in the kitchen", say) waits for a person, saying the state, where it used to be marked Not for ERPNext without a word. When the store moves it on, the next reading puts it back to waiting.
- **Dealt With by Hand**: a Sales Manager who has done what an order waiting for a person needs presses it and says what was done. The order leaves Store Orders Needing a Person (and Payments to Check); nothing more is made from it; who, when and what stay on it. Before this, nothing could take an order out of that count.
- **Store Customers** (`docs/ORDERS.md`): each Store Order keeps the store's customer number. The first draft Sales Order for a number keeps its ERPNext Customer, and that customer's later orders go to the same Customer even after they change their email at the store. Guests are found by email, as before. In the menu under Orders.
- **Clearing customers' details** (`docs/PERSONAL_DATA.md`): on a Store Connection, Clear Customers' Details After (Days), 0 (never) until a person sets it. Then, once a day, settled store orders lose the store's record and the customer's name, email and phone, and finished messages their content, when nothing has happened to them for that long. Nothing in ERPNext is touched.
- **Drafts only from a chosen day** (`docs/ORDERS.md`): Make draft Sales Orders goes only through orders placed on or after Drafts Only for Orders Placed From, a day chosen on the connection; until it is chosen it makes no draft and says so, and it counts the older orders it left. Before, one press would have made drafts of every paid order a store ever had. Every hour, when ticked, starts no earlier than that day.
- **Make its draft Sales Order** on a store order's own page: an order still waiting, or one that waited for a person once its cause is put right. Before, such an order could never be tried again.
- **Dealt With by Hand for many orders** from the Store Orders list (Actions), with one note, up to 500 at once.
- **Delivery method and the customer's note** are kept on each Store Order and go on the draft Sales Order as a comment. The note is cleared with the other customer's details.
- Docs: the out-of-date "not built yet" lists brought up to date.
- Tests: one intake test made two products of one name in one family, which cetech_pim 0.18.1 refuses; they are now in two families.

## 0.10.0 — 2026-11-23

On the same image base as 0.9.1 (`pim-0.18.0-on-043b0e7b`: cetech_pim 0.18.0, Frappe 16.60.2, ERPNext 16.60.0). On Frank's choices of 23 Nov 2026. Upgrading from 0.9.1: `bench migrate`; it adds a sale price list and Read Orders Every Hour on Store Connection, two counts on the overview and Store Orders in the menu. No patch, no existing record changed. Nothing new is sent or read until a person turns it on.

- **Sale prices** (`docs/PRICES.md`): an optional second price list on the connection. The item's price there that runs today, or the next one to start, goes to the store as its sale price with its dates, when it is lower than the normal price. A sale the store app sent and the list no longer holds is ended at the store; a sale set at the store by hand is left alone.
- **Orders every hour** (`docs/ORDERS.md`): with Read Orders Every Hour ticked (it needs the company and warehouse for orders), the store's orders are read every hour, and waiting orders placed from the moment it was ticked become draft Sales Orders. Older orders, and orders waiting for a person, are left to a person.
- **Orders on the overview and in the alerts** (`docs/WATCHING.md`): two counts, Store Orders Needing a Person and Payments to Check; Store Orders in the menu. Sales Managers are now told in the bell when either count goes up; PIM Managers as before, for every count.
- The order reading turns the site's time into GMT before asking the store for orders changed since then (it made no difference on a site in Ghana's time).

## 0.9.1 — 2026-11-23

No change to this app but its image base and its version. It is built on `pim-0.18.0-on-043b0e7b` (cetech_pim 0.18.0; Frappe 16.60.2 and ERPNext 16.60.0 as before), so that the image the site runs holds the PIM release the staff test of the pilot needs. Upgrading from 0.9.0: `bench migrate`; nothing of this app changes.

## 0.9.0 — 2026-11-20

On the same image base as 0.8.0 (`pim-0.17.0-on-043b0e7b`: cetech_pim 0.17.0, Frappe 16.60.2, ERPNext 16.60.0). On Frank's choices of 20 Nov 2026 ("one price list", "check references only"). Upgrading from 0.8.0: `bench migrate`; it adds a Prices section on Store Connection and payment fields on Store Order. No patch, no existing record changed. No price is sent until a person turns it on.

- **Prices to the store** (`docs/PRICES.md`): each product's normal price from the price list chosen on the connection, a pack at its quantity times the item's price. Worked out every hour for a store with Send Prices ticked, sent like a product behind the same three locks. A product with no price keeps the store's; nought or an empty price is never sent; sale and wholesale prices stay at the store. Reads ERPNext only.
- **Payments on store orders** (`docs/ORDERS.md`): each order keeps its payment method, reference and refunds. Before a draft Sales Order is made, an order waits for a person when its payment reference is also on another order, when it was partly refunded, or when it says Paystack and holds no reference; a refund after the draft was made, the same. A Sales Manager presses The payment is right, with a note. Nothing goes into ERPNext's books.
- **Addresses from orders**: the billing address, and a delivery address of its own, become the customer's ERPNext Addresses (one the customer has is used again), named on the draft Sales Order. An address without a country is left out.
- **Choices in the daily comparison** (`docs/WATCHING.md`): for each matched product with choices, the store is asked for its choices' numbers and dates. A choice deleted at the store is Gone from the Store; one changed is read again and listed when it was matched; a new one is New at the Store.

## 0.8.0 — 2026-11-20

On the same image base as 0.7.0 (`pim-0.17.0-on-043b0e7b`: cetech_pim 0.17.0, Frappe 16.60.2, ERPNext 16.60.0). On Frank's choices of 20 Nov 2026. Upgrading from 0.7.0: `bench migrate`; it adds the Store Order record type, a small warehouse list, and Stock and Orders sections on Store Connection. No patch, no existing record changed. Nothing is sent and nothing is read until a person turns it on.

- **Stock to the store** (`docs/STOCK.md`): "what may be sold", stock on hand in the warehouses chosen on the connection less what Sales Orders reserve, in whole packs, never below nought. Worked out every hour for a store with Send Stock Figures ticked; a figure that changed goes on the send list and is sent like a product, behind the same three locks. Reads ERPNext only.
- **Orders from the store** (`docs/ORDERS.md`): Bring in orders (read only) keeps the store's orders as Store Orders; Make draft Sales Orders turns paid ones into **draft** Sales Orders at the prices the store accepted, with delivery and tax as charges, the customer found by email or made with a Contact. The store's total is never changed: a different total waits for a person. An order cancelled at the store after its draft was made waits for a person. Nothing is submitted; nothing is written to the store. Reading the staging shop's real orders waits for Frank's word.

## 0.7.0 — 2026-11-19

On the same image base as 0.6.0 (`pim-0.17.0-on-043b0e7b`: cetech_pim 0.17.0, Frappe 16.60.2, ERPNext 16.60.0). Upgrading from 0.6.0: `bench migrate`; one new choice in a Difference's Kind. No patch, no existing record changed.

- **Products deleted at the store** are found by the daily comparison. After the reading it asks the store for the numbers of all its products, and nothing else. A product the holding list has and the store no longer lists is marked gone, with its choices, and listed as a Difference, Gone from the Store. Only a complete answer is used.
- **Send missing categories** on a store plan, for a PIM Manager: the categories of the product's path that the store lacks go on the send list, the one above first, and are created at the store under it. A category of the same name under the same parent is never made twice, and a category the store has is never changed. Behind the same three locks as sending a product.
- **Pictures go to the store** (on Frank's choice, 19 Nov 2026). A picture the store does not have is given to WooCommerce as a short-lived link to this site, which WooCommerce fetches: good for 30 minutes, sealed with the site's own secret, one picture only, "not found" for anything else. The number the store gives each picture is kept in the PIM. A store plan whose only gap is such pictures can now be sent. No new password.
- **SEO text** was looked at again, on the staging shop's products: none has a title or description of its own, so nothing is brought in (`docs/IMPORTING_PRODUCTS.md`).

## 0.6.0 — 2026-11-19

On the same image base as 0.5.1 (`pim-0.17.0-on-043b0e7b`: cetech_pim 0.17.0, Frappe 16.60.2, ERPNext 16.60.0). Upgrading from 0.5.1: `bench migrate` and nothing else; it adds one field. Nothing is sent to any store after the upgrade: no store is Live with sending allowed.

**Sending a product to a store** (`docs/SENDING_PRODUCTS.md`), on Frank's "Build the sender" (19 Nov 2026). Nothing goes to a store until its External Instance is Live and a System Manager ticks the new **Sending to This Store Is Allowed** on its Store Connection, with a key made for Read and Write. Upgrading: `bench migrate`; it adds that one field. No patch, no existing record changed.

- **Send to the store** on a product's store plan (WooCommerce Publication Profile), for a PIM Manager: a plan that can go as it is goes on the send list; a product with choices as its main product and one change for each choice.
- **The WooCommerce sender.** A product the store does not have is created as a hidden draft, after asking the store for the same SKU or web address (if it has one, nothing is created and a person matches it first), and read back. A product the store has is changed: words, pictures, categories and attributes, never its status or visibility, and an empty list never clears the store's. No price, no stock, no deletion.
- **The send list** gains three reasons to hold a change: No Connection to This Store, Sending Not Allowed for This Store, Its Main Record Is Not at the Store Yet. A store's sender can now say why its store is held.
- **A store category mapped to a PIM category keeps the store's category number in the PIM**, so that a product in that category can be sent. One number for one PIM category; a second store category for the same PIM category is not kept, and the person is told.
- **The store client** gains `StoreWriter` (create and change only), which refuses a connection that does not allow sending, and tells "certainly did not reach the store" from "may have".

## 0.5.1 — 2026-11-19

On the same image base as 0.5.0 (`pim-0.17.0-on-043b0e7b`: cetech_pim 0.17.0, Frappe 16.60.2, ERPNext 16.60.0). Upgrading from 0.5.0: `bench migrate` and nothing else; no patch, no new field or record type. The setup run at the upgrade switches alerts on where the switch was never written; nothing else changes.

- **Alerts start switched on, as the Alerts page says.** On the practice site the switch read as off after 0.5.0: a page of settings takes its starting values only when someone saves it, and the hourly round had saved its counts first. The setup run at each upgrade now writes the switch when it was never written; a switch a person turned off stays off. The tests had always switched it on themselves, which hid this.

- **A suggestion never stops a PIM product being deleted.** On the practice site three store products still held the example "Heavy Duty Gloves" as their suggestion (from before 0.5.0), and that link stopped the PIM's Remove example products. Now, when a PIM product is deleted, every suggestion pointing at it is cleared first (a `doc_events` hook on PIM Product Model). A match a person confirmed still stops the deletion, on purpose.

## 0.5.0 — 2026-11-19

Built on the cetech_pim 0.17.0 image of 0.4.1 (`pim-0.17.0-on-043b0e7b`: Frappe 16.60.2, ERPNext 16.60.0). Upgrading from 0.4.1 or 0.4.0: `bench migrate` and nothing else; no patch, no existing record changed. Nothing is compared with a store until Compare Every Day is ticked on its connection; alerts start on their own (switched off on the Alerts page).

**Watching: the regular comparison and alerts** (`docs/WATCHING.md`). Both only read from the store. Upgrading: `bench migrate`; it adds two record types (Bridge Difference, Bridge Alerts), fields on Store Connection, Import Run and Store Product, a count on the overview, a Watching section in the menu, an hourly and a daily round. No existing record changes.

- **The regular comparison:** with Compare Every Day ticked on a store's connection, once a day the store app reads only what the store changed since the last reading (WooCommerce's "changed after"), updates the holding list, and lists Differences for a person: new at the store, changed after it was matched, the product count differs, a store number the PIM keeps that points at nothing. Found again, a difference stays one line; not found again, it becomes No Longer True. Seen and Resolved, with a note; Assign To gives it an owner. Compare with the store now on the connection.
- **Alerts:** every hour, when a count of what needs a person has gone up, every PIM Manager gets one notification in the bell. No email. Switched off on the Alerts page.
- **Suggestions leave out the PIM's example products.** A store product was suggested to an example product ("Possibly the Same", the gloves on the practice site, 19 Nov 2026). The products made by the PIM's Load example products, as its PIM Example Record lists them, are no longer looked at. A person can still match to one by hand.

## 0.4.1 — 2026-11-19

No change to this app's code. Built on the cetech_pim 0.17.0 image (`pim-0.17.0-on-043b0e7b`), which stands on a new base: Frappe 16.60.2, ERPNext 16.60.0, and the other apps at their releases for Frappe 16 (see the PIM's changelog). This app's full suite passes on those versions. Its GitHub check now installs Frappe 16.60.2 and ERPNext 16.60.0. Upgrading from 0.4.0: `bench migrate` with the new image, which runs the other apps' own upgrade steps too; take a backup first.

## 0.4.0 — 2026-11-19

Needs cetech_pim 0.16.0 beside it, and is built on its image. Upgrading from 0.3.3: `bench migrate` and nothing else; no patch, no existing record changed. It adds eight record types (Bridge Incoming Message, Bridge Handling Attempt, Bridge Store Connection, Bridge Store Product, Bridge Import Run, Bridge Map Line, Bridge Intake Batch and its item lines), their indexes, three counts on the overview, menu sections, and a second scheduled round. Still nothing is sent to any store, and nothing that comes in is acted on.

After the upgrade nothing reaches a store until a System Manager adds a Store Connection with a key, and nothing is taken into the PIM as new until a PIM Manager switches on "The PIM Makes ERPNext Items" in PIM Settings and chooses the item group for new Items.

**The incoming list.** The other half of the engine the send list began: every message from a store is kept first, then dealt with. **Nothing comes in and nothing is acted on by this version.** No receiver (the part that checks a message is genuine) and no handler (the part that acts on one kind of message) exists. The door turns every request away and keeps nothing; a message put on the list waits and says why. `docs/INCOMING_LIST.md` describes it.

Upgrading: `bench migrate`. It adds two record types, three indexes, two counts on the overview and a menu section, and changes no existing record.

- Two record types: `Bridge Incoming Message` (one message from one store, with its status) and `Bridge Handling Attempt` (one attempt and what came of it). PIM Manager and System Manager may read them; nobody may create, change or delete one by hand.
- `cetech_commerce_bridge/receiving/`:
  - put a message on the list (`inbox.record_message`); a repeat is kept once and counted;
  - work the list (`worker.process_due`), scheduled with the send list's round; messages about one thing are dealt with in the order they happened; a handler's work is kept only when it succeeds;
  - the door a store sends to (`door.receive`), and the contracts for a receiver and a handler.
- A field in a message shaped like a key or password is kept as "(not kept)".
- On the page of a message, for a PIM Manager: Try again now, Set aside (with a reason).
- The overview has two more counts, Messages Needing Attention and Messages Waiting. The menu has a Receiving section: Incoming Messages, Handling Attempts.
- The guard in `tests/test_bridge_app.py` now fails if a receiver or a handler is registered.

**A store's connection, read only.** Frank named the staging shop on 18 November (decision D13). A store can now be given a connection: a `Bridge Store Connection` holds the store's WooCommerce key, encrypted in Frappe's password store, and **Test the connection** reads two small things from the store (its status, and how many products it has) and writes down what came back. `docs/STORE_CONNECTION.md` describes it.

- Only a System Manager may enter or change a key; a PIM Manager may read the connection and test it. The key is never shown again, never logged, never put in an error.
- The address has to be https. A key pasted into the wrong box is caught (WooCommerce keys start `ck_` and `cs_`). A new key shows Not Tested until it is tried.
- All talk with a store goes through one client, `woocommerce/client.py`, and it can only read. The guard in `tests/test_bridge_app.py` was changed on purpose: it fails if anything else opens a web connection, if the client gains a way to write, or if a key field appears anywhere else.
- Still no sender, receiver or handler: nothing is sent, and nothing that comes in is acted on.

**Bringing a store's products in, read only.** The first step of moving the existing catalogue into the PIM. On a working Store Connection, **Bring in products (read only)** reads every product and variation of the store, in the background, into a holding list (`Bridge Store Product`), and matches each to the PIM. `docs/IMPORTING_PRODUCTS.md` describes it.

- Matching, first answer wins: the store's number already kept in the PIM; the SKU as a listing's store SKU; only then the SKU as a CETECH SKU or as the ERPNext item code held on one. When several fit, none is chosen.
- Each product says what to tidy before it can be taken in: no SKU, a shared SKU, no price, no picture, a numbered copy of an attribute, a cost kept at the store.
- Never kept: cost, stock figures, sales counts, key-shaped fields. Nothing is created in the PIM or in ERPNext; nothing is changed at the store.
- Each reading is an `Bridge Import Run` with its numbers; it can be stopped. Reading again counts unchanged and changed products, and marks the ones the store no longer has.
- One more count on the overview (Store Products to Match) and a Bringing in section in the menu.
- **Check the products again** matches every kept product again from what is kept, without asking the store.
- A variation that WooCommerce shows with its main product's SKU has no SKU of its own; a SKU that is only the store's own number is named as such.

**From the holding list towards the PIM, in bulk.** `docs/INTAKE.md`. Nothing creates a PIM product, an ERPNext Item, or anything at the store.

- **The Map** (`Bridge Map Line`): every category, attribute and brand the store uses, and the PIM family, category, attribute or brand it becomes. Lines with the same name as a PIM record are suggested; a PIM Manager confirms them together, corrects them, or leaves them out. A line a person decided is never changed by the store app.
- **Suggestions** on each store product: Same Product, Possibly the Same, or New to the PIM, with how close and why. From the name (without the selling line, numbers read apart), the brand and the family. Same Product only when every word of the PIM product's name is in the store's, nothing else is close, and no other store product is close to it.
- **Intake batches** (`Bridge Intake Batch`): tick store products and confirm their suggested PIM products, or leave them for later, at most 200 at a time. Confirming keeps the store's number in the PIM through the PIM's own route. Every batch says who approved what, and can be undone.
- In the menu: The Map, Intake Batches. On the Store Connection, a Bringing in button group.
- **Take in as new** (`woocommerce/take_in.py`): a store product with nothing like it in the PIM becomes a draft PIM product with one item per variation, each with its ERPNext Item made by the PIM (`cetech_pim.services.items.create_sku_with_item`, the PIM's D14, moved on 19 Nov 2026). Uses only confirmed map lines; reads measurements and choices into the PIM's types; checks the whole batch before writing; undo removes what it made unless it is in use or approved. Needs cetech_pim 0.16; `dev/PIM_REF` names its work branch until it is released.

## 0.3.3 — 2026-11-18

Needs cetech_pim 0.15.0 beside it, and is built on its image (`pim-0.15.0-on-95bf8e08`). Upgrading from 0.3.2: `bench migrate` and nothing else; no patch, no record changed.

- **WooCommerce is offered as a kind of store.** The PIM's External System form now offers System Code as a choice from the kinds of store the installed apps declare (the PIM's decision D28). This app declares one, WooCommerce (`pim_store_systems` in `hooks.py`). Nothing is sent to a store, as before.

## 0.3.2 — 2026-11-18

No change to this app. Built on the cetech_pim 0.14.4 image (`pim-0.14.4-on-0557b4dd`), which closes three ERPNext routes to an item's cost and stock for catalogue staff. Upgrading from 0.3.1: `bench migrate` and nothing else.

## 0.3.1 — 2026-11-18

Built on the cetech_pim 0.14.3 image (`pim-0.14.3-on-0557b4dd`) and needs it. Upgrading from 0.3.0: `bench migrate` and nothing else; no patch, no record changed.

- **A captured plan made on example products goes with them.** A captured plan still cannot be deleted by hand, by anyone. It now lets itself go when the PIM's **Remove example products** deletes it, which the PIM marks on each record it removes (`cetech_pim.services.examples.REMOVAL_FLAG`). Needs cetech_pim 0.14.3, which follows a removal from the example products through their snapshots to the plans built on them. Found on the practice site on 14 November, where the removal stopped on a captured plan and changed nothing.

## 0.3.0 — 2026-11-17

Built on the same cetech_pim 0.14.2 image as 0.2.0 (`pim-0.14.2-on-0557b4dd`). A site still on 0.1.2 can go straight to 0.3.0 with one `bench migrate`: it adds the send list of 0.2.0 and the overview together.

**The overview.** The store app's tile now opens a home page, `Store App Overview`, in place of the list of store profiles. Upgrading: `bench migrate`. It adds one page, six counts and a menu, and changes no record.

- Six counts: Changes Needing Attention, Changes Not Confirmed, Store Reference Problems, Changes Waiting to Go, Changes Sent Today, Store Profiles. Clicking a number opens exactly those records. A count is shown only to someone who may read what it counts: a PIM Manager sees all six, an Editor, Reviewer or Viewer sees Store Profiles.
- A menu that names things in words: Store App (Overview); Sending (Outgoing Changes, Send Attempts); Store plans (Store Profiles, Captured Plans). It replaces Frappe's computed menu, which showed the long record type names (finding 6 of the live walk of 13 November).
- Not changed: the record types' own names, which still show as page titles and on the Add button ("Add PIM WooCommerce Publication Profile"). Renaming them is a separate step.

## 0.2.0 — 2026-11-14

The first part of the foundation for sending. Built on the same cetech_pim 0.14.2 image as 0.1.2 (`pim-0.14.2-on-0557b4dd`).

The send list: the lasting list of changes meant for a store. **Nothing is sent by this version.** No sender for any store exists, so every change put on the list waits and says why. Nothing puts a change on the list yet. `docs/SEND_LIST.md` describes it.

Upgrading from 0.1.2: `bench migrate`. It adds two record types and three indexes, and changes no existing record.

- Two record types: `Bridge Outgoing Change` (one change for one store, with its status) and `Bridge Send Attempt` (one attempt and what came of it). PIM Manager and System Manager may read them. Nobody may create, change or delete one by hand.
- `cetech_commerce_bridge/sending/`: put a change on the list (`outbox.enqueue_change`), work the list (`worker.process_due`), and the contract for a sender (`senders.py`). The same change asked for twice is listed once. A newer change to the same thing replaces older ones that have not gone out, and an older one that turns up late never goes. Changes to one thing go out in order. A failed attempt is tried again after 1, 5, 15, 60 and 240 minutes, five attempts in all, and then stops for a person. When it is not known whether the store received a change, it becomes Not Confirmed and is never sent again on a guess.
- A store's changes go out only when its External Instance and External System are enabled and its Outbound Mode is Live. Otherwise they wait, and the Held Because box says which of these holds them.
- On the page of a change, for a PIM Manager: Try again now, Cancel this change, It arrived, It did not arrive. Each records who decided, when, and a note.
- A scheduled round every few minutes (`scheduler_events`, "all"). It is the first scheduled job in either CETECH app. With no sender it sends nothing: it writes down why a change waits, and turns a change left in Sending for 15 minutes into Not Confirmed.
- The guard in `tests/test_bridge_app.py` now also covers the new record types (no password field) and fails if a sender is registered.
- **The store's reference for a PIM record** (`sending/store_ids.py`). A change can say which PIM record it is about and what kind of record that is at the store. The sender is then handed the reference the PIM already holds, and when the store confirms the change and names its reference, it is kept in the PIM's own table, `PIM External Entity Mapping`, through the PIM's own function. This app keeps no second table. A reference that does not agree with what the PIM holds is never written over: the change stays Sent, says which two do not agree, and a PIM Manager settles it with Reference checked. Four new boxes on an outgoing change: Kind of Record at the Store, Language, Reference Kept in the PIM, Reference Problem.

## 0.1.2 — 2026-11-14

Released next to cetech_pim 0.14.2; the base in `dev/image/BASE_IMAGE` is the PIM's 0.14.2 image (`pim-0.14.2-on-0557b4dd`). Fixes from the first profiles and plans made on the live site, 14 November 2026, by a PIM Manager through this app's screens. Both plans were right. Nothing here publishes or sends, and nothing writes an ERPNext Item, stock, price or ledger record.

Upgrading from 0.1.1: `bench migrate` runs one patch, which gives each profile made before its on-screen name. It changes no date and nothing a plan is built from: a captured plan stays as current as it was. No contract change, nothing captured again.

- **A new profile starts in the catalogue's language.** The Language box was filled with the language of the person's own screen (English) where the catalogue's text is in English (Ghana); a profile left that way matched none of the product's listings. It now starts at the Primary Locale of PIM Settings and follows it when a Manager changes it. CETECH PIM did the same for its own boxes in 0.14.1.
- The **Series** box is off the new profile form. It had one choice and asked nothing.
- **The Listing box offers only listings that can be saved**: this product's, in this sales surface and language. Before, it offered every listing and the server refused the wrong ones on Save. The Sales Surface box follows the External Instance in the same way. The rules on the server are unchanged.
- **A profile has a name.** It was shown by its code only, `PIM-WOO-00001`. It is now called after its product and its sales surface, "Example: Work Gloves on Example web store", with the language added when it is not the main one. The name is written when the profile is saved, and profiles are found by it.
- **The plan review shows names.** Profile, product, language, store and sales surface read as their name with the code after it, "Example: Work Gloves (example_work_gloves)", and the page is headed by the profile's name. The names are the ones the form has already loaded for the person; nothing more is asked of the server. The code that was recorded always stays on the line.
- Not changed: the plan review still lists the participating listings by their codes (`PIM-LIST-00001`). The form holds no names for them, and fetching them would mean a new request from a screen that today asks the server for one thing only. The line under Variations says what each listing is: the choice and its Store SKU.
- Not changed: a warning on a plan still names a specification by its code ("example_size is marked as a variant dimension but does not vary"). That sentence is part of the stored plan; changing it would make every captured plan read as changed. It goes with the next change to the plan itself.

## 0.1.1 — 2026-11-13

No change to this app. It is released again so that the image the site runs holds cetech_pim 0.14.1: the base in `dev/image/BASE_IMAGE` is now the PIM's 0.14.1 image (`pim-0.14.1-on-0557b4dd`). Upgrading from 0.1.0: `bench migrate` and nothing else.

## 0.1.0 — 2026-11-13

The first slice: the WooCommerce plan, moved out of `cetech_pim`. Nothing here publishes or sends, and nothing writes an ERPNext Item, stock, price or ledger record.

Needs `cetech_pim` 0.14.0 or later, the first version without the WooCommerce part. Installing on a site that used the WooCommerce records inside the PIM: `bench --site <site> install-app cetech_commerce_bridge`, then `bench --site <site> migrate`. Every profile and plan is kept; `docs/DELIVERY.md` says what was tried.

- A Frappe app of its own, `cetech_commerce_bridge`, that depends on `cetech_pim`. The PIM does not know this app: it names no store and never imports it. A test here fails if that changes.
- Moved from `cetech_pim` 0.13.0 as they were, with only their import paths and module name changed: the plan builder (`woocommerce/transform.py`, adapter contract 1.3), the plan from records (`woocommerce/plan.py`), the sealed plan for review (`woocommerce/plan_snapshots.py`), the profile rules (`woocommerce/profile.py`), four record types, the Capture button and the plan review screen, and their tests.
- The record types keep their names (`PIM WooCommerce Publication Profile` and the three others), so their records stay where they are. They now belong to the module Commerce Bridge.
- The app registers its adapter with the PIM through the hook `pim_publication_adapters`. The snapshot read checks it uses are the PIM's (`cetech_pim.publication.access`).
- An entry on the apps screen, CETECH Commerce Bridge, for anyone who may read store plan profiles. It opens the list of profiles, with a menu of the two record types. This replaces the two WooCommerce lines that were in the PIM's menu.
- `dev/laptop/`: adds the app to the PIM's laptop stack. `dev/image/` and the workflow `Suite image`: add the app to the suite image. `docs/DELIVERY.md`: the route to the practice site and the two settings only the owner can make.
- Not changed by the move: what a plan says. The "Pack size" choice is built as it was in 0.13; whether it stays is the owner's decision (D22 in `cetech_pim/CLAUDE.md`).
