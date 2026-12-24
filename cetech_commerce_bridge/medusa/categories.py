# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The PIM's categories as a Medusa store's own product categories (24 Dec 2026).

Off until **Send Categories** is ticked on the Store Connection. A product's change then names the
categories the product is in, as its approved copy has them, with every category above each one.
Sending the product makes the ones the store lacks, the top one first, and puts the product in its own.

- A category is known at the store by its ``external_id``, which is the PIM's category code. One a
  person made at the store with the same web path, under the same parent and with no
  ``external_id``, is taken over, not made again.
- Its name, its description and its place in the tree follow the PIM. (A category renamed or moved in the
  PIM makes the approved copies of its products out of date: they go once they are prepared again.) Its web path (handle) is
  chosen once, when it is made, because customers and search engines keep it.
- It is made visible. Whether it stays visible is the shop administrator's: that is never sent again.
- Nothing is ever deleted. A category the PIM no longer uses stays at the store, without its products.
- A store whose key may not reach categories still gets the product; the attempt says so.
"""

from itertools import pairwise

import frappe
from cetech_pim.api import normalize_slug

from cetech_commerce_bridge.medusa.client import StoreRefused

PIM_CATEGORY = "PIM Category"
# The product's metadata field with the code of its main category: Medusa's own list has no first one.
MAIN_CATEGORY = "cetech_category"
CLOSED = (401, 403)


def categories_of(payload):
	"""``{"tree": [each category, the ones above first], "in": [codes the product is in, the main one
	first]}`` for one approved copy, or None when it is in no category."""
	taxonomy = payload.get("taxonomy") or {}
	codes = [taxonomy.get("primary_category_code")]
	codes.extend(node.get("category_code") for node in taxonomy.get("additional_categories") or [])
	tree, own = {}, []
	for code in dict.fromkeys(filter(None, codes)):
		path = _path(code)
		if not path:
			continue
		own.append(code)
		for node in path:
			tree.setdefault(node["code"], node)
	return {"tree": list(tree.values()), "in": own} if own else None


def _path(code):
	"""The category and every one above it, the top one first."""
	path, seen = [], set()
	name = frappe.db.get_value(PIM_CATEGORY, {"category_code": code}, "name")
	while name and name not in seen:
		seen.add(name)
		row = frappe.db.get_value(
			PIM_CATEGORY,
			name,
			["category_code", "category_name", "description", "parent_pim_category"],
			as_dict=True,
		)
		if not row:
			break
		node = {"code": row.category_code, "name": row.category_name or row.category_code}
		if (row.description or "").strip():
			node["description"] = row.description.strip()
		path.insert(0, node)
		name = row.parent_pim_category
	for above, node in pairwise(path):
		node["parent"] = above["code"]
	return path


def at_the_store(writer, categories):
	"""The Medusa numbers of the categories a product is in, making or changing what the store lacks.
	None when the store's key may not reach categories."""
	numbers = {}
	try:
		for node in categories.get("tree") or []:
			numbers[node["code"]] = _one(writer, node, numbers.get(node.get("parent")))
	except StoreRefused as exc:
		if exc.status in CLOSED:
			return None
		raise
	return [{"id": numbers[code]} for code in categories.get("in") or [] if numbers.get(code)]


def _one(writer, node, parent):
	code = node["code"]
	held = writer.category_by(external_id=code)
	if held:
		return _follow(writer, held, node, parent)
	path = normalize_slug(node["name"]) or normalize_slug(code)
	there = writer.category_by(handle=path)
	if there:
		if not there.get("external_id") and (there.get("parent_category_id") or None) == parent:
			return _follow(writer, there, node, parent)
		# Another category has this web path, such as Accessories under another heading.
		path = f"{path}-{normalize_slug(code.replace('_', '-'))}"
	body = {
		"name": node["name"],
		"handle": path,
		"external_id": code,
		"is_active": True,
		"is_internal": False,
		**({"description": node["description"]} if node.get("description") else {}),
		**({"parent_category_id": parent} if parent else {}),
	}
	try:
		return writer.save_category(None, body).get("id")
	except StoreRefused:
		# Another product's change may have made it a moment ago.
		held = writer.category_by(external_id=code)
		if held:
			return held.get("id")
		raise


def _follow(writer, held, node, parent):
	"""Give a category the store has the PIM's name, description and place, when they differ."""
	wanted = {"external_id": node["code"], "name": node["name"], "parent_category_id": parent}
	if node.get("description"):
		wanted["description"] = node["description"]
	change = {field: value for field, value in wanted.items() if (held.get(field) or None) != value}
	if change:
		writer.save_category(held["id"], change)
	return held["id"]
