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
  pack of several units has none there. The variant's own ``sku`` at the store stays what it was.
- **Telling a WooCommerce shop.** A WooCommerce shop belongs to one company, the one whose books its
  orders are in. With the same box ticked on its connection (off), the SKU of a product or a choice at
  the shop is that company's own, for a pack the company's code for the pack
  (``woocommerce/shop_skus.py``).
- **Reading an order.** A line whose SKU is no Item, no PIM code and no pack's code may be a
  company's SKU: it then stands for one unit of that company's item, or for the units of its pack
  (``medusa/packs.py``, ``woocommerce/orders.py``). This only finds an Item where none was found before, so it has no
  switch. A code that was switched off in the PIM still finds its Item: an old order may carry it.
  At a Medusa store, where several companies may sell, the line waits for a person when the code
  belongs to another company than the one whose books the order is in (``medusa/orders.py``).
"""

from inspect import signature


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
	"""``(ERPNext Item, Company)`` a company's SKU for one unit of an item stands for; ``(None, None)`` for
	any other code, a company's SKU for a pack among them."""
	owner = whose(code)
	return (owner["item_code"], owner["company"]) if owner and not owner["pack"] else (None, None)


def whose(code):
	"""What a company's SKU stands for: ``{"item_code", "company", "sku_code", "pack", "quantity"}``, or None
	for any other code. ``pack`` is the pack's own code and None for one unit; ``quantity`` its units."""
	code = str(code or "").strip()
	if not code:
		return None
	try:
		from cetech_pim.api import company_sku_owner
	except ImportError:
		return None
	owner = (
		company_sku_owner(code, packs=True) if _knows_packs(company_sku_owner) else company_sku_owner(code)
	)
	if not owner or not owner.get("item_code"):
		return None
	return {"pack": None, "quantity": 1, "company": None, **owner}


def code_for(company, sku_code, pack=None):
	"""The SKU ``company`` sells an item under now, by the item's PIM code; with ``pack``, the pack's own
	code, its SKU for that pack. None where the PIM gave it none."""
	try:
		from cetech_pim.api import company_skus
	except ImportError:
		return None
	if not pack:
		return (company_skus(sku=sku_code) or {}).get(company)
	return (company_skus(pack=pack) or {}).get(company) if _knows_packs(company_skus) else None


def _knows_packs(function):
	"""A PIM up to 0.44 has company SKUs for single units only, and does not take the question."""
	return bool({"pack", "packs"} & set(signature(function).parameters))


def seller_of(instance, surface, currency):
	"""The company whose SKUs the shop behind this sales surface is given, or None: while Send Each Company's
	SKU is not ticked, and where several companies sell there in one currency, so that no one code is right."""
	if not instance:
		return None
	from cetech_commerce_bridge.medusa import sellers
	from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of
	from cetech_commerce_bridge.woocommerce import shop_skus

	if kind_of(instance) != MEDUSA:
		return shop_skus.company_of(instance)
	if not (sellers.is_on(instance) and sellers.skus_are_sent(instance)):
		return None
	companies = {
		row.company
		for row in sellers.seller_lines(instance)
		if row.surface == surface and row.currency == (currency or "").upper()
	}
	return companies.pop() if len(companies) == 1 else None
