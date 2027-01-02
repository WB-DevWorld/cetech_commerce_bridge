# Bringing a store's products in

The first step of moving the existing WooCommerce catalogue into the PIM (job 3 in `CLAUDE.md`). The documents ask for a governed migration: copy the store's products into holding records, match them to the PIM, and tidy them before anything is created. "Do not blindly turn every WooCommerce product or variation into a new ERPNext Item."

**This step only reads.** It changes nothing at the store, creates nothing in the PIM and creates nothing in ERPNext.

## How to run it

On the store's **Store Connection**, once **Test the connection** says Works, a PIM Manager presses **Bring in products (read only)**. The import runs in the background; its **Import Run** page shows the numbers growing, and **Stop this import** stops it after the page it is on. Running it again later reads the store afresh: unchanged products are counted as unchanged, changed ones are updated, and products the store no longer has are marked Gone From the Store, never deleted.

## What it keeps

One **Store Product** for each product and each variation, named after the store and the store's number for it (`staging_shop-1234`), with:
- what the store calls it, its SKU, its status at the store, prices, categories, brands, attributes, the number of pictures, and the whole record as the store gave it. Names are kept as plain words: WooCommerce hands them out with HTML codes ("XH&amp;ZPI", "Business &amp; Industrial"), and the holding list keeps "XH&ZPI" and "Business & Industrial" (from 0.13.3; the upgrade puts right the names kept before, from the record each line keeps, without asking the store);
- **not** kept: any cost (the PIM never holds cost, decision D5), including WooCommerce 11's own `cost_of_goods_sold`; stock figures under any name, including a theme's (WoodMart's `woodmart_total_stock_quantity`), because ERPNext is the authority for stock; the number of sales; a plugin's profit per product (`_alg_wc_cog_*`), which says what it cost; a till's stock per outlet (VitePOS `_vt_stocks`); the internet addresses of visitors to a product's page (WoodMart `woodmart_history_of_visits`), which are personal data; any key-shaped field. A tick box, The Store Keeps a Cost, says whether there was a cost figure.

A store builds each product of a page in full before it answers, so products are read 25 to a page. **Plan on about an hour and a half for the staging shop**: on 5 Dec 2026 its whole catalogue, 4,640 products and 4,802 variations, took 96 minutes (on 18 Nov, 4,633 products had taken 54).

**It gives way to other jobs** (from 2 Jan 2027). The line for long jobs has one worker. Before, a reading held it from the first product to the last, and orders waited behind it to be read. Now a reading stops at the end of a page once it has worked for two minutes, puts the rest at the end of the line, and goes on when its turn comes. The Import Run says Running all the time and counts on. Orders are read in another line, which both workers serve, so they wait for no long job at all.

**When the server is started again in the middle of a reading**, the reading is lost. Before, its Import Run said Running for ever: nobody could start another, **Stop this import** did nothing, and the daily comparison did not come any more. Now the next **Bring in products** or the next daily comparison closes it as Failed, says why, and starts. What was read before is kept.

**Requests to the Store**, on the Import Run, counts every try: a request the store did not answer in time, or could not be reached for, is tried again after 2, 5 and 15 seconds, and each try counts. So it can be a little more than the shop's own log. On 5 Dec 2026 it said 1,312, and the shop's log held 1,291 requests from the import, every one answered: the other 21 were tries that never reached the shop's web server, each tried again. None was refused, and none waited the full minute for an answer.

## How it matches

In this order, and it stops at the first that answers:

1. **The store's number already kept in the PIM** (`PIM External Entity Mapping` for this store, as a product or a variation).
2. **The SKU as a listing's store SKU** (`PIM Sellable Offer`). A listing's store SKU starts as its CETECH SKU's code, so a listing wins over its own SKU.
3. Only when no listing fits: **the SKU as a CETECH SKU** (`PIM SKU`), or as the **ERPNext item code** a CETECH SKU holds.

| Match | Meaning |
| --- | --- |
| Matched | One PIM record fits; PIM Record says which, Matched By says how |
| More Than One Possible | Several fit at the same step; Possible Matches lists them. None is chosen: a person decides |
| No Match | Nothing in the PIM has this SKU yet. The usual case for a catalogue that has not been moved |
| No SKU | The store gives it none |

**ERPNext Item With This Code** shows an ERPNext Item whose code is the SKU, when there is one. It is only shown, so that nobody makes a second Item for the same thing.

## What to tidy

Each store product lists, in words, what has to be put right before it is taken into the PIM:
- no SKU at the store;
- the same SKU on another product at the store;
- no regular price (simple products and variations);
- no picture;
- an attribute that is a numbered copy of another (`pa_size-4` beside `pa_size`): it should be one attribute;
- the store keeps a cost for it (left out; noted only when there is a figure);
- the SKU is only the store's own number for it, not a real SKU;
- a variation with no SKU of its own: WooCommerce shows such a variation with its main product's SKU, and the import does not take that for the variation's own.

**Check the products again**, on the Store Connection, matches every kept product again and lists again what to tidy, from what is kept, without asking the store. Use it after products have been added to the PIM. On the staging shop it took **about 7 minutes** for 9,442 items (5 Dec 2026). It also puts right names kept before 0.13.3 with the store's HTML codes in them.

On the overview, **Store Products to Match** counts the ones with No Match or More Than One Possible. In the menu: Bringing in (Store Products, Import Runs).

## Not built yet

- (Taking products in is built: matched to PIM products already there, taken in as new, or the whole holding list taken in as imported, in `docs/INTAKE.md`.)
- SEO text from Yoast: WooCommerce's API hands out only what Yoast shows on the page (`yoast_head_json`), not the fields a person typed. Looked at on 19 Nov 2026: of the staging shop's 4,633 products, none has an SEO title or description of its own (one description holds "% %"); every title is the shop's default, the product's name and " - CETECH Ghana Departmental Hardware Store". So there is nothing to bring in today. It is kept with each product, for when there is.
- Categories, attributes and brands are mapped to the PIM's in The Map (`docs/INTAKE.md`).
