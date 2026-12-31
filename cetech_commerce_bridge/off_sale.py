# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What became of a stop at each shop, and whether a newer version of a product waits (PIM D64).

``simple.product_in_shops`` asks. Everything here is read from this site's own records, and says only what
they prove: that the shop took the stop, that it still waits, or that this shop does not take stops from
us, so that a person does it there by hand.
"""

import frappe
from cetech_pim.api import item_owner, sale_bar
from frappe import _
from frappe.utils import cint, get_datetime

from cetech_commerce_bridge.sending import CHANGE, NEEDS_ATTENTION, NOT_CONFIRMED, SENT, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import store_held_reason
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, WOOCOMMERCE, kind_of

# A Medusa shop's changes of a product have the same name (medusa/products.py).
from cetech_commerce_bridge.woocommerce.sender import PRODUCT, STOP, VARIATION

MODEL = "PIM Product Model"
LISTING = "PIM Listing"
SKU = "PIM SKU"
SURFACE = "PIM Sales Surface"
SNAPSHOT = "PIM Publication Snapshot"
NOT_SOLD_ON = "PIM Product Not Sold On"
MAPPING = "PIM External Entity Mapping"
STORE_PRODUCT = "Bridge Store Product"
# How far back the sent changes of one product are read, to find since when it is off sale.
LOOK_BACK = 20


def is_stopped(product, store):
	"""True when the PIM keeps this product out of the whole shop, as the shop's own sending decides it."""
	if kind_of(store) == MEDUSA:
		from cetech_commerce_bridge.medusa.stops import stopped_at

		return stopped_at(store, product)
	surfaces = frappe.get_all(SURFACE, filters={"external_instance": store, "enabled": 1}, pluck="name")
	if not surfaces:
		return False
	items = frappe.get_all(SKU, filters={"product_model": product}, pluck="erp_item")
	owners = tuple(sorted({owner for owner in (item_owner(item) for item in items if item) if owner}))
	return all(sale_bar(product, surface, owners=owners) for surface in surfaces)


def stopped_row(product, store, at_shop, standing, day, held):
	"""The line for a product the PIM keeps back. ``at_shop``: the shop has it, as far as is known here."""
	if not at_shop:
		return standing("not_listed", _("Not sold here"), "gray")
	kind = kind_of(store)
	switches = frappe.db.get_value(
		CONNECTION,
		store,
		["send_products", "take_off_stopped", "last_products_on", "last_stops_on", "stops_wait"],
		as_dict=True,
	)
	if kind == MEDUSA and cint(switches.send_products):
		return _at_medusa(product, store, switches, standing, day, held)
	if kind == WOOCOMMERCE and cint(switches.take_off_stopped):
		return _at_woocommerce(product, store, switches, standing, day, held)
	return _by_hand(standing, _("This shop does not take stops from here. Take it off sale there by hand."))


def _by_hand(standing, note):
	return standing("by_hand", _("May still be on sale"), "orange", note)


def _waits(standing, held):
	return standing(
		"stop_waiting", _("Waiting to be sent"), "blue", held or _("It is still on sale there until then.")
	)


def _went_wrong(status, standing):
	if status == NEEDS_ATTENTION:
		return standing(
			"stop_refused",
			_("The shop did not take the stop"),
			"orange",
			_(
				"It may still be on sale. Take it off sale there by hand. A PIM Manager reads why on the send list."
			),
		)
	return standing(
		"unsure",
		_("Not sure the stop arrived"),
		"orange",
		_("A PIM Manager looks at the shop."),
	)


def _off_since(standing, when):
	return standing("off_sale", _("Off sale since {0}").format(when), "gray")


def _at_medusa(product, store, switches, standing, day, held):
	changes = product_saves(product, store)
	if not changes:
		# The shop has a product that was never sent from here.
		if _looked_since(switches.last_products_on, product):
			return _by_hand(
				standing, _("It was not sent to this shop from here. Take it off sale there by hand.")
			)
		return _waits(standing, held)
	newest = changes[0]
	if sells(newest):
		return _waits(standing, held)
	if newest.status in (NEEDS_ATTENTION, NOT_CONFIRMED):
		return _went_wrong(newest.status, standing)
	since = off_since(changes)
	if since:
		return _off_since(standing, day(since))
	return _waits(standing, held)


def _at_woocommerce(product, store, switches, standing, day, held):
	stop = last_stop(product, store)
	since = stopped_on(product)
	if stop and stop.status in (NEEDS_ATTENTION, NOT_CONFIRMED):
		return _went_wrong(stop.status, standing)
	if stop and stop.status != SENT:
		return _waits(standing, held)
	if stop and (not since or get_datetime(stop.sent_on) >= get_datetime(since)):
		return _off_since(standing, day(stop.sent_on))
	if cint(switches.stops_wait):
		return standing(
			"stop_waiting",
			_("Waits for a PIM Manager"),
			"orange",
			_(
				"Many products are stopped at once. A PIM Manager presses Take stopped products off sale now on the shop's connection."
			),
		)
	if _looked_since(switches.last_stops_on, product):
		return standing(
			"off_sale",
			_("Not shown by the shop"),
			"gray",
			_("Last looked at: {0}").format(day(switches.last_stops_on)),
		)
	return standing(
		"stop_waiting",
		_("The shop is being asked"),
		"blue",
		_("If it still shows the product, it is taken off sale within the hour."),
	)


def _looked_since(looked, product):
	"""True when the shop's round certainly looked after the stop was made: where nobody noted when that
	was, after the product was last saved."""
	since = stopped_on(product) or frappe.db.get_value(MODEL, product, "modified")
	return bool(looked) and get_datetime(looked) >= get_datetime(since)


def product_saves(product, store):
	"""The product's own changes for this shop, newest first."""
	return frappe.get_all(
		CHANGE,
		filters={
			"external_instance": store,
			"operation": PRODUCT,
			"subject_doctype": MODEL,
			"subject_name": product,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		fields=["name", "status", "sent_on", "payload"],
		order_by="revision desc, creation desc",
		limit=LOOK_BACK,
	)


def sells(change):
	"""True when this Medusa change puts the product in a sales channel."""
	return bool(
		((frappe.parse_json(change.payload or "{}") or {}).get("product") or {}).get("sales_channels")
	)


def off_since(changes):
	"""When the shop took the first of the changes that keep the product out of every channel; None when the
	last one it took sells the product."""
	since = None
	for change in changes:
		if change.status != SENT:
			continue
		if sells(change):
			break
		since = change.sent_on
	return since


def last_stop(product, store):
	return frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": STOP,
			"subject_doctype": MODEL,
			"subject_name": product,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		["status", "sent_on"],
		as_dict=True,
		order_by="creation desc",
	)


def stopped_on(product):
	"""When the PIM's stop was made, where that is known."""
	if frappe.db.has_column(MODEL, "not_sold_online_on"):
		row = frappe.db.get_value(MODEL, product, ["not_sold_online", "not_sold_online_on"], as_dict=True)
		if row and cint(row.not_sold_online):
			return row.not_sold_online_on
	return frappe.db.get_value(
		NOT_SOLD_ON, {"parent": product, "parenttype": MODEL}, "creation", order_by="creation desc"
	)


def sold_again_row(product, store, standing, day):
	"""The line for a product that is allowed again and that the shop was told to stop; None for any other."""
	if kind_of(store) != MEDUSA:
		return None
	changes = product_saves(product, store)
	if not changes or sells(changes[0]):
		return None
	if not (since := off_since(changes)):
		return None
	return standing(
		"off_sale",
		_("Off sale since {0}").format(day(since)),
		"gray",
		_("It goes back on sale by itself once it is approved, ready for the shops and has a price."),
	)


def hidden_since(product, store):
	"""When a stop last hid this product at a WooCommerce shop, as long as no later reading of the shop's
	products found it published again. None where no stop hid it: also where the PIM had allowed the product
	again before the stop went, because then nothing was changed at the shop."""
	if kind_of(store) != WOOCOMMERCE:
		return None
	off = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": store,
			"operation": STOP,
			"subject_doctype": MODEL,
			"subject_name": product,
			"status": SENT,
			"nothing_told": ("is", "not set"),
		},
		"sent_on",
		order_by="creation desc",
	)
	return None if not off or _published_since(product, store, off) else off


def put_back_note(product, store, day):
	"""At a WooCommerce shop nobody but a person puts a product back on sale: say so."""
	off = hidden_since(product, store)
	if not off:
		return None
	return _(
		"It was taken off sale there on {0}. If the shop does not show it, publish it at the shop."
	).format(day(off))


def _published_since(product, store, off):
	number = frappe.db.get_value(
		MAPPING,
		{
			"external_instance": store,
			"internal_doctype": MODEL,
			"internal_name": product,
			"external_entity_type": "product",
		},
		"external_id",
	)
	return bool(
		number
		and frappe.db.exists(
			STORE_PRODUCT,
			{
				"external_instance": store,
				"store_id": number,
				"store_status": "publish",
				"gone_from_store": 0,
				"last_seen_on": (">", off),
			},
		)
	)


def _goes_by_itself(store):
	"""Whether the round of every hour sends a new version to this Medusa store without anybody."""
	return bool(
		cint(frappe.db.get_value(CONNECTION, store, "send_products")) and not store_held_reason(store)
	)


def newer_version(product, store, surfaces, sent):
	"""What waits when the approved product is newer than what the shop was sent, in words; else None.

	``sent``: when the newest change of the product that the shop took was worked out, or None. At Medusa
	the round of every hour looks at every new version and sends it when it differs, so one that the round
	has seen since does not wait."""
	looked = None
	if kind_of(store) == MEDUSA:
		looked = frappe.db.get_value(CONNECTION, store, "last_products_on")
	for listing in frappe.get_all(
		LISTING,
		filters={
			"product_model": product,
			"enabled": 1,
			"approval_current": 1,
			"product_approval_current": 1,
			"sales_surface": ("in", sorted(surfaces) or [""]),
		},
		fields=["name", "approved_revision"],
	):
		copy = frappe.db.get_value(
			SNAPSHOT,
			{"listing": listing.name},
			["generated_on", "product_approved_revision", "listing_approved_revision"],
			as_dict=True,
			order_by="generated_on desc, name desc",
		)
		if (
			not copy
			or cint(copy.listing_approved_revision) != cint(listing.approved_revision)
			or cint(copy.product_approved_revision)
			!= cint(frappe.db.get_value(MODEL, product, "approved_revision"))
		):
			return _("A newer approved version waits until it is made ready for the shops.")
		made = get_datetime(copy.generated_on)
		if (not sent or made > get_datetime(sent)) and (not looked or made > get_datetime(looked)):
			words = _("A newer approved version waits to be sent.")
			if kind_of(store) == MEDUSA and _goes_by_itself(store):
				words += " " + _("It goes by itself, usually within the hour.")
			return words
	return None
