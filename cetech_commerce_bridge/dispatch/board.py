# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The Dispatch Board: the shop's packed orders, made into riders' runs (ADR-0013).

Off until **Use the Dispatch Board and the Rider Page** is ticked on Bridge Dispatch Settings.

- ``ready()``: the Company That Delivers' submitted Delivery Notes that are on no open Delivery
  Trip, oldest first, with the customer, the address, what is left to pay, and the order's plan.
- ``make_run(delivery_notes, driver)``: one **draft** Delivery Trip for a rider (ERPNext's own run
  record, one stop per Delivery Note), its Bridge Dispatch Run with a delivery code for each drop
  when the settings ask for codes, and the rider's link. A person checks the trip and submits it;
  the rider page works only once it is submitted.
- ``new_link(delivery_trip)``: a new link for a run (the old one stops working).
- ``send_by_courier(delivery_notes, courier)``: one **draft** ERPNext Shipment per packed order,
  with the courier's name, the shop's pickup address, the customer's address and the parcel's weight
  when the Delivery Note has one. A person books the courier, types its tracking number and link,
  and submits the Shipment; submitting it tells the shop (``medusa/shipping_news.py``,
  ``woocommerce/engine_progress.py``) when their connections ask.

The link's secret is shown once, to the person who made it, and only its hash is kept.
"""

import hashlib
import secrets

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, flt, get_url, now_datetime, nowdate

from cetech_commerce_bridge.dispatch import RUN, settings

ROLES = ("System Manager", "Stock Manager", "Stock User")


def secret_hash(secret):
	return hashlib.sha256(str(secret or "").encode()).hexdigest()


def new_code():
	return f"{secrets.randbelow(10000):04d}"


def to_collect(grand_total, paid):
	"""What is left to pay on delivery, never below nought."""
	return max(round(flt(grand_total) - flt(paid), 2), 0)


def _allowed():
	config = settings()
	if not cint(config.enabled):
		frappe.throw(_("The Dispatch Board is off. A System Manager ticks it on Bridge Dispatch Settings."))
	if not set(ROLES) & set(frappe.get_roles()):
		frappe.throw(
			_("Only stock staff and System Managers use the Dispatch Board."), frappe.PermissionError
		)
	return config


@frappe.whitelist()
def ready():
	"""Packed orders that are on no open run yet, and the couriers the board offers."""
	config = _allowed()
	notes = frappe.get_all(
		"Delivery Note",
		filters={"company": config.company, "docstatus": 1, "is_return": 0},
		fields=[
			"name",
			"customer",
			"customer_name",
			"shipping_address_name",
			"customer_address",
			"grand_total",
			"posting_date",
			"delivery_trip",
		],
		order_by="posting_date asc, creation asc",
		limit_page_length=500,
	)
	open_trips = set(
		frappe.get_all(
			"Delivery Trip",
			filters={
				"name": ["in", [n.delivery_trip for n in notes if n.delivery_trip] or [""]],
				"docstatus": ["<", 2],
			},
			pluck="name",
		)
	)
	# An order going by courier is on a Shipment that is not cancelled: it waits for no rider.
	by_courier = set(
		frappe.get_all(
			"Shipment Delivery Note",
			filters={
				"delivery_note": ["in", [n.name for n in notes] or [""]],
				"parent": [
					"in",
					frappe.get_all("Shipment", filters={"docstatus": ["<", 2]}, pluck="name") or [""],
				],
			},
			pluck="delivery_note",
		)
	)
	rows = []
	for note in notes:
		if note.delivery_trip in open_trips or note.name in by_courier:
			continue
		rows.append(
			{
				"delivery_note": note.name,
				"customer": note.customer_name or note.customer,
				"address": note.shipping_address_name or note.customer_address,
				"to_collect": to_collect(note.grand_total, _paid(note.name)),
				"posting_date": str(note.posting_date),
			}
		)
	return {
		"packing_team": config.packing_team or "",
		"orders": rows,
		"couriers": couriers_of(config.couriers),
	}


@frappe.whitelist(methods=["POST"])
def make_run(delivery_notes, driver):
	"""A draft Delivery Trip for these Delivery Notes and this rider, with its link. Returns what to show."""
	config = _allowed()
	notes = (
		frappe.parse_json(delivery_notes) if isinstance(delivery_notes, str) else list(delivery_notes or [])
	)
	if not notes:
		frappe.throw(_("Choose at least one packed order."))
	if not config.vehicle:
		frappe.throw(
			_(
				"Choose a Vehicle for Runs on Bridge Dispatch Settings first: ERPNext asks every Delivery Trip for one."
			)
		)
	if not frappe.db.exists("Driver", driver):
		frappe.throw(_("No rider {0}. Add the rider as a Driver first.").format(driver))
	stops = []
	for name in notes:
		note = frappe.get_doc("Delivery Note", name)
		if note.docstatus != 1 or note.company != config.company:
			frappe.throw(_("{0} is not a submitted Delivery Note of {1}.").format(name, config.company))
		address = note.shipping_address_name or note.customer_address
		if not address:
			frappe.throw(_("{0} has no address. Add the customer's address to it first.").format(name))
		stops.append(
			{
				"customer": note.customer,
				"address": address,
				"contact": note.contact_person,
				"delivery_note": note.name,
				"grand_total": note.grand_total,
			}
		)
	trip = frappe.get_doc(
		{
			"doctype": "Delivery Trip",
			"company": config.company,
			"driver": driver,
			"vehicle": config.vehicle,
			"departure_time": now_datetime(),
			"delivery_stops": stops,
		}
	)
	trip.insert()
	secret = secrets.token_urlsafe(32)
	run = frappe.get_doc(
		{
			"doctype": RUN,
			"delivery_trip": trip.name,
			"driver": driver,
			"token_hash": secret_hash(secret),
			"link_expires_on": add_to_date(now_datetime(), hours=cint(config.link_hours) or 18),
			"stops": [
				{
					"delivery_note": stop["delivery_note"],
					"customer": stop["customer"],
					"delivery_code": new_code() if cint(config.require_delivery_code) else None,
					"to_collect": to_collect(stop["grand_total"], _paid(stop["delivery_note"])),
				}
				for stop in stops
			],
		}
	)
	run.insert(ignore_permissions=True)
	return _shown(run, secret)


@frappe.whitelist(methods=["POST"])
def new_link(delivery_trip):
	"""A new link for a run; the old one stops working."""
	config = _allowed()
	run = frappe.get_doc(RUN, delivery_trip)
	secret = secrets.token_urlsafe(32)
	run.token_hash = secret_hash(secret)
	run.link_expires_on = add_to_date(now_datetime(), hours=cint(config.link_hours) or 18)
	for stop in run.stops:
		stop.wrong_codes = 0
	run.save(ignore_permissions=True)
	return _shown(run, secret)


@frappe.whitelist(methods=["POST"])
def stop_link(delivery_trip):
	"""The run's link stops working now, such as when a phone is lost. New Link makes another."""
	_allowed()
	run = frappe.get_doc(RUN, delivery_trip)
	run.token_hash = None
	run.link_expires_on = None
	run.save(ignore_permissions=True)
	return {"delivery_trip": run.delivery_trip, "stopped": True}


def _shown(run, secret):
	return {
		"delivery_trip": run.delivery_trip,
		"link": get_url(f"/rider?run={secret}"),
		"link_expires_on": str(run.link_expires_on),
		"codes": {stop.delivery_note: stop.delivery_code for stop in run.stops if stop.delivery_code},
	}


def _paid(delivery_note):
	"""What the customer already paid on the Sales Orders behind a Delivery Note."""
	orders = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": delivery_note, "against_sales_order": ["is", "set"]},
		pluck="against_sales_order",
		distinct=True,
	)
	return sum(flt(frappe.db.get_value("Sales Order", order, "advance_paid")) for order in orders)


def couriers_of(text):
	"""The couriers the settings name, one per line, in order, each once. No database."""
	found = []
	for line in str(text or "").splitlines():
		name = line.strip()
		if name and name not in found:
			found.append(name[:140])
	return found


@frappe.whitelist(methods=["POST"])
def send_by_courier(delivery_notes, courier):
	"""A draft Shipment for each of these Delivery Notes with this courier. Returns their names."""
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
	made = {}
	for name in notes:
		made[name] = _courier_shipment(config, name, courier)
	return {"shipments": made}


def _courier_shipment(config, name, courier):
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
	address = note.shipping_address_name or note.customer_address
	if not address:
		frappe.throw(_("{0} has no address. Add the customer's address to it first.").format(name))
	parcels = []
	if flt(note.get("total_net_weight")) > 0:
		parcels.append({"weight": flt(note.total_net_weight), "count": 1})
	lines = ", ".join(f"{flt(row.qty):g} x {row.item_name or row.item_code}" for row in note.items)
	shipment = frappe.get_doc(
		{
			"doctype": "Shipment",
			"pickup_from_type": "Company",
			"pickup_company": config.company,
			"pickup_address_name": config.pickup_address,
			"delivery_to_type": "Customer",
			"delivery_customer": note.customer,
			"delivery_address_name": address,
			"delivery_contact_name": note.contact_person,
			"pickup_date": nowdate(),
			"pickup_type": "Pickup",
			"carrier": courier,
			"description_of_content": (_("Order {0}: {1}").format(name, lines))[:1000],
			"shipment_delivery_note": [{"delivery_note": name}],
			"shipment_parcel": parcels,
		}
	)
	shipment.insert()
	return shipment.name
