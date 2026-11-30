# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stock to the store: how many of each product can be sold. One way, from ERPNext; reads ERPNext only.

Frank's choice (20 Nov 2026), "what may be sold": for each product the store has, the stock on
hand in the warehouses chosen on the store's connection, less what is promised to Sales Orders
(ERPNext's Bin: actual less reserved), never below nought. A pack offer counts whole packs: a
box of 50 with 120 on hand is 2.

Every hour, for each store with Send Stock Figures ticked and warehouses chosen, a figure that
differs from the last one put on the send list goes on it (``stock.level.save``). The send list
sends it only while the store is Live and its connection allows sending, like a product; a newer
figure takes the place of one that has not gone yet. The store's own number for each product is
the one the PIM keeps (`PIM External Entity Mapping`); a product the store does not have gets no
figure.
"""

import math

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cetech_commerce_bridge.markets import market_problem, store_values
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.wording import in_words

STOCK = "stock.level.save"
MAPPING = "PIM External Entity Mapping"
MODEL = "PIM Product Model"
SKU = "PIM SKU"
LISTING = "PIM Listing"
OFFER = "PIM Sellable Offer"


def queue_due_stores():
	"""Scheduler, hourly: put changed stock figures on the send list for every store that asks."""
	for store in frappe.get_all(CONNECTION, filters={"send_stock": 1}, pluck="external_instance"):
		try:
			queue_stock(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: stock figures for {store}")


@frappe.whitelist(methods=["POST"])
def send_stock_now(store):
	"""Work out the stock figures of one store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_stock"):
		frappe.throw(
			_("Tick Send Stock Figures to This Store on the connection first."), frappe.ValidationError
		)
	return queue_stock(store)


def queue_stock(store, commit=True):
	"""Put each figure that changed on the send list. Returns counts of what was found."""
	warehouses = store_values(store, "stock_warehouses")
	counts = {"products": 0, "listed": 0, "unchanged": 0, "no_item": 0}
	if problem := market_problem(store):
		_note(store, problem, commit)
		return counts
	if not warehouses:
		_note(store, _("No warehouse is chosen, so no figure was worked out."), commit)
		return counts
	for record in store_records(store):
		counts["products"] += 1
		if not record["item"]:
			counts["no_item"] += 1
			continue
		quantity = may_be_sold(record["item"], warehouses, record["pack"])
		if last_figure(store, record["key"]) == quantity:
			counts["unchanged"] += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=STOCK,
			business_key=record["key"],
			payload={"path": record["path"], "stock_quantity": quantity, "item": record["item"]},
			title=_("Stock {0}: {1}").format(record["item"], quantity),
			# Each figure is newer than the last for this product, so that 5, 4 and 5 again send 5 again.
			revision=_next_revision(store, record["key"]),
		)
		counts["listed"] += 1
	_note(
		store,
		_("{0}; {1} put on the send list; {2} unchanged; {3} with no ERPNext Item.").format(
			in_words(counts["products"], _("1 product the store has"), _("{0} products the store has")),
			in_words(counts["listed"], _("1 figure"), _("{0} figures")),
			counts["unchanged"],
			counts["no_item"],
		),
		commit,
	)
	return counts


def may_be_sold(item, warehouses, pack=1):
	"""Stock on hand in these warehouses, less what Sales Orders reserve, in whole packs; at least 0."""
	rows = frappe.get_all(
		"Bin",
		filters={"item_code": item, "warehouse": ("in", warehouses)},
		fields=["actual_qty", "reserved_qty"],
	)
	free = sum(flt(row.actual_qty) - flt(row.reserved_qty) for row in rows)
	pack = flt(pack) or 1
	return max(0, math.floor(free / pack + 1e-9))


def _next_revision(store, key):
	newest = frappe.db.sql(
		f"""select max(revision) from `tab{CHANGE}`
		where external_instance = %s and operation = %s and business_key = %s""",
		(store, STOCK, key),
	)[0][0]
	return int(newest or 0) + 1


def last_figure(store, key):
	"""The last figure put on the send list for this product, or None."""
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
	return frappe.parse_json(payload).get("stock_quantity")


def store_records(store):
	"""Each product or choice the store has, with its ERPNext Item, its pack size and its address."""
	records = []
	for mapping in frappe.get_all(
		MAPPING,
		filters={"external_instance": store, "external_entity_type": ("in", ("product", "variation"))},
		fields=["internal_doctype", "internal_name", "external_id", "external_entity_type"],
	):
		item, pack, model = item_of(mapping.internal_doctype, mapping.internal_name)
		number = mapping.external_id
		if mapping.external_entity_type == "variation":
			parent = reference_of(store, MODEL, model, "product") if model else None
			if not parent:
				continue
			path = f"products/{parent}/variations/{number}"
		else:
			if mapping.internal_doctype == MODEL and (
				not item or _has_choices_at(store, mapping.internal_name)
			):
				# A product with choices: its stock is its choices'. A product with only one
				# choice at the store has one SKU too, and is still a product with choices there.
				continue
			path = f"products/{number}"
		records.append(
			{
				"key": f"stock:{mapping.external_entity_type}:{number}",
				"path": path,
				"item": item,
				"pack": pack,
			}
		)
	return records


def _has_choices_at(store, model):
	"""True when one of the product's SKUs, or one of its listings, is a choice (variation) at this store."""
	skus = frappe.get_all(SKU, filters={"product_model": model}, pluck="name")
	if not skus:
		return False
	records = [(SKU, skus)]
	offers = frappe.get_all(OFFER, filters={"sku": ("in", skus)}, pluck="name")
	if offers:
		listings = frappe.get_all(LISTING, filters={"sellable_offer": ("in", offers)}, pluck="name")
		if listings:
			records.append((LISTING, listings))
	return any(
		frappe.db.exists(
			MAPPING,
			{
				"external_instance": store,
				"internal_doctype": doctype,
				"internal_name": ("in", names),
				"external_entity_type": "variation",
			},
		)
		for doctype, names in records
	)


def item_of(doctype, name):
	"""(ERPNext Item, pack size, PIM product) for a PIM record that holds a store number."""
	if doctype == LISTING:
		offer = frappe.db.get_value(LISTING, name, "sellable_offer")
		row = frappe.db.get_value(OFFER, offer, ["sku", "quantity"], as_dict=True) if offer else None
		if not row:
			return None, 1, None
		item, model = frappe.db.get_value(SKU, row.sku, ["erp_item", "product_model"]) or (None, None)
		return item, flt(row.quantity) or 1, model
	if doctype == SKU:
		item, model = frappe.db.get_value(SKU, name, ["erp_item", "product_model"]) or (None, None)
		return item, 1, model
	if doctype == MODEL:
		skus = frappe.get_all(SKU, filters={"product_model": name, "enabled": 1}, pluck="erp_item")
		# A simple product: one SKU. With more, the product has choices.
		return (skus[0] if len(skus) == 1 else None), 1, name
	return None, 1, None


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
