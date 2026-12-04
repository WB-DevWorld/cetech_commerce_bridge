# Quantity prices (WoodMart's Dynamic Discounts)

Feature 4 of Frank's list of 27 November 2026: ERPNext's pricing rules and the shop's quantity rules agree, and a web order at a quantity price arrives at that price.

**In short.** WoodMart keeps its quantity discounts where nothing outside the shop can read or write them, not even with a key. So the store app does not write them. It can compare them with ERPNext once the shop has a small helper, which is written and kept in the store app's repository (`shop_helpers/cetech-quantity-discounts-read.php`) and is **not installed** anywhere; installing it is Frank's decision. A web order at a quantity price already arrives at that price, and a test holds it.

## How WoodMart keeps and uses them

Read on 28 November 2026 in WoodMart 8.6.8 on the staging shop (`wp-content/themes/woodmart/inc/integrations/woocommerce/modules/dynamic-discounts/`, and `wp-content/plugins/woodmart-core/class-post-types.php`), reading only. The training shop (WoodMart 8.6.6) keeps the same fields.

- The feature is a theme setting, **Enable "Dynamic discounts"** (`discounts_enabled`). It is on at both shops. Read on 28 November at 15:39 UTC: the staging shop had no rule, the training shop 1 published and 2 drafts. Read again at 20:56 UTC the same day, after staff had set some up: the staging shop has 1 published rule (2.00 off each for 5 to 9 of one product); the training shop 3 published (one for all products, one for one product, one for a category) and 2 drafts. Read a third time on 30 November at 10:30 UTC: the same rules at both shops. The fields and their shapes were the same at all three readings (this lane's evidence, `01_shop_shapes_2026-11-28.txt`, `05_shop_shapes_evening.txt`, `06_shop_shapes_2026-11-30.txt`).
- Each rule is a WordPress post of the kind `wd_woo_discounts`, published or draft, with five fields that the theme's own settings boxes save:
  - `_woodmart_rule_type`: only "bulk" exists;
  - `discount_rules`: the tiers, each with a from and a to quantity (the last may have no end), and either a percentage off or an amount off the price of one;
  - `discount_condition`: which products: all, one product, a category, a category with its sub-categories, a tag, a brand, an attribute value, a delivery class or a kind of product, each to include or to keep out;
  - `woodmart_discount_priority`: when several rules fit a product, the highest number wins;
  - `discount_quantities`: whether the cart's quantities are counted for each choice, added up over all choices of a product, or added up over every item under the rule.
- In the cart, WoodMart takes the first **published** rule by priority whose condition fits the product (for a choice, its main product), finds the tier for the quantity and lowers the cart line's price (`class-main.php`, `calculate_discounts`). WooCommerce then writes that lower price into the order line. There is no fixed-price tier: only a percentage or an amount off.
- WoodMart keeps a copy of the rules aside (`wd_all_discounts_post_ids`, `wd_transient_discounts_rule_<number>`) and clears it only when a rule is saved in the shop's admin.

## Can they be read or written from outside?

**No, not today.**

| Way in | What it gives |
| --- | --- |
| WooCommerce's API with the store's key (`wc/v3`) | No route for these rules. |
| WordPress's API (`wp/v2/wd_woo_discounts`) | The kind is registered with `show_in_rest`, so the route exists, but **none of the five fields is registered for it** (`get_registered_meta_keys` gives nothing). A visitor sees only a published rule's title and date; on 28 November at 20:56 UTC and on 30 November at 10:30 UTC the staging shop's rule and the training shop's three showed no tier and no condition. |
| WooCommerce's key on WordPress's API | Not accepted: WooCommerce 11.3.1 takes its keys only on routes starting `wc/` or `wc-` (`WC_REST_Authentication::is_wc_namespace`). |
| WoodMart's own assistant plugin (`woodmart-mcp` 1.0.2, on staging) | Content, layouts, headers and theme settings; nothing about discounts. |

Even a WordPress login could not change the tiers through WordPress's API, and a change made by any other means would not be used until WoodMart's copy aside is cleared.

## What the store app does

On a Store Connection, under **Wholesale and Quantity Prices**, **Read the store's price rules** (a PIM Manager or a System Manager: only they may open a Store Connection, which holds the store's key; a Sales Manager reads the lines it makes in the menu, Store Price Lines under Watching, `docs/WHOLESALE.md`):

1. asks the shop for its quantity rules through the helper's route, `wc/v3/cetech/quantity-discounts`, with the store's own key, page by page (100 rules a page) until it has them all;
2. on a shop without the helper, reads nothing and says so on the connection: "That needs a small addition to the shop, which only the owner can approve". With no key on the connection yet, nothing is asked of the shop and the note says who enters one; a shop that cannot be reached, or refuses, is said in words, without codes;
3. with the helper, for each product the store has (the PIM keeps its store number), works out the rule WoodMart would use, as WoodMart does, from the product's categories, tags, brands, delivery class and kind in the list of store products brought in;
4. sets the rule's tiers beside ERPNext's **selling Pricing Rules on that item**: for everyone (no customer, group or territory), valid today, for the store's price list or for none, with a From Quantity above 1 or an Up to Quantity, giving a price, a percentage off or an amount off. A pack offer's quantities and amounts are counted in packs, as the store counts them;
5. lists one line for each such product in **Store Price Lines**, with From Quantity and Up to Quantity read from the rule (its first tier's start, its last tier's end; when the last tier runs on, the page shows No upper limit, kept as 0): Agrees, Differs, Only at the Store, Only in ERPNext, or Not Compared (a draft rule, or a condition the store app cannot follow: by attribute value or by a category's sub-categories). Two tiers agree when they start and end at the same quantities and give the same price of one, whether by the same figure or by another route (3% off 10.00 and a Pricing Rule price of 9.70 agree);
6. writes nothing anywhere: not to the shop, not to ERPNext. Each reading replaces the store's last list.

Where WoodMart adds up quantities (over a product's choices, or over the rule's items), the line says so: ERPNext counts each item on its own unless its Pricing Rule is set to add them up.

## A web order at a quantity price

WoodMart lowers the cart line's price; the order line carries it (`subtotal` and `total` at the lower price). The store app makes the draft Sales Order with each line's rate as the line's total divided by its quantity, **switches ERPNext's Pricing Rules off for that Sales Order** (`ignore_pricing_rule`), sets the rates again after ERPNext has filled its own, and stops for a person if the Sales Order's total differs from the store's (`woocommerce/orders.py`, unchanged since 0.8). Test: `tests/test_quantity_prices.py`, `TestAnOrderAtAQuantityPrice`: 12 drills at 9.00 (10% off 10.00 at the store) arrive at 9.00 and 108.00 in total, although ERPNext's own rule would have given 8.00.

## The smallest helper that would allow it (for Frank; written, not installed)

**What it is.** The reading half is **written** (4 December 2026): `shop_helpers/cetech-quantity-discounts-read.php` in the store app's repository, a WordPress must-use plugin of one PHP file, "CETECH Quantity Discounts (read only)". It is **not installed** on any shop; it goes on a shop only on Frank's word, staging first. `shop_helpers/README.md` says how a shop's administrator puts it in place, checks that it answers, and takes it out. It does not touch WoodMart, the theme, the Delivery Engine or any other plugin, so updates of those do not remove it. Its PHP was checked for syntax with PHP 8.4 on the training shop's server (read from standard input; nothing written there); it has not yet answered on a shop.

**Where it would sit.** `wp-content/mu-plugins/cetech-quantity-discounts-read.php`. WordPress loads every file in that folder by itself: nothing to switch on, and staff cannot switch it off by mistake in the Plugins page. To take it out, delete the file; it leaves nothing behind.

**What it does.**

1. **Reading** (written; one file of about 170 lines, most of them comments in plain English). One route in WooCommerce's own family of routes, so that the store's existing key works and WooCommerce itself decides what a Read key may do: `GET /wp-json/wc/v3/cetech/quantity-discounts`, allowed to a key whose user may read products that are not published (WooCommerce's own check for its product lists, `wc_rest_check_post_permissions`: in WooCommerce 11.3.1 it asks for `read_private_products`, which the shop's managers and administrators have). It answers `{"enabled": <the theme setting>, "rules": [...]}`, each rule with its number, title, state (published, draft, or any other but the Trash) and the five fields exactly as WoodMart keeps them; 100 rules a page, oldest first, with the counts in the headers `X-WP-Total` and `X-WP-TotalPages`, as WooCommerce's own lists give them. It writes nothing, sends nothing, adds no setting, table or timed task, and does nothing on a shop without WoodMart. One sample answer is kept beside it (`shop_helpers/cetech-quantity-discounts-read.sample.json`); the store app's tests hold the sample, the PHP and the tests' stand-in shop to one shape (`tests/test_quantity_prices.py`, `TestTheHelperFile`). This is all the store app's reading needs.
   - WoodMart registers its kind of post only while its "Dynamic discounts" setting is on. So the helper also answers when WoodMart's own settings are there without that kind: it says the discounts are switched off, and the store app compares nothing, rather than taking the shop for one without the helper.
2. **Writing** (not written; about 120 more lines, only if Frank wants ERPNext's Pricing Rules to become the shop's rules). `POST` and `PUT` on the same route, for a key made for Read and Write:
   - only rules that the helper itself made (it marks them), so that rules staff made at the shop are never changed;
   - only the five fields, checked: kind "bulk", whole quantities, a percentage between 0 and 100 or an amount above nought, a condition naming one product;
   - after each change, it clears WoodMart's copy aside, as WoodMart does on a save;
   - it never deletes a rule.

**How the store app would then send** (not built). For each item with Pricing Rules for everyone on the item, one shop rule for that product: each Pricing Rule a tier (From and Up to Quantity; Discount Percentage as a percentage, Discount Amount as an amount). A Pricing Rule that gives a **price** (Rate) has no match at WoodMart, which only takes a percentage or an amount off; such an item would stop for a person rather than be turned into an amount that is wrong as soon as the item's price changes. Off by default, behind its own tick, like every other sending.

**About the size.** Reading alone: the file as written, about 170 lines with its comments. With writing: about 120 lines more.

## Questions for Frank

1. Should the helper (`shop_helpers/cetech-quantity-discounts-read.php`, reading only) be put on the staging shop, so that the comparison can run there? (A shop change: his word, every time.)
2. Is writing wanted at all, or is a list of differences that a person settles at the shop enough?
3. On a shop with B2BKing and WoodMart both active, WoodMart's discount is worked out on the product's own price (it reads the price "as stored", before B2BKing's group price). Whether a wholesale customer's cart then gets the discount off the retail price or the group price was not tried; it should be tried on the training shop before both are used for the same products.

## For whoever builds on it

`woocommerce/woodmart.py` (`quantity_lines`, `read_rules`, `parse_rule`, `rule_for`, `fits_condition`), `woocommerce/price_lines.py` (`read_price_rules`, `erpnext_tiers`, `compare_tiers`), record type `Bridge Store Price Line`. The shop's half: `shop_helpers/` (the PHP file, its sample answer, its README). Tests: `tests/test_quantity_prices.py`.
