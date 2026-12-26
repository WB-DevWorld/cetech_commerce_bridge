# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A company's own SKU for an item, as the store app uses it (PIM D73, D80).

Frank: "different companies selling the same physical product should have their own unique SKUs,
even if it's the same item code". The PIM gives each company that sells an item a code of its own
for it, beside the item's own PIM code, and never changes it. The store app keeps none of these
codes: it asks the PIM each time (``cetech_pim.api.company_skus`` and ``company_sku_owner``), and a
PIM that does not know company SKUs yet answers with none.

Two things are done with them here:

- **Telling a Medusa shop.** With **Send Each Company's SKU** ticked on the Store Connection (off),
  each seller of an item in ``metadata.cetech_sellers`` carries ``sku``: the code of that seller's
  company for the item (``medusa/sellers.py``). A company without a code is named as before, and a
  pack of several units has none, because the code stands for one unit of the item. The variant's
  own ``sku`` at the store stays what it was.
- **Reading an order.** A line whose SKU is no Item, no PIM code and no pack's code may be a
  company's SKU: it then stands for one unit of that company's item (``medusa/packs.py``,
  ``woocommerce/orders.py``). This only finds an Item where none was found before, so it has no
  switch. A code that was switched off in the PIM still finds its Item: an old order may carry it.
  At a Medusa store, where several companies may sell, the line waits for a person when the code
  belongs to another company than the one whose books the order is in (``medusa/orders.py``).
"""


def codes_of(item):
	"""``{Company: its own SKU for this ERPNext Item}``, for the companies that sell it now."""
	if not item:
		return {}
	try:
		from cetech_pim.api import company_skus
	except ImportError:
		return {}
	return dict(company_skus(item_code=item) or {})


def owner_of(code):
	"""``(ERPNext Item, Company)`` a company's SKU stands for; ``(None, None)`` for any other code."""
	code = str(code or "").strip()
	if not code:
		return None, None
	try:
		from cetech_pim.api import company_sku_owner
	except ImportError:
		return None, None
	owner = company_sku_owner(code)
	if not owner or not owner.get("item_code"):
		return None, None
	return owner["item_code"], owner.get("company")
