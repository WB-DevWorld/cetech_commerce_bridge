# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A delivery address that changes at the shop after the order's Sales Order was made.

A customer rings: they moved, or somebody else gets the parcel. The shop's staff change the address on the
order there, and the next reading brings it. Until 31 Dec 2026 only what is worked out from the shop's order
showed the new one: "Where it goes" over ERPNext's forms and the paper for the parcel. The Sales Order, the
Delivery Note, the riders' board, the rider's page and a courier's Shipment kept the old one, and nothing said
that it had changed. ERPNext lets nobody change the address of a Sales Order that is submitted.

Now it follows (``follow``, for both kinds of shop):

- onto the Sales Order, and onto each Delivery Note, rider's run and draft Shipment whose goods can still go to
  the new address: a draft, a parcel that no one took yet, and one that a rider has. The rider's page says that
  the address is new.
- What left with a courier, or without the store app knowing how, keeps the address it left for.
- An address that did not come from the shop's order stays, on the Sales Order or on a Delivery Note: a person
  put it there, for a reason that the store app does not know.

What was done stands in a comment on the Sales Order, and in words over the forms (``words``), with what is
left to do: print the paper again, ring the rider, ask the customer which address is right. Nobody is told by
it, and it says so nowhere else. No amount, tax or delivery charge is changed.
"""

import json

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_address_display
from frappe.utils import cint, escape_html, flt

from cetech_commerce_bridge import collection, ghana_regions, order_addresses
from cetech_commerce_bridge.guided import abroad
from cetech_commerce_bridge.refused_drafts import PASSING

SALES_ORDER, NOTE, TRIP, SHIPMENT = "Sales Order", "Delivery Note", "Delivery Trip", "Shipment"
MARK = "cetech_address_changed:"
SAVEPOINT = "bridge_address_change"
BILLING, SHIPPING = "Billing", "Shipping"


def as_it_was(order):
	"""What of a store order tells its delivery address, before a reading writes the new record."""
	return frappe._dict(
		external_instance=order.external_instance,
		store_record=order.store_record,
		customer_name=order.customer_name,
		customer_phone=order.customer_phone,
	)


def follow(order, was):
	"""Put a delivery address that changed at the shop where the goods of the order are packed and sent from.
	``order``: the store order as it was just read. ``was``: ``as_it_was`` of it before. Whatever goes wrong
	here never stops the reading: the forms and the paper say where the two differ."""
	if not order.sales_order or order.store_record == was.store_record:
		return
	messages = len(frappe.local.message_log)
	frappe.db.savepoint(SAVEPOINT)
	try:
		_follow(order, was)
	except PASSING:
		raise
	except Exception:
		whole = frappe.get_traceback()
		frappe.db.rollback(save_point=SAVEPOINT)
		del frappe.local.message_log[messages:]
		frappe.log_error(title=_("Store app: new delivery address not taken over"), message=whole)


def _follow(order, was):
	sales_order = frappe.db.get_value(
		SALES_ORDER,
		order.sales_order,
		["name", "docstatus", "status", "customer", "shipping_address_name"],
		as_dict=True,
	)
	if not sales_order or sales_order.docstatus == 2 or sales_order.status == "Closed":
		return
	if collection.is_pick_up(order):
		return
	before, now = _goes_to(was), _goes_to(order)
	customer = sales_order.customer
	if not order_addresses.read(customer, *now, order) or _reads(customer, before, was) == _reads(
		customer, now, order
	):
		return
	old = order_addresses.find(customer, *before, was)
	new = order_addresses.keep(customer, *now, order)
	if sales_order.shipping_address_name == new:
		# Somebody put it there already.
		return
	if sales_order.shipping_address_name and sales_order.shipping_address_name != old:
		_write(sales_order.name, {"now": new, "hand": 1, "stands": sales_order.shipping_address_name})
		return
	_put(SALES_ORDER, sales_order.name, new)
	still, gone, runs = _parcels(sales_order.name, old)
	for name in still:
		_put(NOTE, name, new)
	_put_on_runs(runs, new)
	_put_on_shipments(still, new)
	_write(
		sales_order.name,
		{"before": old, "now": new, "on": still, "gone": gone, "runs": _on_the_way(runs)},
	)


def _goes_to(order):
	"""``(the address the goods go to, its kind)`` as the shop's record has it: the delivery address, else the
	customer's own, as the Sales Order is made."""
	record = collection._record(order) or {}
	address = abroad.address_of(record)
	own = record.get("billing_address") or record.get("billing") or {}
	return address, BILLING if address is own else SHIPPING


def _reads(customer, goes_to, order):
	"""All that tells one address from another, also the region, which decides the way there."""
	block, _kind = goes_to
	# A copy of the customer's own address and the address itself are the same door.
	return {
		**(order_addresses.read(customer, block, SHIPPING, order) or {}),
		"region": ghana_regions.name_of(block),
		"country": abroad.country_of(block),
	}


def _parcels(sales_order, old):
	"""``(still, gone, runs)``: the Delivery Notes whose goods can still go to another address, those whose goods
	left, and the open stops of riders' runs that bring some of the first. A note with another address than the
	shop's old one got it from a person, and stays."""
	from cetech_commerce_bridge.dispatch import board

	notes = frappe.db.sql(
		"""select distinct note.name, note.docstatus, note.per_returned, note.creation,
			ifnull(note.shipping_address_name, '') as address
		from `tabDelivery Note` note join `tabDelivery Note Item` line on line.parent = note.name
		where line.against_sales_order = %s and note.docstatus < 2 and note.is_return = 0
		order by note.creation""",
		sales_order,
		as_dict=True,
	)
	notes = [
		note
		for note in notes
		if note.address in ("", old) and not (note.docstatus and flt(note.per_returned) >= 100)
	]
	sent = [note.name for note in notes if note.docstatus == 1]
	runs = _open_stops(sent)
	here = board.still_here(sent) | {row.delivery_note for row in runs} | _with_a_draft_shipment(sent)
	still = [note.name for note in notes if note.docstatus == 0 or note.name in here]
	return still, [name for name in sent if name not in here], runs


def _on_the_way(runs):
	"""The runs whose rider had left with the goods when the address changed: only they have to be rung."""
	return sorted({row.trip for row in runs if row.left_on_it})


def _open_stops(notes):
	"""The stops of runs on which these goods are still to be brought: not delivered, and not given up."""
	if not notes:
		return []
	return frappe.db.sql(
		"""select stop.name, stop.delivery_note, stop.parent as trip, trip.docstatus as left_on_it
		from `tabDelivery Stop` stop
		join `tabDelivery Trip` trip on trip.name = stop.parent
		join `tabBridge Dispatch Run` run on run.delivery_trip = trip.name
		join `tabBridge Dispatch Run Stop` door on door.parent = run.name and door.delivery_note = stop.delivery_note
		where stop.delivery_note in %s and trip.docstatus < 2 and stop.visited = 0 and door.failed_on is null""",
		(tuple(notes),),
		as_dict=True,
	)


def _with_a_draft_shipment(notes):
	"""The ones of these that a courier is to collect and has not collected: their Shipment is a draft."""
	if not notes:
		return set()
	return set(
		frappe.db.sql_list(
			"""select row.delivery_note from `tabShipment Delivery Note` row
			join `tabShipment` parcel on parcel.name = row.parent
			where row.delivery_note in %s and parcel.docstatus = 0""",
			(tuple(notes),),
		)
	)


def _put(doctype, name, address):
	frappe.db.set_value(doctype, name, {"shipping_address_name": address, "shipping_address": shown(address)})


def _put_on_runs(runs, address):
	for row in runs:
		frappe.db.set_value(
			"Delivery Stop", row.name, {"address": address, "customer_address": shown(address)}
		)
	for trip in {row.trip for row in runs}:
		# Whoever has the run open is told by ERPNext that it changed meanwhile.
		frappe.db.set_value(TRIP, trip, "modified", frappe.utils.now(), update_modified=False)


def _put_on_shipments(notes, address):
	if not notes:
		return
	for name in set(
		frappe.db.sql_list(
			"""select parcel.name from `tabShipment` parcel
			join `tabShipment Delivery Note` row on row.parent = parcel.name
			where row.delivery_note in %s and parcel.docstatus = 0""",
			(tuple(notes),),
		)
	):
		frappe.db.set_value(
			SHIPMENT, name, {"delivery_address_name": address, "delivery_address": shown(address)}
		)


def shown(address):
	return get_address_display(frappe.get_doc("Address", address).as_dict())


# What was done, and what is left to do
# -------------------------------------


def _write(sales_order, about):
	about = {key: value for key, value in about.items() if value}
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Comment",
			"comment_email": frappe.session.user,
			"comment_by": _("Store app"),
			"reference_doctype": SALES_ORDER,
			"reference_name": sales_order,
			"content": escape_html(_said(about)),
			"subject": MARK + json.dumps(about),
		}
	).insert(ignore_permissions=True)


def _said(about):
	"""The comment on the Sales Order: what the shop has now, and where it stands in ERPNext."""
	if about.get("hand"):
		return _(
			"The delivery address changed at the shop. It is now {0}. This Sales Order keeps another one, which did not come from the shop's order: {1}."
		).format(in_words(about["now"]), in_words(about["stands"]))
	words = [
		_("The delivery address changed at the shop. It is now {0}. Before: {1}.").format(
			in_words(about["now"]), in_words(about.get("before"))
		)
	]
	if about.get("on"):
		words.append(_("It stands on this Sales Order and on {0}.").format(", ".join(about["on"])))
	if about.get("gone"):
		words.append(_("{0} had left already, for the address before.").format(", ".join(about["gone"])))
	return " ".join(words)


def in_words(address):
	"""An ERPNext Address in one line, as somebody says it on the phone: where, who, and the number."""
	if not address:
		return _("no address that names a place")
	row = frappe.db.get_value(
		"Address",
		address,
		["address_title", "address_line1", "address_line2", "city", "state", "phone"],
		as_dict=True,
	)
	if not row:
		return _("an address that is not in ERPNext any more")
	where = ", ".join(filter(None, (row.address_line1, row.address_line2, row.city, row.state)))
	return " · ".join(filter(None, (where, row.address_title, row.phone)))


def last(sales_orders):
	"""``{Sales Order: its last change of address}``: ``when``, ``now``, ``before``, ``on``, ``gone``, ``runs``,
	``hand`` and ``stands``."""
	names = [name for name in sales_orders if name]
	found = {}
	if not names:
		return found
	for row in frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": SALES_ORDER,
			"reference_name": ("in", names),
			"subject": ("like", f"{MARK}%"),
		},
		fields=["reference_name", "creation", "subject"],
		order_by="creation asc",
	):
		found[row.reference_name] = frappe._dict(json.loads(row.subject[len(MARK) :]), when=row.creation)
	return found


def words(change, day, here=None, left=False, arrived=False):
	"""What the line over a form says of a change, or None: for whoever packs, or has to ring somebody.
	``day``: how the page writes a time. ``here``: ``(doctype, name)`` of the form on screen. ``left``: all
	the goods have gone, so that nobody prints a paper for them any more. ``arrived``: the customer has them."""
	if not change or arrived or (left and not (change.gone or change.runs)):
		return None
	if change.hand:
		return _(
			"The address changed at the shop on {0}. The Sales Order has another one that did not come from the shop's order: {1}. Ask the customer which is right before the goods leave."
		).format(day(change.when), in_words(change.stands))
	name = here[1] if here and here[0] == NOTE else None
	gone = [note for note in change.gone or [] if not name or note == name]
	if gone:
		return _(
			"The address changed at the shop on {0}, after {1} had left for {2}. Ring whoever brings the parcel, and tell the customer."
		).format(day(change.when), ", ".join(gone), in_words(change.before))
	said = [
		_("The address changed at the shop on {0}. Before: {1}.").format(
			day(change.when), in_words(change.before)
		)
	]
	if change.runs and (not name or name in (change.on or [])):
		said.append(_("The rider reads the new one on their page. Ring them too."))
	elif change.on and (not name or name in change.on):
		said.append(_("Was the paper for the parcel printed before that? Print it again."))
	if other := _another_region(change):
		said.append(other)
	return " ".join(said)


def _another_region(change):
	"""The delivery that the customer paid for goes to one region."""
	before, now = _region(change.before), _region(change.now)
	if before == now or not (before[0] and now[0]):
		return None
	return _(
		"It is in another region: {0}, not {1}. Look whether the delivery that the customer chose goes there."
	).format(now[0], before[0])


def _region(address):
	state, country = frappe.db.get_value("Address", address, ["state", "country"]) or (None, None)
	# An address from before 28 Dec 2026 has the shop's code of the region ("AH") and not its name.
	code = "GH" if country == "Ghana" else None
	return ghana_regions.name_of({"state": state, "country": code}), country


def for_riders(delivery_notes):
	"""``{Delivery Note: change}`` for goods that a rider had when the address changed."""
	names = list(delivery_notes)
	if not names:
		return {}
	orders = dict(
		frappe.db.sql(
			"""select parent, max(against_sales_order) from `tabDelivery Note Item`
			where parent in %s and ifnull(against_sales_order, '') != '' group by parent""",
			(tuple(names),),
		)
	)
	changes = last(set(orders.values()))
	return {
		note: change
		for note in names
		if (change := changes.get(orders.get(note))) and change.runs and note in (change.on or [])
	}
