# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Orders from the store: read into a holding list, then made into draft Sales Orders by a person.

Frank's choice (20 Nov 2026): orders become **draft** Sales Orders, which a person checks and
submits; the store's total is kept as the store accepted it.

1. **Bring in orders (read only)** on a Store Connection reads the store's orders into
   `Bridge Store Order`: only the orders placed from the day in the connection's Only Orders
   Placed From, every time; after the first reading, only those of them changed since the last one.
   Without that day nothing is read (the swap-day run sheet, 5 Dec 2026: the first reading had
   asked for every order the store ever had; Frank's B14: orders placed before that day are never
   wanted). It only reads from the store. Reading a store's real orders brings in its customers'
   names and addresses; on the staging shop that waits for Frank's word.
2. **Make draft Sales Orders** turns each waiting order into a draft Sales Order:
   - only an order the store has been paid for, or is handling (processing, on-hold, completed).
     An order the shop holds until a person has seen its money (on hold, with no day paid: a
     transfer or Mobile Money confirmed by hand) waits like an unpaid one, and is made when the
     shop's staff set it to processing (`waits_for_its_money`; 26 Dec 2026, as a Medusa store's
     manual Mobile Money already did);
   - each line's product is found through the store number the PIM keeps (or an ERPNext Item
     whose code is the line's SKU; where the connection says that Item Codes are this shop's
     product numbers, that number goes first); a line with no product stops the order for a person;
   - the customer is found by the store's customer number, when the store app has kept it for
     this store (`Bridge Store Customer`); else by email (an ERPNext Contact linked to a
     Customer); else made, with a Contact. The number is then kept with that Customer, so that a
     customer who changes their email at the store keeps one Customer. A guest is found by email
     only;
   - each line keeps the price the store accepted; delivery and tax go as charges to the accounts
     chosen on the connection; rounding to whole cedis is off, and what the price of
     one piece loses by its two decimals goes on Round Off (`order_rounding.py`);
   - for a store whose market names a Sales Region, the order, each line and each delivery and
     tax row carry it, once the Sales Region tag is set up in ERPNext (regions.py);
   - the store's total is never changed: when the Sales Order's total differs by more than rounding,
     the order says so and waits for a person.
3. An order cancelled or refunded at the store after its Sales Order was made waits for a person.
   So does an order the store's staff changed after that (another total, other lines, another
   delivery charge): the Sales Order is not changed by the store app, and a Sales Manager who has
   changed it presses The payment is right. So does an order in a state the store app does not know
   (another plugin's). A Sales Manager who has dealt with such an order presses Dealt With by
   Hand; nothing more is made from it.
4. A sale at the shop's own till is not a web order: the customer has the goods. A till writes
   such a sale as an order with a mark of its own: WooCommerce's Point of Sale in `created_via`
   (`TILL_MARKS`), the plugin Vitepos in a hidden field of the order (`TILL_FIELDS`). It is left
   out, with nothing of it kept, unless the connection has Make Draft Sales Orders for Till Sales
   Too ticked; the note of the reading says how many were left out. Ticked, a till sale is kept
   and made into a draft like any order, and the draft's comment says the customer has the goods.

Every hour (Frank's choice of 23 Nov 2026), for a store whose connection has Read Orders Every Hour
ticked, the store app does steps 1 and 2 by itself, but makes drafts only of the orders placed from
the moment the tick was set. Older orders, and orders that wait for a person, are left to a person.

Payments (Frank's choice of 20 Nov 2026, "check references only"): each order keeps its payment
method and reference. Before a draft is made, an order waits for a person when its payment
reference is also on another store order, when the store refunded part of it, or when it says it
was paid by Paystack but holds no reference. A Sales Manager who has checked it presses The
payment is right, with a note. Nothing is recorded as paid in ERPNext: nothing goes into its books.

Addresses: the order's billing address, and its delivery address when it has one, become ERPNext
Addresses of the customer (an address the customer already has is used again), and the draft
Sales Order names them.

With Keep the Delivery Engine's Details ticked on the connection, each order also keeps what the
CETECH Delivery Engine recorded at checkout, and its draft Sales Order says it in a comment
(woocommerce/delivery.py).

Nothing is submitted, paid, delivered or posted: drafts only. Nothing is written to the store here;
an order's Completed goes through the send list (woocommerce/order_progress.py).
"""

import json
from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import (
	cint,
	escape_html,
	flt,
	get_datetime,
	get_system_timezone,
	getdate,
	now_datetime,
	strip_html,
)

from cetech_commerce_bridge import (
	address_changes,
	both_ways,
	customer_details,
	order_addresses,
	order_rounding,
	round_notes,
)
from cetech_commerce_bridge.channels import line_cost_centres
from cetech_commerce_bridge.channels import tag_draft as tag_channel
from cetech_commerce_bridge.erasing import erased_record, erased_words, is_erased
from cetech_commerce_bridge.markets import (
	MARKET,
	company_of_order,
	market_tax,
	order_problem,
	store_values,
)
from cetech_commerce_bridge.order_tags import platform_for_kind, tag_order
from cetech_commerce_bridge.paystack.check import stands_against
from cetech_commerce_bridge.receiving.inbox import without_secrets
from cetech_commerce_bridge.refused_drafts import (
	ASIDE,
	keep_or_set_aside,
	make_or_hand_over,
	not_kept_words,
	was_set_aside,
)
from cetech_commerce_bridge.regions import tag_draft
from cetech_commerce_bridge.store_kinds import MEDUSA, READING_LINE, kind_of, stores
from cetech_commerce_bridge.woocommerce import delivery, promise
from cetech_commerce_bridge.woocommerce.b2bking import apply_store_group
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
	refusal_words,
	why_unreachable,
)
from cetech_commerce_bridge.woocommerce.stock import item_of
from cetech_commerce_bridge.wording import (
	changed_after_its_sales_order,
	in_words,
	order_and_shop,
	refunded_after_its_sales_order,
	withdrawn_after_its_sales_order,
)

ORDER = "Bridge Store Order"
STORE_CUSTOMER = "Bridge Store Customer"
MAPPING = "PIM External Entity Mapping"
READERS = frozenset({"System Manager", "Sales Manager"})
PAGE_SIZE = 25
SPARE_MINUTES = 15

WAITING = "Waiting"
MADE = "Made"
NEEDS_A_PERSON = "Needs a Person"
NOT_FOR_ERPNEXT = "Not for ERPNext"
DEALT_WITH = "Dealt With by Hand"

TO_MAKE = ("processing", "on-hold", "completed")
FAILED = "failed"
NOT_PAID_YET = ("pending", FAILED, "checkout-draft")
WITHDRAWN = ("cancelled", "refunded", "trash")
KNOWN = TO_MAKE + NOT_PAID_YET + WITHDRAWN
DROPPED = ("_links", "customer_ip_address", "customer_user_agent", "payment_url", "cart_hash")
# How a shop holds an order whose money a person has to see first: a transfer, or Mobile Money
# confirmed by hand. WooCommerce's own words for the state are "Awaiting payment". The shop gives
# the order its day paid when its staff set it to processing.
HELD_FOR_MONEY = "on-hold"
# Payment methods that always leave a reference at the store when they are paid.
REFERENCE_EXPECTED = ("paystack",)
# The longest customer's note kept from the store's checkout.
NOTE_LENGTH = 1000
# How a shop's own till marks a sale, in the order's `created_via`. WooCommerce's Point of Sale (the
# till of its phone and tablet app) writes pos-rest-api: its PointOfSaleOrderUtil, read in WooCommerce
# 11.4.1. Another till writes a word of its own; it goes here once it has been read on a shop.
TILL_MARKS = frozenset({"pos-rest-api"})
# A till that is a plugin inside the shop may leave `created_via` empty and mark the sale in a hidden
# field of the order instead: the field's name, and the value that says yes, both in small letters.
# Vitepos writes `_is_vitepos` with Y on every sale (its class-pos-payment.php and
# class-pos-order-api.php, read in Vitepos 3.6.2), and WooCommerce gives the field in the order's
# `meta_data` (tried with WooCommerce 11.4.1). Another plugin's field goes here once it has been read.
TILL_FIELDS = {"_is_vitepos": "y"}


# Reading
# -------


@frappe.whitelist(methods=["POST"])
def bring_in_orders(store):
	"""Read the store's orders in the background. Reads only from the store. Refused at once, with
	nothing started, while the connection has no day in Only Orders Placed From."""
	_check(READERS)
	if kind_of(store) == MEDUSA:
		from cetech_commerce_bridge.medusa.orders import bring_in_orders as bring_in_medusa_orders

		return bring_in_medusa_orders(store)
	if not frappe.db.get_value(CONNECTION, store, "drafts_from"):
		frappe.throw(no_day_words(), frappe.ValidationError)
	frappe.enqueue(
		"cetech_commerce_bridge.woocommerce.orders.read_orders",
		queue=READING_LINE,
		timeout=2 * 3600,
		job_id=f"bridge_orders::{store}",
		deduplicate=True,
		enqueue_after_commit=True,
		store=store,
	)
	return "Started"


def read_due_stores():
	"""Scheduler, hourly: read the orders of every store whose connection asks for it.

	A store read every five minutes is left to `read_frequent_stores`."""
	_enqueue_reading(stores({"read_orders_hourly": 1, "read_orders_every_five_minutes": 0}))


def read_frequent_stores():
	"""Scheduler, every five minutes: the stores whose connection asks for orders every five
	minutes (plan of 11 Dec 2026, section 4.5). One reading at a time for a store: a reading
	still running is not started again."""
	_enqueue_reading(stores({"read_orders_hourly": 1, "read_orders_every_five_minutes": 1}))


def _enqueue_reading(found):
	for store in found:
		frappe.enqueue(
			"cetech_commerce_bridge.woocommerce.orders.read_and_make",
			queue=READING_LINE,
			timeout=2 * 3600,
			job_id=f"bridge_orders::{store}",
			deduplicate=True,
			store=store,
		)


def read_and_make(store, client=None, commit=True):
	"""Read the store's orders, then make draft Sales Orders for the waiting orders placed since
	Read Orders Every Hour was ticked. Older orders, and orders waiting for a person, are left to a
	person. Returns counts of what was read and made."""
	connection = frappe.db.get_value(
		CONNECTION, store, ["read_orders_hourly", "hourly_orders_from", "drafts_from"], as_dict=True
	)
	if not connection or not connection.read_orders_hourly or not connection.hourly_orders_from:
		return {}
	if not connection.drafts_from:
		# No reading without the day, and no drafts either: read_orders says why on the connection.
		return {**read_orders(store, client=client, commit=commit), "made": 0, "needs_a_person": 0}
	since = max(in_gmt(connection.hourly_orders_from), in_gmt(get_datetime(connection.drafts_from)))
	counts = read_orders(store, client=client, commit=commit)
	names = frappe.get_all(
		ORDER,
		filters={
			"external_instance": store,
			"intake_state": WAITING,
			"date_created": (">=", since),
		},
		pluck="name",
		order_by="date_created asc",
	)
	made = {MADE: 0, NEEDS_A_PERSON: 0}
	for name in names:
		state = make_sales_order(name)
		if state in made:
			made[state] += 1
		if commit:
			frappe.db.commit()
	if made[MADE] or made[NEEDS_A_PERSON]:
		note = frappe.db.get_value(CONNECTION, store, "last_orders_note") or ""
		_note(
			store,
			(
				note
				+ " "
				+ _("{0}; {1} (Store Orders, State Needs a Person).").format(
					in_words(made[MADE], _("1 draft Sales Order made"), _("{0} draft Sales Orders made")),
					in_words(
						made[NEEDS_A_PERSON] + counts[ASIDE],
						_("1 order waits for a person"),
						_("{0} orders wait for a person"),
					),
				)
			).strip(),
			None,
			commit,
		)
	return {**counts, "made": made[MADE], "needs_a_person": made[NEEDS_A_PERSON]}


def in_gmt(value):
	"""A date and time of this site, as GMT (the store's order dates are kept in GMT)."""
	moment = get_datetime(value).replace(tzinfo=ZoneInfo(get_system_timezone()))
	return moment.astimezone(UTC).replace(tzinfo=None)


def read_orders(store, client=None, commit=True):
	"""Read the store's orders into Store Orders. Every reading asks only for the orders placed from
	the day in the connection's Only Orders Placed From, and each after the first only for those of
	them changed since the last reading, so that an older order is never read, even when the store
	changes it later. Without that day nothing is asked of the store, and the connection's note says
	why. Returns counts of what was found."""
	counts = {"read": 0, "new": 0, "changed": 0, "till": 0, ASIDE: 0}
	connection = frappe.db.get_value(CONNECTION, store, ["orders_read_until", "drafts_from"], as_dict=True)
	if not connection or not connection.drafts_from:
		# Never every order the store ever had, with its customers' details (5 Dec 2026).
		_note(store, no_day_words(), None, commit)
		return counts
	client = client or ReadOnlyClient(store)
	started = now_datetime()
	# WooCommerce's after is "placed after" that moment (its date query leaves the moment itself
	# out), so ask from the last second before the day began. With modified_after both must hold.
	placed = in_gmt(get_datetime(connection.drafts_from)) - timedelta(seconds=1)
	params = {
		"per_page": PAGE_SIZE,
		"orderby": "id",
		"order": "asc",
		"after": placed.strftime("%Y-%m-%dT%H:%M:%S"),
		"dates_are_gmt": "true",
	}
	if connection.orders_read_until:
		changed = in_gmt(connection.orders_read_until) - timedelta(minutes=SPARE_MINUTES)
		params["modified_after"] = changed.strftime("%Y-%m-%dT%H:%M:%S")
	page = 1
	try:
		while True:
			answer = client.get("orders", {**params, "page": page})
			for record in answer.data or []:
				counts["read"] += 1
				counts[keep_or_say_why(store, record)] += 1
			if commit:
				frappe.db.commit()
			if page >= (answer.pages or 1):
				break
			page += 1
	except StoreUnreachable as exc:
		why = _("The store could not be reached: {0}. Check its address and that it is up.").format(
			why_unreachable(exc)
		)
		_note(store, _("The reading stopped. {0} What was read is kept.").format(why), None, commit)
		return counts
	except StoreRefused as exc:
		# Each says what to do and who does it: no key, a key the store turned away, a busy store.
		_note(
			store,
			_("The reading stopped. {0} What was read is kept.").format(refusal_words(exc)),
			None,
			commit,
		)
		return counts
	found = _("{0}: {1} new, {2} changed.").format(
		in_words(counts["read"], _("1 order read"), _("{0} orders read")),
		counts["new"],
		counts["changed"],
	)
	if counts[ASIDE]:
		found += " " + not_kept_words(counts[ASIDE])
	if counts["till"]:
		found += " " + _(
			"{0}: no Sales Order is made for a till sale (Orders, Make Draft Sales Orders for Till Sales Too)."
		).format(
			in_words(
				counts["till"],
				_("1 of them is a sale at the shop's till and was left out"),
				_("{0} of them are sales at the shop's till and were left out"),
			)
		)
	_note(store, found, started, commit)
	return counts


def no_day_words():
	"""Why no orders are read while the connection has no day in Only Orders Placed From."""
	return _(
		"No orders were read: no day is chosen in Only Orders Placed From on the Store Connection. "
		"The store app reads only the orders placed from that day, so that the store's older orders "
		"and their customers' details are not brought in. A System Manager chooses the day under "
		"Orders on the Store Connection and saves, then presses Bring in orders (read only)."
	)


def sold_at_the_till(record):
	"""Whether the shop made this order at its own till: the customer has the goods."""
	return till_mark(record) is not None


def till_mark(record):
	"""The mark that says the shop made this order at its own till, or None: what `created_via`
	says (`TILL_MARKS`), or the name of the till plugin's hidden field (`TILL_FIELDS`)."""
	made = str(record.get("created_via") or "").strip().lower()
	if made in TILL_MARKS:
		return made
	for field in record.get("meta_data") or []:
		if not isinstance(field, dict):
			continue
		name = str(field.get("key") or "").strip().lower()
		if name in TILL_FIELDS and str(field.get("value") or "").strip().lower() == TILL_FIELDS[name]:
			return name
	return None


def keep_or_say_why(store, record):
	"""Keep one order for a round or a message: one that ERPNext refuses waits for a person with the reason,
	and never stops the orders after it. Returns what `keep_order` does, or aside."""
	number = str(record.get("id") or "")
	return keep_or_set_aside(
		lambda: keep_order(store, record),
		store,
		f"{store}-o-{number}",
		number,
		record.get("number") or number,
		str(record.get("status") or "")[:140],
	)


def keep_order(store, record):
	"""Keep one order as the store has it. Returns new, changed or read; or till for a sale at the
	shop's own till that is left out, of which nothing is kept."""
	record = {key: value for key, value in record.items() if key not in DROPPED}
	record = without_secrets(record)
	number = str(record.get("id") or "")
	name = f"{store}-o-{number}"
	if (
		sold_at_the_till(record)
		and not cint(frappe.db.get_value(CONNECTION, store, "till_sales_too"))
		# One kept while the box was ticked is followed to its end.
		and not frappe.db.exists(ORDER, name)
	):
		return "till"
	erased = is_erased(store, number)
	if erased:
		record = erased_record(record)
	billing = record.get("billing") or {}
	status = str(record.get("status") or "")
	values = {
		"title": _("Order {0}: {1}").format(
			record.get("number") or number, _("details erased") if erased else _person(billing)
		)[:140],
		"external_instance": store,
		"store_order_id": number,
		"order_number": str(record.get("number") or number),
		"store_status": status,
		"date_created": _when(record.get("date_created_gmt") or record.get("date_created")),
		"date_paid": _when(record.get("date_paid_gmt") or record.get("date_paid")),
		"customer_name": _person(billing),
		"customer_email": customer_details.email(billing.get("email")),
		"customer_phone": str(billing.get("phone") or "").strip()[:140] or None,
		"store_customer_id": _customer_number(record.get("customer_id")),
		"currency": record.get("currency"),
		"total": flt(record.get("total")),
		"shipping_total": flt(record.get("shipping_total")),
		"total_tax": flt(record.get("total_tax")),
		"discount_total": flt(record.get("discount_total")),
		# A plugin may put its whole instruction in the name of its payment method.
		"payment_method_title": str(record.get("payment_method_title") or "").strip()[:140] or None,
		"transaction_id": (str(record.get("transaction_id") or "").strip() or None),
		"payment_method": record.get("payment_method") or None,
		"refunded_total": _refunded(record),
		"delivery_method": _delivery_method(record),
		"customer_note": _customer_note(record),
		"last_read_on": now_datetime(),
		"store_record": json.dumps(record, sort_keys=True, default=str),
	}
	if delivery.keeps_details(store) and not erased:
		# The Delivery Engine's record, when the store's connection asks for it (woocommerce/delivery.py).
		values.update(delivery.details(record))
	if held_by_the_payment_service(values):
		# Kept when the shop moves the order on: then only this says that the payment was not in order.
		values["held_payment"] = values["transaction_id"]
	existing = frappe.db.get_value(
		ORDER,
		name,
		[
			"intake_state",
			"sales_order",
			"store_status",
			"date_paid",
			"refunded_total",
			"total",
			"store_record",
			"currency",
			"store_customer_id",
		],
		as_dict=True,
	)
	# A login kept to other companies sees nothing of this order.
	values["order_company"] = company_of_order(store, existing and existing.sales_order)
	if existing and existing.store_customer_id and not values["store_customer_id"]:
		# The account was deleted at the shop: WooCommerce then puts 0 on all its orders and marks them as
		# changed. Which orders are one person's is still needed here (erasing.py finds them by it).
		values["store_customer_id"] = existing.store_customer_id
	if existing and was_set_aside(existing):
		existing.update(intake_state=WAITING, store_status=None)
	if not existing:
		doc = frappe.get_doc(
			{
				"doctype": ORDER,
				**values,
				"first_seen_on": now_datetime(),
				"intake_state": NOT_FOR_ERPNEXT if status in WITHDRAWN else WAITING,
			}
		)
		doc.name = name
		doc.flags.from_orders = True
		doc.insert(ignore_permissions=True, set_name=name)
		return "new"
	if existing.sales_order and status in WITHDRAWN and existing.store_status != status:
		values.update(
			intake_state=NEEDS_A_PERSON,
			problem=withdrawn_after_its_sales_order(status, existing.sales_order),
		)
	elif existing.sales_order and values["refunded_total"] > flt(existing.refunded_total) + 0.005:
		values.update(
			intake_state=NEEDS_A_PERSON,
			payment_problem=1,
			problem=refunded_after_its_sales_order(
				money(values["refunded_total"], values.get("currency")), existing.sales_order
			),
		)
	elif (
		existing.sales_order
		and status == FAILED
		and existing.store_status not in NOT_PAID_YET
		and existing.intake_state != DEALT_WITH
	):
		values.update(
			intake_state=NEEDS_A_PERSON,
			payment_problem=1,
			payment_checked_on=None,
			problem=failed_after_it_was_paid(values["transaction_id"], existing.sales_order),
		)
	elif (
		existing.sales_order
		and status not in WITHDRAWN
		and existing.intake_state != DEALT_WITH
		and (changed := _changed_at_the_store(existing, record, values.get("currency")))
	):
		# The Sales Order still says what the customer first ordered. Nothing of it is changed here.
		values.update(
			intake_state=NEEDS_A_PERSON, payment_problem=1, payment_checked_on=None, problem=changed
		)
	elif not existing.sales_order:
		if status in WITHDRAWN:
			# Why it waited is over with it.
			values.update(intake_state=NOT_FOR_ERPNEXT, problem=None)
		elif existing.intake_state == NOT_FOR_ERPNEXT:
			values["intake_state"] = WAITING
		elif (
			existing.intake_state == NEEDS_A_PERSON
			and existing.store_status not in KNOWN
			and status != existing.store_status
		):
			# It waited only because the store app did not know its state; the store has moved it on.
			values.update(intake_state=WAITING, problem=None)
		else:
			values["intake_state"] = existing.intake_state
		if existing.intake_state == WAITING and (
			status != existing.store_status or bool(values["date_paid"]) != bool(existing.date_paid)
		):
			# What a waiting order says is why it is not paid yet. The store has moved it on:
			# the next Make draft Sales Orders says it afresh, or makes the draft.
			values["problem"] = None
	doc = frappe.get_doc(ORDER, name)
	was = address_changes.as_it_was(doc)
	doc.update(values)
	doc.flags.from_orders = True
	if only_read_again(doc, values):
		return "read"
	doc.save(ignore_permissions=True)
	if not erased and status not in WITHDRAWN:
		address_changes.follow(doc, was)
		promise.follow(doc, was)
	return "changed" if existing.store_status != status else "read"


def only_read_again(doc, values):
	"""Whether this reading brought nothing new. Then only the time of the reading is written, and the
	order keeps the time of its last change: every page that asks "since when?" goes by that, and it
	moved forward every five minutes. An order whose product somebody has added to ERPNext meanwhile
	went back to saying that ERPNext does not know it."""
	doc.load_doc_before_save()
	before = doc.get_doc_before_save()
	for field in values:
		# An amount that the shop does not give is empty here and 0 in the database.
		both_empty = not before.get(field) and not doc.get(field)
		if field != "last_read_on" and not both_empty and doc.has_value_changed(field):
			return False
	frappe.db.set_value(ORDER, doc.name, "last_read_on", values["last_read_on"], update_modified=False)
	return True


def waits_for_its_money(status, date_paid):
	"""Whether the shop still waits for this order's money: on hold there, with no day paid.

	A WooCommerce shop puts an order on hold when the customer chose a payment that a person
	confirms by hand (a transfer, Mobile Money). Its pieces are taken from the shop's stock at once,
	and its day paid stays empty until the shop's staff have seen the money and set the order to
	processing. Until then nothing is to be packed, so no draft Sales Order is made. A paid order
	that a person put on hold keeps its day paid: it is made as before."""
	return status == HELD_FOR_MONEY and not date_paid


def held_by_the_payment_service(values):
	"""Whether a payment service took a payment for this order and the shop still put it on hold.

	Paystack's plugin does so when less was paid than the order's total, or in another currency: the
	order is on hold with no day paid, and carries the reference of that payment (read in its version
	5.9.0 and tried on a practice shop)."""
	return bool(
		values["transaction_id"]
		and waits_for_its_money(values["store_status"], values["date_paid"])
		and _through_a_payment_service(values)
	)


def _through_a_payment_service(order):
	method = " ".join(filter(None, (order.get("payment_method"), order.get("payment_method_title")))).lower()
	return any(word in method for word in REFERENCE_EXPECTED)


def failed_after_it_was_paid(reference, sales_order=None):
	"""What to tell a person when the shop calls an order unpaid that it had called paid before.

	Paystack's plugin does so when a customer had the payment page open twice: paid on the first, and
	the card refused on the second. The order turns to failed there, although its money is in (read in
	its version 5.9.0 and seen on a practice shop). The day paid and the reference stay."""
	words = [
		_(
			'The shop marks this order "failed" although it was paid before (payment reference {0}). That happens when a customer had two payment pages open: paid on one, refused on the other.'
		).format(reference or "-")
	]
	if sales_order:
		words.append(
			_("Its Sales Order {0} is made already: send nothing until this is clear.").format(sales_order)
		)
	words.append(
		_(
			"Look for that reference at the payment service. If the payment stands, set the order to Processing at the shop, then press The payment is right. If it does not, cancel the order at the shop."
		)
	)
	return " ".join(words)


def money_not_seen_words(order):
	how = order.payment_method_title or order.payment_method
	if order.held_payment and order.held_payment == order.transaction_id:
		return _(
			"The shop put this order on hold although a payment arrived ({0}, payment reference {1}): too little was paid, or in another currency. The order's notes at the shop say which. Pack nothing for it yet. Settle it there: the rest is paid, or the order is cancelled and the money given back."
		).format(how, order.transaction_id)
	if how:
		return _(
			"The shop is waiting for this order's money ({0}): the order is on hold there. Pack nothing for it yet. Its draft Sales Order is made once the shop's staff have seen the money and confirmed it there: the order is then Processing."
		).format(how)
	return _(
		"The shop is waiting for this order's money: the order is on hold there. Pack nothing for it yet. Its draft Sales Order is made once the shop's staff have seen the money and confirmed it there: the order is then Processing."
	)


def _changed_at_the_store(existing, record, currency):
	"""What to tell a person when the store's staff changed an order after its Sales Order was made, or None.

	A shop lets its staff change an order that waits for its payment (on hold, pending): a piece more,
	another product, another delivery charge. The lines, the delivery charge and the total of this
	reading are held against those of the last one."""
	try:
		before = json.loads(existing.store_record or "{}")
	except ValueError:
		before = {}
	was, now = flt(existing.total), flt(record.get("total"))
	if abs(now - was) > 0.005 or (before and _what_was_ordered(before) != _what_was_ordered(record)):
		return changed_after_its_sales_order(existing.sales_order, money(was, currency), money(now, currency))
	return None


def _what_was_ordered(record):
	"""An order's lines and its delivery charge as the store gives them, in an order that does not matter."""
	lines = sorted(
		(
			cint(line.get("product_id")),
			cint(line.get("variation_id")),
			flt(line.get("quantity"), 3),
			flt(line.get("total"), 2),
		)
		for line in record.get("line_items") or []
	)
	return lines, flt(record.get("shipping_total"), 2)


# Making draft Sales Orders
# -------------------------


@frappe.whitelist(methods=["POST"])
def make_sales_orders(names=None, store=None):
	"""Make draft Sales Orders for these waiting orders, or for all of one store's. Returns counts."""
	_check(READERS)
	_erpnext_reads_items()
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") else [names]
	for name in names or []:
		read_again(name)
	older = 0
	if not names:
		start = _drafts_start(store)
		waiting = {"external_instance": store, "intake_state": WAITING}
		names = frappe.get_all(
			ORDER,
			filters={**waiting, "date_created": (">=", start)},
			pluck="name",
			order_by="date_created asc",
		)
		older = frappe.db.count(ORDER, {**waiting, "date_created": ("<", start)}) + frappe.db.count(
			ORDER, {**waiting, "date_created": ("is", "not set")}
		)
	counts = {MADE: 0, NEEDS_A_PERSON: 0, WAITING: 0, "skipped": 0, "older": older}
	for name in names:
		state = make_sales_order(name)
		counts[state if state in counts else "skipped"] += 1
	return counts


def read_again(name):
	"""Read one order that waits for a person from its WooCommerce shop once more, before its draft is made.

	Somebody corrected something at the shop, such as a product's code. The shop's list names an order only
	when the order itself changed, so the correction would never come. Where the shop can't be reached, or
	refuses, the order is made from what was read before. Returns whether it was read."""
	order = frappe.db.get_value(
		ORDER, name, ["external_instance", "store_order_id", "intake_state", "sales_order"], as_dict=True
	)
	if not order or order.sales_order or order.intake_state != NEEDS_A_PERSON:
		return False
	if kind_of(order.external_instance) == MEDUSA or not cint(order.store_order_id):
		return False
	try:
		record = ReadOnlyClient(order.external_instance).get(f"orders/{cint(order.store_order_id)}").data
	except (StoreUnreachable, StoreRefused, frappe.ValidationError):
		return False
	if not isinstance(record, dict) or str(record.get("id")) != str(order.store_order_id):
		return False
	keep_or_say_why(order.external_instance, record)
	return True


def _drafts_start(store):
	"""The first moment, in the store's GMT, of the day from which a store's orders may become drafts."""
	day = frappe.db.get_value(CONNECTION, store, "drafts_from")
	if not day:
		frappe.throw(
			_(
				"Choose a day in Only Orders Placed From on the Store Connection first. Orders placed before that day stay as Store Orders."
			),
			frappe.ValidationError,
		)
	return in_gmt(get_datetime(day))


def make_sales_order(name):
	"""One draft Sales Order for one waiting order. Returns the order's state afterwards.

	One that ERPNext refuses waits for a person, and never stops the orders after it."""
	if kind_of(frappe.db.get_value(ORDER, name, "external_instance")) == MEDUSA:
		# A Medusa store's order is one company's part of a Medusa order: its own folder makes it.
		from cetech_commerce_bridge.medusa.orders import make_sales_order as make_medusa_sales_order

		return make_medusa_sales_order(name)
	return make_or_hand_over(
		lambda: _make_sales_order(name),
		lambda reason: _set(frappe.get_doc(ORDER, name), NEEDS_A_PERSON, reason),
	)


def _make_sales_order(name):
	order = frappe.get_doc(ORDER, name)
	if order.sales_order or order.intake_state not in (WAITING, NEEDS_A_PERSON):
		return "skipped"
	if was_set_aside(order):
		# It could not be kept whole, so there is nothing to make a draft from. The reason stays.
		return NEEDS_A_PERSON
	if order.store_status == FAILED and order.date_paid and not order.payment_checked_on:
		order.payment_problem = 1
		return _set(order, NEEDS_A_PERSON, failed_after_it_was_paid(order.transaction_id))
	if order.store_status in NOT_PAID_YET:
		return _set(
			order,
			WAITING,
			_("The store has not been paid for this order yet ({0}).").format(order.store_status),
		)
	if waits_for_its_money(order.store_status, order.date_paid):
		return _set(order, WAITING, money_not_seen_words(order))
	if order.store_status in WITHDRAWN:
		return _set(order, NOT_FOR_ERPNEXT, None)
	if order.details_erased_on:
		return _set(order, NEEDS_A_PERSON, erased_words())
	if order.store_status not in TO_MAKE:
		# A state another plugin added (a till's "in the kitchen", say): never dropped unseen.
		return _set(
			order,
			NEEDS_A_PERSON,
			_(
				'The store marks this order "{0}", which the store app does not know. '
				"Check it at the store, make a Sales Order by hand if it is a sale for ERPNext, "
				"then press Dealt With by Hand."
			).format(order.store_status),
		)
	payment = None if order.payment_checked_on else payment_problem(order)
	order.payment_problem = 1 if payment else 0
	if payment:
		return _set(order, NEEDS_A_PERSON, payment)
	connection = store_values(order.external_instance)
	if not connection or not connection.order_company or not connection.order_warehouse:
		return _set(
			order,
			NEEDS_A_PERSON,
			_(
				"No Company for Orders or Warehouse for Order Lines is chosen for this store. A System Manager chooses them on the Store Connection: ask one."
			),
		)
	if problem := order_problem(order):
		return _set(order, NEEDS_A_PERSON, problem)
	record = json.loads(order.store_record or "{}")
	alone = only_a_charge(record)
	if alone and (reason := _why_not_booked_alone(order, alone, connection)):
		return _set(order, NEEDS_A_PERSON, reason)
	problems = []
	lines = [
		{
			"item_code": connection.fee_item,
			"item_name": charge.label,
			"description": charge.label,
			"qty": 1,
			"rate": charge.amount,
			"price_list_rate": charge.amount,
			"discount_percentage": 0,
		}
		for charge in alone
	]
	# How the goods of each line go, for its Delivery Date.
	ways = [None] * len(lines)
	for line in record.get("line_items") or []:
		item, pack, unit = _line_as_sold(order.external_instance, line)
		quantity = flt(line.get("quantity"))
		if not item or quantity <= 0:
			problems.append(_why_no_item(order.external_instance, line))
			continue
		if another := _another_seller(line, connection.order_company):
			problems.append(another)
			continue
		# In the unit a person wrote for it (one box, at the price of the box), else in pieces.
		units = quantity if unit else quantity * (flt(pack) or 1)
		rate = flt(line.get("total")) / units
		lines.append(
			{
				"item_code": item,
				"qty": units,
				**({"uom": unit, "conversion_factor": pack} if unit else {}),
				"rate": rate,
				"price_list_rate": rate,
				"discount_percentage": 0,
			}
		)
		ways.append(delivery.line_record(line).get("fulfilment_choice"))
	taxes = []
	for charge in charges_of(order, record, connection):
		if not charge.account:
			problems.append(no_account_words(charge, connection, order.currency))
			continue
		taxes.append(
			{
				"charge_type": "Actual",
				"account_head": charge.account,
				"description": charge.label,
				"tax_amount": charge.amount,
			}
		)
	if problems or not lines:
		return _set(order, NEEDS_A_PERSON, " ".join(problems) or _("The order has no lines."))

	customer = _customer(order, record)
	billing = order_addresses.keep(customer, record.get("billing") or {}, "Billing", order)
	shipping = order_addresses.keep(customer, record.get("shipping") or {}, "Shipping", order) or billing
	day = getdate(order.date_created or now_datetime())
	# The last day that the shop promised the customer, for each line by how it goes.
	days = promise.days_for(order.external_instance, record, ways, day)
	price_list = connection.order_price_list or frappe.db.get_single_value(
		"Selling Settings", "selling_price_list"
	)
	sales_order = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"company": connection.order_company,
			"customer": customer,
			"transaction_date": day,
			"delivery_date": max(days, default=day),
			"currency": order.currency,
			"selling_price_list": price_list,
			"ignore_pricing_rule": 1,
			"disable_rounded_total": 1,
			# A charge on its own: nothing leaves a shelf for it.
			"skip_delivery_note": 1 if alone else 0,
			"set_warehouse": connection.order_warehouse,
			"customer_address": billing,
			"shipping_address_name": shipping,
			"po_no": _("Store order {0}").format(order.order_number)[:140],
			"po_date": day,
			"items": [
				{**line, "warehouse": connection.order_warehouse, "delivery_date": due}
				for line, due in zip(lines, days, strict=True)
			],
			"taxes": taxes,
			**market_tax(connection, order, taxes),
		}
	)
	# The market's Sales Region on the order, each line and each delivery and tax row (regions.py).
	tag_draft(sales_order, connection.sales_region)
	# Where the customer placed the order: the connection's Sales Channel (channels.py).
	tag_channel(sales_order, connection.get("sales_channel"))
	# The platform and its own order number (order_tags.py, Frank 20 Dec 2026).
	tag_order(sales_order, platform_for_kind(kind_of(order.external_instance)), order.order_number)
	_cost_center(sales_order, connection.order_cost_center)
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
	_cost_center(sales_order, connection.order_cost_center)
	sales_order.save()
	order_rounding.to_the_shops_total(sales_order, order, lines)
	_tell_sales_order(sales_order, order, record)
	differs = abs(flt(sales_order.grand_total) - flt(order.total)) > 0.005
	order.sales_order = sales_order.name
	order.customer = customer
	order.erpnext_total = sales_order.grand_total
	if differs:
		return _set(
			order,
			NEEDS_A_PERSON,
			_(
				"The Sales Order's total is {0}; the store accepted {1}. The store's total is not changed: check the Sales Order before submitting it."
			).format(money(sales_order.grand_total, order.currency), money(order.total, order.currency)),
		)
	return _set(order, MADE, None)


def delivery_fee_label():
	"""What the delivery fee is called on a Sales Order: its parts find it by this name (``order_parts.py``)."""
	return _("Delivery, as charged by the store")


def charges_of(order, record, settings):
	"""What the shop charged beside the goods: the delivery, each fee a plugin of the shop added, and the
	tax. Each has ``amount``, ``label``, ``box`` (the setting that names its account) and ``account``."""
	found = []
	if not only_a_charge(record):
		found.append((order.shipping_total, "delivery_account", delivery_fee_label()))
		found += [(charge.amount, "fee_account", charge.label) for charge in _fees(record)]
	found.append((order.total_tax, "tax_account", _("Tax, as charged by the store")))
	return [
		frappe._dict(amount=flt(amount), box=box, label=label, account=settings.get(box))
		for amount, box, label in found
		if flt(amount) != 0
	]


def _fees(record):
	"""Each fee a plugin of the shop added to the order, with its ``label`` and ``amount``; none of 0."""
	return _charges_in(record.get("fee_lines"), "name", _("A fee the shop added"))


def _charges_in(lines, title, otherwise):
	named = [
		(" ".join(strip_html(str(line.get(title) or "")).split())[:140], flt(line.get("total")))
		for line in lines or []
	]
	return [frappe._dict(label=name or otherwise, amount=amount) for name, amount in named if amount]


def only_a_charge(record):
	"""The charges of an order that holds no goods, or an empty list for every other order.

	A delivery fee that is agreed after the goods were ordered comes as an order of its own: a fee or a
	delivery line, and no product. It is booked like a service: a Sales Order for the Item chosen under
	Item for a Charge on Its Own, with nothing to deliver, its payment and its invoice (docs/ORDERS.md)."""
	if record.get("line_items"):
		return []
	return _charges_in(record.get("shipping_lines"), "method_title", _("Delivery")) + _fees(record)


def charge_words(charges, currency):
	return _("This order holds no goods, only a charge: {0}.").format(
		", ".join(f"{charge.label} ({money(charge.amount, currency)})" for charge in charges)
	)


def _why_not_booked_alone(order, charges, settings):
	"""Why an order that holds only a charge can't become a draft Sales Order, or None."""
	said = charge_words(charges, order.currency)
	if any(charge.amount < 0 for charge in charges):
		return " ".join(
			(said, _("One of them is a discount. Book it by hand, then press Dealt With by Hand."))
		)
	if not settings.fee_item:
		return " ".join((said, no_fee_item_words(settings)))
	return None


def no_fee_item_words(settings, may_choose=False):
	doctype, name = place_of(settings)
	words = (
		_("Choose the Item it is booked under in {0} on {1}, and save.")
		if may_choose
		else _("A System Manager chooses the Item it is booked under in {0} on {1}: ask one.")
	)
	return words.format(
		_(frappe.get_meta(doctype).get_label("fee_item")),
		_("the market {0}").format(name) if doctype == MARKET else _("the Store Connection"),
	)


def place_of(settings):
	"""``(doctype, name)`` of the record that holds the accounts for a shop's orders."""
	return (MARKET, settings.market) if settings.get("market") else (CONNECTION, settings.name)


def no_account_words(charge, settings, currency, may_choose=False):
	doctype, name = place_of(settings)
	words = (
		_("{0} of {1} has no account yet. Choose one under {2} on {3}, and save.")
		if may_choose
		else _("{0} of {1} has no account yet. A System Manager chooses one under {2} on {3}: ask one.")
	)
	return words.format(
		charge.label,
		money(charge.amount, currency),
		_(frappe.get_meta(doctype).get_label(charge.box)),
		_("the market {0}").format(name) if doctype == MARKET else _("the Store Connection"),
	)


def _cost_center(sales_order, cost_center):
	"""Each line's Item's shop or business cost centre; the store's cost centre for orders on a line
	whose Item names none, and on the order and its delivery and tax rows (channels.py)."""
	line_cost_centres(sales_order, cost_center)


def _delivery_method(record):
	"""How the order is to reach the customer: the store's names of its delivery lines, or None."""
	if only_a_charge(record):
		return None
	titles = []
	for line in record.get("shipping_lines") or []:
		title = " ".join(str(line.get("method_title") or line.get("method_id") or "").split())
		if title and title not in titles:
			titles.append(title)
	return ", ".join(titles)[:140] or None


def _customer_note(record):
	"""What the customer wrote at the store's checkout, trimmed, or None."""
	note = str(record.get("customer_note") or "").replace("\r\n", "\n").strip()
	return note[:NOTE_LENGTH].strip() or None


def _tell_sales_order(sales_order, order, record):
	"""Say on the draft Sales Order, as a comment, how it was paid, how it is to be delivered and
	what the customer wrote, when the store says any of them. Nothing else of the Sales Order is
	touched."""
	# An order read before these were kept has them in the store's record only.
	order.delivery_method = order.delivery_method or _delivery_method(record)
	order.customer_note = order.customer_note or _customer_note(record)
	parts = []
	if sold_at_the_till(record):
		parts.append(_("sold at the shop's till, so the customer already has the goods"))
	if order.delivery_method:
		parts.append(_("delivery method {0}").format(escape_html(order.delivery_method)))
	if order.customer_note:
		note = escape_html(order.customer_note).replace("\n", "<br>")
		parts.append(_('the customer\'s note "{0}"').format(note))
	if payment := _payment_words(order):
		parts.append(payment)
	if mistyped := customer_details.mistyped_words(record):
		parts.append(escape_html(mistyped))
	if parts:
		sales_order.add_comment("Comment", _("From the store: {0}.").format("; ".join(parts)))
	delivery.tell_sales_order(sales_order, order, record)
	# Which product the customer collects, where the rest of the order is delivered.
	both_ways.write_on_sales_order(sales_order, order)


def _payment_words(order):
	"""How the shop says the order is paid for, with the reference the shop holds for the payment:
	a payment service's own, or the one a person typed when they had seen the money."""
	how = escape_html(order.payment_method_title or order.payment_method or "")
	reference = escape_html(order.transaction_id or "")
	if how and reference:
		return _("payment method {0}, payment reference {1}").format(how, reference)
	if how:
		return _("payment method {0}, no payment reference").format(how)
	if reference:
		return _("payment reference {0}").format(reference)
	return None


# Payments
# --------


def payment_problem(order):
	"""Why this order's payment needs a person to check it, or None."""
	if flt(order.refunded_total) > 0:
		return _(
			"The store refunded {0} of this order. Check what is still to be sent, then press The payment is right."
		).format(money(order.refunded_total, order.currency))
	if not order.transaction_id:
		if _through_a_payment_service(order):
			return _(
				"The store says this order was paid with {0}, but it holds no payment reference. Check the payment in Paystack, then press The payment is right."
			).format(order.payment_method_title or order.payment_method)
		return None
	other = frappe.db.get_value(
		ORDER,
		{"transaction_id": order.transaction_id, "name": ("!=", order.name)},
		["order_number", "external_instance", "store_name"],
		as_dict=True,
	)
	if other:
		other = order_and_shop(other, order.external_instance)
		if not _through_a_payment_service(order):
			# A reference the shop's staff typed, for a transfer or Mobile Money they confirmed by hand.
			return _(
				"The payment reference {0} is also on store order {1}. One payment never counts for two orders: look where the money came in, then press The payment is right."
			).format(order.transaction_id, other)
		return _(
			"The payment reference {0} is also on store order {1}. One payment never counts for two orders: check it in Paystack, then press The payment is right."
		).format(order.transaction_id, other)
	if stands_against(order):
		return _("{0} Check it in Paystack, then press The payment is right.").format(order.paystack_note)
	if order.held_payment and order.held_payment == order.transaction_id:
		return _(
			"The shop had put this order on hold although a payment arrived (payment reference {0}): too little was paid, or in another currency. Compare what Paystack took with the order's total of {1}, and read the order's notes at the shop. When all of it is paid, press The payment is right."
		).format(order.transaction_id, money(order.total, order.currency))
	return None


@frappe.whitelist(methods=["POST"])
def accept_payment(name, note):
	"""A Sales Manager has checked this order's payment. The next Make draft Sales Orders goes on."""
	_check(READERS)
	note = " ".join(str(note or "").split())[:500]
	if not note:
		frappe.throw(_("Say what was checked, in a few words."), frappe.ValidationError)
	order = frappe.get_doc(ORDER, name)
	if not order.payment_problem:
		frappe.throw(_("This order's payment has nothing to check."), frappe.ValidationError)
	if order.intake_state == DEALT_WITH:
		# Nothing is made from an order a person dealt with by hand: it does not go back to work.
		frappe.throw(
			_("This order was dealt with by hand, so nothing is left to check on it. Nothing was changed."),
			frappe.ValidationError,
		)
	order.payment_problem = 0
	order.payment_checked_by = frappe.session.user
	order.payment_checked_on = now_datetime()
	order.payment_check_note = note
	return _set(order, MADE if order.sales_order else WAITING, None)


@frappe.whitelist(methods=["POST"])
def deal_with(name, note):
	"""A Sales Manager has dealt with an order that waited for a person. Nothing is made from it."""
	_check(READERS)
	note = _what_was_done(note)
	order = frappe.get_doc(ORDER, name)
	if order.intake_state != NEEDS_A_PERSON:
		frappe.throw(
			_("Only an order that waits for a person can be marked as dealt with."), frappe.ValidationError
		)
	return _deal_with(order, note)


MOST_DEALT_WITH_AT_ONCE = 500


@frappe.whitelist(methods=["POST"])
def deal_with_many(names, note):
	"""Dealt With by Hand for many ticked orders at once, with one note. Returns counts.

	An order that does not wait for a person is left as it was and counted, never refused.
	"""
	_check(READERS)
	if isinstance(names, str):
		names = frappe.parse_json(names) if names.strip().startswith("[") else [names]
	names = list(dict.fromkeys(str(name) for name in names or [] if name))
	if not names:
		frappe.throw(_("Tick the store orders first."), frappe.ValidationError)
	if len(names) > MOST_DEALT_WITH_AT_ONCE:
		frappe.throw(
			_(
				"{0} store orders are ticked. At most {1} can be marked at once: tick fewer, and mark the rest after."
			).format(len(names), MOST_DEALT_WITH_AT_ONCE),
			frappe.ValidationError,
		)
	note = _what_was_done(note)
	counts = {"marked": 0, "skipped": 0}
	for name in names:
		if frappe.db.get_value(ORDER, name, "intake_state") != NEEDS_A_PERSON:
			counts["skipped"] += 1
			continue
		_deal_with(frappe.get_doc(ORDER, name), note)
		counts["marked"] += 1
	return counts


def _what_was_done(note):
	note = " ".join(str(note or "").split())[:500]
	if not note:
		frappe.throw(_("Say what was done, in a few words."), frappe.ValidationError)
	return note


def _deal_with(order, note):
	order.payment_problem = 0
	order.dealt_with_by = frappe.session.user
	order.dealt_with_on = now_datetime()
	order.dealt_with_note = note
	# What Needs a Person said stays on the order, so it can be seen what was dealt with.
	return _set(order, DEALT_WITH, order.problem)


def _refunded(record):
	return round(sum(abs(flt(refund.get("total"))) for refund in record.get("refunds") or []), 2)


# Lines and customers
# ---------


def _line_item(store, line):
	"""(ERPNext Item, pack size) for one order line: how many of the Item's own unit one of it is."""
	return _line_as_sold(store, line)[:2]


def _line_as_sold(store, line):
	"""(ERPNext Item, pack size, UOM or None) for one order line, through the store number the PIM keeps,
	the store's number on the connection or in an Item Code (`_numbered_item`), or its SKU. The UOM is the
	one a person wrote beside the number on the connection (`sold_in`)."""
	for number, entity in ((line.get("variation_id"), "variation"), (line.get("product_id"), "product")):
		if not number:
			continue
		mapping = frappe.db.get_value(
			MAPPING,
			{"external_instance": store, "external_entity_type": entity, "external_id": str(number)},
			["internal_doctype", "internal_name"],
			as_dict=True,
		)
		if mapping:
			item, pack, _model = item_of(mapping.internal_doctype, mapping.internal_name)
			if item:
				return item, pack, None
	item, pack, _company, unit = _item_beyond_the_pim(store, line)
	return item, pack, unit


def _item_beyond_the_pim(store, line):
	"""``(Item, pack size, Company, UOM)`` where the PIM keeps no number: the store's number, or the SKU. The
	company as in ``_sku_of``, the UOM as in ``sold_in``."""
	item, other = _numbered_item(store, line)
	if item or other:
		unit, pieces = sold_in(store, line)
		if unit and not pieces:
			# The Item lost the unit: how much one of it is, nobody knows any more (`_why_no_item`).
			return None, 1, None, None
		return item, pieces, None, unit
	return *_sku_of(line), None


def sold_in(store, line):
	"""``(UOM, how many of the Item's own unit are in one)`` that a person wrote beside the shop's number on
	the connection, ``(None, 1)`` where they wrote none, ``(UOM, None)`` where the Item has it no more.

	A shop may sell a box of 400 nails while ERPNext counts nails: without this, an order for one box
	took one nail from the stock (31 Dec 2026)."""
	row = _row_of(store, _number_of(line))
	if not row or not row.unit or row.unit == frappe.db.get_value("Item", row.item, "stock_uom"):
		return None, 1
	return row.unit, pieces_in(row.item, row.unit)


def pieces_in(item, unit):
	"""How many of the Item's own unit are in one ``unit``, by the units of the Item, or of its template as
	ERPNext reads them; None where neither has it. Never ERPNext's general list of units: a Box there is
	not this product's box."""
	own, template = frappe.db.get_value("Item", item, ["stock_uom", "variant_of"]) or (None, None)
	if unit == own:
		return 1
	for parent in (item, template):
		if parent and (
			pieces := flt(
				frappe.db.get_value(
					"UOM Conversion Detail",
					{"parent": parent, "parenttype": "Item", "uom": unit},
					"conversion_factor",
				)
			)
		):
			return pieces
	return None


def units_of(item):
	"""The names of the units an Item has: its own first, then its others and those of its template."""
	own, template = frappe.db.get_value("Item", item, ["stock_uom", "variant_of"])
	others = frappe.get_all(
		"UOM Conversion Detail",
		filters={"parent": ("in", [item, template or item]), "parenttype": "Item", "uom": ("!=", own)},
		pluck="uom",
		order_by="conversion_factor asc",
	)
	return list(dict.fromkeys([own, *others]))


def _number_of(line):
	return cint(line.get("variation_id")) or cint(line.get("product_id"))


def _row_of(store, number):
	"""The row of Shop Products under Another Item Code with this number of the shop, or None."""
	if number <= 0:
		return None
	return frappe.db.get_value(
		"Bridge Shop Number",
		{"parent": store, "parenttype": CONNECTION, "shop_number": number},
		["item", "unit"],
		as_dict=True,
	)


def _sku_of(line):
	"""``(ERPNext Item, units of it, Company)`` for a line's SKU, read as at a Medusa store
	(medusa/packs.py): an Item Code, a PIM code, a pack's code, and last a company's own SKU for an
	item (PIM D73), the only one that names a company."""
	from cetech_commerce_bridge.medusa.packs import sold_as

	return sold_as((line.get("sku") or "").strip())


def _another_seller(line, company):
	"""Why a line waits for a person: its SKU is another company's than the one whose books this
	shop's orders are in. Its number at the shop may have found the Item, which is the same goods."""
	whose = _sku_of(line)[2]
	if not whose or whose == company:
		return None
	return _(
		"The line {0} carries the SKU {1}, which is the SKU of {2} for this item, but this shop's orders are in the books of {3}. Check who sold it. If it is a sale for ERPNext, make its Sales Order by hand, then press Dealt With by Hand."
	).format(line.get("name"), line.get("sku"), whose, company)


# Behind a store's number in an Item Code, where the plain number already belonged to other goods.
WEB = "-WEB"


def _numbered_item(store, line):
	"""``(Item, None)`` by the line's product number at the store, ``(None, None)`` where the number
	says nothing, or ``(None, (Item, Item))`` where the number and the SKU lead to different Items.

	First the connection's Shop Products under Another Item Code, a person's own word. Then, only up
	to the number a person wrote in Item Codes Are This Shop's Product Numbers, up to (0 is off), the
	Item with that number as its code: a store may keep a word as SKU, sends a choice without a SKU
	with its parent's, and may have used another product's number. The Item with -WEB goes before the
	plain number: it was made because the plain one is something else.

	Goods may have been brought in twice, and the stock may stand on the Item under the SKU. So where
	that is another Item that can be sold, nothing is chosen here: the order waits for a person.
	A choice is looked for by its own number alone, never by its parent's, whose Item is the template.
	"""
	number = _number_of(line)
	if number <= 0:
		return None, None
	if row := _row_of(store, number):
		return row.item, None
	if number > cint(frappe.db.get_value(CONNECTION, store, "shop_numbers_up_to")):
		return None, None
	if frappe.db.exists("Item", f"{number}{WEB}"):
		return f"{number}{WEB}", None
	numbered = frappe.db.get_value("Item", str(number), ["name", "has_variants"], as_dict=True)
	if not numbered:
		return None, None
	sku = (line.get("sku") or "").strip()
	of_the_sku = sku and frappe.db.get_value("Item", sku, ["name", "has_variants", "disabled"], as_dict=True)
	if of_the_sku and of_the_sku.name != numbered.name:
		if numbered.has_variants:
			return None, None
		if not (of_the_sku.has_variants or of_the_sku.disabled):
			return None, (numbered.name, of_the_sku.name)
	return numbered.name, None


def _why_no_item(store, line):
	"""Why the order waits for a person because of this line's product."""
	_item, two = _numbered_item(store, line)
	if two:
		return _(
			"The line {0} may be Item {1} (its number at the shop) or Item {2} (its SKU). Look which one it is; a System Manager then writes it on the Store Connection, tab Orders, under Shop Products under Another Item Code."
		).format(line.get("name"), *two)
	unit, pieces = sold_in(store, line)
	if _item and unit and not pieces:
		return _(
			"The line {0} is sold in {1}, and Item {2} has no unit {1} any more. Whoever may change Items adds it there, under Units of Measure, with how many are in one. Then press Make draft Sales Orders again."
		).format(line.get("name"), unit, _item)
	return _("No ERPNext Item for the line {0} (SKU {1}).").format(line.get("name"), line.get("sku") or "-")


def _customer(order, record):
	"""The ERPNext Customer for this order.

	By the store's customer number, when the store app keeps it for this store with a Customer that
	still exists; else by email (an ERPNext Contact linked to a Customer); else a Customer is made,
	with a Contact. The number is then kept with the Customer used. A guest (no number) is found by
	email only. When the number and the email point to different Customers, the number wins: a
	customer may change their email at the store, not their number.
	"""
	# An order read before 0.11 has no number of its own yet: it is in the store's record.
	number = order.store_customer_id or _customer_number(record.get("customer_id"))
	order.store_customer_id = number
	customer = _kept_customer(order.external_instance, number) if number else None
	customer = customer or _customer_by_email(order.customer_email) or _new_customer(order, record)
	if number:
		_keep_customer(order, number, customer)
	# Wholesale: the Customer Group paired with the B2BKing group the store gave the order (off by default).
	apply_store_group(order, record, customer)
	return customer


def _customer_number(value):
	"""The store's customer number, or None for a guest (WooCommerce gives a guest 0)."""
	number = str(value or "").strip()
	return None if number in ("", "0") else number


def _kept_customer(store, number):
	customer = frappe.db.get_value(
		STORE_CUSTOMER, {"external_instance": store, "store_customer_id": number}, "customer"
	)
	return customer if customer and frappe.db.exists("Customer", customer) else None


def _keep_customer(order, number, customer):
	"""Keep, or bring up to date, which Customer this store's customer number belongs to."""
	name = frappe.db.get_value(
		STORE_CUSTOMER, {"external_instance": order.external_instance, "store_customer_id": number}
	)
	values = {
		# No name here: the ERPNext Customer holds it, and the store app keeps no second copy.
		"title": _("Customer {0}").format(number)[:140],
		"customer": customer,
		"last_used_on": now_datetime(),
		"last_store_order": order.name,
	}
	if name:
		doc = frappe.get_doc(STORE_CUSTOMER, name)
		doc.update(values)
		doc.flags.from_orders = True
		doc.save(ignore_permissions=True)
		return
	doc = frappe.get_doc(
		{
			"doctype": STORE_CUSTOMER,
			**values,
			"external_instance": order.external_instance,
			"store_customer_id": number,
			"first_used_on": values["last_used_on"],
		}
	)
	name = f"{order.external_instance}-c-{number}"
	doc.flags.from_orders = True
	doc.insert(ignore_permissions=True, set_name=name)


def _customer_by_email(email):
	if not email:
		return None
	found = frappe.db.sql(
		"""select link.link_name from `tabContact Email` email
		join `tabDynamic Link` link on link.parent = email.parent and link.parenttype = 'Contact'
		where email.email_id = %s and link.link_doctype = 'Customer' limit 1""",
		email,
	)
	return found[0][0] if found else None


def _new_customer(order, record):
	"""A new ERPNext Customer for this order, with a Contact holding its email and phone."""
	email = order.customer_email
	billing = record.get("billing") or {}
	company = (billing.get("company") or "").strip()
	customer = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": customer_details.name(
				company or order.customer_name, customer_details.CUSTOMER_NAME
			)
			or email
			or _("Store customer"),
			"customer_type": "Company" if company else "Individual",
			"customer_group": _default("customer_group", "Customer Group"),
			"territory": _default("territory", "Territory"),
		}
	)
	customer.flags.ignore_permissions = True
	customer.insert()
	named = (billing.get("first_name"), billing.get("last_name"))
	person = named if any(named) else order.customer_name
	contact = customer_details.contact(customer.name, person, email, order.customer_phone)
	frappe.get_doc(contact).insert(ignore_permissions=True)
	return customer.name


def _default(field, doctype):
	chosen = frappe.db.get_single_value("Selling Settings", field)
	if chosen:
		return chosen
	return frappe.db.get_value(doctype, {"is_group": 0}, "name", order_by="creation asc")


# Inside
# ------


def money(amount, currency=None):
	"""An amount as people read money: two figures after the point, and its currency when known."""
	return " ".join(part for part in (f"{flt(amount):.2f}", currency or "") if part)


def _set(order, state, problem):
	order.intake_state = state
	order.problem = problem
	order.flags.from_orders = True
	order.save(ignore_permissions=True)
	return state


def _person(billing):
	name = " ".join(part for part in (billing.get("first_name"), billing.get("last_name")) if part).strip()
	return (name or billing.get("company") or billing.get("email") or "").strip()[:140]


def _when(value):
	if not value:
		return None
	try:
		return get_datetime(str(value).replace("T", " ")[:19])
	except Exception:
		return None


def _note(store, text, until, commit):
	values = {"last_orders_note": text, "last_orders_on": now_datetime()}
	if until:
		values["orders_read_until"] = until
	round_notes.write(store, values, commit)


def _check(roles):
	user = frappe.session.user
	if user != "Administrator" and not (roles & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a Sales Manager."), frappe.PermissionError)


def _erpnext_reads_items():
	"""Stop with plain words, before anything is made, when ERPNext would refuse this login halfway.

	The store app lets a Sales Manager press Make its draft Sales Order. Filling in the order's lines
	goes through ERPNext's own item details, which only a login that may read Items gets. ERPNext
	gives that to Sales User, not to Sales Manager, so a login with Sales Manager alone saw ERPNext's
	"No permission for Item" with no word on what to do.
	"""
	if not frappe.has_permission("Item", "read"):
		frappe.throw(
			_(
				"ERPNext does not let your login read Items, so no draft Sales Order was made. Ask whoever looks after ERPNext logins to give yours the Sales User role as well, then press the button again."
			),
			frappe.PermissionError,
		)
