# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Stock to a Medusa store: how many of each item may be sold, at each of its stock locations.

Frank's rule for Medusa (17 Dec 2026): the figure a WooCommerce store would get, with the Medusa
store's own orders added back, less a buffer of 2 for each item, never below nought. In full, for
the warehouse the stock location names in its metadata (``medusa/locations.py``):

    on hand
    - what submitted Sales Orders reserve
    - what is sold but not yet booked in ERPNext (open web orders of every store, this one's
      included, and open till sales: ``woocommerce/stock.py``, ``not_yet_booked``)
    + what Medusa itself holds for its own orders at that location (the level's
      ``reserved_quantity``), because Medusa takes that off the figure by itself
    - 2 for each item, or the family's units in Units Kept Back by Family when the connection
      names it
    = the location's ``stocked_quantity``, never below nought.

So what a customer can buy at Medusa (its ``available_quantity``: stocked less its reservations)
is what ERPNext has free, less the buffer, and no order is counted twice.

With **Several Companies May Sell the Same Product** ticked, an item that a company sells there has one
figure at one location: what all its sellers have free together (``medusa/sellers.py``).

Which items: every Medusa inventory item whose SKU is the code of an ERPNext Item, or the PIM
code of a PIM SKU that has an ERPNext Item. An item Medusa has no stock level for at a location is
left alone there: nothing is created at Medusa.

Every hour, for each Medusa store with Send Stock Figures ticked, a figure that differs from the
last one put on the send list goes on it (``stock.level.save``); so does one the store no longer
holds, because someone changed it in Medusa. Every minute, the items whose
stock moved or were sold since the last minute (the same note the WooCommerce round reads,
``note_changed_items``) are worked out again for each such store: only their inventory items are
read from Medusa, one by one, at most ``MINUTE_LIMIT`` a minute; the rest wait for the next minute.
Which inventory item stands for which ERPNext Item is kept for half an hour from the last full
read. Should a minute's note be lost, the hourly round finds the change anyway. The send list sends it only while
the store is Live and its connection allows sending, as for every store; a newer figure takes the
place of one that has not gone yet. A product sells for one company: at another company's location it
gets no stock to sell, so that a product that moved to another company is not sold from its old one
(staging, 23 Dec 2026: one order was split in two). Reading the store's items and locations only reads.
"""

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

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
from cetech_commerce_bridge.medusa.sellers import (
	between_sellers,
	companies_of,
	keep_warehouses,
	shared_stock,
)
from cetech_commerce_bridge.sending import (
	CHANGE,
	MANAGER_ROLES,
	SENT,
	UNFINISHED_STATUSES,
	WITHDRAWN_STATUSES,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.woocommerce.stock import (
	may_be_sold,
	not_yet_booked,
	note_changed_items,
	units_kept_back,
)
from cetech_commerce_bridge.wording import in_words

STOCK = "stock.level.save"
PIM_SKU = "PIM SKU"
# Frank, 17 Dec 2026: Medusa keeps 2 of each item back, unless the family's own number is given.
BUFFER = 2
# Which inventory item is which ERPNext Item, per store, from the last full read.
ITEMS_KEY = "bridge_medusa_stock_items"
ITEMS_SECONDS = 30 * 60
# Which company sells which SKU, per store (_sellers).
SELLERS_KEY = "bridge_medusa_sellers"
PRODUCT = "catalogue.product.save"
# At most this many inventory items are read from Medusa in one minute, per store.
MINUTE_LIMIT = 100


def queue_due_stores():
	"""Scheduler, hourly: put changed stock figures on the send list for every Medusa store that asks."""
	for store in stores({"send_stock": 1}, kind=MEDUSA):
		try:
			queue_stock(store)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title=f"Bridge: Medusa stock figures for {store}")


def queue_changed_items(items, commit=True):
	"""Every minute, from the WooCommerce round: the figures of the items noted since the last round."""
	items = set(items or ())
	if not items:
		return
	for store in stores({"send_stock": 1}, kind=MEDUSA):
		try:
			queue_stock(store, commit=commit, only_items=items)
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


def queue_stock(store, client=None, commit=True, only_items=None):
	"""Put each figure that changed on the send list. Returns counts of what was found.

	With ``only_items``, only the inventory items of those ERPNext Items, and no note on the
	connection unless the store could not be read.
	"""
	counts = {"levels": 0, "listed": 0, "unchanged": 0, "no_item": 0, "no_location": 0}
	if problem := market_problem(store):
		_note(store, problem, commit)
		return counts
	known_ids = None
	if only_items is not None:
		only_items = set(only_items)
		known_ids = _known_ids(store, only_items)
		if known_ids == []:
			return counts
	try:
		client = client or MedusaClient(store)
		locations = location_map(client)
		if known_ids is None:
			items = client.inventory_items()
			_keep_known(store, items)
		else:
			items = _read_some(store, client, known_ids)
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
	kept_back = units_kept_back(store)
	known = {row.get("id"): erpnext_item(str(row.get("sku") or "").strip()) for row in items}
	if only_items is not None:
		items = [row for row in items if known.get(row.get("id")) in only_items]
		if not items:
			return counts
	warehouses = sorted({location.warehouse for location in locations.values() if not location.problem})
	sellers = _sellers(store, locations, fresh=only_items is None)
	booked = {
		warehouse: not_yet_booked([warehouse], {item for item in known.values() if item})
		for warehouse in warehouses
	}
	sold_by = companies_of(store, known.values())
	if sold_by:
		keep_warehouses(store, locations)
	shared = _shared(items, known, sold_by, locations)
	for row in items:
		sku = str(row.get("sku") or "").strip()
		for level in row.get("location_levels") or []:
			counts["levels"] += 1
			location = locations.get(level.get("location_id"))
			if not location or location.problem:
				counts["no_location"] += 1
				continue
			item = known.get(row.get("id"))
			if not item:
				counts["no_item"] += 1
				continue
			quantity = may_be_sold(
				item,
				[location.warehouse],
				not_booked=booked[location.warehouse].get(item, 0),
				kept_back=buffer_for(item, kept_back),
				added_back=flt(level.get("reserved_quantity")),
			)
			if item in shared:
				# One figure for all who sell it, at one location; elsewhere only what the store
				# already holds there for its orders, so nothing is sold twice.
				quantity = int(flt(level.get("reserved_quantity")))
				if location.id == shared[item].shown_at:
					quantity = may_be_sold(
						item,
						shared[item].warehouses,
						not_booked=shared[item].not_booked,
						kept_back=buffer_for(item, kept_back),
						added_back=flt(level.get("reserved_quantity")),
					)
			elif sellers.get(sku, location.company) != location.company:
				# Another company sells this product at the store now. Its stock here must not be sold: only
				# what the store already promised to orders stays, so that those can still be fulfilled.
				quantity = int(flt(level.get("reserved_quantity")))
			key = f"stock:{row.get('id')}:{location.id}"
			if last_figure(store, key) == quantity and (
				flt(level.get("stocked_quantity")) == quantity or _on_its_way(store, key)
			):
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
	if only_items is not None:
		if commit:
			frappe.db.commit()
		return counts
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


def _shared(items, known, sold_by, locations):
	"""``{Item: its warehouses, where its figure is shown, what is sold and not yet booked}`` for the
	items several companies may sell. An Item none of them sells is not in it: counted as before."""
	found, groups = {}, {}
	for row in items:
		item = known.get(row.get("id"))
		if item not in sold_by:
			continue
		levels = {level.get("location_id") for level in row.get("location_levels") or []}
		warehouses, shown_at = shared_stock(sold_by[item], locations, levels)
		if not warehouses or not shown_at:
			continue
		found[item] = frappe._dict(warehouses=warehouses, shown_at=shown_at, not_booked=0)
		groups.setdefault(tuple(warehouses), set()).add(item)
	for warehouses, group in groups.items():
		held = not_yet_booked(list(warehouses), group)
		inside = between_sellers(warehouses, group)
		for item in group:
			found[item].not_booked = held.get(item, 0) - inside.get(item, 0)
	return found


def _sellers(store, locations, fresh):
	"""``{SKU: the company that sells it}``, from the last product change of each product sent to this
	store. Worked out in the hourly round and kept for the rounds of each minute. A SKU the store app
	never sent is not in it, and keeps a figure at every location."""
	key = f"{SELLERS_KEY}:{store}"
	if not fresh and (kept := frappe.cache.get_value(key)) is not None:
		return kept
	found = {}
	for payload in frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": PRODUCT, "status": SENT},
		pluck="payload",
		order_by="revision asc, modified asc",
		limit=0,
	):
		body = frappe.parse_json(payload)
		location = locations.get(body.get("location_id"))
		if location and not location.problem:
			for variant in body.get("variants") or []:
				found[variant.get("sku")] = location.company
	frappe.cache.set_value(key, found, expires_in_sec=ITEMS_SECONDS * 3)
	return found


def _known_ids(store, only_items):
	"""Inventory item ids of these Items, from the last full read; None when it is not kept."""
	kept = frappe.cache.get_value(f"{ITEMS_KEY}:{store}")
	if kept is None:
		return None
	return sorted(item_id for item_id, item in kept.items() if item in only_items)


def _keep_known(store, rows):
	kept = {row.get("id"): erpnext_item(str(row.get("sku") or "").strip()) for row in rows if row.get("id")}
	frappe.cache.set_value(f"{ITEMS_KEY}:{store}", kept, expires_in_sec=ITEMS_SECONDS)


def _read_some(store, client, item_ids):
	"""Read these inventory items, at most MINUTE_LIMIT; note the Items of the rest for next minute."""
	now, later = item_ids[:MINUTE_LIMIT], item_ids[MINUTE_LIMIT:]
	if later:
		kept = frappe.cache.get_value(f"{ITEMS_KEY}:{store}") or {}
		note_changed_items([kept.get(item_id) for item_id in later])
	rows = []
	for item_id in now:
		try:
			row = client.inventory_item(item_id)
		except NoKey:
			raise
		except StoreRefused:
			# Gone at the store, most likely: read everything again next minute.
			frappe.cache.delete_value(f"{ITEMS_KEY}:{store}")
			continue
		if row:
			rows.append(row)
	return rows


def buffer_for(item, kept_back):
	"""Units kept back of this item: its family's on the connection, which may be 0, else 2."""
	if kept_back:
		model = frappe.db.get_value(PIM_SKU, {"erp_item": item}, "product_model")
		family = model and frappe.db.get_value("PIM Product Model", model, "product_family")
		if family in kept_back:
			return kept_back[family]
	return BUFFER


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


def _on_its_way(store, key):
	"""True while a figure for this item at this location has not reached its end on the send list."""
	return bool(
		frappe.db.exists(
			CHANGE,
			{
				"external_instance": store,
				"operation": STOCK,
				"business_key": key,
				"status": ("in", UNFINISHED_STATUSES),
			},
		)
	)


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
