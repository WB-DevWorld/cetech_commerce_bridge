# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stock to a Medusa store: how many of each item may be sold, at each of its stock locations.

The same rule as for a WooCommerce store (``stock_rule.may_be_sold``, Frank's choice of 20 Nov
2026): the stock on hand in the ERPNext warehouse less what Sales Orders reserve, never below
nought. For Medusa the warehouse is the one the stock location names in its metadata
(``medusa/locations.py``), so each company's locations show that company's stock.

The figure is sent as the location's ``stocked_quantity``. Medusa takes its own reservations for
orders not yet fulfilled off that figure by itself (its ``available_quantity``): ERPNext keeps the
physical stock, Medusa the online reservations.

Which items: every Medusa inventory item whose SKU is the code of an ERPNext Item, or the PIM
code of a PIM SKU that has an ERPNext Item. An item Medusa has no stock level for at a location is
left alone there: nothing is created at Medusa.

Every hour, for each Medusa store with Send Stock Figures ticked, a figure that differs from the
last one put on the send list goes on it (``stock.level.save``). The send list sends it only while
the store is Live and its connection allows sending, as for every store; a newer figure takes the
place of one that has not gone yet. Reading the store's items and locations only reads.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge.markets import market_problem
from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.stock_rule import may_be_sold
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.wording import in_words

STOCK = "stock.level.save"
PIM_SKU = "PIM SKU"


def queue_due_stores():
	"""Scheduler, hourly: put changed stock figures on the send list for every Medusa store that asks."""
	for store in stores({"send_stock": 1}, kind=MEDUSA):
		try:
			queue_stock(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa stock figures for {store}")


@frappe.whitelist(methods=["POST"])
def send_stock_now(store):
	"""Work out the stock figures of one Medusa store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_stock"):
		frappe.throw(
			_("Tick Send Stock Figures to This Store on the connection first."), frappe.ValidationError
		)
	return queue_stock(store)


def queue_stock(store, client=None, commit=True):
	"""Put each figure that changed on the send list. Returns counts of what was found."""
	counts = {"levels": 0, "listed": 0, "unchanged": 0, "no_item": 0, "no_location": 0}
	if problem := market_problem(store):
		_note(store, problem, commit)
		return counts
	try:
		client = client or MedusaClient(store)
		locations = location_map(client)
		items = client.inventory_items()
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(
			store,
			_("The store could not be reached: {0}. No figure was worked out.").format(why_unreachable(exc)),
			commit,
		)
		return counts
	except StoreRefused as exc:
		_note(store, _("The store refused the reading ({0}). No figure was worked out.").format(exc), commit)
		return counts
	for row in items:
		sku = str(row.get("sku") or "").strip()
		for level in row.get("location_levels") or []:
			counts["levels"] += 1
			location = locations.get(level.get("location_id"))
			if not location or location.problem:
				counts["no_location"] += 1
				continue
			item = erpnext_item(sku)
			if not item:
				counts["no_item"] += 1
				continue
			quantity = may_be_sold(item, [location.warehouse])
			key = f"stock:{row.get('id')}:{location.id}"
			if last_figure(store, key) == quantity:
				counts["unchanged"] += 1
				continue
			enqueue_change(
				external_instance=store,
				operation=STOCK,
				business_key=key,
				payload={
					"inventory_item_id": row.get("id"),
					"location_id": location.id,
					"stocked_quantity": quantity,
					"item": item,
					"sku": sku,
					"warehouse": location.warehouse,
				},
				title=_("Stock {0} at {1}: {2}").format(item, location.name, quantity),
				revision=_next_revision(store, key),
			)
			counts["listed"] += 1
	_note(
		store,
		_(
			"{0}; {1} put on the send list; {2} unchanged; {3} with no ERPNext Item; {4} at a location that names no usable warehouse."
		).format(
			in_words(counts["levels"], _("1 stock level at the store"), _("{0} stock levels at the store")),
			in_words(counts["listed"], _("1 figure"), _("{0} figures")),
			counts["unchanged"],
			counts["no_item"],
			counts["no_location"],
		),
		commit,
	)
	return counts


def erpnext_item(sku):
	"""The ERPNext Item a Medusa SKU stands for: an Item of that code, or the Item of a PIM SKU of that PIM code."""
	if not sku:
		return None
	if frappe.db.exists("Item", sku):
		return sku
	return frappe.db.get_value(PIM_SKU, {"sku_code": sku, "enabled": 1}, "erp_item") or None


def last_figure(store, key):
	"""The last figure put on the send list for this item at this location, or None."""
	payload = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": STOCK,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		"payload",
		order_by="revision desc, creation desc",
	)
	if not payload:
		return None
	return frappe.parse_json(payload).get("stocked_quantity")


def _next_revision(store, key):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, STOCK, key),
	)[0][0]
	return int(newest or 0) + 1


def _note(store, text, commit):
	frappe.db.set_value(
		CONNECTION, store, {"last_stock_on": now_datetime(), "last_stock_note": text}, update_modified=False
	)
	if commit:
		frappe.db.commit()


def _check_manager():
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
