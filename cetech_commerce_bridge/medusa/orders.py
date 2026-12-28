# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Orders from a Medusa store: read into Store Orders, one for each company, then made into draft Sales Orders.

Two ERPNext companies sell through the same Medusa (the owner's decision of 14 Dec 2026). A
Medusa order may hold lines of both. Each line belongs to the company of the stock location
Medusa holds it at (its reservation); a line with no reservation belongs to the company its
product names in its metadata (``company``), at that company's location. Each company's part of
the order is kept as one Store Order, and becomes one draft Sales Order of that company, with
that location's warehouse and cost centre on its lines (``medusa/locations.py``).

1. **Bring in orders (read only)** reads the orders placed from the day in the connection's Only
   Orders Placed From, as for a WooCommerce store; without that day nothing is read. Reading an
   order is idempotent: its Store Orders are named by the store, the Medusa order number and the
   company, and read again they are brought up to date.
2. **Make draft Sales Orders** turns each waiting part into a draft Sales Order:
   - only an order the store holds a payment for: Medusa's payment status ``captured``, or
     ``authorized`` with Medusa's manual payment (``pp_system_default``), which never captures by
     itself. Any other payment only authorized waits: manual Mobile Money (``pp_momo_momo``) is
     authorized from the moment the order is placed, before the customer has sent anything, and
     captured when the shop's staff have seen the money (CETECH_Medusa, MANUAL-MOMO.md);
   - each line's ERPNext Item is the Item whose code is the line's SKU, or the Item of the PIM
     SKU whose PIM code it is; a line with no Item stops the part for a person;
   - each line keeps the price the store accepted, before tax; the tax and the delivery go as
     charges, to the accounts the location names, or else the Store Connection's when they are
     that company's; rounding is off;
   - each tax (VAT, NHIL, GETFund) is its own charge, from the order's tax lines by code, rounded
     once over the part as Medusa shows it, to the account of the same row of the company's
     tax-inside-the-price template (``medusa/tax_lines.py``); a code the template does not have
     goes to the tax account above. A pesewa between ERPNext's rounded nets and those taxes goes
     on the company's Round Off account, so the total is what the customer paid;
   - the customer is found by email (an ERPNext Contact linked to a Customer), else made, with
     a Contact; the order's billing and delivery addresses become the customer's Addresses (one
     already there of the same kind, first line, town and postcode is used again) and go on the
     Sales Order; an order with a delivery address only uses it for both;
   - a payment that needs checking (less captured than the order's total, a Paystack payment
     with no reference, a reference already on another order, one payment for two companies)
     waits for a person, who presses The payment is right, as for WooCommerce;
   - the store's total is never changed: when the Sales Order's total differs, the part waits
     for a person;
   - an order of services only (Matlao's paid plans: no stock item, no delivery) has Skip Delivery
     Note ticked, so that once invoiced it is Completed and never waits for a Delivery Note.
3. An order cancelled or refunded at the store after its Sales Order was made waits for a person; so
   does one refunded in part, and one whose total the store has changed since.
4. Paid On is when Medusa captured the payment (``captured_at``), once what was captured covers
   the order; an order only authorized (Medusa's manual payment) has none. With it, and the
   payment method's account on the Store Connection, the draft Payment Entry of ``payments.py``
   is made when a person submits the Sales Order (ADR-0010), exactly as for WooCommerce.

With **Several Companies May Sell the Same Product** ticked on the connection, a line's company is the
seller the shop was told of for its sales channel and currency, not the stock location's
(``medusa/sellers.py``).

Each line may name the business that owns its goods (``metadata.owner``, copied by Matlao from the
product, ``medusa/owners.py``). One Matlao basket is one order whoever owns its goods (Frank, 21 Dec
2026); the Item's Owning business stays the record, and a line naming another owner is noted on the
draft for a person.

Nothing is submitted, paid, delivered or posted: drafts only. Nothing is written to the store.
"""

import json
from datetime import UTC
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import (
	add_to_date,
	create_batch,
	flt,
	formatdate,
	get_datetime,
	get_system_timezone,
	getdate,
	now_datetime,
)

from cetech_commerce_bridge import ghana_regions, round_notes
from cetech_commerce_bridge.channels import item_cost_centres, medusa_channel, tag_draft
from cetech_commerce_bridge.collection import SHOP_SAYS_PICK_UP
from cetech_commerce_bridge.company_settings import country_called
from cetech_commerce_bridge.erasing import erased_record, erased_words, is_erased, line_kept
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
from cetech_commerce_bridge.medusa.owners import owner_differences
from cetech_commerce_bridge.medusa.packs import sold_as, sold_item
from cetech_commerce_bridge.medusa.promise import promised_day, told_day
from cetech_commerce_bridge.medusa.sellers import LineSellers, location_of, price_list_of
from cetech_commerce_bridge.medusa.shared_payments import may_be_shared
from cetech_commerce_bridge.medusa.tax_lines import tax_accounts
from cetech_commerce_bridge.order_tags import MEDUSA as MEDUSA_PLATFORM
from cetech_commerce_bridge.order_tags import tag_order
from cetech_commerce_bridge.paystack.check import stands_against
from cetech_commerce_bridge.receiving.inbox import without_secrets
from cetech_commerce_bridge.refused_drafts import make_or_hand_over
from cetech_commerce_bridge.store_kinds import MEDUSA, stores
from cetech_commerce_bridge.wording import (
	in_words,
	order_and_shop,
	refunded_after_its_sales_order,
	withdrawn_after_its_sales_order,
)

ORDER = "Bridge Store Order"
READERS = frozenset({"System Manager", "Sales Manager"})

WAITING = "Waiting"
MADE = "Made"
NEEDS_A_PERSON = "Needs a Person"
NOT_FOR_ERPNEXT = "Not for ERPNext"
DEALT_WITH = "Dealt With by Hand"

# Medusa's payment statuses under which the store holds the money, or a promise of it.
PAID = ("authorized", "captured")
# An order Medusa no longer means to fill.
WITHDRAWN_ORDER = ("canceled", "archived")
WITHDRAWN_PAYMENT = ("canceled", "refunded")
# Money is held, but not the order's whole total: a draft is made only once a person has said the
# payment is right.
PART_PAID = ("partially_captured", "partially_refunded")
# The five-minute reading asks for the orders of the last few days, and for every order once an hour.
RECENT_DAYS = 3
FULL_READING_EVERY_MINUTES = 55
LINES_IN_ONE_QUESTION = 50
# Personal details Medusa sends that the store app does not keep.
PESEWA = Decimal("0.01")
# How a tax row of a draft Sales Order is named, by Medusa's code; any other code is named by itself.
TAX_NAMES = {"VAT": "VAT", "NHIL": "NHIL", "GETFUND": "GETFund"}
DROPPED = ("customer_ip_address", "metadata_ip")
# Of a payment, only these are kept: its provider's data (Paystack's card and IP details) is not.
PAYMENT_KEPT = ("id", "amount", "currency_code", "provider_id", "captured_at", "canceled_at", "created_at")
# What a payment's data says when the card was charged in another currency than the order's.
CHARGE = "cetech_charge"
MANUAL_PAYMENT = "pp_system_default"


# Reading
# -------


@frappe.whitelist(methods=["POST"])
def bring_in_orders(store):
	"""Read the store's orders in the background. Reads only from the store."""
	_check(READERS)
	if not frappe.db.get_value(CONNECTION, store, "drafts_from"):
		frappe.throw(no_day_words(), frappe.ValidationError)
	frappe.enqueue(
		"cetech_commerce_bridge.medusa.orders.read_orders",
		queue="long",
		timeout=2 * 3600,
		job_id=f"bridge_orders::{store}",
		enqueue_after_commit=True,
		store=store,
	)
	return "Started"


def read_due_stores():
	"""Scheduler, hourly: read the orders of every Medusa store whose connection asks for it.

	A store read every five minutes is left to ``read_frequent_stores``."""
	_enqueue_reading(stores({"read_orders_hourly": 1, "read_orders_every_five_minutes": 0}, kind=MEDUSA))


def read_frequent_stores():
	"""Scheduler, every five minutes: the Medusa stores whose connection asks for it. A reading
	still running is not started again."""
	_enqueue_reading(stores({"read_orders_hourly": 1, "read_orders_every_five_minutes": 1}, kind=MEDUSA))


def _enqueue_reading(found):
	for store in found:
		frappe.enqueue(
			"cetech_commerce_bridge.medusa.orders.read_and_make",
			queue="long",
			timeout=2 * 3600,
			job_id=f"bridge_orders::{store}",
			deduplicate=True,
			store=store,
		)


def read_and_make(store, client=None, commit=True):
	"""Read the store's orders, then make draft Sales Orders of the waiting parts placed since Read
	Orders Every Hour was ticked. Older orders, and parts waiting for a person, are left to a person."""
	connection = frappe.db.get_value(
		CONNECTION,
		store,
		[
			"read_orders_hourly",
			"read_orders_every_five_minutes",
			"hourly_orders_from",
			"drafts_from",
			"orders_read_until",
		],
		as_dict=True,
	)
	if not connection or not connection.read_orders_hourly or not connection.hourly_orders_from:
		return {}
	counts = read_orders(store, client=client, commit=commit, recent_only=_recent_is_enough(connection))
	if not connection.drafts_from:
		return {**counts, "made": 0, "needs_a_person": 0}
	# A Store Order's date is Medusa's, in UTC; the two moments on the connection are this site's.
	since = max(day_start_utc(connection.hourly_orders_from), day_start_utc(connection.drafts_from)).replace(
		tzinfo=None
	)
	made = {MADE: 0, NEEDS_A_PERSON: 0}
	for name in frappe.get_all(
		ORDER,
		filters={"external_instance": store, "intake_state": WAITING, "date_created": (">=", since)},
		pluck="name",
		order_by="date_created asc",
	):
		try:
			state = make_sales_order(name)
		except frappe.QueryDeadlockError:
			# A person or a message is at this order at this moment. The next reading looks again.
			if not commit:
				raise
			frappe.db.rollback()
			continue
		if state in made:
			made[state] += 1
		if commit:
			frappe.db.commit()
	return {**counts, "made": made[MADE], "needs_a_person": made[NEEDS_A_PERSON]}


def _recent_is_enough(connection):
	"""True for a five-minute reading while the last reading of every order is under an hour old."""
	if not connection.read_orders_every_five_minutes or not connection.orders_read_until:
		return False
	oldest = add_to_date(now_datetime(), minutes=-FULL_READING_EVERY_MINUTES)
	return get_datetime(connection.orders_read_until) > oldest


def no_day_words():
	return _(
		"No orders were read: no day is chosen in Only Orders Placed From on the Store Connection. The store app reads only the orders placed from that day. A System Manager chooses the day under Orders on the Store Connection and saves, then presses Bring in orders (read only)."
	)


def read_orders(store, client=None, commit=True, recent_only=False):
	"""Read the store's orders placed from the connection's day into Store Orders. Returns counts.

	``recent_only``: only those placed in the last few days, and never from before that day."""
	counts = {"read": 0, "new": 0, "changed": 0, "unchanged": 0, "parts": 0}
	day = frappe.db.get_value(CONNECTION, store, "drafts_from")
	if not day:
		_note(store, no_day_words(), commit)
		return counts
	started = now_datetime()
	try:
		client = client or MedusaClient(store)
		locations = location_map(client)
		first = day_start_utc(day)
		if recent_only:
			first = max(first, day_start_utc(add_to_date(started, days=-RECENT_DAYS)))
		placed = first.strftime("%Y-%m-%dT%H:%M:%S.000Z")
		records = client.orders(placed)
		held_at = _held_at(client, records)
		for record in records:
			counts["read"] += 1
			parts = order_parts(client, store, record, locations, held_at)
			counts["parts"] += len(parts)
			for outcome in _keep_parts(store, record, parts, commit):
				counts[outcome] += 1
	except NoKey:
		_note(store, no_key_words(), commit)
		return counts
	except StoreUnreachable as exc:
		_note(
			store,
			_("The reading stopped. The store could not be reached: {0}. What was read is kept.").format(
				why_unreachable(exc)
			),
			commit,
		)
		return counts
	except StoreRefused as exc:
		_note(
			store,
			_("The reading stopped. The store refused it ({0}). What was read is kept.").format(exc),
			commit,
		)
		return counts
	_note(
		store,
		_("{0}, in {1}: {2} new, {3} changed.").format(
			in_words(counts["read"], _("1 order read"), _("{0} orders read")),
			in_words(counts["parts"], _("1 Store Order"), _("{0} Store Orders")),
			counts["new"],
			counts["changed"],
		),
		commit,
		# Orders Read Until says when every order was last read.
		until=None if recent_only else started,
	)
	return counts


def _keep_parts(store, record, parts, commit, again=True):
	"""Keep an order's parts. Returns what became of each.

	An order that a message, another reading or a person changes at the same moment is kept on a
	second try; if it is still being changed then, the next reading keeps it. The orders after it are
	read either way."""
	try:
		outcomes = [keep_part(store, record, part) for part in parts]
		if commit:
			frappe.db.commit()
		return outcomes
	except frappe.QueryDeadlockError:
		if not commit:
			raise
		frappe.db.rollback()
		return _keep_parts(store, record, parts, commit, again=False) if again else []


def day_start_utc(day):
	"""A day (its first moment) or a moment of this site's calendar, in UTC, as Medusa keeps its times."""
	local = get_datetime(day).replace(tzinfo=ZoneInfo(get_system_timezone()))
	return local.astimezone(UTC)


def _held_at(client, records):
	"""``{order line: the stock location that Medusa holds it at}`` for these orders, asked for many
	lines at a time: the reading of every order must not ask once for each."""
	lines = [item.get("id") for record in records for item in record.get("items") or []]
	return {
		row.get("line_item_id"): row.get("location_id")
		for some in create_batch(lines, LINES_IN_ONE_QUESTION)
		for row in client.reservations(some)
	}


def order_parts(client, store, record, locations, held_at=None):
	"""One order's parts as this store keeps them: by who sells each line, where several companies
	may sell a product, and else by where it is held.

	Every way an order comes in (the reading, a message from the store) asks here, so that none can
	put an order in another company's books than the others do (issue 143)."""
	sellers = LineSellers(client, store, record, locations)
	return split_by_company(client, record, locations, sellers, held_at)


def split_by_company(client, record, locations, sellers=None, held_at=None):
	"""The order's parts, one for each company: ``[{company, location, lines, shipping, problem}]``.

	A line goes to the company of the location Medusa holds it at; without a reservation, to the
	location of the company its product names. Delivery goes with the company whose location
	sends it; when that cannot be told and the order has one company, to that company.

	``sellers`` (``medusa/sellers.py``) is asked first: with several sellers the location only says
	where the goods are held, and the seller's own location gives its books. ``held_at`` is what
	``_held_at`` found for many orders; without it, this order's lines are asked for here.
	"""
	items = record.get("items") or []
	if held_at is None:
		held_at = _held_at(client, [record])
	by_company_key = {}
	for location in locations.values():
		key = None
		if location.id:
			key = _location_company_key(location)
		if key and key not in by_company_key and not location.problem:
			by_company_key[key] = location
	parts, problems = {}, []
	for item in items:
		location = locations.get(held_at.get(item.get("id")))
		seller, unclear = sellers.of(item) if sellers else (None, None)
		if unclear:
			problems.append(unclear)
		if seller:
			books = location_of(seller, locations)
			if not books:
				problems.append(
					_("{0} sells the line {1}, but no usable stock location at Medusa names {0}.").format(
						seller, item.get("title") or item.get("id")
					)
				)
				continue
			part = parts.setdefault(
				seller, {"company": seller, "location": books, "lines": [], "shipping": [], "by_seller": 1}
			)
			part["lines"].append(item)
			part["held_at"] = part.get("held_at") or held_at.get(item.get("id"))
			continue
		if unclear:
			continue
		if not location:
			key = _product_company_key(client, item.get("product_id"))
			location = by_company_key.get(key) if key else None
		if not location:
			problems.append(
				_(
					"The line {0} (SKU {1}) is held at no stock location, and its product names no company with one."
				).format(item.get("title") or item.get("id"), item.get("variant_sku") or "-")
			)
			continue
		if location.problem:
			problems.append(location.problem)
			continue
		part = parts.setdefault(
			location.company, {"company": location.company, "location": location, "lines": [], "shipping": []}
		)
		part["lines"].append(item)
	for method in record.get("shipping_methods") or []:
		option = method.get("shipping_option_id")
		where = client.shipping_option_location(option) if option else None
		if option and client.customer_collects(option):
			# An order names only the option; what kind it is, the shop says beside its location.
			method = {**method, SHOP_SAYS_PICK_UP: 1}
		location = locations.get(where)
		company = location.company if location and not location.problem else None
		if company not in parts:
			company = next(iter(parts)) if len(parts) == 1 else None
		if company:
			parts[company]["shipping"].append(method)
		elif flt(method.get("total")):
			problems.append(
				_("The delivery {0} cannot be told to belong to one company.").format(
					method.get("name") or method.get("id")
				)
			)
	result = list(parts.values())
	for part in result:
		part["companies"] = [other["company"] for other in result]
		part["all_parts"] = sum(_part_total(other) for other in result)
	if problems:
		if not result:
			result = [
				{
					"company": None,
					"location": None,
					"lines": items,
					"shipping": record.get("shipping_methods") or [],
				}
			]
		for part in result:
			part["problem"] = " ".join(dict.fromkeys(problems))
	return result


def _part_total(part):
	return sum(flt(row.get("total")) for row in [*part["lines"], *part["shipping"]])


def keep_part(store, record, part):
	"""Keep one company's part of one order as the store has it. Returns new, changed or unchanged."""
	record = without_secrets({key: value for key, value in record.items() if key not in DROPPED})
	if "payment_collections" in record:
		record["payment_collections"] = _collections_kept(record)
	number = str(record.get("id") or "")
	erased = is_erased(store, number)
	if erased:
		record = erased_record(record)
		part = {
			**part,
			"lines": [line_kept(line) for line in part["lines"]],
			"shipping": [line_kept(row) for row in part["shipping"]],
		}
	location = part.get("location")
	company = part.get("company")
	abbr = (company and frappe.db.get_value("Company", company, "abbr")) or "unsorted"
	name = f"{store}-o-{number}-{abbr}"[:140]
	lines, shipping = part["lines"], part["shipping"]
	tax = sum(flt(line.get("tax_total")) for line in lines) + sum(
		flt(row.get("tax_total")) for row in shipping
	)
	delivery = sum(flt(row.get("total")) - flt(row.get("tax_total")) for row in shipping)
	total = _part_total(part)
	status = store_status(record)
	address = record.get("shipping_address") or record.get("billing_address") or {}
	payment, payment_problem = payment_values(
		record,
		number,
		several_companies=len(part.get("companies") or []) > 1,
		shared=may_be_shared(store, record.get("sales_channel_id"), part.get("companies") or []),
		all_parts=part.get("all_parts"),
		kept_since=frappe.db.get_value(ORDER, name, "creation"),
		store=store,
	)
	values = {
		"title": _("Order {0}: {1}").format(
			record.get("display_id") or number, _("details erased") if erased else _person(record, address)
		)[:140],
		"external_instance": store,
		"store_order_id": number,
		"order_number": str(record.get("display_id") or number),
		"store_status": status,
		"date_created": _when(record.get("created_at")),
		"customer_name": _person(record, address),
		"customer_email": (record.get("email") or "").strip().lower() or None,
		"customer_phone": address.get("phone") or None,
		"store_customer_id": record.get("customer_id") or None,
		"currency": str(record.get("currency_code") or "").upper() or None,
		"total": total,
		"shipping_total": delivery,
		"total_tax": tax,
		"discount_total": sum(flt(line.get("discount_total")) for line in lines),
		"delivery_method": ", ".join(
			dict.fromkeys(str(row.get("name") or "") for row in shipping if row.get("name"))
		)[:140]
		or None,
		"order_company": company,
		"order_warehouse": location.warehouse if location else None,
		"order_cost_center": location.cost_center if location else None,
		**payment,
		"last_read_on": now_datetime(),
		"store_record": json.dumps(
			{
				**{key: value for key, value in record.items() if key not in ("items", "shipping_methods")},
				"items": lines,
				"shipping_methods": shipping,
				"cetech_part": {
					"company": company,
					"location": dict(location) if location else None,
					"problem": part.get("problem"),
					"payment_problem": payment_problem,
					**({"by_seller": 1, "held_at": part.get("held_at")} if part.get("by_seller") else {}),
				},
			},
			sort_keys=True,
			default=str,
		),
	}
	withdrawn = _withdrawn(record)
	existing = frappe.db.get_value(
		ORDER,
		name,
		[
			"intake_state",
			"sales_order",
			"store_status",
			"store_record",
			"payment_checked_on",
			"payment_problem",
			"refunded_total",
			"total",
		],
		as_dict=True,
	)
	if existing and existing.payment_checked_on:
		# A Sales Manager said the payment is right: reading the order again does not undo that.
		values["payment_problem"] = 0
	if not existing:
		doc = frappe.get_doc(
			{
				"doctype": ORDER,
				**values,
				"first_seen_on": now_datetime(),
				"intake_state": NOT_FOR_ERPNEXT if withdrawn else WAITING,
			}
		)
		doc.flags.from_orders = True
		doc.insert(ignore_permissions=True, set_name=name)
		return "new"
	if existing.sales_order and withdrawn and existing.store_status != status:
		values.update(
			intake_state=NEEDS_A_PERSON,
			problem=withdrawn_after_its_sales_order(status, existing.sales_order),
		)
	elif existing.sales_order and flt(values.get("refunded_total")) > flt(existing.refunded_total) + 0.005:
		values.update(
			intake_state=NEEDS_A_PERSON,
			payment_problem=1,
			payment_checked_on=None,
			problem=refunded_after_its_sales_order(
				money(values["refunded_total"], values["currency"]), existing.sales_order
			),
		)
	elif (
		existing.sales_order
		and existing.intake_state != DEALT_WITH
		and abs(total - flt(existing.total)) > 0.005
	):
		values.update(
			intake_state=NEEDS_A_PERSON,
			payment_problem=1,
			payment_checked_on=None,
			problem=_(
				"The store changed this order after its Sales Order {0} was made: its total was {1} and is now {2}. Compare the lines, change the Sales Order, then press The payment is right."
			).format(
				existing.sales_order,
				money(existing.total, values["currency"]),
				money(total, values["currency"]),
			),
		)
	elif existing.sales_order:
		if existing.payment_problem and not existing.payment_checked_on:
			# Still waiting for a person to say the payment is right.
			values["payment_problem"] = 1
	else:
		if withdrawn:
			# Why it waited is over: a refused Mobile Money payment is not "not confirmed yet".
			values.update(intake_state=NOT_FOR_ERPNEXT, problem=None)
		elif existing.intake_state == NOT_FOR_ERPNEXT:
			values["intake_state"] = WAITING
	if existing.intake_state == DEALT_WITH and "intake_state" not in values:
		# A person dealt with this order by hand, and the shop says nothing new that asks for a person
		# again. What its payment shows (a refund, say) was there when they did: reading the order
		# again does not ask for a check that Dealt With by Hand already answered.
		values["payment_problem"] = 0
	if existing.store_status == status and existing.store_record == values["store_record"]:
		return "unchanged"
	doc = frappe.get_doc(ORDER, name)
	doc.update(values)
	doc.flags.from_orders = True
	doc.save(ignore_permissions=True)
	return "changed"


def store_status(record):
	"""The order's state as Medusa gives it: the order's status and its payment status."""
	return f"{record.get('status') or '-'} / {record.get('payment_status') or '-'}"


# Payments
# --------


def payment_values(
	record, number, several_companies=False, kept_since=None, shared=False, all_parts=None, store=None
):
	"""(Paid On, Paid By, Payment Reference and Refunded at the Store of one order, why its payment
	needs checking or None).

	Medusa's order has no date paid: it is when Medusa captured the payment, once what was captured
	covers the order's total. A payment only authorized (Medusa's manual payment) gives none, and so
	no draft Payment Entry.

	One payment for several companies waits for a person, unless the shop's payments are ``shared``
	(``shared_payments.py``) and the companies' parts come to exactly what was captured.
	"""
	payments = [
		payment
		for collection in record.get("payment_collections") or []
		for payment in collection.get("payments") or []
		if not payment.get("canceled_at")
	]
	if not payments:
		return {"date_paid": None, "payment_problem": 0}, None
	captured = [payment for payment in payments if payment.get("captured_at")]
	first = (captured or payments)[0]
	provider = str(first.get("provider_id") or "").strip() or None
	reference = _reference(first)
	paid = sum(flt(payment.get("amount")) for payment in captured)
	owed = flt(record.get("total")) or sum(
		flt(row.get("total")) for row in (record.get("items") or []) + (record.get("shipping_methods") or [])
	)
	ordered_in = str(record.get("currency_code") or "").upper()
	paid_in = {str(payment.get("currency_code") or "").upper() for payment in captured} - {"", ordered_in}
	# 100 cedis never cover 12 dollars: an amount in another currency is for a person.
	other_currency = bool(ordered_in and paid_in)
	covered = bool(captured) and not other_currency and paid >= owed - 0.005
	refunds = [refund for payment in payments for refund in payment.get("refunds") or []]
	charge, charge_problem = _charge(captured, ordered_in)
	covered = covered and not charge_problem
	values = {
		"date_paid": min(_when(payment.get("captured_at")) for payment in captured) if covered else None,
		"payment_method": provider,
		"payment_method_title": provider_title(provider),
		"transaction_id": (reference or first.get("id") or "")[:140] or None,
		"refunded_total": round(sum(abs(flt(refund.get("amount"))) for refund in refunds), 2),
		**charge,
	}
	problem = None
	if captured and values["refunded_total"] > 0.005:
		problem = _(
			"Medusa refunded {0} of this order. Check what is still to be sent, then press The payment is right."
		).format(money(values["refunded_total"]))
	elif other_currency:
		problem = _(
			"This order is in {0}, but Medusa captured its payment in {1}. Check in Medusa and Paystack that the whole order was paid, then press The payment is right."
		).format(ordered_in, ", ".join(sorted(paid_in)))
	elif charge_problem:
		problem = charge_problem
	elif captured and not covered:
		problem = _(
			"Medusa captured {0} of this order's {1}. Check the payment in Medusa and Paystack, then press The payment is right."
		).format(money(paid), money(owed))
	elif provider and "paystack" in provider.lower() and not reference:
		problem = _(
			"Medusa says this order was paid with Paystack, but it holds no Paystack reference. Check the payment in Paystack, then press The payment is right."
		)
	elif values["transaction_id"] and (
		other := frappe.db.get_value(
			ORDER,
			{
				"transaction_id": values["transaction_id"],
				"store_order_id": ("!=", number),
				# Only an order kept before this one: the second to carry a reference is the one to check.
				**({"creation": ("<", kept_since)} if kept_since else {}),
			},
			["order_number", "external_instance", "store_name"],
			as_dict=True,
		)
	):
		problem = _(
			"The payment reference {0} is also on store order {1}. One payment never counts for two orders: check it in Paystack, then press The payment is right."
		).format(values["transaction_id"], order_and_shop(other, store))
	elif several_companies and captured and shared:
		if values["charged_currency"]:
			problem = _(
				"One payment paid for the parts of two companies, and the card was charged in {0}. The store app does not share it out: check it, then press The payment is right."
			).format(values["charged_currency"])
		elif abs(paid - flt(all_parts)) > 0.005:
			problem = _(
				"One payment paid for the parts of two companies, but the parts come to {0} and {1} was paid. Check the order in Medusa, then press The payment is right."
			).format(money(all_parts), money(paid))
	elif several_companies and captured:
		problem = _(
			"One payment paid for the parts of two companies, into one account. The store app does not split a payment: check which company was paid, then press The payment is right."
		)
	values["payment_problem"] = 1 if problem else 0
	return values, problem


def _charge(captured, ordered_in):
	"""What the card was charged when that was another currency than the order's, and why a person has to
	look, or None: a dollar order may be charged in cedis at the day's rate. Medusa's payment then stays in
	dollars and its data says what was charged: ``cetech_charge``: ``{"currency", "amount", "rate",
	"rate_date"}``, the rate being how much of the charged currency one of the order's costs."""
	none = {"charged_currency": None, "charged_amount": 0}
	charges = [charge for payment in captured if (charge := (payment.get("data") or {}).get(CHARGE))]
	if not charges:
		return none, None
	charge = charges[0] if isinstance(charges[0], dict) else {}
	currency = str(charge.get("currency") or "").upper()
	amount, rate = flt(charge.get("amount")), flt(charge.get("rate"))
	if len(captured) > 1 or not currency or currency == ordered_in or amount <= 0 or rate <= 0:
		return none, _(
			"Medusa does not say clearly what the card was charged for this order. Check the payment in Medusa and Paystack, then press The payment is right."
		)
	values = {"charged_currency": currency, "charged_amount": amount}
	wanted = flt(captured[0].get("amount")) * rate
	if abs(wanted - amount) > 0.011:
		return values, _(
			"The card was charged {0}, but this payment of {1} at the rate {2} comes to {3}. Check the payment in Medusa and Paystack, then press The payment is right."
		).format(
			f"{currency} {amount:.2f}",
			f"{ordered_in} {flt(captured[0].get('amount')):.2f}",
			charge.get("rate"),
			f"{currency} {wanted:.2f}",
		)
	return values, None


def provider_title(provider):
	"""The payment method as people name it: Paystack for ``pp_matlao-paystack_paystack``."""
	if not provider:
		return None
	if provider == MANUAL_PAYMENT:
		return _("Manual payment")
	word = provider.removeprefix("pp_").rsplit("_", 1)[-1].replace("-", " ").strip()
	return (word.title() or provider)[:140]


def _reference(payment):
	"""The payment provider's own reference (Paystack's), or None."""
	data = payment.get("data") or {}
	tx = data.get("paystackTxData") if isinstance(data.get("paystackTxData"), dict) else {}
	for value in (
		payment.get("reference"),
		data.get("paystackTxRef"),
		data.get("reference"),
		tx.get("reference"),
	):
		if value and str(value).strip():
			return str(value).strip()
	return None


def _collections_kept(record):
	"""The order's payments as the store app keeps them: amounts, times, method and reference only."""
	kept = []
	for collection in record.get("payment_collections") or []:
		payments = []
		for payment in collection.get("payments") or []:
			row = {key: payment.get(key) for key in PAYMENT_KEPT if payment.get(key) is not None}
			if reference := _reference(payment):
				row["reference"] = reference
			if (payment.get("data") or {}).get(CHARGE):
				row["data"] = {CHARGE: payment["data"][CHARGE]}
			row["refunds"] = [
				{key: refund.get(key) for key in ("id", "amount", "created_at")}
				for refund in payment.get("refunds") or []
			]
			payments.append(row)
		kept.append({"id": collection.get("id"), "status": collection.get("status"), "payments": payments})
	return kept


# Making draft Sales Orders
# -------------------------


@frappe.whitelist(methods=["POST"])
def make_sales_orders(names=None, store=None):
	"""Make draft Sales Orders for these waiting parts, or for all of one store's. Returns counts."""
	_check(READERS)
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") else [names]
	if not names:
		names = frappe.get_all(
			ORDER,
			filters={"external_instance": store, "intake_state": WAITING},
			pluck="name",
			order_by="date_created asc",
		)
	counts = {MADE: 0, NEEDS_A_PERSON: 0, WAITING: 0, "skipped": 0}
	for name in names:
		state = make_sales_order(name)
		counts[state if state in counts else "skipped"] += 1
	return counts


def make_sales_order(name):
	"""One draft Sales Order for one company's part of one order. Returns the part's state afterwards.

	One that ERPNext refuses waits for a person, and never stops the orders after it."""
	return make_or_hand_over(
		lambda: _make_sales_order(name),
		lambda reason: _set(frappe.get_doc(ORDER, name), NEEDS_A_PERSON, reason),
	)


def _make_sales_order(name):
	order = frappe.get_doc(ORDER, name)
	if order.sales_order or order.intake_state not in (WAITING, NEEDS_A_PERSON):
		return "skipped"
	record = json.loads(order.store_record or "{}")
	if _withdrawn(record):
		return _set(order, NOT_FOR_ERPNEXT, None)
	if order.details_erased_on:
		return _set(order, NEEDS_A_PERSON, erased_words())
	payment = record.get("payment_status")
	if payment not in PAID and not (
		payment in PART_PAID and (order.payment_problem or order.payment_checked_on)
	):
		if payment in ("not_paid", "awaiting", None):
			return _set(
				order,
				WAITING,
				_("The store holds no payment for this order yet ({0}).").format(payment or "-"),
			)
		return _set(
			order,
			NEEDS_A_PERSON,
			_(
				'The store gives this order the payment status "{0}", which the store app does not make drafts from. Check it in Medusa, make a Sales Order by hand if it is a sale for ERPNext, then press Dealt With by Hand.'
			).format(payment),
		)
	if payment == "authorized" and (waits_on := _not_confirmed(record)):
		return _set(
			order,
			WAITING,
			_(
				"The shop is waiting for this order's money ({0}): nobody has confirmed it there yet. Pack nothing for it yet. Somebody looks for the money in the account it was sent to, then confirms or refuses the payment in the shop's own admin. Its draft Sales Order is made once the payment is confirmed."
			).format(waits_on),
		)
	part = record.get("cetech_part") or {}
	if part.get("problem") or not order.order_company:
		return _set(order, NEEDS_A_PERSON, part.get("problem") or _("The order's company is not known."))
	if order.payment_problem and not order.payment_checked_on:
		return _set(
			order,
			NEEDS_A_PERSON,
			part.get("payment_problem")
			or (
				stands_against(order)
				and _("{0} Check it in Paystack, then press The payment is right.").format(
					order.paystack_note
				)
			)
			or _("Its payment needs checking. Check it in Medusa and Paystack."),
		)
	company = order.order_company
	location = frappe._dict(part.get("location") or {})
	books = frappe.db.get_value("Company", company, "default_currency")
	if books and order.currency and order.currency != books:
		return _set(
			order,
			NEEDS_A_PERSON,
			_(
				"This order was paid in {0}, but the accounts of {1} are kept in {2}. The store app converts nothing. Make its Sales Order by hand if it is a sale for ERPNext, then press Dealt With by Hand."
			).format(order.currency, company, books),
		)
	connection = (
		frappe.db.get_value(
			CONNECTION,
			order.external_instance,
			["order_price_list", "tax_account", "delivery_account", "sales_channel", "delivery_cost_center"],
			as_dict=True,
		)
		or frappe._dict()
	)
	problems, lines, owned = [], [], []
	# Each line's cost centre is its Item's shop or business; the location's only when it names none.
	centres = item_cost_centres(
		company,
		[sold_item(str(line.get("variant_sku") or "").strip())[0] for line in record.get("items") or []],
	)
	for line in record.get("items") or []:
		sku = str(line.get("variant_sku") or "").strip()
		# A pack is sold as its units: the quantity and the rate are per unit, the line's total stays.
		item, units, whose = sold_as(sku)
		quantity = flt(line.get("quantity")) * units
		if not item or quantity <= 0:
			problems.append(
				_("No ERPNext Item for the line {0} (SKU {1}).").format(line.get("title"), sku or "-")
			)
			continue
		if whose and whose != company:
			# Found through a company's own SKU (PIM D73), and the order is in another company's books.
			problems.append(
				_(
					"The line {0} carries the SKU {1}, which is the SKU of {2} for this item, but this order is in the books of {3}. Check who sold it. If it is a sale for ERPNext, make its Sales Order by hand, then press Dealt With by Hand."
				).format(line.get("title"), sku, whose, company)
			)
			continue
		owned.append((line, item))
		rate = (flt(line.get("total")) - flt(line.get("tax_total"))) / quantity
		lines.append(
			{
				"item_code": item,
				"qty": quantity,
				"rate": rate,
				"price_list_rate": rate,
				"discount_percentage": 0,
				"warehouse": order.order_warehouse,
				"cost_center": centres.get(item) or order.order_cost_center,
			}
		)
	taxes = []
	charges = [
		(
			order.shipping_total,
			_account(location, connection, "delivery_account", company),
			_("Delivery, as charged by the store"),
		)
	]
	by_code = taxes_by_code(record)
	if by_code is None:
		# An order read before its tax lines were (or a store that sends none): one tax row.
		charges.append(
			(
				order.total_tax,
				_account(location, connection, "tax_account", company),
				_("Tax, as charged by the store"),
			)
		)
	else:
		accounts = tax_accounts(company)
		for code, amount in by_code.items():
			charges.append(
				(
					amount,
					accounts.get(code) or _account(location, connection, "tax_account", company),
					_("{0}, as charged by the store").format(TAX_NAMES.get(code) or code),
				)
			)
	# The delivery charge's cost centre: the connection's Delivery Cost Centre when it names one of
	# this company's (fulfilment blueprint, 20 Dec 2026); else the location's, as before.
	delivery_centre = _company_cost_center(connection.get("delivery_cost_center"), company)
	for index, (amount, account, label) in enumerate(charges):
		if flt(amount) == 0:
			continue
		if not account:
			problems.append(
				_(
					"{0} of {1} has no account of {2}: the Medusa stock location names none, and the Store Connection's is not one of {2}. The shop's administrator adds it to the location's metadata at Medusa, or a System Manager chooses one on the Store Connection."
				).format(label, money(amount, order.currency), company)
			)
			continue
		taxes.append(
			{
				"charge_type": "Actual",
				"account_head": account,
				"description": label,
				"tax_amount": flt(amount),
				"cost_center": (
					delivery_centre if index == 0 and delivery_centre else order.order_cost_center
				),
			}
		)
	default_list = connection.order_price_list or frappe.db.get_single_value(
		"Selling Settings", "selling_price_list"
	)
	# With several sellers, the list its seller sells from in that shop and currency.
	price_list = (
		price_list_of(order.external_instance, record.get("sales_channel_id"), order.currency, company)
		if part.get("by_seller")
		else None
	) or _price_list(order.currency, default_list)
	if default_list and not price_list:
		problems.append(
			_(
				"This order is in {0}, but the connection's Selling Price List is not, and there is not exactly one enabled selling price list in {0} to use instead. A System Manager puts that right."
			).format(order.currency)
		)
	if problems or not lines:
		return _set(order, NEEDS_A_PERSON, " ".join(problems) or _("This part of the order has no lines."))

	customer = _customer(order)
	shipping = _address(customer, record.get("shipping_address"), "Shipping", order)
	billing = _address(customer, record.get("billing_address"), "Billing", order) or shipping
	day = getdate(order.date_created or now_datetime())
	# Where the customer placed the order: the Medusa sales channel's Sales Channel (channels.py).
	channel = medusa_channel(
		order.external_instance, record.get("sales_channel_id"), connection.sales_channel
	)
	# The day the delivery choice promises (medusa/promise.py); none promises the order's own day.
	# The company's settings for this storefront, location, market and country decide the cut-off
	# times and the days with delivery (company_settings/).
	promised = promised_day(
		company,
		record.get("shipping_methods"),
		order.date_paid or order.date_created,
		storefront=channel,
		location=order.order_warehouse,
		market=frappe.db.get_value(CONNECTION, order.external_instance, "market"),
		country=country_called((record.get("shipping_address") or {}).get("country_code")),
	)
	deliver_on = max(day, promised) if promised else day
	# What the shop's own fixed words gave the customer. Where ERPNext counts a later day, staff
	# read it on the draft and tell the customer.
	told = told_day(record.get("shipping_methods"), order.date_paid or order.date_created)
	sales_order = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"company": company,
			"customer": customer,
			"transaction_date": day,
			"delivery_date": deliver_on,
			"currency": order.currency,
			"selling_price_list": price_list,
			"ignore_pricing_rule": 1,
			"disable_rounded_total": 1,
			"skip_delivery_note": 1 if _nothing_to_deliver(lines, record) else 0,
			"set_warehouse": order.order_warehouse,
			"cost_center": order.order_cost_center,
			"customer_address": billing,
			"shipping_address_name": shipping or billing,
			# One Medusa order may be two Sales Orders, one for each company, for the same customer:
			# ERPNext refuses a second Sales Order of a customer with the same order reference.
			"po_no": _("Medusa order {0}, {1}").format(
				order.order_number, frappe.db.get_value("Company", company, "abbr") or company
			)[:140],
			"po_date": day,
			"items": [{**line, "delivery_date": deliver_on} for line in lines],
			"taxes": taxes,
		}
	)
	tag_draft(sales_order, channel)
	# The platform and its own order number (order_tags.py, Frank 20 Dec 2026).
	tag_order(sales_order, MEDUSA_PLATFORM, order.order_number)
	sales_order.flags.ignore_permissions = True
	# The store's own tax and delivery are the only charges. Without this, an order with none
	# (no tax, no delivery) would be given the company's default template, or a Tax Rule's, by
	# ERPNext, adding tax on top of a price that already holds it.
	sales_order.flags.dont_auto_add_taxes = True
	sales_order.insert()
	# The price the store accepted, kept: ERPNext may have filled a rate of its own.
	for row, line in zip(sales_order.items, lines, strict=True):
		row.rate = line["rate"]
		row.price_list_rate = line["rate"]
		row.discount_percentage = 0
		row.cost_center = line["cost_center"] or row.cost_center
	sales_order.save()
	_round_to_the_total(sales_order, order)
	if order.delivery_method:
		sales_order.add_comment(
			"Comment",
			_("From the store: delivery method {0}.").format(frappe.utils.escape_html(order.delivery_method))
			+ (" " + _("Promised for {0}.").format(formatdate(promised)) if promised else "")
			+ (
				" "
				+ _(
					"The shop's own words gave the customer {0}. This company's settings, closed days or holiday list in ERPNext make it later: tell the customer the new day."
				).format(formatdate(told))
				if promised and told and promised > told
				else ""
			),
		)
	# Whose goods each line is, as the store says (Matlao copies the product's owner onto the line):
	# ERPNext's Item stays the record, so a line that names another owner is said, not followed.
	differences = owner_differences(owned, company, location.company_key)
	if differences:
		sales_order.add_comment(
			"Comment",
			frappe.utils.escape_html(
				" ".join(differences)
				+ " "
				+ _(
					"Settlement and the orders to supplying businesses follow the Item. Check the Item's Owning business, or the product's owner at the store."
				)
			),
		)
	order.sales_order = sales_order.name
	order.customer = customer
	order.erpnext_total = sales_order.grand_total
	if abs(flt(sales_order.grand_total) - flt(order.total)) > 0.005:
		return _set(
			order,
			NEEDS_A_PERSON,
			_(
				"The Sales Order's total is {0}; the store accepted {1} for this part. The store's total is not changed: check the Sales Order before submitting it."
			).format(money(sales_order.grand_total, order.currency), money(order.total, order.currency)),
		)
	return _set(order, MADE, None)


def _price_list(currency, default):
	"""The selling price list for a draft in this currency: ``default`` when it is in it (or when either
	is not known, as before), else the only enabled selling list that is. None when a person has to choose.

	The lines keep the store's prices either way; but with a list in another currency ERPNext asks
	for that day's rate between the two, which it cannot fetch for the cedi."""
	if not default or not currency or frappe.db.get_value("Price List", default, "currency") == currency:
		return default
	found = frappe.get_all(
		"Price List", filters={"currency": currency, "selling": 1, "enabled": 1}, pluck="name", limit=2
	)
	return found[0] if len(found) == 1 else None


def _not_confirmed(record):
	"""The name of the payment method the order still waits for, or None.

	For an order whose payment is only authorized. Medusa's manual payment (staging) stays authorized
	for good, so it counts as paid, as does an order read without its payments.
	"""
	for collection in record.get("payment_collections") or []:
		for payment in collection.get("payments") or []:
			provider = str(payment.get("provider_id") or "").strip()
			if provider in ("", MANUAL_PAYMENT) or payment.get("canceled_at") or payment.get("captured_at"):
				continue
			return provider_title(provider)
	return None


def _nothing_to_deliver(lines, record):
	"""True when the part holds services only: no delivery, and no Item that is kept in stock or is a
	bundle (a bundle's own Item is not kept in stock, but what is in it may be)."""
	if record.get("shipping_methods"):
		return False
	items = {line["item_code"] for line in lines}
	return not (
		frappe.db.exists("Item", {"name": ("in", items), "is_stock_item": 1})
		or frappe.db.exists("Product Bundle", {"new_item_code": ("in", items)})
	)


def taxes_by_code(record):
	"""``{tax code: amount}`` of the whole part, each tax rounded once, half up, as Medusa shows it.

	Medusa keeps each line's and each delivery's tax lines unrounded, with their code (VAT, NHIL,
	GETFUND). Each code is summed over the part and rounded once to the pesewa, half up: the
	figures Medusa shows the customer (CETECH_Medusa docs/handover/GHANA-TAX.md). None when a line
	with tax carries no tax lines (an order read before they were): its tax then goes as one row.
	"""
	found = {}
	for row in (record.get("items") or []) + (record.get("shipping_methods") or []):
		lines = row.get("tax_lines")
		if not lines:
			if flt(row.get("tax_total")):
				return None
			continue
		for line in lines:
			code = str(line.get("code") or "").strip().upper()
			if not code:
				return None
			found[code] = found.get(code, Decimal(0)) + Decimal(str(line.get("total") or 0))
	return {code: float(amount.quantize(PESEWA, rounding=ROUND_HALF_UP)) for code, amount in found.items()}


def _round_to_the_total(sales_order, order):
	"""The pesewa between ERPNext's rounded nets and the taxes as Medusa rounds them, on Round Off.

	ERPNext rounds each line's net on its own; Medusa rounds each tax once over the order and
	takes the net as total minus tax. The two can differ by a pesewa or so. That goes on the
	company's Round Off account, as ERPNext does with its own tax-inclusive prices, so the Sales
	Order's total is what the customer paid and each tax is what Medusa showed. Never more than
	five pesewas: anything more waits for a person, as before.
	"""
	gap = flt(flt(order.total) - flt(sales_order.grand_total), 2)
	if not gap or abs(gap) > 0.05:
		return
	account, cost_center = frappe.get_cached_value(
		"Company", sales_order.company, ["round_off_account", "round_off_cost_center"]
	)
	if not account:
		return
	sales_order.append(
		"taxes",
		{
			"charge_type": "Actual",
			"account_head": account,
			"description": _("Rounding, to the total the customer paid"),
			"tax_amount": gap,
			"cost_center": cost_center or order.order_cost_center,
		},
	)
	sales_order.save()


def _company_cost_center(cost_center, company):
	"""This cost centre when it is one of the company's, not a group and not switched off; else None."""
	if not cost_center:
		return None
	row = frappe.db.get_value("Cost Center", cost_center, ["company", "is_group", "disabled"], as_dict=True)
	if row and row.company == company and not row.is_group and not row.disabled:
		return cost_center
	return None


def _account(location, connection, field, company):
	"""The account for a charge of this company: the location's, else the connection's when it is the company's."""
	if location.get(field):
		return location.get(field)
	account = connection.get(field)
	if account and frappe.db.get_value("Account", account, "company") == company:
		return account
	return None


def _customer(order):
	"""The ERPNext Customer for this order: by email, else a new one with a Contact."""
	email = order.customer_email
	if email:
		found = frappe.db.sql(
			"""select link.link_name from `tabContact Email` email
			join `tabDynamic Link` link on link.parent = email.parent and link.parenttype = 'Contact'
			where email.email_id = %s and link.link_doctype = 'Customer' limit 1""",
			email,
		)
		if found:
			return found[0][0]
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": (order.customer_name or email or _("Store customer"))[:140],
			"customer_type": "Individual",
			"customer_group": _default("customer_group", "Customer Group"),
			"territory": _default("territory", "Territory"),
		}
	)
	customer.flags.ignore_permissions = True
	customer.insert()
	contact = {
		"doctype": "Contact",
		"first_name": (order.customer_name or email or _("Store customer"))[:140],
		"links": [{"link_doctype": "Customer", "link_name": customer.name}],
	}
	if email:
		contact["email_ids"] = [{"email_id": email, "is_primary": 1}]
	if order.customer_phone:
		contact["phone_nos"] = [{"phone": order.customer_phone, "is_primary_phone": 1}]
	frappe.get_doc(contact).insert(ignore_permissions=True)
	return customer.name


def _address(customer, block, kind, order):
	"""An ERPNext Address of the customer for one of the order's Medusa addresses, or None without one.

	An address the customer already has, of the same kind, first line, town and postcode, is used again.
	"""
	block = block or {}
	line1 = str(block.get("address_1") or "").strip()[:240]
	city = str(block.get("city") or "").strip()[:140]
	code = str(block.get("country_code") or "").strip().lower()
	country = frappe.db.get_value("Country", {"code": code}, "name") if code else None
	if not line1 or not city or not country:
		return None
	postcode = str(block.get("postal_code") or "").strip()[:140]
	found = frappe.db.sql(
		"""select address.name from `tabAddress` address
		join `tabDynamic Link` link on link.parent = address.name and link.parenttype = 'Address'
		where link.link_doctype = 'Customer' and link.link_name = %s
			and address.address_type = %s and address.address_line1 = %s and address.city = %s
			and ifnull(address.pincode, '') = %s and address.disabled = 0
		limit 1""",
		(customer, kind, line1, city, postcode),
	)
	if found:
		return found[0][0]
	phone = str(block.get("phone") or "").strip() or order.customer_phone
	address = frappe.get_doc(
		{
			"doctype": "Address",
			"address_title": (_person({}, block) or order.customer_name or customer)[:140],
			"address_type": kind,
			"address_line1": line1,
			"address_line2": str(block.get("address_2") or "").strip()[:240] or None,
			"city": city,
			"state": ghana_regions.name_of(block)[:140] or None,
			"pincode": postcode or None,
			"country": country,
			"email_id": order.customer_email if kind == "Billing" else None,
			"phone": (phone or "")[:140] or None,
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	)
	address.flags.ignore_permissions = True
	address.insert()
	return address.name


def _default(field, doctype):
	chosen = frappe.db.get_single_value("Selling Settings", field)
	if chosen:
		return chosen
	return frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="creation asc")


# Inside
# ------


# Medusa's fulfilment states in which it still holds stock for the order.
NOT_SENT_YET = ("not_fulfilled", "partially_fulfilled")
SETTLED = (DEALT_WITH, NOT_FOR_ERPNEXT)


def open_orders(warehouses, items):
	"""{Item: units} on a Medusa store's open orders whose Sales Order is not submitted yet.

	For the stock figures of every store (``woocommerce/stock.py``, ``not_yet_booked``): a Medusa
	order is sold, and ERPNext's Bin does not know it until its Sales Order is submitted. An order
	counts while Medusa means to fill it and has not sent it all: not cancelled, archived or
	refunded, not Dealt With by Hand. Each part counts in its own warehouse; a draft Sales Order
	counts its own lines, as for WooCommerce.
	"""
	held = {}
	items = {item for item in items or () if item}
	if not items or not warehouses:
		return held
	medusa_stores = stores({}, kind=MEDUSA)
	if not medusa_stores:
		return held
	parts = frappe.db.sql(
		f"""select store_order.sales_order, store_order.order_warehouse, store_order.store_record
		from `tab{ORDER}` store_order
		left join `tabSales Order` sales_order on sales_order.name = store_order.sales_order
		where store_order.external_instance in %(stores)s and store_order.intake_state not in %(settled)s
			and (ifnull(store_order.sales_order, '') = '' or sales_order.docstatus = 0)""",
		{"stores": tuple(medusa_stores), "settled": SETTLED},
		as_dict=True,
	)
	for part in parts:
		record = json.loads(part.store_record or "{}")
		if _withdrawn(record) or (record.get("fulfillment_status") or "not_fulfilled") not in NOT_SENT_YET:
			continue
		if part.sales_order:
			lines = frappe.get_all(
				"Sales Order Item",
				filters={
					"parent": part.sales_order,
					"item_code": ("in", tuple(items)),
					"warehouse": ("in", tuple(warehouses)),
				},
				fields=["item_code", "stock_qty"],
			)
			for line in lines:
				held[line.item_code] = held.get(line.item_code, 0) + flt(line.stock_qty)
			continue
		if part.order_warehouse not in warehouses:
			continue
		for line in record.get("items") or []:
			item, in_pack = sold_item(str(line.get("variant_sku") or "").strip())
			units = flt(line.get("quantity")) - flt((line.get("detail") or {}).get("fulfilled_quantity"))
			units *= in_pack
			if item in items and units > 0:
				held[item] = held.get(item, 0) + units
	return held


def _withdrawn(record):
	return record.get("status") in WITHDRAWN_ORDER or record.get("payment_status") in WITHDRAWN_PAYMENT


def _location_company_key(location):
	"""The short company word a location's metadata gives (``company``), as products name it."""
	return (location.get("company_key") or "").strip().lower() or None


_product_companies = {}


def _product_company_key(client, product_id):
	"""The company a product names in its metadata (``company``: cetech, consolidated), or None."""
	if not product_id:
		return None
	if product_id not in _product_companies:
		try:
			answer = client.get(f"products/{product_id}", {"fields": "id,metadata"})
			metadata = ((answer.data or {}).get("product") or {}).get("metadata") or {}
			_product_companies[product_id] = str(metadata.get("company") or "").strip().lower() or None
		except StoreRefused, ValueError:
			_product_companies[product_id] = None
	return _product_companies[product_id]


def money(amount, currency=None):
	"""An amount as people read money: two figures after the point, and its currency when known."""
	return " ".join(part for part in (f"{flt(amount):.2f}", currency or "") if part)


def _set(order, state, problem):
	order.intake_state = state
	order.problem = problem
	order.flags.from_orders = True
	order.save(ignore_permissions=True)
	return state


def _person(record, address):
	name = " ".join(part for part in (address.get("first_name"), address.get("last_name")) if part).strip()
	customer = record.get("customer") or {}
	return (
		name or address.get("company") or customer.get("company_name") or record.get("email") or ""
	).strip()[:140]


def _when(value):
	"""A Medusa time (ISO, UTC) as this site keeps a Store Order's dates: UTC, without a zone."""
	if not value:
		return None
	try:
		return get_datetime(str(value).replace("T", " ").replace("Z", "")[:19])
	except Exception:
		return None


def _note(store, text, commit, until=None):
	values = {"last_orders_note": text}
	if until:
		values["orders_read_until"] = until
	round_notes.write(store, values, commit)


def _check(roles):
	user = frappe.session.user
	if user != "Administrator" and not (roles & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a Sales Manager."), frappe.PermissionError)
