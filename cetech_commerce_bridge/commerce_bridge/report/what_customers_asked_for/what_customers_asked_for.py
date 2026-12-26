# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What customers asked for and could not get, added up for whoever buys (docs/CUSTOMER_REQUESTS.md).

One line for each Item, and one for each thing asked for that has no Item yet (the same words, whatever
their capitals and spaces): how many customers asked, how many pieces in all, at which shops and stores,
how many still wait for their goods, how many only wait to be told, and the day of the oldest request
that still waits. Buying itself stays in ERPNext's Material Requests: this only shows the demand.

A line an online shop added up and answers for itself counts for as many customers as the shop said
stand behind it. When its goods are here it is counted under The Shop Tells, never under To Tell:
nobody here has to ring anyone for it.

Read with the person's own rights, so somebody kept to one company sees that company's requests only.
Reads only.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from cetech_commerce_bridge.customer_requests import REQUEST, SHOP_TELLS, STILL_WAIT, TO_TELL

FIELDS = (
	"name",
	"item",
	"asked_for",
	"stock_qty",
	"warehouse",
	"status",
	"creation",
	"customer_name",
	"phone",
	"email",
	"customers",
)


def execute(filters=None):
	frappe.has_permission(REQUEST, "read", throw=True)
	return columns(), rows(frappe._dict(filters or {})), message()


def message():
	return _(
		"Each line adds up what customers asked for and could not get. Still Wait counts those without their goods; To Tell counts those whose goods are here and whom somebody here tells; The Shop Tells counts lines of an online shop whose goods are here: the shop tells its own customers, and nobody here has to ring anyone. To buy, open the draft Material Request in ERPNext, check it and submit it."
	)


def columns():
	def column(fieldname, label, fieldtype="Data", width=120, **more):
		return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, **more}

	return [
		column("what", _("What Was Asked For"), width=260),
		column("item", _("Item"), "Link", 160, options="Item"),
		column("customers", _("Customers"), "Int", 100),
		column("quantity", _("Pieces Asked For"), "Float", 130),
		column("unit", _("Unit"), width=80),
		column("shops", _("Shops and Stores"), width=240),
		column("still_wait", _("Still Wait"), "Int", 100),
		column("to_tell", _("To Tell"), "Int", 90),
		column("shop_tells", _("The Shop Tells"), "Int", 120),
		column("oldest", _("Oldest Request"), "Date", 120),
	]


def rows(filters):
	wanted = []
	if filters.get("company"):
		wanted.append(["company", "=", filters.company])
	if filters.get("from_date"):
		wanted.append(["creation", ">=", f"{getdate(filters.from_date)} 00:00:00"])
	if filters.get("to_date"):
		wanted.append(["creation", "<=", f"{getdate(filters.to_date)} 23:59:59"])
	found = frappe.get_list(
		REQUEST, filters=wanted, fields=list(FIELDS), order_by="creation asc", limit_page_length=0
	)
	lines = {}
	for request in found:
		key = ("item", request.item) if request.item else ("words", _same_words(request.asked_for))
		line = lines.setdefault(
			key,
			frappe._dict(
				item=request.item,
				what=request.asked_for,
				people=set(),
				behind=0,
				quantity=0,
				places=set(),
				still_wait=0,
				to_tell=0,
				shop_tells=0,
				oldest=None,
				first=getdate(request.creation),
			),
		)
		if cint(request.customers) > 0:
			line.behind += cint(request.customers)
		else:
			line.people.add(_same_words(request.phone or request.email or request.customer_name))
		line.quantity += flt(request.stock_qty)
		line.places.add(request.warehouse)
		if request.status in STILL_WAIT:
			line.still_wait += 1
			line.oldest = line.oldest or getdate(request.creation)
		elif request.status in TO_TELL:
			line.to_tell += 1
		elif request.status in SHOP_TELLS:
			line.shop_tells += 1
	items = _named("Item", {line.item for line in lines.values() if line.item}, ["item_name", "stock_uom"])
	places = _named(
		"Warehouse", {place for line in lines.values() for place in line.places}, ["warehouse_name"]
	)
	made = [
		{
			"what": items[line.item].item_name if line.item in items else line.what,
			"item": line.item,
			"customers": len(line.people) + line.behind,
			"quantity": line.quantity,
			"unit": items[line.item].stock_uom if line.item in items else "",
			"shops": ", ".join(
				sorted(places[place].warehouse_name if place in places else place for place in line.places)
			),
			"still_wait": line.still_wait,
			"to_tell": line.to_tell,
			"shop_tells": line.shop_tells,
			"oldest": line.oldest or line.first,
		}
		for line in lines.values()
	]
	return sorted(made, key=lambda line: (-line["still_wait"], -line["quantity"], str(line["what"])))


def _same_words(text):
	return " ".join(str(text or "").lower().split())


def _named(doctype, names, fields):
	if not names:
		return {}
	return {
		row.name: row
		for row in frappe.get_all(doctype, filters={"name": ("in", sorted(names))}, fields=["name", *fields])
	}
