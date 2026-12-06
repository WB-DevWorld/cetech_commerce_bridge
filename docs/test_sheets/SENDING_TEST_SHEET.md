# Sending: the test sheet for the staging shop

Feature 1 of the store app's five (the Commerce Bridge brief of 28 November 2026): **sending, fully tested**. It is proven when every line below has passed against the staging shop, `https://staging.cetechbpa.com`, with its evidence kept. Written on 28 November 2026 for store app 0.11.0, from the code in `woocommerce/sender.py`, `publishing.py`, `client.py`, `stock.py`, `prices.py`, `picture_links.py` and `sending/`.

## How it is run

The runner does every line, one after the other, from a laptop site, and keeps the evidence: `dev/staging_proof/`.

| Run | How | What it needs |
| --- | --- | --- |
| Against the stand-in shop | `bash dev/staging_proof/run_stand_in.sh <container> <laptop site> "<evidence folder>"` | Nothing. Nothing leaves the laptop; the key is made up |
| Against the staging shop | `powershell -File dev/staging_proof/Run-OnStaging.ps1 -IHaveFranksWord -Evidence "<evidence folder>"` | The three things below |

**Before the run against the staging shop:**

1. **The key.** A WooCommerce key on the staging shop with Read/Write permission, typed by Frank into the key tool (`_key_entry/ENTER_A_KEY.cmd`, choice 5, saved as `staging-shop-rw`). The launcher calls the key tool in its own shell; the key tool hands the key to that one command, and `docker exec -e CETECH_CONSUMER_KEY -e CETECH_CONSUMER_SECRET -e CETECH_SHOP_URL` passes it into the container from the environment, so it never appears on a command line. The runner takes it out of its environment at once, puts it in the run's Store Connection on the laptop site, and empties those two boxes again when the run ends.
2. **Frank's word for the run.** The runner refuses to start without `-IHaveFranksWord` (the Python runner: `--i-have-franks-word`). It is given only after Frank has said yes in the session, for that run.
3. **The staging shop's email stop on.** `staging-safety.php` stops all email and all webhooks. It was found switched off on 28 November and switched back on that day at 15:52 UTC on Frank's word (`Claude outputs/cb_lanes_2026-11-28/staging_changes/2026-11-28_1552_email_stop_on.md`). Staff have switched it off before, so it is read again just before the run. Line by line below, no line should make the shop send an email; with the stop on, none can.

The runner refuses any shop address but `https://staging.cetechbpa.com`, and any site whose name does not end `.localhost`. Give it a laptop site of its own: every run leaves its PIM records there, and the two apps' test suites need a site without them. It stops after the first line that fails, so that a person can look before anything more is sent (`--keep-going` goes on; a failure at line 3 or 4 always stops it).

**Each run has a tag** (the hour and minute it started, UTC). Every name the run gives starts `CETECH TEST <tag>`, every web address `cetech-test-<tag>-`, and every SKU is a PIM code from `CT-970001` up (the laptop site's SKU counter is moved there first, so a test SKU is never a code the real PIM will give). A second run never meets the first one's products at the shop.

**What stays at the shop.** The store app deletes nothing. The test products, their choices and the two test categories stay at the shop as hidden drafts, listed at line 32. Whether a person removes them later is Frank's choice.

## The products

**Made-up test products,** created by the run as hidden drafts: a simple product (Hammer), a product with two choices (Pump: Volume 4.5 L and 20 L), a Saw (line 20), a Clamp (line 21), and two that the shop refuses and that are therefore never created (Door, line 16; Picture Drill, line 19). Two test categories: `CETECH TEST <tag> Tools` at the top and `CETECH TEST <tag> Drills` under it. The test products' picture is a copy of named product E1's picture, which the shop fetches from its own address (the shop could fetch it: read on 28 November, answer 200, image/png).

**The named handful of existing products,** chosen on 28 November from the staging shop's database (read only; numbers and SKUs only): published, in stock, a picture, never on any order line, in no WoodMart wishlist, no B2BKing visibility setting.

| | Number | SKU | Kind | Used by |
| --- | --- | --- | --- | --- |
| E1 | 21082 | `wofeng-wood-chisel` | Simple, one picture, one category, no gallery | Line 29 (its words changed and put back). Its picture's address is copied for the test products |
| E2 | 19980, choice 20581 | `security-door-g896-multiple-sizes-available-for-homes-and-offices`, choice `20581` | With choices (3, each with a normal price, no sale, stock not counted by the shop) | Line 28 (one choice's price changed and put back) |
| E3 | 23693 | `9-epica-pincers` | Simple, one picture | Line 16 (its web address, read only) |

Each is read at line 4, before anything is written, and the run stops there if one has changed in a way the lines rely on. At line 32 each is read again and compared with line 4.

## The rules that hold on every line

The runner checks these before each request leaves (`dev/staging_proof/proof_recorder.py`) and stops the request, and the run, if one would be broken. Line 31 checks them again over the whole run.

1. **A product is created only as a hidden draft.** Every new product is sent with status `draft` and catalogue visibility `hidden`; every new choice with status `draft`. Its name starts `CETECH TEST`.
2. **Status and visibility are never sent** to a product the shop has. A live product stays live, a draft stays a draft.
3. **Nothing is deleted.** Only GET, POST and PUT; the store app's client has no way to delete.
4. **Nothing is sent again on a guess.** A change whose answer did not come back waits for a person; it goes again only after a person says It did not arrive.
5. **A product or choice carries no price and no stock.** A price, a sale or a stock figure goes as a change of its own, with nothing else in it.
6. **A change goes only to a record this run made**, or to a named product in the one line that may change it.
7. **No key in the evidence.** The key travels only in the request's authorisation, which is never kept; the runner never prints it.

## What the shop could send (read on 28 November 2026)

Read from the shop's code and settings over SSH (`Claude outputs/cb_lanes_2026-11-28/evidence_sending/2026-11-28_email_triggers_reading*.txt`, `..._products_and_rules_reading*.txt`, `..._safety_plugin_reading.txt`), while the email stop was off: the table says what the shop would do without the stop. With the stop on, WordPress sends no email at all and no webhook.

| What could send | Reading | For this sheet |
| --- | --- | --- |
| WooCommerce's emails about orders and accounts | On | No line touches an order or a customer |
| WooCommerce low stock and no stock emails to staff | On (at 5 and at 0) | WooCommerce 11.3.1 sends them only when an order changes stock. A stock figure set through the REST API does not: the function that would fire them for other stock changes (`wc_trigger_stock_change_actions`) is called nowhere. All figures in line 22 are above 5 anyway |
| WooCommerce's own back-in-stock emails to customers | Off (`customer_stock_notifications_enabled = no`), 0 sign-ups | None |
| WooCommerce push notifications to staff's phones | Not switched on; fired only by the low and no stock events above | None |
| WoodMart waitlist (back in stock) | Off (`waitlist_enabled = 0`) | None |
| WoodMart wishlist emails (back in stock, on sale) | Both off. The theme still notes a product for wishlist owners when it comes back in stock or goes on sale, and drops the note at its next hourly run | The test products and E1, E2, E3 are in no wishlist (67 products are), so nothing is noted |
| WoodMart promotional email | On, but sent only by a person from the wishlist screen | None |
| B2BKing emails (accounts, quotes, offers, messages) | On | None is about a product, a price or stock. B2BKing's only other mails go to its maker (a feedback form, an early-access form), never from a product change |
| Jetpack Subscriptions | On, for blog posts only, when one is published | Products are never posts and nothing is published |
| Wordfence alerts to staff | On for a blocked address, a lock-out and an admin login; its request limits are off | A WooCommerce key is not a login and does not count against lock-outs. Signing in as admin to look at the shop does send Wordfence's admin-login email |
| Webhooks | None set up | None |
| Delivery Engine | Sends no email in use (only its test scripts touch mail, to stop it) | None |

**Not email, but leaves the shop:** a picture the shop takes in is compressed by Smush through its maker's service and copied to the shop's file store by the media offloader, as every upload is; Jetpack and WooCommerce Analytics pass product changes to WordPress.com.

## The lines

Each line says what is done; what must be seen at the shop, read back through the REST API; what must be seen in the PIM and in the store app; the evidence kept; and whether the shop could send an email or a message. The evidence of each line is one file, `line_<number>.json`, in the run's folder: the checks (what was expected and what was seen), every request (method, path, what was sent, the status and a short form of the answer), what the runner read back, the send list's records (Bridge Outgoing Change with each Bridge Send Attempt) and the store numbers the PIM keeps (PIM External Entity Mapping). `summary.md` lists every line's result; `requests_all.jsonl` holds every request of the run.

"Nothing leaves" means the runner counts no request from the store app for that line.

### Locks and reading: lines 1 to 8

**1. No connection: the change waits and nothing leaves.**
- Done: the store (a PIM External Instance, Live, Enabled, for `https://staging.cetechbpa.com`) has no Store Connection. A PIM Manager presses Send missing categories on a store plan whose category the shop lacks (a carrier product, never sent itself).
- Shop: nothing leaves.
- PIM and store app: two changes on the send list, the top category first; both Waiting, Held Because **No Connection to This Store**.
- Email: none (no request).

**2. A key marked Read Only: sending is not allowed, and the form refuses to allow it.**
- Done: a System Manager adds the Store Connection with the key, What the Key May Do: Read Only, Sending to This Store Is Allowed not ticked. Then tries to tick Sending to This Store Is Allowed.
- Shop: nothing leaves.
- Store app: the connection keeps the shop's address from the store. Ticking is refused: "Sending needs a key made for Read and Write...". Both changes Held Because **Sending Not Allowed for This Store**.
- Email: none.

**3. Test the connection (read only).**
- Done: Test the connection.
- Shop: two readings (its status; its product count). No write.
- Store app: Result Works; WooCommerce 11.3.1; Store Currency USD; Products at the Store (about 4,636 on 28 November).
- Email: none (reading only).

**4. The named products and this run's names, read before anything is written (read only).**
- Done: the runner reads E1, E2 with its choices, and E3 (edit view), and looks for this run's names.
- Shop: E1 live, visible, simple, SKU `wofeng-wood-chisel`, one category, one picture, not on sale, its picture on `https://staging.cetechbpa.com/`. E2 live with choices; choice 20581 has a normal price, no sale price, stock not counted. E3 live with a web address. No product or category named `CETECH TEST <tag>`.
- Store app: what was read is kept as the "before" of line 32.
- Email: none.

**5. Sending to This Store Is Allowed not ticked: nothing leaves.**
- Done: What the Key May Do: Read and Write; the tick left off.
- Shop: nothing leaves. Store app: Held Because **Sending Not Allowed for This Store**. Email: none.

**6. The store not Live (Dry Run): nothing leaves.**
- Done: the tick on; the store's Outbound Mode set to Dry Run.
- Shop: nothing leaves. Store app: Held Because **Store Not Live**. Email: none.

**7. The store switched off: nothing leaves.**
- Done: Outbound Mode Live; the store's Enabled taken off, then put back.
- Shop: nothing leaves. Store app: Held Because **Store Switched Off**; once Enabled again, the top category may go and the child still waits, **Its Main Record Is Not at the Store Yet**. Email: none.

**8. Not ready: Send to the store refuses while a category has no number at the shop.**
- Done: the simple test product (Hammer) is made in the PIM and approved, its listing prepared; Send to the store.
- Shop: nothing leaves.
- PIM and store app: refused, "This product cannot be sent yet... use Send missing categories first"; nothing put on the send list.
- Email: none.

### Categories: lines 9 and 10

**9. Send missing categories: the parent first, the child under it, numbers kept.**
- Done: the two changes of line 1 are worked, in order.
- Shop: two categories created, `CETECH TEST <tag> Tools` at the top (parent 0) and `CETECH TEST <tag> Drills` under it; read back with their names and parents.
- PIM and store app: both changes Sent; the PIM keeps each category's number at the shop.
- Email: none. Nothing at the shop mails about a category.

**10. A category of the same name under the same parent is never made twice.**
- Done: a second PIM category with the top one's name, at the top, is put on the send list as Send missing categories lists one.
- Shop: one reading (a search by name under the parent); nothing created.
- Store app: Needs Attention, `already_at_store`: "The store already has a category ... Map it to this PIM category on The Map". The runner then cancels it.
- Email: none (reading only).

### Products: lines 11 to 21

**11. A simple product: created as a hidden draft, its picture fetched, numbers kept.**
- Done: Send to the store on the Hammer's plan; the change is worked.
- Shop: one product created (one POST; before it, one reading for the same SKU). Sent as `draft` and `hidden`, with no price and no stock, its picture as an address. Read back: draft, hidden, simple; its name and its SKU (`CT-97....`); in the Drills category and in Tools above it (the plan sends the product's whole category path); no price; stock not counted; one picture.
- PIM and store app: Sent; the attempt says "Created at the store as number ... (draft, hidden). Read back: as sent. The store fetched 1 picture(s)". The PIM keeps the product's number against the PIM product and the picture's number against its PIM Media Asset.
- Email: none. WooCommerce mails nothing when a product is made; the product is in no wishlist; Jetpack mails only about blog posts. The new picture goes through Smush and the offloader.

**12. Send to the store again with nothing changed: nothing is added.**
- Done: Send to the store right after line 11; the change it lists is worked; then Send to the store once more.
- Shop: the first press lists one change, because the plan now gives the picture by the number the shop gave it at line 11. It goes as one change (PUT) to the Hammer, the picture by its number; nothing is created. The second press sends nothing. Read back: still a hidden draft with the same one picture.
- Store app: first "listed 1"; then "listed 0, already 1": the change already there is named.
- Email: none.

**13. A product with choices: the main product, then its choices under it.**
- Done: the Pump (two choices, Volume 4.5 L and 20 L) is made and approved; Send to the store; the changes are worked.
- Shop: the main product created first (`draft`, `hidden`), then each choice under it (`draft`, no price, no stock). Read back: a hidden draft with choices; the customer chooses the Volume, 20 L or 4.5 L; two choices with the PIM's SKUs.
- PIM and store app: three changes; until the main product is at the shop each choice is Held Because **Its Main Record Is Not at the Store Yet**; then all three Sent. The PIM keeps the main product's number against the PIM product, and each choice's against its SKU.
- Email: none, as line 11.

**14. A change to a product already sent: words changed, status and visibility not sent, picture by its number.**
- Done: the Hammer's name and short description are changed in the PIM, approved again, its listing prepared again; Send to the store.
- Shop: one change (PUT) to the Hammer's number; nothing created. It carries no status and no visibility; its picture goes by the number the shop gave it, not as an address to fetch again. Read back: the new name; still draft and hidden; the same picture; one product with that SKU.
- PIM and store app: a new change, Sent ("Changed at the store as number ...").
- Email: none. The theme checks a changed product against wishlists; the product is in none.

**15. The shop already has the SKU: refused, matched, then changed, never made twice.**
- Done: on the laptop the PIM's number for the Hammer is taken away, as if lost. Its words are changed again and Send to the store pressed. Then the match is made as Store Products makes it (the PIM keeps the shop's number again) and Try again now pressed.
- Shop: first one reading for the SKU, which finds the Hammer; nothing created. After the match, one change (PUT) to the Hammer; still one product with that SKU.
- Store app: first Needs Attention, `already_at_store`: "The store already has a product with SKU ... Match it to this PIM product in Store Products ...". After Try again now: Sent.
- Email: none.

**16. The shop already has the web address: refused, nothing created.**
- Done: a test product with choices (Door) whose web address is E3's; Send to the store. (A product with choices carries no SKU of its own, so the shop is asked for the web address.)
- Shop: one reading for the web address, which finds E3; nothing created; E3 unchanged.
- Store app: the main product Needs Attention, `already_at_store`, "...the web address ... Match it ..."; its choices still wait for it. The runner then cancels the three.
- On a laptop site that ran the sheet before, the earlier run's Door gives up that web address in the PIM first (the PIM gives a web address to one product only). Laptop only.
- Email: none (reading only).

**17. The shop no longer has the number the PIM holds: refused, nothing changed.**
- Done: the runner reads number 987654321 at the shop (not found), then on the laptop gives the Hammer that number in the PIM, and puts a change on the list as Send to the store would.
- Shop: one change tried at `products/987654321`, answered 404; nothing changed anywhere.
- Store app: Needs Attention, `not_at_store`: "The store has no record number ... any more...". The PIM's number is put back; the change cancelled.
- Email: none.

**18. A picture by the short-lived link of 0.7.0 (only from a site the shop can reach).**
- Done: a test product whose picture is a file on the site that sends; Send to the store.
- Shop: the product created; its picture fetched through `https://<the site>/bridge-picture/...`; read back with one picture.
- PIM and store app: Sent; the picture's number kept.
- **Not run from a laptop site**: the shop fetches the link from the site that sends, and cannot reach a laptop. It runs from a site the shop can reach over https (the new site, or `pim.cetechbpa.com`). On a laptop the runner marks it NOT RUN and line 19 shows what the shop does instead. Frank's choice where it runs.
- Email: none, as line 11.

**19. A picture the shop cannot fetch: refused, nothing created; the link's own checks.**
- Done (from a laptop site): a test product (Picture Drill) whose picture is a file on the laptop; Send to the store. Then, on the laptop, the link is opened as the shop would, changed, and opened after its 30 minutes.
- Shop: one reading for the SKU, then one product request, refused with 400 (WordPress refuses an address on the laptop: `woocommerce_product_image_upload_error`); read back by SKU, nothing created.
- Store app: Needs Attention, `picture_not_fetched`: "...Check that the store can reach this site ..., then Try again now". On the laptop: the link opens the picture; with its seal changed, not found; after 30 minutes, not found. The runner then cancels the change.
- Email: none.

**20. The shop cannot be reached: tried again later, created once.**
- Done: a test product (Saw); Send to the store; for its first attempt the runner cuts the line on the laptop, before anything leaves. Then Try again now.
- Shop: first nothing. Then one reading and one product created; one product with that SKU.
- Store app: first Will Retry, `unreachable`, "The store could not be reached (...). Nothing was sent.", the next try a minute later. Then Sent.
- Email: none, as line 11.

**21. The answer is lost: Not Confirmed, never sent again on a guess, a person settles it.**
- Done: a test product (Clamp); Send to the store; the runner does not wait for the shop's answer (0.3 seconds), after the request has gone. Its words are then changed and Send to the store pressed again. The runner, as the person, looks at the shop for the SKU (up to a minute) and says It arrived with the number it finds (or It did not arrive, if it is not there).
- Shop: one request to create it; no second one before the person's word. At the end one product with that SKU, with the newer words.
- PIM and store app: the first change Not Confirmed, `answer_lost`, "The change went out and no answer came back ... Look at the store ..."; one attempt only. The newer change Held Because **An Earlier Change Is Not Finished**. After It arrived: the first Sent with the shop's number, the PIM keeps it, and the newer change goes as a change to that number. (After It did not arrive, the first goes again by the person's word, then the newer.)
- Email: none, as line 11.

### Stock and prices: lines 22 to 27

These go to the run's own test products (the Hammer, the Pump's two choices, the Saw, the Clamp), never to a named product.

**22. Stock: what may be sold, for a simple product and for choices.**
- Done: on the laptop, stock on hand less reserved in a warehouse of its own: 10, 11, 12, 13 and 14. On the connection, that warehouse chosen and Send Stock Figures to This Store ticked; Sending stock figures now; the changes are worked. Then Sending stock figures now again.
- Shop: five changes, each with only `manage_stock` and `stock_quantity` (the choices under their main product). Read back: the shop counts the stock, the figure sent, in stock.
- Store app: five figures listed and Sent; the second time, nothing listed, five unchanged. The Pump's main product gets no figure of its own.
- Email: none. See "What the shop could send": a stock figure through the REST API sends no low stock email, and every figure is above 5; nothing goes back in stock.

**23. Normal prices from the price list; a product with no price keeps the shop's.**
- Done: a selling price list in USD with prices for four of the five (25.00, 40.00, none for the Pump's second choice, 18.00, 12.00). On the connection, that list chosen and Send Prices to This Store ticked; Send prices now; the changes are worked.
- Shop: four changes, each with only `regular_price`. Read back: each price. The choice with no price in the list keeps the shop's (none), and nothing was sent to it.
- Store app: four listed and Sent; "1 with no price".
- Email: none. No plugin mails on a price; the products are in no wishlist.

**24. A sale price with its dates.**
- Done: a second price list in USD with the Hammer at 20.00 from today for seven days; chosen as the Price List for Sale Prices; Send prices now.
- Shop: one change with only `sale_price` 20.00, `date_on_sale_from` today 00:00:00 and `date_on_sale_to` in seven days 23:59:59. Read back: sale price 20.00, on sale, those dates.
- Store app: one sale listed and Sent.
- Email: none. The WoodMart on-sale email is off and the product is in no wishlist.

**25. The sale ended.**
- Done: on the laptop the sale's Item Price is deleted (the price list's way of ending a sale early); Send prices now.
- Shop: one change with an empty `sale_price` and empty dates, nothing else. Read back: no sale price, not on sale, the normal price 25.00 kept. From 6 Dec 2026 (not released) the store app first reads the product, and sends the end only because it still shows the sale of line 24 (`docs/PRICES.md`, Ending a sale).
- Store app: "1 ended". Email: none.

**26. The shop busy (503, answered on the laptop): tried again later.**
- Done: the Hammer's price set to 26.00; Send prices now; the runner answers 503 in place of the shop (nothing leaves) for the first attempt; then Try again now. The shop cannot be made busy on purpose, so the busy answer is made on the laptop.
- Shop: first nothing; then one change; read back 26.00.
- Store app: first Will Retry, `http_503`, "The store was busy ... Tried again later"; then Sent.
- Email: none.

**27. The shop broke while handling it (500, answered on the laptop): a person settles it.**
- Done: the price set to 27.00; Send prices now; the runner answers 500 in place of the shop (nothing leaves). The runner, as the person, reads the shop's price (still 26.00) and says It did not arrive.
- Shop: first nothing; then one change, by the person's word; read back 27.00.
- Store app: first Not Confirmed, `http_500`, "The store broke while handling the change ... Look at the store before going on", one attempt only, not tried again; after It did not arrive, Sent.
- Email: none.

### Named live products: lines 28 and 29

**28. A live product's choice: its price changed and put back.**
- Done: Send Stock Figures is unticked first (so no stock figure can reach a named product). On the laptop a PIM product holds E2's number and one SKU holds choice 20581's (as a match in Store Products would), with that choice's price raised by 0.01 in the price list; Send prices now. Then the price put back to the one read at line 4; Send prices now. The PIM's numbers for E2 are then taken away on the laptop.
- Shop: one change to `products/19980/variations/20581` with only `regular_price`, then one putting it back. Read back: the raised price, then the price of line 4. E2 itself is as it was: live, its attributes and pictures; its other choices' prices as they were.
- Store app: each Sent.
- Email: none. E2 is in no wishlist and not on sale.

**29. A live product's words: only the words go; it stays live with its picture and category; put back.**
- Done: on the laptop a PIM product holds E1's number. A change is put on the list holding a new short description (E1's, with one test sentence added), and also a status of draft, a visibility of hidden, and empty picture and category lists, as a draft product's plan holds. Then a second change putting the short description back as read at line 4. The PIM's number for E1 is then taken away on the laptop. (Sending E1 from a full store plan is not done: that would also give E1 the PIM's own SKU and its pictures and categories, which cannot be put back through the store app.)
- Shop: one change to `products/21082` carrying the short description only: no status, no visibility, no empty lists. Read back: still live and visible; its picture, category and SKU as they were; the new words. Then one change putting the words back; read back as at line 4.
- Store app: both Sent.
- Email: none. E1 is in no wishlist and not on sale.

### A key the shop does not accept: line 30

**30. A key the shop does not accept (401): stops for a person; with the right key it goes.**
- Done: on the laptop the connection's secret is replaced by a made-up one; the Hammer's price set to 28.00; Send prices now. Then the right secret put back, Test the connection, Try again now.
- Shop: one change, refused with 401; nothing changed. Then one change; read back 28.00.
- Store app: first Needs Attention, `http_401`, "The store did not accept the key for this (...). Check that the key is made for Read and Write."; then Sent.
- With a key made for Read only at the shop, the shop answers the same way (401) to a change; trying that needs a second key in the key tool. This line uses the Read and Write key with its secret spoiled instead.
- Email: none. A refused WooCommerce key is not a Wordfence lock-out.

### The whole run: lines 31 and 32

**31. The rules held over the whole run.**
- Checked over every request of the run: none stopped by a rule; no DELETE; every new product sent as a hidden draft; no change with a status or a visibility; no change sent twice, and none tried again after Not Confirmed without a person's word; nothing left Sending, Waiting, Will Retry, Needs Attention or Not Confirmed.
- Evidence: `requests_all.jsonl` and this line's checks.

**32. What the shop holds at the end.**
- Read back: each product this run made is a hidden draft named `CETECH TEST <tag> ...`. E1, E2 (with its choices) and E3 are as they were at line 4: name, SKU, web address, status, visibility, words, price, sale price, stock, pictures, categories.
- Evidence: the list of what this run left at the shop, in `summary.md`.

## Found while writing this sheet (28 November 2026)

- **Put right:** a picture the PIM holds as a web address (External URL) was fetched again by the shop at every sending, which kept one more copy each time; its number is now kept, as for a link (`publishing.py`, `sender.py`; tests in `tests/test_sender.py`).
- **Put right:** a product with only one choice at the shop (one SKU in the PIM) was given a stock figure and a price of its own as well as its choice's (`stock.py`, `store_records`; test in `tests/test_stock.py`). Prices take their list from the same place.
- **Seen, not changed:** pressing Send to the store again right after a product's first sending lists one more change when the shop gave its pictures numbers at that sending: the plan now gives them by number. That change only repeats the product's words and gives the pictures by number; it creates nothing. A further press adds nothing (line 12).
- **Not sent, as before:** the PIM's SEO title and description (`catalogue_seo` in the plan; WooCommerce leaves the field aside; Yoast is active at the shop). Later (branch `cb/seo-fields`, 6 Dec 2026, not released): `catalogue_seo` is no longer sent at all, and a Store Connection can name Yoast SEO or Rank Math to get the two texts in its fields; None, the default, is what this run used. Not yet a line of this sheet.
- **To know before sending a matched live product from its plan:** the shop's SKU becomes the PIM's code, and its pictures and categories become the PIM's. A picture sent by its number takes the PIM's file name as its title at the shop.
