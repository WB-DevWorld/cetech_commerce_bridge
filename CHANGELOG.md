# Changelog

## Unreleased

### Take in as imported (branch `feat/lane3-bulk-take-in`, 28 November 2026, lane 3)

Needs cetech_pim with the imported mark (branch `feat/lane3-take-in-as-imported`: `services/imported.py`). Upgrading: `bench migrate`; it adds Take-In Runs and Intake Exceptions, a new action on Intake Batch and a new intake state on Store Product. One patch (`v0_12.intake_records_in_plain_words`) brings records a take-in made before 30 Nov 2026 to the words below; on a site without any it does nothing. Nothing is read from a store but pictures, and nothing is written there.

- **Take in as imported** (`docs/INTAKE.md`, part 5): on a Store Connection, Bringing in > Take in as imported makes every product of the holding list a draft PIM product, as the store has it: name, the store's whole name as the title, short and long text, address name, pictures, family and category, brand, and one item for a simple product or for each variation, with the values of the family's variant dimensions. The PIM marks each one Imported, not yet refined. Each item is linked to the ERPNext Item that already has its code at the store (its SKU, then its number at the store); only where none has it does the PIM make the Item. This app still writes no ERPNext record.
- **Nothing is dropped unseen.** What cannot be read into the PIM's types is kept as the store wrote it and listed in **Intake Exceptions** with the reason in words: a value without a unit the attribute allows, a choice the PIM does not have, a brand or another category that is not mapped, an item whose ERPNext Item is already another product's, a picture that could not be read, a name already used in the family (the product is named with its store number), an address name longer than the PIM takes (cut at a hyphen; two products of the staging shop), a linked Item whose name has little in common with the store's. A Manager marks an exception Dealt with, with a note.
- **Only confirmed lines of The Map are used.** A product whose categories have no line mapped to a PIM family by a person is held back, listed with what The Map suggests for it and the line that decides it, and taken in by the next run once the line is confirmed. A grouped or external product is held back and listed.
- **In the background, in batches, resumable.** Each run is a **Take-In Run** whose page shows its numbers as it goes and loads itself again; Stop after this batch, and Go on from where it stood. A product that fails is rolled back whole and listed; the others go on. Each batch of 50 products is an Intake Batch, and **Undo this batch** removes what it made and what was listed about it, puts the store products back as waiting, and never removes an ERPNext Item that was already there. Refused at once when one of its products has been sent for review; otherwise the undo runs in the background (a batch of 50 took 8 minutes on the laptop, mostly ERPNext's checks before each Item the PIM made is removed), and the batch's page says it is being undone, or why it did not go through.
- **Run again, nothing twice.** A product already taken in is found by the store's number kept in the PIM and left as it is. One changed at the store since (the product, or a choice changed, new or gone) is listed once as Changed at the Store, and the PIM product is not changed. "Changed" means a change to what the take-in reads (name, text, address name, SKU, categories, brands, pictures, choices, the store's own product fields), not to a view counter, a price or a theme's setting: the fresh reading of 30 Nov changed 8,470 of the staging shop's 9,432 records, mostly by plugins' counters.
- **The store's own product fields** (Advanced Custom Fields, the group "CETECH Product Decision Support" made on staging on 30 Nov: value proposition, benefits, ideal for, what's included, warranty, datasheet, manual, certificate and six more) are kept as written and listed (Text Kept as Written), and passed on with the store's text. On 30 Nov the group applies to blog posts, not products, and no product holds a value yet.
- **The import keeps no profit, no till's stock and no visitor's address.** The fresh reading of 30 Nov found three plugins' fields the reading kept: a cost plugin's profit per product (`_alg_wc_cog_profit`, on 2,419 records), a till's stock per outlet (VitePOS `_vt_stocks`, 5,559) and the internet addresses of visitors to a product's page (WoodMart `woodmart_history_of_visits`, 3,933). They are now left out like cost and stock, and a profit counts as the store keeping a cost. Records already kept lose them at the next reading.
- **Pictures** are read through the one store client (`ReadOnlyClient.read_picture`): only the store's own pictures, on its own host or on WordPress's picture service under its own host (`https://i0.wp.com/staging.cetechbpa.com/...`, which is where all 10,701 of the staging shop's picture addresses are), over https with the certificate checked, without the key, only picture files of at most 15 MB, no redirects. The guard in `tests/test_bridge_app.py` still finds one reading request in the client.
- **Pictures not fetched yet are kept, and fetched later once.** A picture the store cannot hand out now (no answer, a certificate not accepted, busy), and every picture of a run started without pictures, is kept by its address on the product's line **Pictures Not Fetched Yet**. The next run with pictures fetches them for products already taken in, puts them on the product and closes the line; nothing is fetched or made twice, and what it made goes with the batch that made the product, so that batch's undo removes it too. A picture that will not come (not a picture file, not the store's own, too large, none at the address) is listed as Picture Not Taken In.
- **The Map says which products wait for a line.** A category line that is not mapped to a PIM family says that its products are taken in only once a person confirms it, and **Products held back for this line** opens them in Intake Exceptions.
- **Codes That Say Something** (report, PIM Manager): ERPNext Items whose code carries a colour, a size or quantity, a pack or other letters (decision D21), with the PIM item that links each, and store products sold with a pack or quantity choice (D22). It reads only; nothing is given a new code.
- Older tests changed with the rules: `test_overview` (two more entries under Bringing in) and `test_bridge_app` (two more record types of this app). `dev/practice_site/check_send_list.py` expects the two new menu entries where the record types exist.

What the checker found on screen on 30 Nov 2026 (`lane3.localhost`; faults 1 to 3 and wording rows W10 to W22, W24, W25 of `WORDING_FINDINGS.md`, round 4):

- **Products held back for this line** finds them. A product held back because its categories give it no PIM family now keeps the map line that decides it, also when that line is mapped to a PIM category with no family (the case the checker met: Drills). The button opens only the products held back. A later run fills the line on an exception listed before without it, and the patch fills it on a site at once (on `lane3.localhost`: the two drills, on line Drills).
- **Codes That Say Something is in the menu**, under Bringing in after Intake Exceptions, and on the overview's Bringing in card with a line saying what it is. The decision numbers D21 and D22 are gone from the screen: the column Why Listed says "The code says more than which item it is" or "A pack or quantity sold as a choice", and a line under the title says it is a list only and that Frank decides what happens to these codes. The Bringing in card no longer says "Nothing is changed anywhere": the take-in makes PIM products; nothing is changed at the store.
- **Intake Exceptions are read by the product's name.** Each exception keeps the store product's name (Product, read only), which is its title in the list, in links and in search, so a PIM Editor, who may not open the holding list, sees which product a line is about. The store number stays in the Store Product column. Only one status column in the lists of Intake Exceptions and The Map.
- **No Category at the Store**, a held-back kind of its own, for a product the store puts in no category (it was Category Not Mapped with "none" as the category).
- **The Map: Mapped, No Family.** A category line with a PIM category but no PIM family shows so in the list and says on its page that its products are held back until a PIM Manager chooses a family. The held-back reason says the same and who does it, in place of "is mapped, but to no PIM family. Confirm or map the line".
- **Reasons say who does what:** a brand not mapped ("A PIM Manager maps it there ... Then a PIM Editor chooses the brand on the product"); the web path the take-in could not use says the reason that applies (another product's text has it, naming it; or no letter the PIM can use) and calls it the web path (Slug), as the product text's form does; a product changed at the store says that undoing its batch removes all its products, up to 50, and that the next run takes them in again. Its page no longer says that a part was "kept as the store wrote it": "The store changed this product after it was taken in. Nothing in the PIM was changed."
- **A batch says in words what it made.** Made by This Batch on a product's line reads "Product: ...", "Its text in English (Ghana)", "Item CT-008419, with the ERPNext Item the PIM made for it" (or "linked to ERPNext Item ..., which was there before"), the pictures and the store's numbers, for both kinds of take-in, and stays after an undo; the written list of records the undo works from is kept and hidden. A batch of Take in as imported says Taken In By and Taken In On, not Approved; the list has no Approved On column.
- **An undone batch says what the undo did:** "This batch was undone by ... on ...: 50 products removed, with their text, pictures and items; 65 ERPNext Items the PIM had made removed; 34 ERPNext Items that were there before kept." (for batches undone from now on; one undone before says who and when).
- **Take-In Run:** the tick is "Take the Pictures In Too", as in the start window, and the count stays "Pictures Taken In"; Exceptions Listed by This Run has a line saying what it counts.
- The patch, on `lane3.localhost` (30 Nov 2026): 8,856 exceptions named; 3 held back turned No Category at the Store and 2 given their map line; 1,750 brand, 6 web path and 29 changed-at-the-store reasons in the new words, each with the fingerprint a later run computes (checked, read only), so nothing is listed twice; 4,678 batch lines (all of them) in words.
- Not changed here: the sentence for a second run in the Take in as imported window (W24) is on the Store Connection's page, which another session is changing.
- **The undo of Take in as new no longer deletes ERPNext Items itself** (asked by the store app's other session): ERPNext then dropped their item prices without a word. Each Item goes through the PIM's own removal (`cetech_pim.services.items.remove_item_made_by_pim`), which removes only an Item the PIM made and keeps one with a price, a stock record or variants, or one ERPNext still links to. The undo goes through, and the batch says what it removed and each Item it kept, with why ("1 product removed, with its items; 1 ERPNext Item the PIM had made removed. Kept: ERPNext Item CT-000123 is in use in ERPNext (it has a price), so it was not removed. Whoever looks after ERPNext Items decides what happens to it.").
- Seen on screen afterwards and corrected: an undone batch named the person looking as "You" ("undone by You on ..."); it now gives the person's name. The report's Why Listed column is wide enough for its words.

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
