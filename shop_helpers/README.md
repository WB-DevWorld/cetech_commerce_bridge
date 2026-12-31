# Shop helpers

Small files a WooCommerce shop would need so that the store app can read something the shop does not show through its API, or have the shop show something it cannot by itself. They are kept here so that they are reviewed, tested and versioned with the store app.

**One file of this folder is on one shop:** `cetech-quantity-discounts-read.php`, on the staging shop since 5 December 2026, 09:24 (Frank's answer to question 12 of the questions for Frank; `docs/QUANTITY_PRICES.md`). Nothing is on any other shop. Putting a file on a shop is Frank's decision, each time.


## CETECH Store Connector: one plugin for every shop

The helpers below in one ordinary plugin, for any WooCommerce shop connected to the store app (Frank, 23 December 2026). It holds no shop's address, key or setting, so the same zip fits every shop; the store app reaches it with the WooCommerce key of the shop's Store Connection.

- **Build it:** `python3 shop_helpers/build_connector.py <folder>` writes `cetech-store-connector-<version>.zip`. The helper files stay here once; raise `Version` in `cetech-store-connector/cetech-store-connector.php` whenever one of them changes.
- **Put it on a shop** (only on Frank's word, each shop): Plugins > Add New Plugin > Upload Plugin, choose the zip, Install Now, Activate. A newer version goes on the same way. It needs WordPress 6.5 or later and WooCommerce.
- **A shop that already has a helper in `wp-content/mu-plugins/`** keeps using that copy, and the plugin's own does nothing. Delete the old file so that the plugin's newer versions count.
- **Before switching it off:** a picture the shop never had a copy of then shows nothing until its product is sent again.

Run on 23 December 2026 on WordPress 7.2 with WooCommerce 11.3.1 in a throwaway shop: installed from the zip, switched on, with and without the single file beside it, switched off. On no shop of ours yet.

## CETECH Product Details

A plugin of its own (`cetech-product-details/`), not part of the connector, because it also serves a shop that no store app sends to. Fields for everything a customer wants to know about a product, asked by the kind of product and shown in sections on its page. **On no shop yet.** `docs/PRODUCT_DETAILS.md` says what it does and how it comes to a shop. Build it with `python3 shop_helpers/build_product_details.py <folder>`; check it on a practice shop with `wp eval-file practice/check_product_details.php`.

## cetech-quantity-discounts-read.php

A must-use plugin of one file. It lets the store app read WoodMart's quantity discounts ("Dynamic discounts") with the shop's own WooCommerce key. Without it nothing outside the shop can read them, not even with a key (`docs/QUANTITY_PRICES.md` says why).

Written on 4 December 2026. **On the staging shop since 5 December 2026, 09:24**, and on no other shop. Its PHP was checked for mistakes of syntax with PHP 8.4 on the training shop's server (the file was read from standard input; nothing was written there). It first answered on the staging shop on 5 December 2026: the store app read staging's one rule through it, nothing lost. Read against WooCommerce 11.3.1 and WoodMart 8.6.6 (training shop) and 8.6.8 (staging shop, 28 and 30 November).

### What it does

- It adds one address to WooCommerce's own API: `GET /wp-json/wc/v3/cetech/quantity-discounts`. Because the address starts with `wc/`, WooCommerce accepts the store's existing key there and checks it as it does for its own lists: a key made for Read, or for Read and Write, may ask; a key made for Write only may not.
- Only a key whose user may read products that are not published gets an answer: the shop's managers and administrators. This is WooCommerce's own check for reading its product lists. Anyone else is refused.
- The answer says whether WoodMart's "Dynamic discounts" setting is on, and lists every rule (published, draft, or any other state except the Trash), each with its number, title, state and WoodMart's five settings exactly as WoodMart keeps them: the kind of rule, the tiers, which products, the priority, and how the cart's quantities are counted.
- Up to 100 rules a page, oldest first. The answer's headers `X-WP-Total` and `X-WP-TotalPages` say how many rules and pages there are; `?page=2` gives the next page. The store app reads every page.
- On a shop without WoodMart it does nothing at all. With WoodMart's discounts switched off, it answers that they are off, and the store app compares nothing.

A sample answer: [cetech-quantity-discounts-read.sample.json](cetech-quantity-discounts-read.sample.json). It is made from two rules of the training shop as WoodMart keeps them (one draft, one published; the titles are examples). The store app's tests check that this sample, the PHP file and the stand-in shop the tests use all have the same shape (`cetech_commerce_bridge/tests/test_quantity_prices.py`, `TestTheHelperFile`).

### What it does not do

It writes nothing, sends nothing, and adds no setting, table or timed task. It does not change WoodMart, WooCommerce or any other plugin, and it never changes a rule. (WooCommerce itself notes when a key was last used, as it does for every request made with a key.)

### Putting it on a shop (the shop's administrator, only on Frank's word)

1. Copy `cetech-quantity-discounts-read.php` into `wp-content/mu-plugins/` on the shop's server. Make the folder if it is not there. The file belongs to the site's own user, like the shop's other files. Put it in one place only.
2. There is nothing to switch on: WordPress loads every PHP file in that folder by itself. In the shop's admin it is listed under Plugins, Must-Use, not among the ordinary plugins.
3. Check that it answers (below).

### Checking that it answers

With the store's key, the one on the store app's Store Connection. Give only the consumer key on the line; curl then asks for the consumer secret, so the secret is not kept in the terminal's history:

```
curl -u "<consumer key>" "https://<shop address>/wp-json/wc/v3/cetech/quantity-discounts"
```

- The answer looks like the sample. Then, in the store app, a PIM Manager presses **Read the store's price rules** on the Store Connection; its note says how many rules are in use at the store.
- "rest_no_route" (404): the file is not in `wp-content/mu-plugins/`, or WoodMart is not on the shop.
- "woocommerce_rest_cannot_view" or an authentication error (401 or 403): the key is wrong, is made for Write only, or its user may not read products that are not published.

### Taking it out

Delete `cetech-quantity-discounts-read.php` from `wp-content/mu-plugins/`. Nothing else is left behind: it made no setting, table or timed task. The store app then reads nothing again and says so on the Store Connection.

### After an update of WoodMart or WooCommerce

The file reads WoodMart's five settings by their names (`_woodmart_rule_type`, `discount_rules`, `discount_condition`, `woodmart_discount_priority`, `discount_quantities`). If an update of WoodMart renames them, the answer still comes, but each rule's settings are empty and the store app finds no tiers in them. Read WoodMart's `dynamic-discounts/class-admin.php` again after an update, and compare with the sample.

## cetech-shared-pictures.php

A must-use plugin of one file. It lets the shop show product pictures and manuals from CETECH's shared media store (`docs/PICTURE_STORE.md`) without keeping a copy. **On no shop yet.** Run on 23 December 2026 against WooCommerce 11.3.1 on WordPress 7.2 in a throwaway shop: two products with the same pictures, no file on the shop, and a picture the shop held itself switched to the shared one.

- It adds one address: `POST /wp-json/wc/v3/cetech/shared-pictures`, for a key whose user may make products. Each picture it is given gets a Media Library entry that holds the addresses and no file; the same picture gets the same entry each time.
- Wherever the shop shows such an entry, WordPress is given the shared address and its sizes. The shared pictures keep their own shape: the shop's setting to crop thumbnails square does not apply to them.
- A product with manuals, datasheets or videos gets a **Downloads** tab.
- It fetches nothing, deletes no file, and leaves every other picture of the shop alone.

**Putting it on a shop** (only on Frank's word): copy the file into `wp-content/mu-plugins/`, as above. Then send a product again from the store app; the change's note on the send list says that the shop shows its pictures from the shared picture store.

**Taking it out:** delete the file. A picture the shop had a copy of shows that copy again. One it never had shows nothing until its product is sent again, so do that first for the products on sale.

**Beside an offload plugin** (for what staff upload in the shop itself): leave the shared entries out of it, as they have no file. Not tried together yet.

## cetech-local-words.php

A must-use plugin of one file. On a product's own page it shows the customer the product's approved words for where they are, which the store app sends when **Send Words for Places and for This Shop** is ticked on the Store Connection (`docs/SENDING_PRODUCTS.md`). **On no shop yet.** Run on 23 December 2026 against WooCommerce 11.3.1 on WordPress 7.2 in a throwaway shop, with a classic and a block theme; not with WoodMart, Yoast SEO, Rank Math or a page cache.

- Each box is filled on its own: the city's words, then the region's, the country's, those for this shop alone, and otherwise the product's own text. Only words in the language of the page are used.
- Where the customer is, is what WooCommerce holds: the delivery address they gave, or else its **Default customer location** (WooCommerce > Settings > General). With "Shop base address" there, a new visitor counts as being in the shop's own country.
- A product with words for places is kept out of page caches; other products are cached as before.
- A page built with a page builder shows its own text blocks: only WordPress's and WooCommerce's own title, short description and description are replaced.
- Lists, the cart, orders and emails keep the product's own title. It writes nothing and sends nothing.
- A row of `_cetech_local_words` may also hold `search_words`, a list of approved search phrases (from 26 December 2026). The helper does not use them: they are there for the shop's search plugin or its tags, for whoever looks after the shop to read.

**Putting it on a shop** (only on Frank's word, the staging shop first): it is part of the CETECH Store Connector from version 1.1.0 (above). Or copy the file into `wp-content/mu-plugins/`, as above. Open a product with words for your country and look at its page.

**Taking it out:** delete the file. Every page shows the product's own text again.

## cetech-one-payment-at-a-time.php

A must-use plugin of one file, for a shop that takes cards through Paystack's own plugin ("Paystack WooCommerce Payment Gateway", read at 5.9.0, the newest on 27 December 2026). **On no shop yet.**

- **The fault it is for.** After a payment two things reach the shop: Paystack's message and the customer's browser coming back. When both arrive in the same second, the plugin marks the order paid twice: one piece sold takes two off the shop's stock, and the notes stand twice on the order. The money is taken once, and the order and what ERPNext makes of it are right. Seen on a staging shop with the first test card, 27 December 2026.
- **What it does.** The second of the two waits until the first is through, then finds the order paid, and the plugin leaves it alone. Orders do not wait for each other. It decides nothing about a payment and refuses nobody; when the wait passes half a minute, the shop goes on as it did without the file.
- **Tried** on a practice shop with WooCommerce 11.4 on WordPress 7.2 and the real plugin, Paystack's answers stood in and both let through at the same moment: without the file every order took two pieces (7 of 7), with it none did (14 of 14), also where too little was paid, and with the Redis object cache. The journey `a_payment_through_paystacks_own_plugin` in CETECH-ERPNext holds it.

**Putting it on a shop** (only on the owner's word, the staging shop first): copy the file into `wp-content/mu-plugins/`, as above, or use the CETECH Store Connector from version 1.2.0. Then:

- `wp eval 'var_dump( function_exists( "cetech_one_payment_at_a_time" ) );'` says `true`.
- The shop's address for Paystack's messages, asked with an unsigned POST, still answers 401.
- After the next paid test order its notes name the payment once, and the stock went down by what was bought.

**Stock counted wrong before the file was there** is not put right by it: look for orders whose notes say twice that the stock was reduced, and correct the count of their products at the shop.

**Taking it out:** delete the file. Nothing else is left behind.

**After an update of Paystack's plugin**, look whether its two addresses are still `wc-api/WC_Gateway_Paystack` and `wc-api/Tbz_WC_Paystack_Webhook`, and its payments still begin with the order's number. If not, the file does nothing.

## cetech-new-arrivals.php

A must-use plugin of one file, for a shop whose Store Connection says **New Products Arrive As: Pending Review**. **On no shop yet.**

- **What it does.** Adds **New from ERPNext**, with their number, above the shop's own list of products: the draft and pending products that the store app has just made (mark `_cetech_new_arrival`). The mark goes when a product is published. It publishes nothing, and customers see nothing of it.
- **Tried** on a practice shop with WooCommerce 11.4 on WordPress 7.2, with new products from the store app: the link, its list, and the mark gone after publishing.

**Putting it on a shop** (only on the owner's word, the staging shop first): copy the file into `wp-content/mu-plugins/`, or use the CETECH Store Connector from version 1.3.0. **Taking it out:** delete the file; the products stay as they are.
