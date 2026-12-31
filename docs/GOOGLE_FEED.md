# Product feeds in Google's format

A **Product Feed** makes a file of products in the format Google Merchant Center takes, from the approved listings of one sales surface. The file is made on this site and downloaded by a person. **Nothing is sent to Google**, and no part of the store app opens a connection for it. ERPNext is only read.

A feed is a channel: it carries price and stock, so it is the store app's, not the PIM's (decision D24). It has a folder of its own, `cetech_commerce_bridge/google_feed/`.

## Setting one up

In the store app's menu, **Channels > Product Feeds > Add** (a PIM Manager or a System Manager; nobody else sees a feed, since its file carries prices):

| Box | What it does |
| --- | --- |
| Name of the Feed | Tells feeds apart. It is also the file's title and its name ("Google, Retail" gives `google_retail.xml`). The name stays the same each time, as Merchant Center wants. |
| Sales Surface, Language | The listings that go in: this surface's, in this language. |
| Price List | The ERPNext selling price list whose price, valid today and for every customer, goes in. Choose the one the shop's prices come from: when the shop's Store Connection sends prices from another list, the file says so. A price list in another currency than the feed's, or one not for selling, is refused when the feed is saved, and again when a file is made (its currency may have changed since). |
| Currency | GHS to start with. It comes from the feed and its price list, never from the shop: the staging shop sells in USD with a currency switcher, and that changes nothing here. |
| Warehouses Whose Stock Counts | An item is in stock when these hold at least one not promised to a Sales Order (a pack: one whole pack). |
| Shop Address, Address of a Product's Page | Each product links to the shop address plus this, with `{slug}` standing for the product's web path, the **Web Path** on its text in the PIM. WooCommerce uses `/product/{slug}/`. |
| Only Products the Shop Has | Ticked to start with: a product goes in only when the PIM keeps the shop's own number for it (its External Entity Mapping at the sales surface's store), so its page is known to be there. |

**Make the file** on the feed makes it. About the Whole File then says what the check found about the file as a whole: a file with no product (a problem: given to Google, it would remove every product), or a shop sent its prices from another list than the feed (worth knowing). The feed then shows whether the file passes Google's rules, how many items are in it, how many with problems, how many listings were left out and how many were never approved, the two files to download, and one line for each listing: in the file, in it with problems, or left out, and why, and what to do. The same from a terminal on the server: `bench --site <site> make-product-feed "<name of the feed>"` (or without a name, every feed).

## What goes into the file, and from where

| Google's attribute | From |
| --- | --- |
| `id` | The offer's Store SKU (the PIM's plain code). Where the shop is given the SKUs of the company that sells there (**Send Each Company's SKU** on its connection), that company's SKU, for a pack too; the PIM's code where the company has none, or where several companies sell on this surface in the feed's currency. Google knows a product by its `id`: tick that box before the first file goes to Google, because with another `id` it counts as a new product there |
| `title` | The product's title; for an item that differs from the product's others, its label after a comma ("Vinyl Matt Paint, 4 L / Cream"); for a pack, the offer's name |
| `description` | The long description as plain text (paragraphs and list lines kept, the cells of a table with a comma between), else the short one |
| `structured_title`, `structured_description` | In place of the two above when the text was written with AI and accepted in the PIM (`cetech_pim.api.written_with_ai`), marked `trained_algorithmic_media`. Google asks for this; its pages do not say that a person's check changes it, so checked text is marked too. A text a person wrote afresh later is a plain one again. |
| `link` | Shop address + the product's page, from its web path |
| `image_link`, `additional_image_link` | The main picture, and up to ten others, when anyone may open them: a public file of this site, a picture given by its web address, or its JPEG copy in the public picture store when that is on (`docs/PICTURE_STORE.md`). A private picture with no copy is not used. |
| `availability` | `in_stock` or `out_of_stock`, never a number |
| `price` | The price list's price today, times the pack's quantity for a pack: "55.00 GHS" |
| `sale_price`, `sale_price_effective_date` | The sale the shop is sent: when the sales surface's store has a Store Connection with Send Prices to This Store ticked and a Price List for Sale Prices, the item's sale there that runs today, else the next to start, when it is lower than the normal price (as `woocommerce/prices.py` sends it), times the pack's quantity. Its dates as Google writes them, from the start day at 00:00 to the end day at 23:59 in the site's time zone: "2026-12-01T00:00+0000/2026-12-31T23:59+0000". A sale that runs today with no end has no dates (Google applies it at once). A sale that starts later with no end cannot be given to Google, which needs an end: the file keeps the normal price and the line says so. |
| `brand` | The product's brand, or nothing (Google says not to make one up) |
| `gtin` | A barcode on the ERPNext Item that is a real GTIN. A pack: a barcode of the pack's own ERPNext unit (a pack the maker made has a GTIN of its own), else the single item's: Google's gtin page says a pack the shop made up carries the GTIN, MPN and brand of its single product |
| `mpn` | The product's manufacturer model, for a product whose items do not differ |
| `identifier_exists` | `no` when there is no GTIN and not both a brand and an MPN |
| `condition` | The product's **Condition** in the PIM: new, refurbished or used. Open box counts as used, as Google says. Without one: `new` where the feed has **Products With No Condition Are New** ticked, else the product is left out and listed, because Google reads a missing condition as new. |
| `gender`, `age_group`, `size_system`, `size_type` | The product's **For**, **Age**, **Whose sizes these are** and **Cut**, when the choice is one Google has a word for |
| `unit_pricing_measure` | The **Amount inside**, else the **Net volume**, else the **Net weight**, times the pack's quantity: "4l", "7920ml" |
| `product_highlight` | The product's key features, from two to ten, each of at most 150 characters |
| `product_detail` | The product's other specifications, name and value, each of at most 150 characters |
| `google_product_category` | Google's category number from the sealed copy (contract 1.4); a 1.3 copy has none, and the file then has none. A category with more exact ones below it is left out too (PIM decision D58): Google works one out by itself, and `product_type` still tells it our own |
| `product_type` | The PIM's category path, "Building > Paint" |
| `item_group_id` | The product's code, for two or more items of one product that differ, each sold one at a time |
| `color`, `size`, `material`, `pattern` | The item's variant values whose attribute is called so (Colour or Color, Size, Material, Pattern), else the product's own. With no size among them and one other variant value left, that is the size (a paint's Volume, "4 Litre"). Units in full (D23). An attribute called exactly so comes first (Material before Sole Material). |
| `multipack` | A pack's quantity. A pack is its own product in the file and never in an item group. |

Price and stock are worked out by the same code as a WooCommerce shop's (`woocommerce/prices.py` `store_price`, `woocommerce/stock.py` `may_be_sold`), so the file and the shop's page agree, as Google asks.

### Left out, with the reason

A listing of the surface and language that is approved, or that was prepared once, and:

- is not approved as it is now (the PIM's own reason follows);
- has no sealed copy, or one that is not the current one: made by an older version of the PIM (after the PIM changes what a sealed copy holds, as from contract 1.3 to 1.4, every copy is), or of what has changed or been approved again since; either way, prepare it again;
- has no ERPNext Item, or no price in the price list for today;
- has no title, no description, no web path;
- has no main picture, only a private one, or one still being copied to the public picture store (make the file again in a few minutes);
- is not on the shop as far as the PIM knows (while Only Products the Shop Has is ticked).

Nothing is made up in place of what is missing. A listing never approved nor prepared is counted, not listed: on a site with thousands of drafts, the lines would bury the ones a person can act on.

A file with no product at all is still saved, and the check says that giving it to Google would remove every product Google has from that source.

## The check against Google's rules

Every file is checked before it is saved (`google_feed/rules.py`). A file that fails is saved all the same; its problems are on the lines. A **problem** is what Google's pages say leads to the item being refused, cut or ignored; a **warning** is what Google holds against an item only for some products (no brand: refused if the product has one, fine if it has none).

What is checked:

- **Present**: id, title, description, link, image_link, availability, price.
- **Lengths**: id 50, title 150, description 5000, link and each picture's address 2000, brand 70, mpn 70, product_type 750, item_group_id 50, color 100 in all and 40 a colour, size 100, material 200, pattern 100; at most 10 more pictures.
- **Formats**: an address starts with http or https, is plain ASCII and has no spaces; a picture is a JPEG, WebP, PNG, GIF, BMP or TIFF by its name; availability is `in_stock`, `out_of_stock`, `preorder` or `backorder`, and the last two need a date; price is a number with a period and at most two decimals, a space and the file's currency, and not nought; condition is `new`, `refurbished` or `used`; identifier_exists is yes, no, true or false and not no beside a GTIN; a GTIN has 8, 12, 13 or 14 digits and a right check digit and is not from a range a shop gives itself (02, 04, 2) or a coupon range (05, 98, 99); Google's category is one number or one path; a title or description holds no HTML and is not all in capitals; a colour has no numbers, codes, single letters or words such as multicolour; a brand is not N/A, Generic or the like; multipack is a whole number of 2 or more; the Store SKU keeps to letters, numbers, dashes and underscores (a warning).
- **Sale prices**: written like the price, in the file's currency, beside a price and lower than it; dates as Google writes them, the start before the end.
- **The file**: each id once, also when two differ only in capitals; an item group is shared by two items or more, and its items differ in colour, size, material or pattern; at least one product.

What it does **not** check, and why:

- **Anything Google finds by fetching**: whether the page at the link exists, is on the verified domain, and shows the same price and availability; whether the pictures open, are at least 500 by 500 pixels (enforced from 31 January 2027), under 64 megapixels and 16 MB, and are not placeholders, watermarked or covered in text. The check reads nothing outside the file.
- **Google's policies**: what may be sold, and the editorial rules on promotional words, the shop's name, comparisons or links in a title or description, beyond HTML and capitals.
- **Category rules**: apparel's colour, size, gender and age group, required in some countries and for free listings; categories with set values (mobile phones, gift cards). The file gives them when the product has them, and does not say when they are missing.
- **Shipping and tax**, which are set in the Merchant Center account. Ghana is not among the countries where `shipping` is required in the file.
- **Whether a GTIN belongs to the product** (GS1's register), or an MPN is the maker's.
- **Across Google's account**: whether an item group or id is used by another product outside this file; `item_group_title` is not written.
- **That the currency suits the country** Google is told to sell in, and that the text is in the data source's language.
- **A page of its own for each item that differs**: Google recommends one; all items of one product link to the product's page.
- **Whether a text the PIM does not know of was written with AI**: text taken in from a shop, or pasted by a person from another tool, is written as a plain title and description.
- **What the file does not write**: `availability_date`, `shipping`, `item_group_title`, `variant_option`, energy labels and `adult`. A sale set at the shop by hand, which the store app never sent, is not known to the feed.
- **File-level limits**: Google's limits on file size and number of items, and that the name matches the one registered in Merchant Center (the name stays the same; registering it is a person's step).

## Google's pages, read on 28 November 2026 (and on 30 November for sale prices and packs)

None shows a date of its own (the footer reads "©2026 Google"). Read with a web fetch, as text:

- Product data specification, `support.google.com/merchants/answer/7052112`
- RSS 2.0 specification, `.../answer/14987622` (its example writes every product attribute with `g:`, title, link and description too; it writes availability as "in stock", where the specification lists `in_stock`: the file follows the specification)
- Tab-delimited product data source, `.../answer/160569`
- Attributes with repeated fields, `.../answer/15001087`
- Sale price `6324471` and sale price effective date `6324460` (30 Nov 2026): a sale price is written like the price, beside it, and lower; its dates are "start/end", each `YYYY-MM-DDThh:mm` with a zone, at most 51 characters. The gtin page again (30 Nov): a pack the shop made up carries its single product's GTIN, MPN and brand; a maker's pack its own.
- The attribute pages: id `6324405`, title `6324415`, description `6324468`, link `6324416`, image_link `6324350`, additional_image_link `6324370`, price `6324371`, brand `6324351`, gtin `6324461`, identifier_exists `6324478`, item_group_id `6324507`

The attributes condition, gender, age_group, size_system, size_type, unit_pricing_measure, product_highlight and product_detail were read on 24 December 2026 (product data specification; answers `9216100`, `9218260`). The PIM codes they come from are those of its ready-made kinds of product (PIM decision D52, `cetech_pim/data/product_kinds/details.json`).

## For whoever builds on it

- `google_feed/feed.py`: `make_feed_file` (the button), `make_file`, `listings_to_consider`, `read_listing`, `facts_of`, `link_of`, `pictures_of`, `gtin_of`, `give_item_groups`, `save_file`.
- `google_feed/entries.py`: `build_entry`, a sealed copy plus the facts into one product, or reasons. Reads nothing.
- `google_feed/files.py`: `make_xml`, `make_tsv`. `google_feed/rules.py`: `check_feed`, `check_item`. `google_feed/gtin.py`: `gtin_problem`.
- `commands.py`: `bench make-product-feed`.
- Record types: `Bridge Product Feed`, `Bridge Product Feed Line`; the warehouses reuse `Bridge Stock Warehouse`.
- Tests: `tests/test_product_feed_record.py`, `tests/test_google_feed.py` (real sealed copies, price lists and stock), `tests/test_google_feed_entries.py`, `tests/test_google_feed_rules.py` (every rule both ways), `tests/js/test_bridge_product_feed.js`.
- Each file made replaces the last one on the feed (the File records attached to it are deleted first, then the new one is saved under the same name).
- The feed reads `cetech_pim.publication.snapshots` (`latest_snapshot`, `snapshot_is_current`) and `cetech_pim.services.review.evaluate_publication_eligibility`; it works out the current payload of each listing to know whether its sealed copy is current, so a feed of many hundreds of listings takes a while. The bench command suits a large one.
