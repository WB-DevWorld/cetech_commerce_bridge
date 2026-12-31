# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Which of a WooCommerce shop's products a price can go to, and to which ERPNext Item each belongs.

A price went only to a product whose number at the shop the PIM keeps (``stock.store_records``). A shop
whose products came into ERPNext before the PIM had them sells hundreds that the PIM does not know, and
none of them got a price (31 December 2026, the owner: ERPNext is the one place where a price is made).

With **Send Prices Also to Products That Are Not in the PIM** ticked on the Store Connection (off), the
others go too. Each is found exactly as a line of a web order finds its Item (``orders._line_item``: the
connection's own list, the shop's number, the SKU), so that the price a product shows is always the price
of the Item its orders are booked on. They are taken from the list of the shop's products that was brought
in (Bridge Store Product), which also knows the main product of a choice.

What gets no price from here, and is said in the report Shop Prices Beside ERPNext Prices:

- a product without an Item, or whose Item is switched off or a template;
- a choice that only has its main product's SKU: an order would book every choice on that one Item, and
  one price would take the place of several;
- several products of the shop that lead to one Item and show different prices;
- a choice the PIM does not know, of a product that it does: the PIM is in charge of that product.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.woocommerce.stock import rows_of, store_records

PRODUCT = "Bridge Store Product"
MAPPING = "PIM External Entity Mapping"
TICK = "prices_beyond_the_pim"
ON_SALE = "publish"
# Behind a store's number in an Item Code, where the plain number belonged to other goods (``orders.WEB``).
WEB = "-WEB"
# Where a code is kept that is no Item Code and still stands for an Item, a pack or a company's own SKU.
CODES = (
	("PIM SKU", "sku_code"),
	("PIM Sellable Offer", "store_sku"),
	("PIM Company SKU", "code"),
	("PIM Company Pack SKU", "code"),
)


def price_records(store):
	"""``store_records`` and, where ticked, the shop's other products (the same keys and addresses)."""
	records = store_records(store)
	if cint(frappe.db.get_value(CONNECTION, store, TICK)):
		records += [record for record in others(store) if record["item"]]
	return records


def others(store):
	"""The products and choices on sale at the shop that the PIM keeps no number of, each with its Item, or
	with ``why`` it gets no price. ``title``, ``sku``, ``regular_price``, ``sale_price`` and ``read_on`` are
	the shop's, from the last time its products were read."""
	known = set(
		frappe.get_all(
			MAPPING,
			filters={"external_instance": store, "external_entity_type": ("in", ("product", "variation"))},
			pluck="external_id",
		)
	)
	rows = [row for row in _rows(store) if row.store_id not in known]
	finder = _Finder(store, rows)
	records = []
	for row in rows:
		record = {
			"key": f"stock:{'variation' if row.parent_id else 'product'}:{row.store_id}",
			"path": f"products/{row.parent_id}/variations/{row.store_id}"
			if row.parent_id
			else f"products/{row.store_id}",
			"pack": 1,
			"model": None,
			"item": None,
			"unit": None,
			"why": None,
			"in_the_pim": 0,
			**{field: row[field] for field in ("title", "sku", "regular_price", "sale_price", "read_on")},
		}
		if row.parent_id and row.parent_id in known:
			record["why"] = _("The PIM knows its main product and not this choice.")
		else:
			record["item"], record["pack"], record["unit"], record["why"] = finder.find(row)
		records.append(record)
	_same_item_other_price(records)
	return records


def _rows(store):
	return frappe.db.sql(
		f"""select product.store_id, product.title, product.sku, product.regular_price, product.sale_price,
			product.last_seen_on as read_on, main.store_id as parent_id, main.sku as parent_sku
		from `tab{PRODUCT}` product
		left join `tab{PRODUCT}` main on main.name = product.parent_product
		where product.external_instance = %(store)s and product.gone_from_store = 0
			and product.store_status = %(on_sale)s
			and (product.kind = 'Simple' or (product.kind = 'Variation' and main.gone_from_store = 0
				and main.store_status = %(on_sale)s))
		order by cast(product.store_id as unsigned)""",
		{"store": store, "on_sale": ON_SALE},
		as_dict=True,
	)


class _Finder:
	"""Finds the Item of each row as an order's line does (``orders._item_beyond_the_pim``), and asks the
	database in bulk first: a shop may show eight thousand sizes. Where the number and the SKU leave no doubt
	the answer is read from what was asked; for all the rest the orders' own function is asked."""

	def __init__(self, store, rows):
		self.store, self.company = store, _company(store)
		self.up_to = cint(frappe.db.get_value(CONNECTION, store, "shop_numbers_up_to"))
		self.listed = {
			cint(number)
			for number in frappe.get_all(
				"Bridge Shop Number", filters={"parent": store, "parenttype": CONNECTION}, pluck="shop_number"
			)
		}
		skus = {_own_sku(row) for row in rows} - {""}
		numbers = {row.store_id for row in rows}
		self.items = rows_of(
			"Item",
			skus | numbers | {f"{number}{WEB}" for number in numbers},
			["name", "disabled", "has_variants"],
		)
		self.codes = {
			code
			for doctype, key in CODES
			if frappe.db.exists("DocType", doctype)  # a PIM up to 0.44 has no company SKUs for packs
			for code in rows_of(doctype, skus, ["name"], key=key)
		}

	def find(self, row):
		"""``(Item, pieces, the unit it is sold by or None, None)``, or ``(None, 1, None, why not)``."""
		sku = _own_sku(row)
		item, pack, company, unit = self._without_doubt(row, sku) or self._as_an_order(row, sku)
		if not item:
			if row.parent_id and row.sku and not sku:
				return None, 1, None, _("It has no SKU of its own, only its main product's.")
			return (
				None,
				1,
				None,
				_("No ERPNext Item is found for it: a web order with it waits for a person too."),
			)
		if company and company != self.company:
			return None, 1, None, _("Its SKU is the one of {0} for the Item {1}.").format(company, item)
		found = self.items.get(item) or frappe.db.get_value(
			"Item", item, ["disabled", "has_variants"], as_dict=True
		)
		if not found or cint(found.disabled):
			return None, 1, None, _("Its Item {0} is switched off.").format(item)
		if cint(found.has_variants):
			return None, 1, None, _("Its Item {0} is a template: the choices have the prices.").format(item)
		return item, flt(pack) or 1, unit, None

	def _without_doubt(self, row, sku):
		number = cint(row.store_id)
		by_number = self.items.get(row.store_id) if number <= self.up_to else None
		by_sku = self.items.get(sku)
		if (
			number in self.listed
			or sku in self.codes
			or (number <= self.up_to and f"{row.store_id}{WEB}" in self.items)
			or (by_number and (cint(by_number.has_variants) or (by_sku and by_sku.name != by_number.name)))
		):
			return None
		found = by_number or by_sku
		return (found.name if found else None), 1, None, None

	def _as_an_order(self, row, sku):
		from cetech_commerce_bridge.woocommerce.orders import _item_beyond_the_pim, _sku_of

		line = {
			"name": row.title,
			"sku": sku,
			"product_id": cint(row.parent_id or row.store_id),
			"variation_id": cint(row.store_id) if row.parent_id else 0,
		}
		item, pack, _company_of_it, unit = _item_beyond_the_pim(self.store, line)
		# Also where the number found the Item: an order whose SKU is another company's waits for a person.
		return item, pack, _sku_of(line)[2], unit


def _own_sku(row):
	"""The row's SKU, or "" for a choice that shows its main product's: WooCommerce gives it that one."""
	sku = (row.sku or "").strip()
	return "" if row.parent_id and sku == (row.parent_sku or "").strip() else sku


def _company(store):
	from cetech_commerce_bridge.markets import store_values

	return store_values(store, "order_company")


def _same_item_other_price(records):
	"""Several products of the shop for one Item, at different prices: one of them is something else."""
	found = {}
	for record in records:
		if record["item"]:
			found.setdefault((record["item"], record["pack"], record["unit"]), []).append(record)
	for (item, _pack, _unit), same in found.items():
		if len({flt(record["regular_price"]) for record in same if record["regular_price"]}) < 2:
			continue
		numbers = ", ".join(record["path"].rsplit("/", 1)[-1] for record in same)
		for record in same:
			record["item"] = None
			record["why"] = _(
				"Several products at the shop lead to the Item {0} and show different prices: {1}. Is one of them something else, write its right Item on the Store Connection, under Shop Products under Another Item Code. Are they the same, give them one price at the shop first."
			).format(item, numbers)
