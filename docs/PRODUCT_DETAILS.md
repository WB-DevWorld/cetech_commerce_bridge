# Product details on a WooCommerce shop

A WooCommerce product has a name, a price, two texts, pictures and one flat list of attributes. A customer also wants to know what it is made of, what it fits, what is in the box, how it is used and who repairs it. The plugin **CETECH Product Details** (`shop_helpers/cetech-product-details/`) gives the shop a field for each of these, asks only for what suits the kind of product, and shows what is filled in on the product's page. Built on 28 December 2026 on the owner's request. On the staging shop since 31 December 2026; on no shop that sells.

## One design, not two

The fields are the PIM's own: the same 314 details and 157 kinds of product, by the same codes ([PRODUCT_KINDS.md](https://github.com/WB-DevWorld/CETECH-ERPNext/blob/main/docs/contracts/PRODUCT_KINDS.md)). The plugin carries a copy, made by `python3 shop_helpers/build_product_details.py --lists <folder of cetech_pim>`; `tests/test_product_details.py` fails when the copy is older than the PIM's lists. The one kind more, "Other goods", is for a product whose category stands for none.

## Secure Custom Fields or Advanced Custom Fields

**Secure Custom Fields (SCF)**, free from WordPress.org. It is the same program as Advanced Custom Fields under another name, and it has repeated rows and galleries, which the free ACF does not. The plugin works with either, so a shop that has ACF Pro keeps it. **Never both on one shop**: they use the same names inside.

Only the form in the admin needs it. What customers see is read straight from the product, so a shop that switches SCF off still shows everything.

## What staff see

- **Kind of product**, at the side of the product's form. By default it follows the category: the shop's categories have Google's names, and each kind says which of Google's categories it covers. Of the 3,808 products published in an export of 22 December 2026, all but 205 got a kind this way, nearly all of those 205 being in "Uncategorized". Choose another kind or tick another category, and the fields change at once, before saving. Nothing filled in is lost by it: details the new kind does not ask for stand under **Also filled in**.
- **Product details**, below Product data: what the kind asks for, under headings. "(needed)" marks a must-have. Choices are lists, sizes have a unit beside them, and a wrong value is named beside its field.
- **More about this product**: key features, model, further specifications (name and value, as many as wanted), manuals and other files, videos, and diagrams.
- Brand, SKU, barcode, weight and size for delivery stay in WooCommerce's own places.
- **The list of products** has a column with the kind, how many of the asked details are there and how many needed ones are missing; a filter for products that lack a needed one; and the bulk action **Kind of product**.
- **Products > Product details**: what each kind asks for can be changed for this shop (needed, asked, not asked, one more detail), whether a missing needed detail only shows or stops the saving in the admin, and a support text for every product. A category's own page can name the kind for its products.
- A detail that came **from the PIM** is shown and not typed here: it is changed in the PIM.

## What customers see

Sections on the product's page, each only when it has something in it: Key features, Specifications (in groups, with brand, model, part number, weight, size and the shop's visible attributes), Compatibility, What's in the box, Use and care, Safety, Warranty (and support), Downloads and manuals, Videos and diagrams. They are WooCommerce's own tabs, so each theme shows them its own way. All of it is in the page as it is served, for search engines, and there is no script.

- An attribute that says the same thing as a detail is shown once, with the detail's value. What the customer chooses (size, colour) stays the attribute's list.
- A warranty is shown only when somebody also said who gives it: the rule of all our shops. "None" is not shown to customers either; staff see it in the form.
- **A weight of 0, and a size of 1 × 1 × 1 cm, are no longer shown.** They are fillers. The product's data is not changed.
- "Dangers: None" and the like are for staff and are not shown.

**Search engines** get the specifications, the model and the maker's part number inside the product that the SEO plugin (Rank Math, Yoast) or WooCommerce already describes; there is never a second one. A barcode that is no barcode (wrong length or wrong last figure, such as the shop's own product number) and the filler size are left out there.

## Three ways to fill it in from outside

| Way | How |
|---|---|
| WooCommerce's import | A column for each detail: `Meta: cetech_material`, and for a measurement `Meta: cetech_length` with `24 cm`, or the unit apart in `Meta: cetech_length_unit`. Codes or words of a choice, several with commas. An empty cell leaves what is there; a cell with only `-` takes it away. The export with "Export custom meta" gives the same columns |
| WooCommerce's API | `meta_data` with the same names, or `cetech_details` on `wc/v3/products`: `{"kind": "hand_tools", "details": {"length": "24 cm", "material": ["steel"]}, "features": [], "model": "", "more": [{"name": "", "value": ""}], "files": [{"title": "", "link": ""}], "videos": [], "diagrams": []}`. Only what is named is changed. Reading a product gives it back in words, with what is `missing` |
| The store app | **Send Product Details** on the Store Connection, below |

A value that cannot be kept (a number without its unit, a choice that does not exist) is refused with the reason, and nothing of that product is saved.

## From the PIM

With **Send Product Details** ticked on the Store Connection (off; System Manager), each product sent carries `cetech_details` with `"source": "pim"`: its specifications by code and in words, its key features and its model, from the sealed copy of the listing.

- It is the PIM's whole answer: a detail taken away in the PIM goes away at the shop. Details the PIM does not say, typed at the shop, stay.
- A value typed at the shop that the PIM's replaces is kept once in `_cetech_before_pim` on the product.
- A detail or choice that the shop's copy of the lists does not know yet is shown all the same, in the PIM's words.
- The visible attributes go as before, because the shop's filters use them.
- The names and words are in the listing's language.
- A shop without the plugin is sent the same product as before, and the attempt says that the plugin is missing.
- Manuals and videos go as they did (`docs/PICTURE_STORE.md`); the plugin shows them in its own sections.

`woocommerce/product_details.py`; tests: `tests/test_product_details.py`; the journey `a_products_details_fill_the_shops_own_sections` in CETECH-ERPNext.

## Putting it on a shop

Only on the owner's word for each shop, staging first, after a backup.

1. Look at Plugins: is ACF or SCF there already? If neither: Plugins > Add New Plugin > Secure Custom Fields > Install Now > Activate.
2. `python3 shop_helpers/build_product_details.py <folder>` writes the zip. Plugins > Add New Plugin > Upload Plugin > Install Now > Activate.
3. Open Products > Product details: it names 158 kinds. Open a product in a category and look for its fields.
4. Empty the page cache, then look at three products on a phone and a computer: one with details, one with only attributes, one with choices.
5. For a shop connected to the store app: tick **Send Product Details**, send one product, read the attempt.

**Taking it out:** deactivate it. Every field stays on its product, and the pages are as they were before.

## Checked, and not

`shop_helpers/practice/check_product_details.php` (`wp eval-file`) makes products on a practice shop, checks 73 things and takes them away. Run on 28 December 2026 with WordPress 7.2, WooCommerce 11.4.1, SCF 6.9.14, the theme Storefront, with and without Rank Math 1.0.285. The form was used in a browser: change of kind and category, a refused value, saving, the list and the bulk action.

**Not tried:** WoodMart and its layout builder, WPML (a `wpml-config.xml` says what is translated), WP Rocket, ACF Pro in place of SCF, Yoast. The staging shop is for that.
