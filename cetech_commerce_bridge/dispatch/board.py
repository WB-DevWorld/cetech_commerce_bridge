# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The Dispatch Board: the shop's packed orders, sent out with our own riders or a courier (ADR-0013).

Off until **Use the Dispatch Board and the Rider Page** is ticked on Bridge Dispatch Settings. Its pages are
two of Orders and Shops, drawn by ``public/js/store_guided_runs.js``:

- the board (``page``): the Company That Delivers' submitted Delivery Notes that nobody has taken yet, the
  oldest first, with the customer, the address, what is left to pay (``money.py``) and why a rider brought one
  back; the riders and couriers that can be chosen; and the runs that are open;
- a run (``run``): its rider, its orders, how each one went, and the one thing to do next.

What the presses do:

- ``make_run``: one **draft** Delivery Trip for a rider (ERPNext's own record of a run, one stop per Delivery
  Note) and its Bridge Dispatch Run, with a delivery code for each order when the settings ask for codes;
- ``leave``: the rider leaves. The person's own submit of that trip, and the rider's link, shown once: only its
  hash is kept. ``new_link`` makes another, ``stop_link`` ends it;
- ``say``: how a delivery went, written down by the shop when the rider rings instead (``rider.py``);
- ``take_back``: the run is not needed after all, while no delivery of it is written down;
- ``has_it``: the customer has the goods without a rider, so the order waits here no longer;
- ``send_by_courier``: one **draft** ERPNext Shipment per packed order, with the courier's name, the shop's
  pickup address, the customer's address and the parcel's weight when the Delivery Note has one. A person
  books the courier, types its tracking number and link, and submits the Shipment; submitting it tells the
  shop (``medusa/shipping_news.py``, ``woocommerce/engine_progress.py``) when their connections ask.

A delivery that failed frees its Delivery Note from the trip, as ERPNext frees one that is taken off a run:
ERPNext lets a Delivery Note be on one open trip only, so until 27 Dec 2026 such an order could go out again
in no way at all. Nothing here gives anyone a right: a run is submitted and cancelled as the person who presses.
"""

import hashlib
import re
import secrets

import frappe
from frappe import _
from frappe.contacts.doctype.address.address import get_address_display
from frappe.utils import add_to_date, cint, flt, get_url, getdate, now_datetime, nowdate, strip_html

from cetech_commerce_bridge import address_changes
from cetech_commerce_bridge.dispatch import RUN, money, settings

ROLES = ("System Manager", "Stock Manager", "Stock User")
STOP = "Bridge Dispatch Run Stop"
TRIP, NOTE, SHIPMENT = "Delivery Trip", "Delivery Note", "Shipment"
ORDER = "Bridge Store Order"
# The subject of the comment on a Delivery Note that says the customer has the goods without a rider.
HAS_IT = "cetech_customer_has_it"
MOST_LOOKED_AT = 500
MOST_SHOWN = 100
PAGE = "store-home/runs"


def secret_hash(secret):
	return hashlib.sha256(str(secret or "").encode()).hexdigest()


def new_code():
	return f"{secrets.randbelow(10000):04d}"


def is_on(company=None):
	"""Whether the board is used, and for this company where one is named."""
	config = settings()
	return bool(cint(config.enabled) and config.company and company in (None, config.company))


def follows(company, days):
	"""Whether goods of this company that left stock on one of these days wait on the board until somebody
	takes them. What left before the board was used never stood there."""
	since = settings().packed_from
	return is_on(company) and any(not since or getdate(day) >= getdate(since) for day in days)


def may_use():
	return bool(set(ROLES) & set(frappe.get_roles()))


def _allowed():
	config = settings()
	if not may_use():
		frappe.throw(
			_("Only stock staff and System Managers use the Dispatch Board."), frappe.PermissionError
		)
	if not cint(config.enabled):
		frappe.throw(_("The Dispatch Board is off. A System Manager ticks it on Bridge Dispatch Settings."))
	return config


# The board
# ---------


@frappe.whitelist()
def page(ticked=None):
	"""What the board's page shows. Where it is off, that is the answer and not an error."""
	if may_use() and not cint(settings().enabled):
		return {"off": True}
	return ready(ticked)


def board_for(delivery_notes):
	"""The board's address with these ticked: somebody who came for one order does not look for it again."""
	return "/".join((PAGE, ",".join(delivery_notes))) if delivery_notes else PAGE


@frappe.whitelist()
def ready(ticked=None):
	"""The packed orders nobody has taken yet, who can take them, and the runs that are open. The ones the
	person came for (``ticked``, names with commas) stand first, then those that came back."""
	config = _allowed()
	wanted = set(str(ticked or "").split(","))
	rows = sorted(packed(config), key=lambda row: (row["delivery_note"] not in wanted, not row["came_back"]))
	return {
		"packing_team": config.packing_team or "",
		"count": len(rows),
		"orders": rows[:MOST_SHOWN],
		"takes_cash": bool(cint(config.riders_collect_cash)),
		"riders": riders(),
		"vehicle": bool(config.vehicle),
		"couriers": couriers_of(config.couriers),
		# ERPNext lets a Stock Manager make a Shipment, and not every storekeeper.
		"may_ship": bool(frappe.has_permission(SHIPMENT, "create")),
		"pickup_address": bool(config.pickup_address),
		"runs": open_runs(),
		"handed": handed_today(config),
	}


def packed(config):
	"""The Delivery Notes that wait for a rider or a courier, the oldest first, at most ``MOST_LOOKED_AT``.

	A shop's Delivery Notes only grow in number, so the ones that are done are left out where they are read:
	read five hundred at a time from the oldest, they would one day fill the board and hide what waits."""
	found, start = [], 0
	while len(found) < MOST_LOOKED_AT:
		notes = _nobody_took(config, start)
		found += _to_bring(notes)
		if len(notes) < MOST_LOOKED_AT:
			break
		start += MOST_LOOKED_AT
	return found[:MOST_LOOKED_AT]


def _nobody_took(config, start, names=None):
	"""Delivery Notes that are on no run, with no courier, delivered by no rider, not marked as handed over,
	and not of an order that was made ready to be collected. One that goes both ways is read all the same, and
	``_to_bring`` looks which part a note holds. ``names``: only these."""
	return frappe.db.sql(
		f"""select note.name, note.customer, note.customer_name, note.shipping_address_name,
			note.customer_address, note.shipping_address, note.address_display, note.currency,
			note.posting_date, note.total_net_weight
		from `tabDelivery Note` note
		where note.company = %(company)s and note.docstatus = 1 and note.is_return = 0
			and note.status != 'Closed' and note.per_returned < 100
			and note.posting_date >= %(since)s
			{"and note.name in %(names)s" if names else ""}
			and not exists (select 1 from `tabDelivery Trip` trip
				where trip.name = note.delivery_trip and trip.docstatus < 2)
			and note.name not in (select carried.delivery_note from `tabShipment Delivery Note` carried
				join `tabShipment` parcel on parcel.name = carried.parent
				where carried.delivery_note is not null and parcel.docstatus < 2
				and ifnull(parcel.tracking_status, '') != 'Returned')
			and note.name not in (select stop.delivery_note from `tabDelivery Stop` stop
				join `tabDelivery Trip` trip on trip.name = stop.parent
				where stop.delivery_note is not null and trip.docstatus = 1 and stop.visited = 1)
			and not exists (select 1 from `tabComment` said
				where said.reference_doctype = %(note)s and said.reference_name = note.name
				and said.subject = %(has_it)s)
			and not exists (select 1 from `tabDelivery Note Item` line
				join `tabBridge Store Order` bo on bo.sales_order = line.against_sales_order
				where line.parent = note.name and bo.ready_to_collect_on is not null
				and not ifnull(bo.store_record, '') regexp 'fulfilment_choice[^a-z]+delivery')
		order by note.posting_date asc, note.creation asc, note.name asc
		limit %(most)s offset %(start)s""",
		{
			"company": config.company,
			"since": config.packed_from or "1900-01-01",
			"note": NOTE,
			"has_it": HAS_IT,
			"most": MOST_LOOKED_AT,
			"start": start,
			"names": tuple(names or ()),
		},
		as_dict=True,
	)


def _to_bring(notes):
	"""The board's rows for these. An order the customer collects leaves stock when it is handed over, also
	where nobody pressed Ready to Collect: nobody brings it. One that the shop took back stays here."""
	orders = orders_of([note.name for note in notes])
	notes = [
		note
		for note in notes
		if not orders.get(note.name, {}).get("collects") and not orders.get(note.name, {}).get("stays")
	]
	names = [note.name for note in notes]
	if not names:
		return []
	_the_customers_own_address(notes)
	left, goods, failed, phones = money.left_of(names), _goods(names), failures(names), phones_of(names)
	return [_row(note, orders.get(note.name) or {}, left, goods, failed, phones) for note in notes]


def _for(who, where):
	"""A place, with the name to ask for there where that is not the customer's own."""
	return _("For {0}: {1}").format(who, where) if who and where else where


def still_here(names):
	"""The ones of these Delivery Notes whose goods no rider and no courier took yet, though they left stock."""
	config = settings()
	if not names or not cint(config.enabled):
		return set()
	return {note.name for note in _nobody_took(config, 0, names)}


def _the_customers_own_address(notes):
	"""A Delivery Note without an address gets the one that stands on its customer. ERPNext lets nobody write
	an address on a Delivery Note that is submitted, so this is how such an order can still go out."""
	for note in notes:
		if note.shipping_address_name or note.customer_address:
			continue
		found = address_of_the_customer(note.customer)
		if found:
			note.shipping_address_name = found
			note.shipping_address = get_address_display(frappe.get_cached_doc("Address", found).as_dict())


def address_of_the_customer(customer):
	"""The address on a customer: the one goods are sent to by preference, else the newest."""
	found = frappe.db.sql(
		"""select address.name from `tabAddress` address
		join `tabDynamic Link` link on link.parent = address.name and link.parenttype = 'Address'
		where link.link_doctype = 'Customer' and link.link_name = %s and ifnull(address.disabled, 0) = 0
		order by address.is_shipping_address desc, address.is_primary_address desc, address.creation desc
		limit 1""",
		(customer,),
	)
	return found[0][0] if found else None


def _row(note, order, left, goods, failed, phones):
	owed = flt(left.get(note.name))
	back = failed.get(note.name)
	return {
		"delivery_note": note.name,
		"title": order.get("title") or note.name,
		"customer": note.customer_name or note.customer,
		"customer_id": note.customer,
		"where": _for(order.get("for_whom"), in_one_line(note.shipping_address or note.address_display)),
		"address": note.shipping_address_name or note.customer_address or "",
		"phone": phones.get(note.name, ""),
		"goods": goods.get(note.name, ""),
		# What a parcel weighs as far as ERPNext knows it: the window for a courier starts from it.
		"weight": flt(note.get("total_net_weight"), 3),
		"to_collect": owed,
		"to_collect_words": amount(owed, note.currency) if owed else "",
		"posting_date": str(note.posting_date),
		"left_stock": _date(note.posting_date),
		"came_back": back["words"] if back else "",
	}


def _with_a_courier(names):
	"""The ones on a Shipment that is not cancelled. Goods a courier brought back may go with a rider."""
	return set(
		frappe.db.sql_list(
			"""select distinct carried.delivery_note from `tabShipment Delivery Note` carried
			join `tabShipment` parcel on parcel.name = carried.parent
			where carried.delivery_note in %s and parcel.docstatus < 2
			and ifnull(parcel.tracking_status, '') != 'Returned'""",
			(tuple(names),),
		)
	)


def delivered_by_riders(names):
	"""The ones a rider delivered, also after a try that failed."""
	names = [name for name in names if name]
	if not names:
		return set()
	return set(
		frappe.db.sql_list(
			"""select distinct stop.delivery_note from `tabDelivery Stop` stop
			join `tabDelivery Trip` trip on trip.name = stop.parent
			where stop.delivery_note in %s and trip.docstatus = 1 and stop.visited = 1""",
			(tuple(names),),
		)
	)


def orders_of(names):
	"""``{Delivery Note: {"title", "order", "collects", "stays", "for_whom"}}``: the shop's order it was packed
	for, or its Sales Order. ``stays``: the shop took the order back, and nobody said that the customer gets the
	goods all the same. ``for_whom``: who gets the parcel, where the customer has it sent to somebody else."""
	from cetech_commerce_bridge import both_ways, collection
	from cetech_commerce_bridge.guided.withdrawn import waits_taken_back

	if not names:
		return {}
	sales_orders = dict(
		frappe.db.sql(
			"""select parent, min(against_sales_order) from `tabDelivery Note Item`
			where parenttype = %s and parent in %s and ifnull(against_sales_order, '') != '' group by parent""",
			(NOTE, tuple(names)),
		)
	)
	if not sales_orders:
		return {}
	shops = {
		row.sales_order: row
		for row in frappe.get_all(
			ORDER,
			filters={"sales_order": ("in", list(set(sales_orders.values())))},
			fields=[
				"name",
				"order_number",
				"sales_order",
				"external_instance",
				"store_record",
				"ready_to_collect_on",
				"store_status",
				"intake_state",
				"customer_name",
			],
			order_by="creation desc",
		)
	}
	found = {}
	for note, sales_order in sales_orders.items():
		order = shops.get(sales_order)
		found[note] = (
			{
				"title": _("Order {0}").format(order.order_number),
				"order": order.name,
				# Of an order that goes both ways, only the note of the goods that are collected.
				"collects": both_ways.way_of_note(order, note) == both_ways.COLLECT
				if both_ways.of_order(order)
				else bool(order.ready_to_collect_on) or collection.is_pick_up(order),
				"stays": waits_taken_back(order),
				"for_whom": _somebody_else(order),
			}
			if order
			else {"title": sales_order, "order": None, "collects": False, "stays": False}
		)
	return found


def _somebody_else(order):
	"""Who the shop's order says gets the goods, where that is not whoever ordered them, or None. The rider asks
	for that name at the door."""
	from cetech_commerce_bridge import collection, order_addresses
	from cetech_commerce_bridge.guided import abroad

	who = order_addresses.person(abroad.address_of(collection._record(order)))
	return who if who and who.lower() != " ".join(str(order.customer_name or "").split()).lower() else None


def phones_of(names):
	"""``{Delivery Note: the number to ring at the door}``: the one of the address the goods go to, else the
	customer's contact, else what the customer typed at the shop's checkout."""
	if not names:
		return {}
	found = {}
	for row in frappe.db.sql(
		"""select note.name, address.phone, note.contact_mobile, contact.mobile_no, contact.phone as other,
			(select max(bo.customer_phone) from `tabBridge Store Order` bo
				join `tabDelivery Note Item` line on line.against_sales_order = bo.sales_order
				where line.parent = note.name) as typed
		from `tabDelivery Note` note
		left join `tabAddress` address
			on address.name = ifnull(nullif(note.shipping_address_name, ''), note.customer_address)
		left join `tabContact` contact on contact.name = note.contact_person
		where note.name in %s""",
		(tuple(names),),
	):
		found[row[0]] = next((first_number(number) for number in row[1:] if first_number(number)), "")
	return found


def _goods(names):
	"""``{Delivery Note: "2 x Cordless drill, 1 x Bulb"}``, so that somebody finds the parcel."""
	if not names:
		return {}
	found = {}
	for row in frappe.get_all(
		f"{NOTE} Item",
		filters={"parent": ("in", names), "parenttype": NOTE},
		fields=["parent", "item_name", "item_code", "qty"],
		order_by="parent, idx",
	):
		found.setdefault(row.parent, []).append(f"{flt(row.qty):g} x {row.item_name or row.item_code}")
	return {
		note: ", ".join(lines[:3]) + (", " + _("{0} more").format(len(lines) - 3) if len(lines) > 3 else "")
		for note, lines in found.items()
	}


def riders():
	"""The riders who can be chosen: ERPNext's active Drivers whose licence has not ended."""
	return [
		{"name": row.name, "label": row.full_name or row.name}
		for row in frappe.get_all(
			"Driver",
			filters={"status": "Active"},
			fields=["name", "full_name", "expiry_date"],
			order_by="full_name",
		)
		if not row.expiry_date or str(row.expiry_date) >= nowdate()
	]


# An order that needs no rider
# ----------------------------


@frappe.whitelist(methods=["POST"])
def has_it(delivery_note):
	"""The customer has these goods without a rider or a courier: the order waits on the board no longer."""
	config = _allowed()
	if delivery_note not in [row["delivery_note"] for row in packed(config)]:
		frappe.throw(_not_here(delivery_note))
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Comment",
			"comment_email": frappe.session.user,
			"comment_by": frappe.utils.get_fullname(),
			"reference_doctype": NOTE,
			"reference_name": delivery_note,
			"content": _("The customer has the goods, without a rider or a courier."),
			"subject": HAS_IT,
		}
	).insert(ignore_permissions=True)
	return ready()


@frappe.whitelist(methods=["POST"])
def not_after_all(delivery_note):
	"""That was a mistake: the order waits on the board again."""
	_allowed()
	for name in _marked([delivery_note]).values():
		frappe.delete_doc("Comment", name, ignore_permissions=True)
	return ready()


def _marked(names):
	"""``{Delivery Note: the comment that says the customer has its goods}``."""
	if not names:
		return {}
	return {
		row.reference_name: row.name
		for row in frappe.get_all(
			"Comment",
			filters={"reference_doctype": NOTE, "reference_name": ("in", names), "subject": HAS_IT},
			fields=["name", "reference_name"],
		)
	}


def customer_has(names):
	"""The Delivery Notes among these of which somebody said that the customer has the goods."""
	return set(_marked(names))


def handed_today(config):
	"""What was taken off the board today, so that a wrong press can be undone."""
	rows = frappe.get_all(
		"Comment",
		filters={"reference_doctype": NOTE, "subject": HAS_IT, "creation": (">=", nowdate())},
		fields=["reference_name"],
		order_by="creation desc",
		limit_page_length=20,
	)
	orders = orders_of([row.reference_name for row in rows])
	return [
		{
			"delivery_note": row.reference_name,
			"title": (orders.get(row.reference_name) or {}).get("title") or row.reference_name,
		}
		for row in rows
	]


# A run
# -----


@frappe.whitelist(methods=["POST"])
def make_run(delivery_notes, driver):
	"""A draft Delivery Trip for these Delivery Notes and this rider. Returns the run's page."""
	config = _allowed()
	notes = _named(delivery_notes)
	if not config.vehicle:
		frappe.throw(
			_(
				"Choose a Vehicle for Runs on Bridge Dispatch Settings first: ERPNext asks every Delivery Trip for one."
			)
		)
	if not frappe.db.exists("Driver", driver):
		frappe.throw(_("No rider {0}. Add the rider as a Driver first.").format(driver))
	waiting = {row["delivery_note"]: row for row in packed(config)}
	stops = []
	for name in notes:
		row = waiting.get(name)
		if not row:
			frappe.throw(_not_here(name))
		if not row["address"]:
			frappe.throw(
				_("{0} has no address. Write one on its customer, {1}, first.").format(
					row["title"], row["customer"]
				)
			)
		note = frappe.get_doc(NOTE, name)
		stops.append(
			{
				"customer": note.customer,
				"address": row["address"],
				"contact": note.contact_person,
				"delivery_note": note.name,
				"grand_total": note.grand_total,
			}
		)
	trip = frappe.get_doc(
		{
			"doctype": TRIP,
			"company": config.company,
			"driver": driver,
			"vehicle": config.vehicle,
			"departure_time": now_datetime(),
			"delivery_stops": stops,
		}
	)
	trip.insert()
	frappe.get_doc(
		{
			"doctype": RUN,
			"delivery_trip": trip.name,
			"driver": driver,
			"stops": [
				{
					"delivery_note": stop["delivery_note"],
					"customer": stop["customer"],
					"delivery_code": new_code() if cint(config.require_delivery_code) else None,
					"to_collect": waiting[stop["delivery_note"]]["to_collect"],
				}
				for stop in stops
			],
		}
	).insert(ignore_permissions=True)
	# ERPNext says "Delivery Notes ... updated" about its own link: the run's page shows the orders.
	frappe.clear_messages()
	return run(trip.name)


@frappe.whitelist(methods=["POST"])
def leave(delivery_trip):
	"""The rider leaves with the parcels: the trip is submitted by the person who presses, and the rider's link
	is made. It is in this answer only."""
	_allowed()
	doc = frappe.get_doc(RUN, delivery_trip)
	trip = frappe.get_doc(TRIP, doc.delivery_trip)
	if trip.docstatus == 2:
		frappe.throw(_("This run was taken back. Make a new one on the Dispatch Board."))
	if trip.docstatus == 0:
		trip.submit()
	return _with_link(doc)


@frappe.whitelist(methods=["POST"])
def new_link(delivery_trip):
	"""A new link for a run; the old one stops working."""
	_allowed()
	doc = frappe.get_doc(RUN, delivery_trip)
	if cint(frappe.db.get_value(TRIP, doc.delivery_trip, "docstatus")) != 1:
		frappe.throw(_("The rider's link is made when the rider leaves."))
	return _with_link(doc)


def _with_link(doc):
	secret = secrets.token_urlsafe(32)
	doc.token_hash = secret_hash(secret)
	doc.link_expires_on = add_to_date(now_datetime(), hours=cint(settings().link_hours) or 18)
	doc.left_on = doc.left_on or now_datetime()
	for stop in doc.stops:
		stop.wrong_codes = 0
	doc.save(ignore_permissions=True)
	link = get_url(f"/rider?run={secret}")
	return {
		**run(doc.delivery_trip),
		"link": link,
		"whatsapp": _whatsapp(doc.driver, link),
	}


@frappe.whitelist(methods=["POST"])
def stop_link(delivery_trip):
	"""The run's link stops working now, such as when a phone is lost. ``new_link`` makes another."""
	_allowed()
	doc = frappe.get_doc(RUN, delivery_trip)
	_end_link(doc)
	return run(doc.delivery_trip)


def _end_link(doc):
	doc.token_hash = None
	doc.link_expires_on = None
	doc.save(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def take_back(delivery_trip):
	"""The run is not needed after all: its orders wait on the board again. Only while no delivery of it is
	written down; ERPNext's own discard of a draft and cancel of a submitted trip, as the person who presses."""
	_allowed()
	doc = frappe.get_doc(RUN, delivery_trip)
	trip = frappe.get_doc(TRIP, doc.delivery_trip)
	if any(cint(stop.visited) for stop in trip.delivery_stops) or any(stop.failed_on for stop in doc.stops):
		frappe.throw(
			_("A delivery of this run is written down already, so the run stays. Say how the others went.")
		)
	if trip.docstatus == 0:
		trip.discard()
	elif trip.docstatus == 1:
		trip.cancel()
	_end_link(doc)
	frappe.clear_messages()
	return {"taken_back": True}


@frappe.whitelist(methods=["POST"])
def say(delivery_trip, delivery_note, how, why=None, cash=None):
	"""How a delivery went, written down by the shop when the rider rings instead: ``how`` is "delivered" or
	"failed", with ``why``. No delivery code is asked: the shop holds them."""
	from cetech_commerce_bridge.dispatch import rider

	config = _allowed()
	doc = frappe.get_doc(RUN, delivery_trip)
	trip = frappe.get_doc(TRIP, doc.delivery_trip)
	if trip.docstatus != 1:
		frappe.throw(_("This run has not left yet."))
	if how == "failed":
		rider.write_failed(doc, trip, delivery_note, why, by=frappe.session.user)
	else:
		rider.write_delivered(config, doc, trip, delivery_note, cash, by=frappe.session.user)
	frappe.clear_messages()
	return run(doc.delivery_trip)


@frappe.whitelist()
def run(name):
	"""One run on one page: who has it, how each of its orders went, and what to do now. For stock staff, and
	for accounts, who count the cash a rider hands in."""
	from cetech_commerce_bridge.dispatch import cash

	if not may_use() and not cash.may_take_in():
		frappe.throw(_("Only stock staff and accounts look at a rider's run."), frappe.PermissionError)
	doc = frappe.get_doc(RUN, name)
	trip = frappe.get_doc(TRIP, doc.delivery_trip)
	config = settings()
	drops = _drops(config, doc, trip)
	rider = frappe.db.get_value("Driver", doc.driver, ["full_name", "cell_number"], as_dict=True) or {}
	page = {
		"trip": trip.name,
		"docstatus": cint(trip.docstatus),
		"rider": rider.get("full_name") or doc.driver,
		"phone": first_number(rider.get("cell_number")),
		"left_on": _day(doc.left_on),
		"link_on": link_is_on(doc),
		"link_until": _day(doc.link_expires_on) if link_is_on(doc) else None,
		"asks_code": bool(cint(config.require_delivery_code)),
		"takes_cash": bool(cint(config.riders_collect_cash)),
		"drops": drops,
		"cash": cash.of_run(doc),
		"stock": may_use(),
	}
	page["next"] = _next(page)
	return page


def link_is_on(doc):
	return bool(doc.token_hash and doc.link_expires_on and now_datetime() <= doc.link_expires_on)


def _drops(config, doc, trip):
	visited = {stop.delivery_note: cint(stop.visited) for stop in trip.delivery_stops}
	wheres = {stop.delivery_note: in_one_line(stop.customer_address) for stop in trip.delivery_stops}
	names = [row.delivery_note for row in doc.stops]
	orders, goods, left, phones = orders_of(names), _goods(names), money.left_of(names), phones_of(names)
	moved = address_changes.for_riders(names)
	drops = []
	for row in doc.stops:
		if row.delivery_note not in visited:
			continue
		note = (
			frappe.db.get_value(NOTE, row.delivery_note, ["customer_name", "currency"], as_dict=True)
			or frappe._dict()
		)
		state = "delivered" if visited[row.delivery_note] else "failed" if row.failed_on else "open"
		owed = still_to_collect(row, left) if state == "open" else 0
		unpaid = flt(left.get(row.delivery_note)) if state == "delivered" else 0
		drops.append(
			{
				"delivery_note": row.delivery_note,
				"title": (orders.get(row.delivery_note) or {}).get("title") or row.delivery_note,
				"order": (orders.get(row.delivery_note) or {}).get("order"),
				"customer": note.customer_name or row.customer,
				"where": _for(
					(orders.get(row.delivery_note) or {}).get("for_whom"), wheres.get(row.delivery_note, "")
				),
				"phone": phones.get(row.delivery_note, ""),
				"goods": goods.get(row.delivery_note, ""),
				"code": row.delivery_code if state == "open" else None,
				"too_many_codes": state == "open" and cint(row.wrong_codes) >= 5,
				"to_collect": owed,
				"to_collect_words": amount(owed, note.currency) if owed else "",
				"state": state,
				"words": _how_it_went(row, state, note.currency)
				or (
					_(
						"The address changed at the shop on {0}. The rider's page has the new one: ring them."
					).format(_day(moved[row.delivery_note].when))
					if row.delivery_note in moved
					else ""
				),
				# The customer has the goods and money is still open: said here, because the run is over.
				"unpaid": amount(unpaid, note.currency) if unpaid else "",
				# Free again, and not on another run, with a courier or back in stock yet.
				"waits": False,
			}
		)
	failed = [drop["delivery_note"] for drop in drops if drop["state"] == "failed"]
	if failed:
		waiting = {row["delivery_note"] for row in packed(config)}
		for drop in drops:
			drop["waits"] = drop["state"] == "failed" and drop["delivery_note"] in waiting
	return drops


def still_to_collect(row, left):
	"""What the rider asks for now: what was left when the run was made, or less where the customer has paid
	something since."""
	return round(max(min(flt(row.to_collect), flt(left.get(row.delivery_note))), 0), 2)


def _how_it_went(row, state, currency):
	if state == "delivered":
		words = _("Delivered on {0}.").format(_day(row.delivered_on)) if row.delivered_on else _("Delivered.")
		if flt(row.cash_collected):
			words += " " + _("Cash collected: {0}.").format(amount(row.cash_collected, currency))
	elif state == "failed":
		words = _("Not delivered on {0}: {1}").format(_day(row.failed_on), row.failed_why)
	else:
		return ""
	if row.said_by:
		words += " " + _("Written down by {0}.").format(_person(row.said_by))
	return words


def _next(page):
	"""The one thing to do on a run, or who acts and how one knows."""
	drops = page["drops"]
	open_ = [drop for drop in drops if drop["state"] == "open"]
	failed = [drop for drop in drops if drop["state"] == "failed"]
	card = {"tone": "blue", "title": "", "why": None, "tip": None, "who": None, "buttons": []}
	if page["docstatus"] == 2:
		card.update(
			tone="gray",
			title=_("This run was taken back"),
			why=_("Its orders wait on the Dispatch Board for another run or a courier."),
		)
	elif page["docstatus"] == 0:
		card.update(
			title=_("Hand over the parcels, then {0} leaves").format(page["rider"]),
			why=_("1 parcel. Compare its address with the one below.")
			if len(drops) == 1
			else _("{0} parcels. Compare each address with the ones below.").format(len(drops)),
		)
		card["buttons"] = [
			_button(
				"leave",
				_("The rider leaves now"),
				_(
					"It submits the Delivery Trip and makes the link that the rider opens on their phone. The orders then say that they are on a rider's run."
				),
			),
			_button("take_back", _("Not this run after all"), minor=1),
		]
	elif open_:
		done = len(drops) - len(open_)
		card.update(
			title=_("With the rider"),
			why=_("{0} left on {1}. {2} of {3} said so far.").format(
				page["rider"], page["left_on"], done, len(drops)
			)
			if page["left_on"]
			else _("{0} of {1} said so far.").format(done, len(drops)),
			who=_(
				"{0} says at each door how it went, on their phone. When they ring instead, write it down at the order below."
			).format(page["rider"]),
		)
		if page["link_on"]:
			card["buttons"] = [
				_button(
					"new_link", _("Make a new link"), _("The rider's old link then stops working."), minor=1
				),
				_button("stop_link", _("Stop the link"), minor=1),
			]
		else:
			card["why"] += " " + _("They have no link that works.")
			card["buttons"] = [
				_button("new_link", _("Make the rider's link"), _("It is shown once, for you to send on."))
			]
		if not done:
			card["buttons"].append(_button("take_back", _("Not this run after all"), minor=1))
	else:
		waits = [drop for drop in failed if drop["waits"]]
		if waits:
			card.update(
				tone="orange",
				title=_("One order came back")
				if len(waits) == 1
				else _("{0} orders came back").format(len(waits)),
				why=(
					_("Take the parcel of {0} from the rider. Then agree a new day with the customer.")
					if len(waits) == 1
					else _("Take the parcels from the rider: {0}. Then agree a new day with each customer.")
				).format(", ".join(drop["title"] for drop in waits)),
			)
			card["buttons"] = [
				{
					"action": "route",
					"route": board_for([drop["delivery_note"] for drop in waits]),
					"label": _("Send it out again") if len(waits) == 1 else _("Send them out again"),
					"does": _("It opens the Dispatch Board. Opening it changes nothing."),
				}
			]
		else:
			card.update(
				tone="green",
				title=_("This run is finished"),
				why=_("Every order was delivered.") if not failed else _("What came back was dealt with."),
			)
		unpaid = [f"{drop['title']}: {drop['unpaid']}" for drop in drops if drop["unpaid"]]
		if unpaid:
			card["who"] = _("Still to pay: {0}. Sales staff ask the customer for it.").format(
				", ".join(unpaid)
			)
	return _with_cash(card, page)


def _with_cash(card, page):
	"""The rider's cash. For accounts it is the thing to do once the run has ended, and a light press while the
	rider is on the way (they may hold no more than the settings say); for others, a line about who does it."""
	from cetech_commerce_bridge.dispatch import cash

	found = page["cash"]
	if not found or found["taken_in"] or page["docstatus"] != 1:
		return card
	mine, on_the_way = cash.may_take_in(), any(drop["state"] == "open" for drop in page["drops"])
	button = _button(
		"take_in",
		_("Count the cash"),
		_("You type what you counted. Where it agrees with what the rider wrote down, it is booked."),
		minor=1 if on_the_way else 0,
	)
	if not mine:
		if not on_the_way:
			card["tip"] = _("{0} hands in {1} in cash to accounts, who count it and book it.").format(
				page["rider"], found["words"]
			)
		return card
	if on_the_way:
		card["tip"] = _("{0} holds {1} in cash.").format(page["rider"], found["words"])
		card["buttons"].append(button)
		return card
	return {
		"tone": "blue",
		"title": _("Take in {0} from {1}").format(found["words"], page["rider"]),
		"why": _("The rider wrote down this cash at the doors. Count the notes in hand."),
		"tip": None,
		"who": card["who"],
		"buttons": [button, *[{**one, "minor": 1} for one in card["buttons"]]],
	}


def _button(action, label, does=None, minor=0):
	return {"action": action, "label": label, "does": does, "minor": minor}


# What is open, for the board and the first page
# ----------------------------------------------


def open_runs():
	"""The runs that have not ended, the oldest first, each with what it waits for in a few words."""
	rows = frappe.db.sql(
		"""select run.name, run.driver, run.left_on, trip.docstatus, count(stop.name) as drops,
			sum(ifnull(way.visited, 0)) as delivered,
			sum(if(ifnull(way.visited, 0) = 0 and stop.failed_on is not null, 1, 0)) as failed
		from `tabBridge Dispatch Run` run
		join `tabDelivery Trip` trip on trip.name = run.delivery_trip
		join `tabBridge Dispatch Run Stop` stop on stop.parent = run.name and stop.parenttype = %s
		left join `tabDelivery Stop` way on way.parent = trip.name and way.delivery_note = stop.delivery_note
		where trip.docstatus < 2 and trip.company = %s
		group by run.name, run.driver, run.left_on, trip.docstatus
		having delivered + failed < drops
		order by run.creation asc limit 50""",
		(RUN, settings().company),
		as_dict=True,
	)
	names = _rider_names([row.driver for row in rows])
	return [
		{
			"trip": row.name,
			"rider": names.get(row.driver) or row.driver,
			"left": cint(row.docstatus) == 1,
			"title": _("Run of {0}").format(names.get(row.driver) or row.driver)
			if cint(row.docstatus) == 1
			else _("Run of {0}: hand over the parcels").format(names.get(row.driver) or row.driver),
			"line": _so_far(row),
		}
		for row in rows
	]


def _so_far(row):
	total = _("1 order") if cint(row.drops) == 1 else _("{0} orders").format(cint(row.drops))
	if cint(row.docstatus) == 0:
		return _("{0}, not left yet").format(total)
	parts = [total, _("{0} delivered").format(cint(row.delivered))]
	if cint(row.failed):
		parts.append(_("{0} not delivered").format(cint(row.failed)))
	if row.left_on:
		parts.append(_("left on {0}").format(_day(row.left_on)))
	return ", ".join(parts)


def _rider_names(drivers):
	drivers = [one for one in dict.fromkeys(drivers) if one]
	if not drivers:
		return {}
	return dict(
		frappe.get_all(
			"Driver", filters={"name": ("in", drivers)}, fields=["name", "full_name"], as_list=True
		)
	)


def home_group():
	"""The board on the first page of whoever sends goods out: the parcels that wait, and the open runs."""
	if not may_use() or not is_on():
		return None
	waiting = packed(settings())
	back = [row for row in waiting if row["came_back"]]
	rows = [
		_line(
			_("{0} came back: send it out again").format(row["title"]),
			f"{row['customer']} · {row['came_back']}",
			f"runs/{row['delivery_note']}",
		)
		for row in back[:5]
	]
	fresh = len(waiting) - len(back)
	if fresh:
		rows.append(
			_line(
				_("Send out 1 packed order") if fresh == 1 else _("Send out {0} packed orders").format(fresh),
				_("With one of our riders, or with a courier"),
				"runs",
			)
		)
	runs = open_runs()
	rows += [_line(row["title"], row["line"], f"run/{row['trip']}") for row in runs]
	return {
		"key": "runs",
		"title": _("Dispatch Board"),
		"note": None,
		"count": len(waiting) + len(runs),
		# One row speaks for all the packed orders, so the count is not the number of rows.
		"counted_in_rows": True,
		"rows": rows,
		"mine": True,
		"kind": "tasks",
	}


def _line(title, line, go):
	return {"title": title, "line": line, "go": go, "end": None, "doctype": None, "name": None}


# What failed, for the pages of an order
# --------------------------------------


def failures(names):
	"""``{Delivery Note: its last try with a rider that failed}``: ``why``, ``when``, ``rider``, ``trip``,
	``by`` (who wrote it down for the rider) and ``words``."""
	found = {}
	for row in tries(names):
		found[row["delivery_note"]] = row
	return found


def tries(names):
	"""Every delivery with a rider that failed, the oldest first."""
	names = [name for name in names if name]
	if not names:
		return []
	rows = frappe.db.sql(
		"""select stop.delivery_note, stop.failed_on, stop.failed_why, stop.said_by, run.driver,
			run.delivery_trip
		from `tabBridge Dispatch Run Stop` stop join `tabBridge Dispatch Run` run on run.name = stop.parent
		where stop.parenttype = %s and stop.delivery_note in %s and stop.failed_on is not null
		order by stop.failed_on""",
		(RUN, tuple(names)),
		as_dict=True,
	)
	riders_ = _rider_names([row.driver for row in rows])
	return [
		{
			"delivery_note": row.delivery_note,
			"trip": row.delivery_trip,
			"rider": riders_.get(row.driver) or row.driver,
			"why": row.failed_why,
			"when": row.failed_on,
			"by": row.said_by,
			"words": _("{0} could not deliver it on {1}: {2}").format(
				riders_.get(row.driver) or row.driver, _day(row.failed_on), row.failed_why
			),
		}
		for row in rows
	]


# Small things
# ------------


def _named(delivery_notes):
	names = (
		frappe.parse_json(delivery_notes) if isinstance(delivery_notes, str) else list(delivery_notes or [])
	)
	names = list(dict.fromkeys(name for name in names if name))
	if not names:
		frappe.throw(_("Choose at least one packed order."))
	return names


def _not_here(name):
	return _(
		"{0} does not wait on the Dispatch Board any more: somebody has taken it since you opened this page."
	).format(name)


def in_one_line(address):
	"""An address as ERPNext shows it, in one line and without the phone and email under it."""
	parts = [strip_html(part).strip(" ,") for part in re.split(r"<br\s*/?>|\n", str(address or ""))]
	return ", ".join(
		part for part in parts if part and not re.match(r"(phone|email|fax)\b", part, flags=re.IGNORECASE)
	)


def first_number(text):
	"""The first of the phone numbers a contact has: ERPNext puts them in one field, one below the other."""
	return next((part.strip() for part in re.split(r"<br\s*/?>|[\n,;]", str(text or "")) if part.strip()), "")


def _whatsapp(driver, link):
	"""The address that opens WhatsApp with the rider's link written, to the rider where their number is known.
	WhatsApp takes a number in its international form only."""
	from urllib.parse import quote

	number = re.sub(r"[^0-9+]", "", first_number(frappe.db.get_value("Driver", driver, "cell_number")))
	if number.startswith("0") and not number.startswith("00"):
		number = _country_code() + number[1:]
	number = number.lstrip("+").lstrip("0") if number.startswith(("+", "00")) else ""
	words = _("Your run: {0}").format(link)
	return f"https://wa.me/{number}?text={quote(words, safe='')}"


def _country_code():
	from frappe.geo.country_info import get_country_info

	country = frappe.db.get_value("Company", settings().company, "country")
	return (get_country_info(country) or {}).get("isd") or ""


def amount(value, currency):
	from cetech_commerce_bridge.simple import _money

	return _money(value, currency)


def _date(value):
	from cetech_commerce_bridge.guided.orders import _date

	return _date(value)


def _day(value):
	from cetech_commerce_bridge.simple import _day

	return _day(value)


def _person(login):
	from cetech_commerce_bridge.guided.orders import _person

	return _person(login)


# A courier
# ---------


def couriers_of(text):
	"""The couriers the settings name, one per line, in order, each once. No database."""
	found = []
	for line in str(text or "").splitlines():
		name = line.strip()
		if name and name not in found:
			found.append(name[:140])
	return found


@frappe.whitelist(methods=["POST"])
def send_by_courier(delivery_notes, courier, parcels=None):
	"""A draft Shipment for each of these Delivery Notes with this courier. Returns their names.
	``parcels`` says for each Delivery Note how many parcels there are and what one weighs, in kg."""
	config = _allowed()
	if courier not in couriers_of(config.couriers):
		frappe.throw(_("Choose one of the couriers on Bridge Dispatch Settings."))
	if not config.pickup_address:
		frappe.throw(_("Choose where couriers pick up from on Bridge Dispatch Settings first."))
	notes = (
		frappe.parse_json(delivery_notes) if isinstance(delivery_notes, str) else list(delivery_notes or [])
	)
	if not notes:
		frappe.throw(_("Choose at least one packed order."))
	parcels = frappe.parse_json(parcels) if isinstance(parcels, str) else parcels
	parcels = parcels if isinstance(parcels, dict) else {}
	made = {}
	for name in notes:
		made[name] = _courier_shipment(config, name, courier, parcels.get(name))
	return {"shipments": made}


def _courier_shipment(config, name, courier, said=None):
	"""ERPNext's own Shipment from the Delivery Note, which names whoever hands the parcel over and whom
	the courier phones, with what the board knows on top. It submits only with all of that, so whatever
	is left out here stops the storekeeper at the last press."""
	from erpnext.stock.doctype.delivery_note.delivery_note import make_shipment

	note = frappe.get_doc("Delivery Note", name)
	if note.docstatus != 1 or note.company != config.company:
		frappe.throw(_("{0} is not a submitted Delivery Note of {1}.").format(name, config.company))
	existing = frappe.db.sql(
		"""select shipment.name from `tabShipment` shipment
		join `tabShipment Delivery Note` row on row.parent = shipment.name
		where row.delivery_note = %s and shipment.docstatus < 2 limit 1""",
		name,
	)
	if existing:
		return existing[0][0]
	if orders_of([name]).get(name, {}).get("stays"):
		frappe.throw(
			_(
				"The shop cancelled or refunded the order of {0}. Keep the parcel here. Nothing was made."
			).format(name)
		)
	address = note.shipping_address_name or note.customer_address or address_of_the_customer(note.customer)
	if not address:
		frappe.throw(
			_("{0} has no address. Write one on its customer, {1}, first.").format(
				name, note.customer_name or note.customer
			)
		)
	lines = ", ".join(f"{flt(row.qty):g} x {row.item_name or row.item_code}" for row in note.items)
	shipment = make_shipment(name)
	shipment.update(
		{
			"pickup_from_type": "Company",
			"pickup_company": config.company,
			"pickup_address_name": config.pickup_address,
			"pickup_address": _shown(config.pickup_address),
			"delivery_to_type": "Customer",
			"delivery_customer": note.customer,
			"delivery_address_name": address,
			"delivery_address": _shown(address),
			"delivery_contact_name": shipment.delivery_contact_name or _contact_of(note, address),
			"pickup_date": nowdate(),
			"pickup_type": "Pickup",
			"carrier": courier,
			"description_of_content": (_("Order {0}: {1}").format(name, lines))[:1000],
			"shipment_parcel": _parcels(note, said),
		}
	)
	shipment.insert()
	return shipment.name


def _parcels(note, said):
	"""The one line under Parcels: what the storekeeper said, or the weight ERPNext knows of the goods."""
	said = said if isinstance(said, dict) else {}
	weight, count = flt(said.get("weight"), 3), cint(said.get("count") or 1)
	if said and (weight <= 0 or count < 1):
		frappe.throw(_("Say what one parcel weighs, and how many there are."))
	weight = weight or flt(note.get("total_net_weight"), 3)
	return [{"weight": weight, "count": count}] if weight > 0 else []


def _shown(address):
	return get_address_display(frappe.get_cached_doc("Address", address).as_dict())


def _contact_of(note, address):
	"""ERPNext submits no Shipment without a contact of the customer. A customer of a shop has one; for one
	typed in without any, it is made from the name and the phone number that stand on the parcel."""
	from cetech_commerce_bridge import customer_details

	values = customer_details.contact(
		note.customer,
		note.customer_name,
		None,
		note.contact_mobile or frappe.db.get_value("Address", address, "phone"),
	)
	return frappe.get_doc(values).insert(ignore_permissions=True).name
