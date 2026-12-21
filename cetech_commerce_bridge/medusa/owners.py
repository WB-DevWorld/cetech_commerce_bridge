# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Who owns the goods of each Medusa product and order line, beside the company that sells them.

Frank, 21 Dec 2026: Matlao is one marketplace. Consolidated Businesses is the shop that sells today,
but any business may sell there at any time, and a Matlao basket is always one cart and one
checkout whoever owns its goods. So every product, and every line of every order, says whose goods
they are, as well as which company sells them (ADR-0011, the shop resells).

- **On products** (``medusa/products.py``): ``metadata.company`` stays the selling company's short
  word (``cb``), and ``metadata.owner`` / ``metadata.owner_name`` name the business that owns the
  goods: the Item's "Owning business" (``owning_company``, set by the PIM and CETECH-ERPNext's
  ``erpnext/companies/item_owners.py``). Each variant carries its own Item's owner too. An Item with
  no owner is the selling company's own.
- **The owner's code** is the selling company's short word when the owner is the seller, else the
  owner's ERPNext abbreviation in small letters (``KINGSALES`` -> ``kingsales``), as Matlao expects.
- **On orders** (``medusa/orders.py``): Matlao copies the product's owner onto each cart line
  (``metadata.owner``). ERPNext's Item stays the record of who owns what: the weekly settlement,
  the orders to supplying businesses and the report "Shop Sales of Our Goods" read the Item. When a
  line names another owner than its Item, the draft Sales Order says so, for a person to check.
"""

import frappe
from frappe import _

from cetech_commerce_bridge.order_tags import has_field
from cetech_commerce_bridge.supply_orders import OWNER


def item_owners(items):
	"""``{item code: owning Company or None}`` for the given Items."""
	codes = sorted({item for item in items if item})
	if not codes or not has_field("Item", OWNER):
		return {code: None for code in codes}
	return dict(frappe.get_all("Item", filters={"name": ["in", codes]}, fields=["name", OWNER], as_list=True))


def owner_code(owner, seller, seller_key):
	"""The short code a store is given for the business `owner`, when `seller` (short word `seller_key`) sells."""
	if not owner or owner == seller:
		return seller_key
	abbr = frappe.db.get_value("Company", owner, "abbr")
	return str(abbr or owner).strip().lower()


def owner_values(owner, seller, seller_key):
	"""``{"owner": code, "owner_name": Company}`` for the business that owns the goods."""
	company = owner or seller
	return {"owner": owner_code(owner, seller, seller_key), "owner_name": company}


def same_owner(line, owner, seller, seller_key):
	"""True when what the store says of a line's owner agrees with its Item's owner, or it says nothing."""
	metadata = line.get("metadata") or {}
	said = str(metadata.get("owner") or "").strip().lower()
	if not said:
		return True
	company = owner or seller
	codes = {owner_code(owner, seller, seller_key), str(company).strip().lower()}
	abbr = frappe.db.get_value("Company", company, "abbr")
	if abbr:
		codes.add(abbr.strip().lower())
	return said in {code for code in codes if code}


def owner_differences(lines, seller, seller_key):
	"""Words for each line whose store owner is not its Item's owner: ``lines`` is ``[(store line, item)]``."""
	owners = item_owners([item for _line, item in lines])
	words = []
	for line, item in lines:
		owner = owners.get(item)
		if same_owner(line, owner, seller, seller_key):
			continue
		metadata = line.get("metadata") or {}
		said = metadata.get("owner_name") or metadata.get("owner")
		words.append(
			_(
				"The store says the line {0} (Item {1}) is the goods of {2}, but the Item's Owning business is {3}."
			).format(
				line.get("title") or item,
				item,
				said,
				owner or _("not set (the goods of {0})").format(seller),
			)
		)
	return words
