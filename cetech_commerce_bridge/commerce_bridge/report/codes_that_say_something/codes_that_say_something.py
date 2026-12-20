# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Codes that say something (D21) and packs sold as a choice (D22): a record, so nothing is re-coded unseen.

On screen the decisions are said in words (Why Listed), and a line under the title says what the
report is for. A PIM Manager finds it in the store app's menu, under Bringing in.

- **D21**: a code only identifies; a plain number, no letters or quantities in it. ERPNext Items
  whose code carries a colour, a size, a quantity, a pack or other letters are listed, with
  what it seems to say.
- **D22**: a pack gets a code of its own only where a store sells it as its own line. A store
  product sold with a pack or quantity choice (Quantity: Piece / Half box / Box of 200) is listed.

Reads only, from ERPNext's Items and the store app's holding list. Nothing is changed, and
nothing is given a new code: what is listed is for a person to decide.
"""

import json
import re

import frappe
from frappe import _

PRODUCT = "Bridge Store Product"
# Why a line is listed, in words (the decisions are D21 and D22 of the PIM's record).
CODE_SAYS_MORE = "The code says more than which item it is"
PACK_AS_A_CHOICE = "A pack or quantity sold as a choice"

# A plain code: a number, or the PIM's own PIM-000123 (CT-000123 for codes given before D32).
PLAIN = re.compile(r"^(\d+|(?:PIM|CT)-\d{6})$")
COLOURS = frozenset(
	"red blue green black white yellow cream grey gray brown orange pink purple violet silver gold "
	"golden beige ivory maroon navy transparent clear chrome bronze copper teal cyan magenta".split()
)
SIZES = frozenset("xs s m l xl xxl xxxl small medium large big mini".split())
PACKS = frozenset(
	"box bx pack pk pkt packet carton ctn dozen doz set pair pr roll bag bundle half pcs pc pieces piece".split()
)
QUANTITY = re.compile(
	r"(\d+(?:[.,]\d+)?)\s*(mm|cm|m|mtr|l|ltr|ml|kg|g|gm|w|kw|v|a|in|inch|ft|pcs|pc|pk|bx|ctn|oz|lb)\b"
	r"|\d+\s*x\s*\d+",
	re.IGNORECASE,
)
PACK_CHOICE_NAMES = re.compile(r"quantit|qty|pack|piece|pcs|carton|bundle|dozen|box", re.IGNORECASE)
PACK_OPTION = re.compile(
	r"\b(box|pack|carton|dozen|bundle|half box|roll|bag)\b|\bof\s+\d+|^\d+\s*(pcs|pieces|pc|pk)\b|^(piece|single)$",
	re.IGNORECASE,
)


def execute(filters=None):
	filters = frappe._dict(filters or {})
	rows = []
	if filters.get("what") in (None, "", "ERPNext Items"):
		rows += item_findings(only_taken_in=bool(filters.get("taken_in_only")), store=filters.get("store"))
	if filters.get("what") in (None, "", "Store products"):
		rows += pack_choice_findings(filters.get("store"))
	return columns(), rows, message()


def message():
	"""The line under the report's title: what it is for, and what to do with a line."""
	return _(
		"A list only: nothing here changes a code. Each line is an ERPNext Item whose code says more than which item it is, or a store product sold with a pack or quantity as a choice. The business owner decides what happens to these codes; until then they stay as they are."
	)


def columns():
	return [
		{"fieldname": "rule", "label": _("Why Listed"), "fieldtype": "Data", "width": 320},
		{"fieldname": "what", "label": _("What"), "fieldtype": "Data", "width": 120},
		{"fieldname": "code", "label": _("Code or Store Number"), "fieldtype": "Data", "width": 200},
		{"fieldname": "name", "label": _("Name"), "fieldtype": "Data", "width": 280},
		{"fieldname": "says", "label": _("What It Seems to Say"), "fieldtype": "Data", "width": 280},
		{
			"fieldname": "pim_item",
			"label": _("PIM Item"),
			"fieldtype": "Link",
			"options": "PIM SKU",
			"width": 130,
		},
		{
			"fieldname": "store_product",
			"label": _("Store Product"),
			"fieldtype": "Link",
			"options": PRODUCT,
			"width": 170,
		},
	]


def what_a_code_says(code):
	"""What an Item code seems to say, in words, or "" for a plain code."""
	code = str(code or "").strip()
	if not code or PLAIN.match(code):
		return ""
	lower = code.lower()
	words = set(re.split(r"[^a-z0-9]+", lower)) - {""}
	said = []
	colours = sorted(words & COLOURS)
	if colours:
		said.append(_("a colour ({0})").format(", ".join(colours)))
	quantities = [match.group(0) for match in QUANTITY.finditer(code)]
	if quantities:
		said.append(_("a size or quantity ({0})").format(", ".join(quantities[:3])))
	packs = sorted(words & PACKS)
	if packs:
		said.append(_("a pack ({0})").format(", ".join(packs)))
	sizes = sorted(words & SIZES)
	if sizes:
		said.append(_("a size ({0})").format(", ".join(sizes)))
	if not said and re.search(r"[a-z]", lower):
		said.append(_("letters, such as a maker's model or a name"))
	if not said:
		said.append(_("signs other than a plain number"))
	return "; ".join(said)


def item_findings(only_taken_in=False, store=None):
	"""ERPNext Items whose code is not plain, with the PIM item that links each, where there is one."""
	linked = {
		row.erp_item: row.name
		for row in frappe.get_all("PIM SKU", filters={"erp_item": ("is", "set")}, fields=["name", "erp_item"])
	}
	taken_in = None
	if only_taken_in or store:
		filters = {"internal_doctype": "PIM SKU"}
		if store:
			filters["external_instance"] = store
		taken_in = set(frappe.get_all("PIM External Entity Mapping", filters=filters, pluck="internal_name"))
		taken_in |= set(
			frappe.get_all(
				"PIM SKU",
				filters={
					"product_model": (
						"in",
						frappe.get_all(
							"PIM External Entity Mapping",
							filters={
								"internal_doctype": "PIM Product Model",
								**({"external_instance": store} if store else {}),
							},
							pluck="internal_name",
						)
						or [""],
					)
				},
				pluck="name",
			)
		)
	rows = []
	for name, item_name in frappe.db.sql("select name, item_name from `tabItem` order by name"):
		says = what_a_code_says(name)
		if not says:
			continue
		sku = linked.get(name)
		if taken_in is not None and sku not in taken_in:
			continue
		rows.append(
			{
				"rule": _(CODE_SAYS_MORE),
				"what": _("ERPNext Item"),
				"code": name,
				"name": item_name,
				"says": says,
				"pim_item": sku,
				"store_product": None,
			}
		)
	return rows


def pack_choice_findings(store=None):
	"""Store products whose choices are packs or quantities: a pack sold as a choice (D22)."""
	conditions = "kind = 'Variable' and gone_from_store = 0"
	values = {}
	if store:
		conditions += " and external_instance = %(store)s"
		values["store"] = store
	rows = []
	for name, title, store_id, text in frappe.db.sql(
		f"select name, title, store_id, store_record from `tab{PRODUCT}` where {conditions} order by name",
		values,
	):
		record = json.loads(text or "{}")
		for attribute in record.get("attributes") or []:
			if attribute.get("variation") is False:
				continue
			options = [str(option) for option in attribute.get("options") or []]
			named = bool(PACK_CHOICE_NAMES.search(str(attribute.get("name") or "")))
			packed = [option for option in options if PACK_OPTION.search(option.strip())]
			if not (named or len(packed) >= 2):
				continue
			rows.append(
				{
					"rule": _(PACK_AS_A_CHOICE),
					"what": _("Store product"),
					"code": store_id,
					"name": title,
					"says": _("sold with the choice {0}: {1}").format(
						attribute.get("name") or "", ", ".join(options[:8])
					)[:280],
					"pim_item": None,
					"store_product": name,
				}
			)
			break
	return rows
