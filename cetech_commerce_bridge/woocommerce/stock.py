# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stock to the store: how many of each product can be sold. One way, from ERPNext; reads ERPNext only.

Frank's choice (20 Nov 2026), "what may be sold": for each product the store has, the stock on
hand in the warehouses chosen on the store's connection, less what is promised to Sales Orders
(ERPNext's Bin: actual less reserved), never below nought. A pack offer counts whole packs: a
box of 50 with 120 on hand is 2.

From 0.14.1 (plan of 11 Dec 2026, section 6) the figure also leaves out what is sold but not yet
booked in ERPNext, so that the shop never puts it on sale a second time:

- **open web orders**: store orders the shop holds as pending, on hold, processing or completed,
  whose Sales Order is still a draft or not made yet (a draft reserves nothing in ERPNext). A
  draft's own lines are counted (a person may have changed them); an order with no Sales Order
  yet, its store lines. Cancelled, failed and refunded orders, and those a person dealt with by
  hand or found not for ERPNext, do not count;
- **open till sales**: submitted POS Invoices not yet consolidated at the POS closing, which
  ERPNext puts into its stock figures only then.

Every five minutes, for each store with Send Stock Figures ticked and warehouses chosen, a figure
that differs from the last one put on the send list goes on it (``stock.level.save``). When stock
moves, or a till sale, a Sales Order or a store order changes, its items are noted, and the round
that runs every minute works out only those items' figures, so the shop hears within about a
minute. The send list
sends it only while the store is Live and its connection allows sending, like a product; a newer
figure takes the place of one that has not gone yet. The store's own number for each product is
the one the PIM keeps (`PIM External Entity Mapping`); a product the store does not have gets no
figure.
"""

import math
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cetech_commerce_bridge.markets import market_problem, store_values
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.store_kinds import stores
from cetech_commerce_bridge.woocommerce.client import CONNECTION
from cetech_commerce_bridge.wording import in_words

STOCK = "stock.level.save"
MAPPING = "PIM External Entity Mapping"
MODEL = "PIM Product Model"
SKU = "PIM SKU"
LISTING = "PIM Listing"
OFFER = "PIM Sellable Offer"
STORE_ORDER = "Bridge Store Order"

# The shop's states of an order it has taken and still counts as sold.
OPEN_AT_THE_SHOP = ("pending", "on-hold", "processing", "completed")
# Store orders a person settled some other way: nothing more is made from them.
SETTLED = ("Dealt With by Hand", "Not for ERPNext")

# Items whose figure has to be worked out again soon (stock moved, a sale was made).
CHANGED_ITEMS = "bridge_stock_changed_items"
# Each store's products and their Items, kept a while: reading them all takes thousands of queries.
RECORDS_KEY = "bridge_stock_records"
RECORDS_SECONDS = 30 * 60


def queue_due_stores():
	"""Scheduler, every five minutes: put changed stock figures on the send list for every store that asks."""
	for store in _stores():
		try:
			queue_stock(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: stock figures for {store}")


def refresh_due_stores():
	"""Scheduler, hourly: read each store's products again, then work out every figure."""
	for store in _stores():
		frappe.cache.delete_value(f"{RECORDS_KEY}:{store}")
	queue_due_stores()


def queue_changed_items(commit=True):
	"""Scheduler, every minute: the figures of the items noted since the last round, and only those.

	For WooCommerce stores here, and for Medusa stores in ``medusa/stock.py``.
	"""
	items = _take_changed_items()
	if not items:
		return
	for store in _stores():
		try:
			queue_stock(store, commit=commit, only_items=items)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: stock figures for {store}")
	# The same items for every Medusa store (medusa/stock.py); imported here, as it imports this module.
	from cetech_commerce_bridge.medusa import stock as medusa_stock

	medusa_stock.queue_changed_items(items, commit=commit)


def _stores():
	"""The WooCommerce stores whose connection sends stock figures (a Medusa store has its own)."""
	return stores({"send_stock": 1})


def note_changed_items(items):
	"""Note items whose figure may have changed; the round of every minute works them out.

	Called while stock moves or a sale is saved: it never stops that. Should the note be lost,
	the round of every five minutes finds the change anyway.
	"""
	items = [item for item in set(items or ()) if item]
	if not items:
		return
	try:
		frappe.cache.sadd(CHANGED_ITEMS, *items)
	except Exception:
		pass


def _take_changed_items():
	items = frappe.cache.smembers(CHANGED_ITEMS) or set()
	if items:
		frappe.cache.srem(CHANGED_ITEMS, *items)
	return {item.decode() if isinstance(item, bytes) else item for item in items}


# Hooks (doc_events): what moves stock, or sells it before ERPNext books it.


def on_stock_ledger_entry(doc, method=None):
	note_changed_items([doc.item_code])


def on_selling_document(doc, method=None):
	"""A Sales Order or a POS Invoice was submitted, cancelled, changed or deleted."""
	note_changed_items([row.item_code for row in doc.get("items") or ()])


def on_store_order(doc, method=None):
	"""A store order came in or changed: its lines' Items."""
	try:
		items = []
		if doc.sales_order:
			items = frappe.get_all("Sales Order Item", filters={"parent": doc.sales_order}, pluck="item_code")
		note_changed_items(items + [item for item, _units in _store_lines(doc)])
	except Exception:
		# Never in the way of reading an order; the round of every five minutes counts it anyway.
		pass


@frappe.whitelist(methods=["POST"])
def send_stock_now(store):
	"""Work out the stock figures of one store now. Returns what was found."""
	_check_manager()
	if not frappe.db.get_value(CONNECTION, store, "send_stock"):
		frappe.throw(
			_("Tick Send Stock Figures to This Store on the connection first."), frappe.ValidationError
		)
	return queue_stock(store)


def queue_stock(store, commit=True, only_items=None):
	"""Put each figure that changed on the send list. Returns counts of what was found.

	With `only_items`, only the products whose Item is one of them, and no note on the connection.
	"""
	warehouses = store_values(store, "stock_warehouses")
	counts = {"products": 0, "listed": 0, "unchanged": 0, "no_item": 0}
	if problem := market_problem(store):
		_note(store, problem, commit)
		return counts
	if not warehouses:
		_note(store, _("No warehouse is chosen, so no figure was worked out."), commit)
		return counts
	records = cached_store_records(store) if only_items is not None else store_records(store)
	if only_items is not None:
		records = [record for record in records if record["item"] in only_items]
		if not records:
			return counts
	held = not_yet_booked(warehouses, {record["item"] for record in records if record["item"]})
	kept_back = units_kept_back(store)
	for record in records:
		counts["products"] += 1
		if not record["item"]:
			counts["no_item"] += 1
			continue
		quantity = may_be_sold(
			record["item"],
			warehouses,
			record["pack"],
			held.get(record["item"], 0),
			kept_back=kept_back_for(kept_back, record.get("model")),
		)
		if last_figure(store, record["key"]) == quantity:
			counts["unchanged"] += 1
			continue
		enqueue_change(
			external_instance=store,
			operation=STOCK,
			business_key=record["key"],
			payload={
				"path": record["path"],
				"stock_quantity": quantity,
				"item": record["item"],
				# Units sold but not yet booked in ERPNext, left out of the figure (0.14.1).
				"not_yet_booked": held.get(record["item"], 0),
			},
			title=_("Stock {0}: {1}").format(record["item"], quantity),
			# Each figure is newer than the last for this product, so that 5, 4 and 5 again send 5 again.
			revision=_next_revision(store, record["key"]),
		)
		counts["listed"] += 1
	if only_items is not None:
		if commit:
			frappe.db.commit()
		return counts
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


def may_be_sold(item, warehouses, pack=1, not_booked=None, kept_back=0, added_back=0):
	"""Stock on hand in these warehouses, less what Sales Orders reserve, less what is sold but not
	yet booked in ERPNext (open web orders and till sales), less the units kept back for the item's
	family on the store's connection, in whole packs; at least 0.

	`not_booked`: those units, when the caller has counted them already for many items at once.
	`added_back`: units the store takes off the figure by itself (a Medusa store's own reservations).
	"""
	rows = frappe.get_all(
		"Bin",
		filters={"item_code": item, "warehouse": ("in", warehouses)},
		fields=["actual_qty", "reserved_qty"],
	)
	if not_booked is None:
		not_booked = not_yet_booked(warehouses, {item}).get(item, 0)
	free = (
		sum(flt(row.actual_qty) - flt(row.reserved_qty) for row in rows)
		- flt(not_booked)
		- flt(kept_back)
		+ flt(added_back)
	)
	pack = flt(pack) or 1
	return max(0, math.floor(free / pack + 1e-9))


def units_kept_back(store):
	"""{PIM family: units} from Units Kept Back by Family on the store's connection (plan of 11 Dec
	2026, section 6: an optional hold-back for each family, none by default). A family with 0 is there too:
	at a Medusa store it takes the place of the 2 kept back of everything else."""
	rows = frappe.get_all(
		"Bridge Stock Hold Back",
		filters={"parent": store, "parenttype": CONNECTION, "parentfield": "stock_hold_back"},
		fields=["product_family", "units"],
	)
	return {row.product_family: flt(row.units) for row in rows if row.product_family}


def kept_back_for(kept_back, model):
	"""The units kept back for the family of this PIM product, or 0."""
	if not kept_back or not model:
		return 0
	return kept_back.get(frappe.db.get_value(MODEL, model, "product_family"), 0)


def not_yet_booked(warehouses, items):
	"""{Item: units} sold but not yet in ERPNext's Bin, in these warehouses: open web orders and
	open till sales, and what another company sold of the same goods. Counted once for all the items asked for."""
	held = defaultdict(float)
	items = {item for item in items or () if item}
	if not items or not warehouses:
		return held
	for item, units in open_web_orders(warehouses, items).items():
		held[item] += units
	for item, units in open_till_sales(warehouses, items).items():
		held[item] += units
	# Sold by another company that sells the same goods (medusa/sellers.py); nothing while no store
	# has several sellers.
	from cetech_commerce_bridge.medusa.sellers import owed_elsewhere

	for item, units in owed_elsewhere(warehouses, items, _counted_open).items():
		held[item] += units
	return held


def _counted_open(warehouses, items):
	held = open_web_orders(warehouses, items)
	for item, units in open_till_sales(warehouses, items).items():
		held[item] += units
	return held


def open_web_orders(warehouses, items):
	"""{Item: units} on store orders the shop has taken and ERPNext has not reserved yet."""
	held = defaultdict(float)
	# Orders with no Sales Order, or with one still a draft. A submitted Sales Order is in the
	# Bin's reserved figure already; a cancelled one holds nothing.
	orders = frappe.db.sql(
		f"""select store_order.name, store_order.external_instance, store_order.sales_order,
			store_order.store_record
		from `tab{STORE_ORDER}` store_order
		left join `tabSales Order` sales_order on sales_order.name = store_order.sales_order
		where store_order.store_status in %(open)s and store_order.intake_state not in %(settled)s
			and (ifnull(store_order.sales_order, '') = '' or sales_order.docstatus = 0)""",
		{"open": OPEN_AT_THE_SHOP, "settled": SETTLED},
		as_dict=True,
	)
	drafts = []
	for order in orders:
		if order.sales_order:
			drafts.append(order.sales_order)
			continue
		# No Sales Order yet: the lines the shop sold, into the warehouse its orders go to.
		warehouse = store_values(order.external_instance, "order_warehouse")
		if warehouse and warehouse not in warehouses:
			continue
		for item, units in _store_lines(order):
			if item in items:
				held[item] += units
	if drafts:
		for row in frappe.db.sql(
			"""select item.item_code, sum(item.stock_qty)
			from `tabSales Order Item` item
			join `tabSales Order` sales_order on sales_order.name = item.parent
			where sales_order.name in %(drafts)s and sales_order.docstatus = 0
				and item.item_code in %(items)s and item.warehouse in %(warehouses)s
			group by item.item_code""",
			{"drafts": tuple(set(drafts)), "items": tuple(items), "warehouses": tuple(warehouses)},
		):
			held[row[0]] += flt(row[1])
	# A Medusa store's open orders, which are not in WooCommerce's states (medusa/orders.py).
	from cetech_commerce_bridge.medusa.orders import open_orders

	for item, units in open_orders(warehouses, items).items():
		held[item] += units
	return held


def open_till_sales(warehouses, items):
	"""{Item: units} on till sales (POS Invoices) submitted and not yet consolidated: ERPNext moves
	their stock only at the POS closing. A product bundle counts its parts, as ERPNext does."""
	held = defaultdict(float)
	if not frappe.db.table_exists("POS Invoice"):
		return held
	for child, quantity in (("POS Invoice Item", "stock_qty"), ("Packed Item", "qty")):
		for row in frappe.db.sql(
			f"""select item.item_code, sum(item.`{quantity}`)
			from `tab{child}` item
			join `tabPOS Invoice` invoice on invoice.name = item.parent
			where item.parenttype = 'POS Invoice' and item.docstatus = 1
				and ifnull(invoice.consolidated_invoice, '') = ''
				and item.item_code in %(items)s and item.warehouse in %(warehouses)s
			group by item.item_code""",
			{"items": tuple(items), "warehouses": tuple(warehouses)},
		):
			held[row[0]] += flt(row[1])
	return held


def _store_lines(order):
	"""(Item, units) for each line of a store order whose product is known."""
	from cetech_commerce_bridge.woocommerce.orders import _line_item

	try:
		record = frappe.parse_json(order.store_record or "{}") or {}
	except Exception:
		return []
	lines = []
	for line in record.get("line_items") or []:
		quantity = flt(line.get("quantity"))
		if quantity <= 0:
			continue
		item, pack = _line_item(order.external_instance, line)
		if item:
			lines.append((item, quantity * (flt(pack) or 1)))
	return lines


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


def cached_store_records(store):
	"""`store_records`, kept for half an hour; the hourly round reads them again."""
	key = f"{RECORDS_KEY}:{store}"
	records = frappe.cache.get_value(key)
	if records is None:
		records = store_records(store)
		frappe.cache.set_value(key, records, expires_in_sec=RECORDS_SECONDS)
	return records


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
				"model": model,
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
