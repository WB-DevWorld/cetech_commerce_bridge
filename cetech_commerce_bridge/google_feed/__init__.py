# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product file in Google's format, made from approved listings. Nothing is sent to Google.

A feed is a channel: it carries price and stock, so it lives in the store app, not in the PIM
(decision D24). This folder is the channel's own, as `woocommerce/` is the WooCommerce store's.

- ``Bridge Product Feed``: which sales surface's approved listings go in, the ERPNext price list
  that gives the price, the warehouses that give availability, the currency, the shop's address
  and the language. It keeps the last file made and what went in or was left out, and why.
- ``entries``: one approved listing's sealed copy (and what ERPNext says of its item) into the
  attributes of one product in the file. Nothing is invented: a value Google needs that is not
  there leaves the item out, with the reason.
- ``files``: the XML file (RSS 2.0 with Google's ``g:`` namespace) and the tab-separated file.
- ``rules``: the check of every file against Google's published format rules.
- ``feed``: the screen's button and the bench command; reads, checks and saves.

The file is saved on this site as a private file. No module here opens a connection: the file
is downloaded by a person, and what happens to it after that is a person's choice.

Google's rules, as read on 28 November 2026 (pages carry no date of their own, "©2026 Google"):

- Product data specification, support.google.com/merchants/answer/7052112
- RSS 2.0 specification, support.google.com/merchants/answer/14987622
- Tab-delimited product data source, support.google.com/merchants/answer/160569
- Attributes with repeated fields, support.google.com/merchants/answer/15001087
- On 30 November 2026: sale_price (6324471), sale_price_effective_date (6324460), and gtin again
  (6324461) for packs.
- The pages of id (6324405), title (6324415), description (6324468), link (6324416),
  image_link (6324350), additional_image_link (6324370), price (6324371), brand (6324351),
  gtin (6324461), identifier_exists (6324478) and item_group_id (6324507).

`docs/GOOGLE_FEED.md` says what the check covers and what it does not.
"""

FEED = "Bridge Product Feed"
LINE = "Bridge Product Feed Line"

# The namespace Google's RSS 2.0 page declares on the root element.
GOOGLE_NAMESPACE = "http://base.google.com/ns/1.0"

# The words the record and its lines use.
NOT_MADE = "Not Made Yet"
PASSES = "Passes Google's Rules"
HAS_PROBLEMS = "Has Problems"

IN_FILE = "In the File"
IN_FILE_WITH_PROBLEMS = "In the File, With Problems"
LEFT_OUT = "Left Out"

DEFAULT_PRODUCT_PAGE = "/product/{slug}/"
