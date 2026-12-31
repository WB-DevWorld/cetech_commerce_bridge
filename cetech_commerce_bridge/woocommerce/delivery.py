# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The CETECH Delivery Engine's record on a web order: kept on the Store Order, carried to ERPNext.

Off until a person ticks Keep the Delivery Engine's Details on the store's connection. Then:

1. Each store order read keeps what the Delivery Engine recorded at checkout (delivery or pickup,
   the delivery option, the estimate, the area and zone it was priced for, the charge it quoted,
   the pickup place, its own shipment) and whether the order is paid in cash on delivery. They
   come from the order's REST answer: the plugin's hidden order and line fields are in its
   ``meta_data`` (docs/DELIVERY_ENGINE_FIELDS.md). Nothing is asked of the store beyond the order.
2. The draft Sales Order says them in a comment, as 0.11 does for the delivery method and the
   customer's note: no new ERPNext field.
3. A Sales Manager can make the draft Delivery Note of a submitted Sales Order from the Store Order
   with ERPNext's own mapping (``make_delivery_note`` of the Sales Order); the details go in its
   Instructions box, an ERPNext field. The store app never submits it.

The recipient's name, phone and address the plugin keeps on each line are not copied into any field
of the store app; they stay only in the store's record (docs/PERSONAL_DATA.md).
"""

import json
from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, escape_html, flt

from cetech_commerce_bridge.woocommerce.client import CONNECTION

ORDER = "Bridge Store Order"
READERS = frozenset({"System Manager", "Sales Manager"})
# A store order whose Sales Order is the one to deliver (woocommerce/orders.py). Dealt With by Hand
# too: staff mark an order so after putting its Sales Order right themselves, and only this step
# brings the Delivery Engine's details into the Delivery Note's Instructions.
DELIVERABLE = ("Made", "Dealt With by Hand")

ORDER_SNAPSHOT = "_cetech_de_delivery_quote_snapshot"
ORDER_SNAPSHOT_VERSION = "_cetech_de_order_delivery_snapshot_version"
LINE_SNAPSHOT = "_cetech_de_delivery_snapshot"
SHIPMENT_STATE = "_cetech_de_shipment_creation_state"
SHIPMENT_ERROR = "_cetech_de_shipment_creation_error_code"
COD_AWAITING = "_cetech_de_cod_awaiting_shipment"
# The days it promised the customer, and the only shape of that record known here.
PROMISE = "_cetech_de_promise_snapshot"
PROMISE_FORMAT = 1
METHOD_ID = "delivery_engine_selected_offer"
# WooCommerce's own payment method for cash on delivery.
CASH_ON_DELIVERY = "cod"
PICKUP = "store_pickup"
DELIVERY = "delivery"

# The Store Order's fields for the Delivery Engine's record, all filled by `details`.
FIELDS = (
	"de_record",
	"de_fulfilment",
	"de_delivery_option",
	"de_estimate",
	"de_area",
	"de_zone",
	"de_charge",
	"de_cash_on_delivery",
	"de_pickup_location",
	"de_shipment",
)
DATA_LENGTH = 140


def keeps_details(store):
	"""True when the store's connection asks for the Delivery Engine's details."""
	return bool(cint(frappe.db.get_value(CONNECTION, store, "keep_delivery_details")))


def details(record):
	"""The Store Order's delivery fields, read from one WooCommerce order as the REST answer gives it."""
	record = record or {}
	meta = _meta(record.get("meta_data"))
	package = _json(meta.get(ORDER_SNAPSHOT))
	lines = [line_record(line) for line in _rows(record, "line_items")]
	lines = [line for line in lines if line]
	ours = [line for line in _rows(record, "shipping_lines") if line.get("method_id") == METHOD_ID]
	groups = [group for group in package.get("groups") or [] if isinstance(group, dict)]
	found = bool(package or lines or ours)
	values = dict.fromkeys(FIELDS)
	values["de_cash_on_delivery"] = (
		1 if str(record.get("payment_method") or "").strip().lower() == CASH_ON_DELIVERY else 0
	)
	if not found:
		values["de_record"] = _("None for this order")
		return values
	version = str(meta.get(ORDER_SNAPSHOT_VERSION) or package.get("snapshot_version") or "").strip()
	values["de_record"] = _("Read, version {0}").format(version) if version else _("Read")

	values["de_fulfilment"] = _fulfilment(_choices(groups, lines, ours))
	values["de_delivery_option"] = _text(
		", ".join(
			_unique(_chosen(line) for line in lines)
			or _unique(group.get("shipping_method_label") for group in groups)
			or _unique(line.get("method_title") for line in ours)
		)
	)
	values["de_estimate"] = _text("; ".join(_unique(line.get("estimate_text") for line in lines)))
	values["de_area"] = _text("; ".join(_unique(_area(line.get("matching_location")) for line in lines)))
	zones = _unique([package.get("destination_zone_id")]) or _unique(
		line.get("destination_zone_id") for line in lines
	)
	values["de_zone"] = _text(", ".join(zones))
	amount = package.get("package_total_delivery_amount")
	values["de_charge"] = flt(amount) if amount not in (None, "") else None
	values["de_pickup_location"] = (
		"; ".join(_unique(pickup_place(line) for line in lines if line.get("fulfilment_choice") == PICKUP))[
			:1000
		]
		or None
	)
	values["de_shipment"] = _shipment(meta)
	return values


def fulfilment_choices(record):
	"""How the order goes, as the Delivery Engine recorded it at checkout: ``delivery``, ``store_pickup``,
	both for an order that goes in part each way, or nothing when it recorded none. Read from the
	store's own record of the order, whether or not the connection keeps the engine's details."""
	record = record or {}
	package = _json(_meta(record.get("meta_data")).get(ORDER_SNAPSHOT))
	lines = [line_record(line) for line in _rows(record, "line_items")]
	ours = [line for line in _rows(record, "shipping_lines") if line.get("method_id") == METHOD_ID]
	groups = [group for group in package.get("groups") or [] if isinstance(group, dict)]
	return _choices(groups, [line for line in lines if line], ours)


def line_record(line):
	"""What the Delivery Engine recorded on one line of a WooCommerce order, or {} when it recorded nothing.
	``fulfilment_choice`` says how that product goes (``both_ways.py``)."""
	return _json(_meta(line.get("meta_data")).get(LINE_SNAPSHOT))


def promised_days(record):
	"""The last day the customer was promised, for each way the goods go: ``delivery``, ``store_pickup``, or
	None where the Delivery Engine named no way. Empty for an order without its promise, or with one in a
	shape that is not known here: nothing is guessed from it."""
	promise = _json(_meta((record or {}).get("meta_data")).get(PROMISE))
	if cint(promise.get("format")) != PROMISE_FORMAT:
		return {}
	days = {}
	for group in promise.get("groups") or []:
		if not isinstance(group, dict):
			continue
		day = _day(group.get("to")) or _day(group.get("from"))
		if day:
			way = group.get("fulfilment_choice")
			way = way if way in (DELIVERY, PICKUP) else None
			days[way] = max(day, days.get(way) or day)
	return days


def due_on(line, days, placed_on):
	"""The day one line of a WooCommerce order is due: the last day promised for the way it goes, and the day
	the order was placed where nothing was promised. Never before that day, which ERPNext would refuse."""
	way = line_record(line).get("fulfilment_choice")
	if way in (DELIVERY, PICKUP):
		promised = days.get(way) or days.get(None)
	else:
		promised = max(days.values(), default=None)
	return max(promised or placed_on, placed_on)


def pickup_place(said):
	"""Where the customer collects, from the record of one line that is collected, or None."""
	return _place(said.get("pickup_location_label"), said.get("pickup_address")) or None


def _choices(groups, lines, ours):
	choices = _unique(group.get("fulfilment_choice") for group in groups) or _unique(
		line.get("fulfilment_choice") for line in lines
	)
	if not choices and ours:
		choices = [DELIVERY]
	return choices


def fill_missing(order, record=None):
	"""Fill an order's delivery fields from the store's record it keeps, when they are empty.

	An order read before Keep the Delivery Engine's Details was ticked has them in that record only.
	Returns True when it filled them. The caller saves the order.
	"""
	if order.get("de_record"):
		return False
	if record is None:
		record = json.loads(order.store_record or "{}")
	if not record:
		return False
	order.update(details(record))
	return True


def summary(order):
	"""The Delivery Engine's details of one store order in a few words, or None when it has none.

	Cash on delivery is the order's own (WooCommerce's payment method): `cash_line` says it.
	"""
	parts = []
	what = ", ".join(part for part in (order.get("de_fulfilment"), order.get("de_delivery_option")) if part)
	if what:
		parts.append(what)
	if order.get("de_area"):
		parts.append(_("to {0}").format(order.de_area))
	if order.get("de_zone"):
		parts.append(_("zone {0} in the Delivery Engine").format(order.de_zone))
	# A charge is said for an order that goes by delivery; nought is then a free delivery.
	if order.get("de_fulfilment") in (_("Delivery"), _("Delivery and pickup")):
		parts.append(
			_("delivery charge quoted {0} {1}").format(_money(order.de_charge), order.currency or "")
		)
	if order.get("de_estimate"):
		parts.append(_("estimate {0}").format(order.de_estimate))
	if order.get("de_pickup_location"):
		parts.append(_("pickup at {0}").format(order.de_pickup_location))
	return "; ".join(" ".join(part.split()) for part in parts) or None


def cash_line(order):
	"""What to collect when the order is paid in cash on delivery, or None."""
	from cetech_commerce_bridge.guided.cash import is_cash_on_delivery

	# Also for a shop whose delivery details are not kept here: then only the way of paying says it.
	if not is_cash_on_delivery(order):
		return None
	return " ".join(
		_("cash on delivery: collect {0} {1}").format(_money(order.total), order.currency or "").split()
	)


def tell_sales_order(sales_order, order, record):
	"""Say the Delivery Engine's details on the draft Sales Order, as a comment, when the store's
	connection asks for them. Nothing else of the Sales Order is touched."""
	if not keeps_details(order.external_instance):
		return
	fill_missing(order, record)
	text, cash = summary(order), cash_line(order)
	if text:
		said = "; ".join(part for part in (text, cash) if part)
		sales_order.add_comment("Comment", _("From the Delivery Engine: {0}.").format(escape_html(said)))
	elif cash:
		# An order the Delivery Engine did not handle: only how it is paid is said.
		sales_order.add_comment("Comment", _("From the store: {0}.").format(escape_html(cash)))


# The draft Delivery Note
# -----------------------


@frappe.whitelist(methods=["POST"])
def make_delivery_note(name):
	"""The draft Delivery Note of one store order's submitted Sales Order. Returns its name.

	Made by ERPNext's own mapping from the Sales Order, with the delivery details in its
	Instructions box. Never submitted: a person checks it and submits it. An order that goes both ways
	(``both_ways.py``) gets that of what is delivered first, and at the next press that of what is collected.
	"""
	_check(READERS)
	order = frappe.get_doc(ORDER, name)
	if not keeps_details(order.external_instance):
		frappe.throw(
			_(
				"Tick Keep the Delivery Engine's Details on the Store Connection first, or make the Delivery Note from the Sales Order as usual."
			),
			frappe.ValidationError,
		)
	if not order.sales_order or not frappe.db.exists("Sales Order", order.sales_order):
		frappe.throw(
			_("This store order has no Sales Order yet. Make its draft Sales Order first."),
			frappe.ValidationError,
		)
	sales_order = frappe.db.get_value(
		"Sales Order", order.sales_order, ["docstatus", "status", "per_delivered"], as_dict=True
	)
	# Said before anything else: a cancelled Sales Order cannot be submitted (the check of 0.13.1 on
	# screen, order 8105, was told to submit it).
	if sales_order.docstatus == 2:
		frappe.throw(
			_(
				"The Sales Order {0} was cancelled in ERPNext, so no Delivery Note can be made from it. If the order is still a sale, make its Sales Order by hand, and its Delivery Note from that."
			).format(order.sales_order),
			frappe.ValidationError,
		)
	if order.intake_state not in DELIVERABLE:
		frappe.throw(
			_(
				"This store order waits for a person: {0} Put that right first, or make the Delivery Note from the Sales Order by hand."
			).format(order.problem or ""),
			frappe.ValidationError,
		)
	if sales_order.docstatus != 1:
		frappe.throw(
			_(
				"The Sales Order {0} is not submitted. Check it and submit it, then make its Delivery Note."
			).format(order.sales_order),
			frappe.ValidationError,
		)
	if flt(sales_order.per_delivered) >= 100:
		frappe.throw(
			_(
				"The Sales Order {0} has all been delivered, so there is nothing left for a Delivery Note. Nothing more needs doing here."
			).format(order.sales_order),
			frappe.ValidationError,
		)
	if sales_order.status in ("On Hold", "Closed"):
		frappe.throw(on_hold_or_closed(order.sales_order, sales_order.status), frappe.ValidationError)
	from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note as erpnext_mapping

	from cetech_commerce_bridge import both_ways

	# Of an order that goes both ways, the part that comes first gets its Delivery Note.
	both = both_ways.of_order(order)
	way = both_ways.first(both) if both and both.told else None
	draft = (
		both_ways.begun_note(both, order.sales_order, way) if way else _draft_delivery_note(order.sales_order)
	)
	if draft:
		return {"name": draft, "made": False}

	# ERPNext's own permissions hold: the store app makes no Delivery Note for a login that may not.
	try:
		note = both_ways.map_part(order.sales_order, both, way) if way else erpnext_mapping(order.sales_order)
		if fill_missing(order):
			order.flags.from_orders = True
			order.save(ignore_permissions=True)
		note.instructions = both_ways.instructions(order, both, way) if way else instructions(order)
		note.insert()
	except frappe.PermissionError:
		# ERPNext's own refusal is left out: shown as well, it ran into this one and sent the
		# page back to the desk's home (Frappe's "Not permitted" box goes back a page).
		frappe.clear_messages()
		frappe.flags.error_message = None
		frappe.throw(
			_(
				"Your login may not make Delivery Notes in ERPNext, so none was made. Ask for the Sales User or Stock User role, or ask someone who has it to press this button."
			),
			frappe.PermissionError,
			title=_("Not made"),
		)
	frappe.db.set_value(ORDER, order.name, "delivery_note", note.name, update_modified=False)
	return {"name": note.name, "made": True}


def may_change_status(sales_order):
	"""Whether this login may put a Sales Order on hold or closed back on its way.

	ERPNext offers Status, Resume and Status, Re-open only to a login that may submit Sales Orders
	(``sales_order.js``, ``frm.has_perm("submit")``), and its ``update_status`` checks the same
	right (read in ERPNext 16.51.1). Of the pilot's roles, Sales User and Sales Manager have it;
	System Manager and PIM Manager do not.
	"""
	return bool(frappe.has_permission("Sales Order", "submit", doc=sales_order))


def may_make_delivery_note():
	"""Whether this login may make Delivery Notes: ERPNext's own right, which its mapping then checks.

	Of the pilot's roles, Sales User and Stock User have it; a Sales Manager alone, a System Manager
	alone and a PIM Manager do not (ERPNext 16, Delivery Note's permissions).
	"""
	return bool(frappe.has_permission("Delivery Note", "create"))


def on_hold_or_closed(sales_order, status):
	"""Why no Delivery Note is made from a Sales Order on hold or closed, and what to do: said for the
	person who reads it. Someone who may not resume or re-open it is told who can; someone who may
	not make Delivery Notes is not told to press the button again, but whom to ask (the review of
	0.13.1: a Sales Manager alone was told to press it, and was then refused)."""
	mine = may_change_status(sales_order)
	may_make = may_make_delivery_note()
	if status == "On Hold":
		head = _("The Sales Order {0} is on hold, so no Delivery Note is made from it.").format(sales_order)
		if mine and may_make:
			how = _("When it may go ahead, open it and choose Status, Resume, then press this button again.")
		elif mine:
			how = _("When it may go ahead, open it and choose Status, Resume.")
		else:
			how = _(
				"Your login may not resume it: when it may go ahead, ask someone with the Sales User or Sales Manager role to open it and choose Status, Resume."
			)
	else:
		head = _("The Sales Order {0} is closed, so no Delivery Note is made from it.").format(sales_order)
		if mine and may_make:
			how = _(
				"If something is still to be delivered, open it and choose Status, Re-open, then press this button again."
			)
		elif mine:
			how = _("If something is still to be delivered, open it and choose Status, Re-open.")
		else:
			how = _(
				"Your login may not re-open it: if something is still to be delivered, ask someone with the Sales User or Sales Manager role to open it and choose Status, Re-open."
			)
	if not may_make:
		then = _(
			"Then ask someone with the Sales User or Stock User role to make its Delivery Note: your login may not make Delivery Notes in ERPNext."
		)
	elif not mine:
		then = _("Then press this button again.")
	else:
		then = ""
	return " ".join(part for part in (head, how, then) if part)


def forget_delivery_note(doc, method=None):
	"""Delivery Note, on delete: a store order forgets the draft it made, so that it never stands in the way."""
	for name in frappe.get_all(ORDER, filters={"delivery_note": doc.name}, pluck="name"):
		frappe.db.set_value(ORDER, name, "delivery_note", None, update_modified=False)


def instructions(order):
	"""What the Delivery Note's Instructions box says: where the order came from and how it goes."""
	lines = [_("Store order {0}.").format(order.order_number)]
	if order.delivery_method:
		lines.append(_("Delivery method at the store: {0}.").format(order.delivery_method))
	text = summary(order)
	if text:
		lines.append(_("From the Delivery Engine: {0}.").format(text))
	cash = cash_line(order)
	if cash:
		lines.append(cash[:1].upper() + cash[1:] + ".")
	if order.customer_note:
		lines.append(_('The customer\'s note: "{0}"').format(order.customer_note))
	return "\n".join(lines)


def _draft_delivery_note(sales_order):
	found = frappe.db.sql(
		"""select distinct note.name from `tabDelivery Note` note
		join `tabDelivery Note Item` item on item.parent = note.name
		where item.against_sales_order = %s and note.docstatus = 0
		order by note.creation limit 1""",
		sales_order,
	)
	return found[0][0] if found else None


# Inside
# ------


def _meta(rows):
	"""A REST answer's ``meta_data`` as key to value. The last row of a key wins, as in WooCommerce."""
	found = {}
	for row in rows or []:
		if isinstance(row, dict) and row.get("key"):
			found[str(row["key"])] = row.get("value")
	return found


def _json(value):
	"""A JSON text the plugin keeps in a field, as a dict; or {} when it is empty or not readable."""
	if isinstance(value, dict):
		return value
	if not isinstance(value, str) or not value.strip().startswith("{"):
		return {}
	try:
		found = json.loads(value)
	except ValueError:
		return {}
	return found if isinstance(found, dict) else {}


def _day(value):
	"""A day written as 2027-01-04, or None for anything else."""
	try:
		return date.fromisoformat(str(value or "").strip()[:10])
	except ValueError:
		return None


def _rows(record, field):
	return [row for row in record.get(field) or [] if isinstance(row, dict)]


def _unique(values):
	found = []
	for value in values:
		text = " ".join(str(value if value is not None else "").split())
		if text and text not in found:
			found.append(text)
	return found


def _fulfilment(choices):
	names = {DELIVERY: _("Delivery"), PICKUP: _("Pickup")}
	known = [names[choice] for choice in (DELIVERY, PICKUP) if choice in choices]
	if len(known) == 2:
		return _("Delivery and pickup")
	return known[0] if known else None


def _chosen(line):
	"""How the customer chose to get one product: the delivery's own name, or where they collect it. The name
	of a pick-up is often the place alone, which beside a delivery's name reads as a second delivery."""
	place = " ".join(str(line.get("pickup_location_label") or "").split())
	if line.get("fulfilment_choice") == PICKUP and place:
		return _("Pickup at {0}").format(place)
	return line.get("delivery_offer_public_label")


def _area(location):
	if not isinstance(location, dict):
		return None
	return ", ".join(_unique(location.get(part) for part in ("area", "city", "state")))


def _place(label, address):
	label = " ".join(str(label or "").split())
	address = " ".join(str(address or "").split())
	if label and address:
		return f"{label} ({address})"
	return label or address


def _shipment(meta):
	state = str(meta.get(SHIPMENT_STATE) or "").strip()
	if state == "failed":
		code = str(meta.get(SHIPMENT_ERROR) or "").strip()
		reason = _why_not_made().get(code) or code or _("it gave no reason")
		return _text(_("Not made: {0}. Look at the order in the Delivery Engine.").format(reason))
	if str(meta.get(COD_AWAITING) or "").strip() == "awaiting":
		return _text(_("To be made by hand in the Delivery Engine: cash on delivery, not paid yet."))
	if state == "succeeded":
		return _("Made")
	return None


def _why_not_made():
	"""The Delivery Engine's reasons for not making its shipment, in words (ShipmentCreationErrorCode)."""
	return {
		"missing_snapshot": _("its record on the order is missing"),
		"malformed_group_snapshot": _("its record on the order cannot be read"),
		"missing_order_item": _("an order line is missing"),
		"group_item_mismatch": _("the order's lines do not match its record"),
		"shipping_amount_mismatch": _("the delivery charge does not match what it quoted"),
		"repository_write_failed": _("it could not save the shipment"),
		"aggregate_incomplete": _("the shipment is not complete"),
	}


def _text(value):
	return (value or "")[:DATA_LENGTH] or None


def _money(value):
	return f"{flt(value):.2f}"


def _check(roles):
	user = frappe.session.user
	if user != "Administrator" and not (roles & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a Sales Manager."), frappe.PermissionError)
