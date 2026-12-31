# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order the customer collects: Ready to Collect, its last day, and the hand-over (D79).

**Ready to Collect is a press by a person**, on the store order of a pick-up order, once the goods
are packed and set aside. It is offered only when both of these hold:

- the shop's own record of the order says the customer collects all of it. A WooCommerce order
  says so through the Delivery Engine's details (``store_pickup`` for every group), or, without the
  engine, through WooCommerce's own pick-up methods on every shipping line. A Medusa order names
  only its shipping options. What each of them is, the shop itself says: it keeps an option in a
  set for pick-up or in one for delivery, and that is read with the order (``medusa/orders.py``).
  Where a delivery set-up of that shop that a person has checked (``delivery_setup.py``) names the
  option, the set-up's word stands before the shop's. An order that does not say is never guessed at:
  the press is not offered. **An order that goes both ways**, a part collected and the rest delivered,
  can be made ready for the part that is collected, where it is known which goods those are
  (``both_ways.py``). Ready, waiting and handed over are then said of that part, whatever became of the
  other one;
- its Sales Order is submitted, not closed or on hold, and not delivered in full. A draft holds no
  goods for the customer, so nothing is promised from it (``medusa/collection.py`` says why this
  matters for the stock figure).

Who may press: whoever may read the store order and may write its Sales Order in ERPNext. Nothing
here gives anyone a right they did not have.

The press writes who pressed and when. **The last day to collect** is said once, by whoever tells
the customer:

- for a WooCommerce order that the Delivery Engine handles, the engine keeps the day and its email
  names it. The store app counts none of its own there: it reads ``collect_by`` from the engine's
  answer to ``ready_for_collection`` and keeps that on the order (``keep_last_day``; CETECH-ERPNext
  issue 205). Until the engine has answered, and where it is not told at all, the order has no last
  day here;
- everywhere else (a Medusa store, a WooCommerce shop without the engine) the shop's delivery system
  gives none, so it is the day the order was made ready plus **Days Kept for Collection** from the
  shop's connection. That box starts empty, and empty means no last day: none is written and none is
  told to anyone.

**Not ready after all.** Whoever may press can take the press back, while not all of the order is
handed over and no shop was told (``not_ready_after_all``). A change still waiting on the send list
is taken back with it, and a new press later lists a change of its own. Once the shop was told, or
may have been, nothing is taken back anywhere: the shop may have told the customer, the store app
cannot undo that, and nothing is cancelled at a shop on a guess. The answer says so and what to do.

**The hand-over is the Delivery Note**, submitted at the counter, as for every order.

**Telling the shop**, each behind a tick that starts off, each through the send list:

- a Medusa store, under Tell the Store When an Order Is Ready to Collect (``medusa/collection.py``);
- the Delivery Engine of a WooCommerce shop, under Tell the Delivery Engine How Deliveries Go
  (``woocommerce/engine_progress.py``): ``ready_for_collection`` at the press, with ``processing``
  first where the shipment has not had it, and ``collected`` at the Delivery Note that hands over
  the last of it. A shop that does not record pick-ups has no shipment for the order: nothing is
  sent, and the change, a comment on the order and the order's page say so (``say_not_recorded``).

The store app sends the customer no message: the shop does, from what it is told.

**Nothing is done by a clock.** An order past its last day is named on Orders and Shops, and that
is all: nothing is cancelled and nothing goes back into stock until a person does it. An order made
ready whose Sales Order or Delivery Note is then cancelled gets a comment that says what to do at
the shop; nothing is cancelled there on a guess.

None of this can stop a Delivery Note or a Sales Order: what goes wrong in telling a shop is written
to the Error Log.
"""

import json
import re

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, format_date, getdate, now_datetime

from cetech_commerce_bridge import both_ways
from cetech_commerce_bridge.one_page import once_a_page
from cetech_commerce_bridge.store_kinds import CONNECTION, MEDUSA, kind_of

ORDER = "Bridge Store Order"
DAYS = "days_kept_for_collection"
MADE = "Made"
DEALT_WITH = "Dealt With by Hand"
# The states in which a store order's Sales Order is the one to hand over.
DELIVERABLE = (MADE, DEALT_WITH)
# How the Delivery Engine names an order the customer collects, and WooCommerce's own pick-up methods
# (its Local pickup, the older one, and the pick-up places of its block checkout).
STORE_PICKUP = "store_pickup"
WOOCOMMERCE_PICK_UPS = ("local_pickup", "legacy_local_pickup", "pickup_location")
PICK_UP = "Pick-up"
# On a delivery line of a Medusa order as the store app keeps it: the shop itself has this shipping
# option in a set that customers collect from.
SHOP_SAYS_PICK_UP = "cetech_pick_up"
SAVEPOINT = "bridge_collection"
# On the note that Not Ready After All leaves on an order (the note's own subject).
TAKEN_BACK = "not_ready_after_all"
# A day as the Delivery Engine writes it in ``collect_by``: 2027-01-31.
A_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
ROW_FIELDS = (
	"name",
	"external_instance",
	"store_order_id",
	"order_number",
	"sales_order",
	"intake_state",
	"ready_to_collect_on",
	"collect_by",
	"store_record",
)


# What the shop's record says
# ---------------------------


def is_pick_up(order):
	"""True only when the shop's own record of this order says the customer collects all of it."""
	record = _record(order)
	if not record:
		return False
	if kind_of(order.external_instance) == MEDUSA:
		return _medusa_pick_up(order.external_instance, record)
	return _woocommerce_pick_up(record)


def collected_part(order):
	"""What ``both_ways.of_order`` says of an order that goes both ways and whose collected goods are known;
	None for every other order."""
	both = both_ways.of_order(order)
	return both if both and both.told and both_ways.part(both, both_ways.COLLECT) else None


def _is_handed_over(sales_order, both):
	"""Whether the customer has what they collect: all of the order, or their part of it."""
	if both:
		return not both_ways.is_open(both, both_ways.COLLECT)
	return flt(sales_order.per_delivered) >= 100


def shop_names_the_day(order):
	"""True for an order whose last day to collect is the shop's delivery system's to say: a WooCommerce
	order that the Delivery Engine handles. The engine keeps the day and names it to the customer, so
	the store app counts none of its own for it (CETECH-ERPNext issue 205)."""
	if kind_of(order.external_instance) == MEDUSA:
		return False
	from cetech_commerce_bridge.woocommerce.delivery import fulfilment_choices

	return bool(fulfilment_choices(_record(order)))


def _record(order):
	try:
		record = json.loads(order.get("store_record") or "{}")
	except ValueError:
		return {}
	return record if isinstance(record, dict) else {}


def _woocommerce_pick_up(record):
	from cetech_commerce_bridge.woocommerce.delivery import fulfilment_choices

	choices = fulfilment_choices(record)
	if choices:
		return choices == [STORE_PICKUP]
	methods = [
		str(line.get("method_id") or "").split(":")[0]
		for line in record.get("shipping_lines") or []
		if isinstance(line, dict)
	]
	return bool(methods) and all(method in WOOCOMMERCE_PICK_UPS for method in methods)


def _medusa_pick_up(store, record):
	methods = [method for method in record.get("shipping_methods") or [] if isinstance(method, dict)]
	if not methods or not all(method.get("shipping_option_id") for method in methods):
		return False
	kinds = _kinds_of_choices(store)
	return all(
		kinds.get(str(method["shipping_option_id"]), {PICK_UP} if method.get(SHOP_SAYS_PICK_UP) else None)
		== {PICK_UP}
		for method in methods
	)


@once_a_page
def _kinds_of_choices(store):
	"""``{the shop's own number of a delivery choice: the kinds the set-ups that count give it}``."""
	from cetech_commerce_bridge import delivery_setup

	setups = delivery_setup.counting_setups(store)
	if not setups:
		return {}
	kinds = {}
	for row in frappe.get_all(
		delivery_setup.CHOICE,
		filters={
			"parent": ("in", setups),
			"parenttype": delivery_setup.SETUP,
			"shop_reference": ("is", "set"),
		},
		fields=["shop_reference", "kind"],
	):
		kinds.setdefault(row.shop_reference, set()).add(row.kind)
	return kinds


# Where an order stands
# ---------------------


def standing(order):
	"""Where a pick-up order stands, for its pages, or the collected part of an order that goes both ways.
	None for an order that is neither.

	``ready_on``, ``collect_by``, ``late`` (its last day has passed), ``waits`` (made ready and not
	handed over yet), ``take_back`` (and this login may say it is not ready after all), ``open`` (it
	can be made ready now), ``offer`` (and this login may press Ready to Collect), ``question`` (what is asked
	before that press counts) and ``words``.
	"""
	from cetech_commerce_bridge.woocommerce.orders import NOT_FOR_ERPNEXT

	ready_on = order.get("ready_to_collect_on")
	both = collected_part(order)
	if not ready_on and not both and not is_pick_up(order):
		return None
	found = {
		"ready_on": ready_on,
		"collect_by": order.get("collect_by"),
		"late": False,
		"waits": False,
		"take_back": False,
		"open": False,
		"offer": False,
		"question": None,
		"words": None,
	}
	sales_order = _sales_order(order)
	if ready_on:
		since = _day(ready_on)
		if not sales_order or sales_order.docstatus != 1 or sales_order.status == "Closed":
			found["words"] = _(
				"This order was marked ready to collect on {0}. Its Sales Order has since been cancelled or closed, so there is nothing to hand over. If the customer will not collect it, put the goods back and cancel the order at the shop by hand."
			).format(since)
		elif _is_handed_over(sales_order, both):
			found["words"] = _("It was ready to collect from {0} and has been handed over.").format(since)
		else:
			found["waits"] = True
			found["take_back"] = may_press(order)
			found["late"] = is_late(order.get("collect_by"))
			words = _waiting_words(order, since, order.get("collect_by"), found["late"])
			found["words"] = f"{both_ways.collected_words(both)} {words}" if both else words
		return found
	if order.get("intake_state") == NOT_FOR_ERPNEXT:
		# Cancelled at the shop before anything was made: nobody gets it ready, so nothing is said.
		return found
	why = _why_not_now(order, sales_order, both)
	what = both_ways.collected_words(both) if both else _("The customer collects this order.")
	then = None
	if not why:
		found["open"] = True
		if may_press(order):
			found["offer"] = True
			found["question"] = _ready_question(both)
			then = _("Once it is packed and set aside, press Ready to Collect.")
		else:
			then = _(
				"Once it is packed and set aside, someone with the Sales User or the Stock User role presses Ready to Collect."
			)
	elif not sales_order or sales_order.docstatus == 0:
		then = _("It can be marked ready to collect once its Sales Order is submitted.")
	if then:
		found["words"] = f"{what} {then}"
	return found


def _ready_question(both):
	if both:
		return _(
			"Is the part that the customer collects packed and set aside: {0}? Where the shop is told, it may tell the customer that it is ready."
		).format(both_ways.goods(both, both_ways.COLLECT, left=True))
	return _(
		"Is this order packed and set aside for the customer? Where the shop is told, it may tell the customer that the order is ready."
	)


def is_late(collect_by):
	"""True when the last day to collect has passed. An order with no last day is never late."""
	return bool(collect_by) and getdate(collect_by) < getdate()


def last_day(store, ready_on):
	"""The last day to collect for an order of this shop made ready then, or None when the shop keeps none.

	Counted by the store app, so only for an order whose shop's delivery system names no day of its own
	(``shop_names_the_day``)."""
	days = cint(frappe.db.get_value(CONNECTION, store, DAYS))
	if days <= 0:
		return None
	return add_days(getdate(ready_on), days)


def may_press(order):
	"""Whether this login may say that this order is ready: whoever sells it, or whoever packs it.

	The owner, 26 Dec 2026, asked whether the storekeeper who packed an order may press it too: "any
	of them should be able to do it" (D79 point 7). Whoever sells it reads the store order and may
	write its Sales Order. Whoever packs it is asked by ``packs``."""
	if not order.get("sales_order"):
		return False
	if frappe.has_permission(ORDER, "read", doc=order.name) and frappe.has_permission(
		"Sales Order", "write", doc=order.sales_order
	):
		return True
	return packs(order)


def packs(order):
	"""Whether this login packs this order: ERPNext lets it make Delivery Notes, and it reads the
	order's Sales Order. Stock staff, who may not read the store order itself: its customer's details
	and its payment stay closed to them, and they press on the Sales Order or on its Delivery Note."""
	sales_order = order.get("sales_order")
	return bool(
		sales_order
		and frappe.has_permission("Delivery Note", "create")
		and frappe.has_permission("Sales Order", "read", doc=sales_order)
	)


def _order_of_a_press(name, sales_order):
	"""The store order a press is for. Whoever packs names the order's Sales Order, which they read;
	the store order's own name is not given to them. Whoever may neither read the store order nor
	pack it is refused by Frappe's own check."""
	if not name and sales_order:
		if frappe.db.exists("Sales Order", sales_order) and frappe.has_permission(
			"Sales Order", "read", doc=sales_order
		):
			name = frappe.db.get_value(ORDER, {"sales_order": sales_order}, "name")
		if not name:
			frappe.throw(
				_("No order of a shop was found for this Sales Order, so nothing was changed."),
				frappe.ValidationError,
			)
	if not name:
		frappe.throw(_("Say which order this is for."), frappe.ValidationError)
	order = frappe.get_doc(ORDER, name)
	if not packs(order):
		order.check_permission("read")
	return order


def why_not(order, sales_order=None):
	"""Why this order cannot be marked ready to collect now, in words for the person, or None."""
	both = both_ways.of_order(order)
	if both and not both.told and order.get("sales_order"):
		return both_ways.not_told_words(both)
	if both and not both_ways.part(both, both_ways.COLLECT) and order.get("sales_order"):
		return _("The goods that the customer would collect are no longer on the Sales Order.")
	if not both and not is_pick_up(order):
		return _(
			"The shop's record of this order does not say that the customer collects all of it, so it cannot be marked ready to collect here. Deliver it as usual."
		)
	return _why_not_now(order, sales_order or _sales_order(order), both)


def _why_not_now(order, sales_order, both=None):
	if order.intake_state not in DELIVERABLE or not sales_order:
		return _("This order has no Sales Order yet. Make its Sales Order, check it and submit it first.")
	if sales_order.docstatus == 0:
		return _(
			"Its Sales Order is still a draft. Check it and submit it first: the goods are held for this customer only from then on."
		)
	if sales_order.docstatus != 1:
		return _("Its Sales Order was cancelled, so there is nothing to hand over.")
	if sales_order.status in ("On Hold", "Closed"):
		return _(
			"Its Sales Order is on hold or closed. Open the Sales Order and, under Status, choose Resume or Re-open first."
		)
	if both and _is_handed_over(sales_order, both):
		return _("The customer already has what they collect of this order.")
	if flt(sales_order.per_delivered) >= 100:
		return _("All of this order has already been handed over.")
	return None


# The press
# ---------


@frappe.whitelist(methods=["POST"])
def ready_to_collect(name=None, sales_order=None):
	"""Say that a pick-up order is packed and set aside. Returns ``{"ready_on", "collect_by", "message"}``.

	Writes who pressed, when and, where the store app counts it, the last day; tells the shop when its
	connection asks for it. It changes no Sales Order, no stock and no payment.

	``name``: the store order. ``sales_order``: in its place, the order's Sales Order, for whoever
	packs and may not read the store order (``packs``).
	"""
	order = _order_of_a_press(name, sales_order)
	name = order.name
	if order.ready_to_collect_on:
		frappe.throw(
			_("This order is already marked ready to collect, since {0}.").format(
				_day(order.ready_to_collect_on)
			),
			frappe.ValidationError,
		)
	if why := why_not(order):
		frappe.throw(why, frappe.ValidationError)
	if not may_press(order):
		frappe.throw(
			_(
				"Your login may neither change Sales Orders nor make Delivery Notes, so it cannot mark this order ready to collect. Ask someone with the Sales User or the Stock User role."
			),
			frappe.PermissionError,
		)
	# One press only, also when two people press at the same moment.
	if frappe.db.get_value(ORDER, name, "ready_to_collect_on", for_update=True):
		frappe.throw(_("This order is already marked ready to collect."), frappe.ValidationError)
	ready_on = now_datetime()
	from_the_shop = shop_names_the_day(order)
	collect_by = None if from_the_shop else last_day(order.external_instance, ready_on)
	frappe.db.set_value(
		ORDER,
		name,
		{
			"ready_to_collect_on": ready_on,
			"ready_to_collect_by": frappe.session.user,
			"collect_by": collect_by,
		},
		update_modified=False,
	)
	order.ready_to_collect_on, order.collect_by = ready_on, collect_by
	order.ready_to_collect_by = frappe.session.user
	both = collected_part(order)
	words = " ".join(
		filter(
			None,
			(
				_("Ready to collect."),
				both and both_ways.collected_words(both),
				_last_day_words(order, collect_by),
			),
		)
	)
	order.add_comment("Comment", frappe.utils.escape_html(words) if both else words)
	_safely(_tell_ready, order)
	return {
		"ready_on": str(ready_on),
		"collect_by": str(collect_by) if collect_by else None,
		"message": words,
	}


def _tell_ready(order):
	if kind_of(order.external_instance) == MEDUSA:
		from cetech_commerce_bridge.medusa import collection as medusa_collection

		return medusa_collection.tell_ready(order)
	from cetech_commerce_bridge.woocommerce import engine_progress

	return engine_progress.tell_collection(order, engine_progress.READY)


# Not ready after all
# -------------------


@frappe.whitelist(methods=["POST"])
def not_ready_after_all(name=None, sales_order=None):
	"""Take Ready to Collect back for an order that is not ready after all. Returns ``{"message"}``.

	Only while not all of it is handed over, and only while no shop was told. A change that waits on
	the send list is taken back with it. Once the shop was told, or may have been, this refuses in
	words that say so and what to do, and changes nothing here or at the shop. It changes no Sales
	Order, no stock and no payment.
	"""
	order = _order_of_a_press(name, sales_order)
	name = order.name
	if not order.ready_to_collect_on:
		frappe.throw(
			_("This order is not marked ready to collect, so there is nothing to take back."),
			frappe.ValidationError,
		)
	if not may_press(order):
		frappe.throw(
			_(
				"Your login may neither change Sales Orders nor make Delivery Notes, so it cannot take Ready to Collect back. Ask someone with the Sales User or the Stock User role."
			),
			frappe.PermissionError,
		)
	if _handed_over(order):
		frappe.throw(
			_("All of this order has already been handed over, so Ready to Collect cannot be taken back.")
			if not collected_part(order)
			else _("The customer already has what they collect, so Ready to Collect cannot be taken back."),
			frappe.ValidationError,
		)
	# One at a time, also when two people press at the same moment.
	ready_on = frappe.db.get_value(ORDER, name, "ready_to_collect_on", for_update=True)
	if not ready_on:
		frappe.throw(_("This order is no longer marked ready to collect."), frappe.ValidationError)
	medusa = kind_of(order.external_instance) == MEDUSA
	why = _(
		"Taken back: the order was not ready to collect after all, said before this change went to the shop."
	)
	tried = False
	if medusa:
		from cetech_commerce_bridge.medusa import collection as medusa_collection

		done = medusa_collection.take_back_ready(order, why)
	else:
		tried = _tried_in_part(order)
		done = _take_back_engine(order, "ready_for_collection", None, why)
	if done == "told":
		frappe.throw(_told_words(medusa), frappe.ValidationError, title=_("The shop was already told"))
	frappe.db.set_value(
		ORDER,
		name,
		{"ready_to_collect_on": None, "ready_to_collect_by": None, "collect_by": None},
		update_modified=False,
	)
	words = [
		_("This order is no longer marked ready to collect (it had been since {0}).").format(_day(ready_on))
	]
	if done:
		words.append(_("The shop had not been told yet, and it will not be."))
	else:
		words.append(_("No shop had been told."))
	if done and tried:
		words.append(
			_(
				"A try at telling the shop had failed before, so its shipment may have been moved part of the way: look at the order in WordPress."
			)
		)
	words.append(_("Press Ready to Collect again once it is packed and set aside."))
	words = " ".join(words)
	note = order.add_comment("Comment", words)
	# The day it was ready is gone from the order. The note keeps that it was taken back, by whom and
	# when, for the order's history (guided/orders.py).
	note.db_set("subject", TAKEN_BACK, update_modified=False)
	return {"message": words}


def taken_back(name):
	"""Each time somebody pressed Not Ready After All on this order: ``[(when, who)]``, oldest first."""
	return frappe.get_all(
		"Comment",
		filters={"reference_doctype": ORDER, "reference_name": name, "subject": TAKEN_BACK},
		fields=["creation", "owner"],
		order_by="creation asc",
		as_list=1,
	)


def _day(value):
	"""A day as every guided page writes it, 30 Dec 2026, whatever form the site gives its dates."""
	return format_date(getdate(value), "d MMM yyyy")


def _told_words(medusa):
	words = [
		_(
			"The shop was already told that this order is ready, or may have been, and it may have told the customer. So it cannot be taken back here. Nothing was changed at the shop, and the order still waits to be collected."
		),
		_(
			"Tell the customer that the order is not ready yet. Once it is ready, nothing more needs doing here."
		),
	]
	if medusa:
		words.append(
			_(
				"If it will not be collected at all, cancel its Sales Order: the store order then says what to do in Medusa."
			)
		)
	else:
		words.append(
			_(
				"If it will not be collected at all, cancel its Sales Order: the store order then says what to do in WordPress."
			)
		)
	return " ".join(words)


def _tried_in_part(order):
	"""True when a try at telling the Delivery Engine began and failed after it may have written: the
	change waits or stands for a person, was tried, and was not stopped before anything was sent."""
	from cetech_commerce_bridge.sending import NEEDS_ATTENTION, WILL_RETRY
	from cetech_commerce_bridge.woocommerce import engine_progress

	change = engine_progress.ready_change(order)
	return bool(
		change
		and change.status in (WILL_RETRY, NEEDS_ATTENTION)
		and cint(change.attempts)
		and change.last_error_code not in engine_progress.NOTHING_WRITTEN
	)


# What the shop's delivery system answered (woocommerce/engine_progress.py calls these)
# ------------------------------------------------------------------------------------


def keep_last_day(name, days):
	"""Keep the last day to collect as the shop's delivery system named it. Returns the day kept, or None.

	``days``: what the Delivery Engine said in ``collect_by`` for each pick-up shipment of the order,
	as it came. Of several days the earliest is kept. Nothing readable among them, or an order that is
	no longer marked ready, changes nothing: a day already kept is never taken away here.
	"""
	found = sorted(day for day in (_as_day(text) for text in days or []) if day)
	if not found or not name:
		return None
	order = frappe.db.get_value(ORDER, name, ["ready_to_collect_on", "collect_by"], as_dict=True)
	if not order or not order.ready_to_collect_on:
		return None
	day = found[0]
	if order.collect_by and getdate(order.collect_by) == day:
		return day
	frappe.db.set_value(ORDER, name, "collect_by", day, update_modified=False)
	frappe.get_doc(ORDER, name).add_comment(
		"Comment",
		_("The shop's delivery system says the last day to collect is {0}.").format(_day(day)),
	)
	return day


def say_not_recorded(name):
	"""Say on the order, once, that the shop was not told because it holds no pick-up shipment for it."""
	if not name or not frappe.db.exists(ORDER, name):
		return
	words = _not_recorded_words()
	said = frappe.get_all(
		"Comment",
		filters={"reference_doctype": ORDER, "reference_name": name, "comment_type": "Comment"},
		pluck="content",
	)
	if not any(words in (text or "") for text in said):
		frappe.get_doc(ORDER, name).add_comment("Comment", words)


def _not_recorded_words():
	return _(
		"The shop was not told that this order is ready: its Delivery Engine has no shipment for it, which is so when the shop does not record pick-ups. The shop sends the customer no message then. Tell the customer yourself that the order is ready."
	)


def _as_day(text):
	if not isinstance(text, str) or not A_DAY.fullmatch(text.strip()):
		return None
	try:
		return getdate(text.strip())
	except Exception:
		return None


# The lists
# ---------


def waiting():
	"""The orders made ready that still wait to be collected: the late ones first, the longest late
	first, then the others, the longest waiting first. Each has ``name``, ``ready_on``, ``collect_by``,
	``late`` and ``ask_the_shop`` (late by a day that the shop's delivery system named and may have
	moved since)."""
	from cetech_commerce_bridge.guided import came_back

	order = frappe.qb.DocType(ORDER)
	sales_order = frappe.qb.DocType("Sales Order")
	rows = (
		frappe.qb.from_(order)
		.join(sales_order)
		.on(sales_order.name == order.sales_order)
		.select(
			order.name,
			order.sales_order,
			order.ready_to_collect_on,
			order.collect_by,
			order.external_instance,
			order.store_record,
		)
		.where(order.ready_to_collect_on.isnotnull())
		.where(order.intake_state.isin(DELIVERABLE))
		.where(sales_order.docstatus == 1)
		.where(sales_order.per_delivered < 100)
		.where(sales_order.status != "Closed")
		.orderby(order.ready_to_collect_on)
		.run(as_dict=True)
	)
	# One that was collected and brought back waits for sales staff, not for the customer.
	back = came_back.undecided([row.sales_order for row in rows])
	rows = [row for row in rows if row.sales_order not in back]
	# Of an order that goes both ways the customer may have their part, while the rest still waits to be sent.
	rows = [row for row in rows if not (both := collected_part(row)) or not _is_handed_over(row, both)]
	found = [
		frappe._dict(
			name=row.name,
			ready_on=row.ready_to_collect_on,
			collect_by=row.collect_by,
			late=is_late(row.collect_by),
			ask_the_shop=False,
		)
		for row in rows
	]
	late = sorted((row for row in found if row.late), key=lambda row: getdate(row.collect_by))
	for row in late:
		row.ask_the_shop = _the_shop_may_keep_it_longer(row.name)
	return late + [row for row in found if not row.late]


# Hooks
# -----


def on_delivery_note_submit(doc, method=None):
	"""Delivery Note, on submit: an order made ready that is now handed over in full is told as collected."""
	for order in _ready_orders(_sales_orders(doc)):
		if _holds_what_is_collected(order, doc):
			_safely(_tell_collected, order, doc.name)


def on_delivery_note_cancel(doc, method=None):
	"""Delivery Note, on cancel: what it told is taken back if it has not gone, else a person is told."""
	for order in _ready_orders(_sales_orders(doc)):
		if _holds_what_is_collected(order, doc):
			_safely(_untell_collected, order, doc.name)


def _holds_what_is_collected(order, note):
	"""Whether goods that the customer collects are on this Delivery Note: false only for the parcel of an
	order that goes both ways."""
	both = both_ways.of_order(order)
	if not both or not both.told:
		return True
	rows = [row.get("so_detail") for row in note.get("items") or []]
	return both_ways.way_of_rows(both, rows) != both_ways.DELIVER


def on_sales_order_cancel(doc, method=None):
	"""Sales Order, on cancel: an order made ready is no longer to be collected. Nothing is cancelled at
	the shop on a guess: a person is told what to do there."""
	for order in _ready_orders([doc.name]):
		_safely(_order_cancelled, order, doc.name)


def _tell_collected(order, delivery_note):
	if not _handed_over(order):
		return None
	if kind_of(order.external_instance) == MEDUSA:
		from cetech_commerce_bridge.medusa import collection as medusa_collection

		return medusa_collection.tell_collected(order, delivery_note)
	from cetech_commerce_bridge.woocommerce import engine_progress

	return engine_progress.tell_collection(order, engine_progress.COLLECTED, delivery_note)


def _untell_collected(order, delivery_note):
	why = _("Taken back: the Delivery Note {0} was cancelled before this change went to the shop.").format(
		delivery_note
	)
	if kind_of(order.external_instance) == MEDUSA:
		from cetech_commerce_bridge.medusa import collection as medusa_collection

		done = medusa_collection.take_back_collected(order, delivery_note, why)
		where = _(
			"Medusa cannot take that back: look at the order there and decide with the customer what happens."
		)
	else:
		done = _take_back_engine(order, "collected", delivery_note, why)
		where = _("Put its shipment right in WordPress by hand.")
	if done == "told":
		frappe.get_doc(ORDER, order.name).add_comment(
			"Comment",
			_(
				"The Delivery Note {0} was cancelled after the shop was told, or may have been told, that this order was collected. {1}"
			).format(delivery_note, where),
		)
	return done


def _order_cancelled(order, sales_order):
	why = _("Taken back: the Sales Order {0} was cancelled before this change went to the shop.").format(
		sales_order
	)
	medusa = kind_of(order.external_instance) == MEDUSA
	if medusa:
		from cetech_commerce_bridge.medusa import collection as medusa_collection

		done = medusa_collection.take_back_ready(order, why)
	else:
		done = _take_back_engine(order, "ready_for_collection", None, why)
	words = _(
		"This order was marked ready to collect on {0}, and its Sales Order {1} has now been cancelled. Nothing was changed at the shop. If the customer will not collect it, put the goods back on the shelf and cancel the order at the shop by hand."
	).format(_day(order.ready_to_collect_on), sales_order)
	if done == "told" and medusa:
		words += " " + _(
			"The shop was told, or may have been told, that it is ready: in Medusa, cancel that fulfilment of the order first."
		)
	elif done == "told":
		words += " " + _(
			"The Delivery Engine was told, or may have been told, that it is ready: put its shipment right in WordPress."
		)
	frappe.get_doc(ORDER, order.name).add_comment("Comment", words)
	frappe.msgprint(words, title=_("An order that was ready to collect"), indicator="orange")
	return done


def _take_back_engine(order, target, delivery_note, why):
	from cetech_commerce_bridge.sending import (
		CANCELLED,
		CHANGE,
		NEEDS_ATTENTION,
		NOT_CONFIRMED,
		SENDING,
		SENT,
		WAITING,
		WILL_RETRY,
	)
	from cetech_commerce_bridge.woocommerce import engine_progress

	number = str(order.store_order_id or "").strip()
	# The newest: an order made ready a second time has a change for each press.
	change = frappe.db.get_value(
		CHANGE,
		{
			"external_instance": order.external_instance,
			"operation": engine_progress.OPERATION,
			"business_key": engine_progress.collection_key(number, target, delivery_note),
		},
		["name", "status", "nothing_told"],
		as_dict=True,
		for_update=True,
		order_by="creation desc",
	)
	if not change:
		return None
	if change.status in (WAITING, WILL_RETRY, NEEDS_ATTENTION):
		frappe.db.set_value(
			CHANGE,
			change.name,
			{
				"status": CANCELLED,
				"held_for": "",
				"next_attempt_after": None,
				# Taken back by the store app, not decided by a person: no one is named.
				"decided_by": None,
				"decided_on": now_datetime(),
				"decision_note": why,
			},
		)
		return CANCELLED
	if change.nothing_told:
		# Closed without a word to the shop: there is nothing to put right there.
		return None
	if change.status in (SENDING, SENT, NOT_CONFIRMED):
		return "told"
	return None


# Inside
# ------


def _last_day_words(order, collect_by):
	"""The sentence on the last day of an order made ready and not past it."""
	if collect_by:
		return _("The last day to collect is {0}.").format(_day(collect_by))
	if not shop_names_the_day(order):
		return _("This shop keeps no last day for collection.")
	from cetech_commerce_bridge.woocommerce import engine_progress

	told = engine_progress.told_ready(order)
	if told == engine_progress.NO_SHIPMENT:
		return _not_recorded_words()
	if told == engine_progress.TOLD:
		return _("The shop's delivery system named no last day to collect for this order.")
	if told or engine_progress.is_on(order.external_instance):
		return _(
			"The shop's delivery system sets the last day to collect: it is written here once the shop has answered."
		)
	return _(
		"The shop's delivery system sets the last day to collect. It is not known here, because the store app is not asked to tell this shop when an order is ready."
	)


def _waiting_words(order, since, collect_by, late):
	words = [_("Ready to collect since {0}.").format(since)]
	if not collect_by:
		words.append(_last_day_words(order, collect_by))
	elif late and shop_names_the_day(order):
		words.append(
			_(
				"Its last day to collect was {0}, as the shop's delivery system first said, and that day has passed. The shop may have agreed to keep the goods longer, which is not read here: ask the shop before putting the goods back. Nothing happens by itself: phone the customer, then decide what becomes of the order."
			).format(_day(collect_by))
		)
	elif late:
		words.append(
			_(
				"Its last day to collect was {0}, and that day has passed. Nothing happens by itself: phone the customer, then decide what becomes of the order."
			).format(_day(collect_by))
		)
	else:
		words.append(_("The last day to collect is {0}.").format(_day(collect_by)))
	words.append(_("When the customer comes, submit its Delivery Note: that is the hand-over."))
	return " ".join(words)


def _the_shop_may_keep_it_longer(name):
	"""True for an order whose last day the shop's delivery system named. That day is read once, with
	the engine's answer, and staff at the shop can move it later afterwards (CETECH-ERPNext issue
	205): the day kept here may then be the earlier one."""
	order = frappe.db.get_value(ORDER, name, ["external_instance", "store_record"], as_dict=True)
	return bool(order) and shop_names_the_day(order)


def _sales_order(order):
	if not order.get("sales_order"):
		return None
	return frappe.db.get_value(
		"Sales Order", order.sales_order, ["docstatus", "status", "per_delivered"], as_dict=True
	)


def _sales_orders(doc):
	found = []
	for row in doc.get("items") or []:
		if row.get("against_sales_order") and row.against_sales_order not in found:
			found.append(row.against_sales_order)
	return found


def _ready_orders(sales_orders):
	if not sales_orders:
		return []
	return frappe.get_all(
		ORDER,
		filters={"sales_order": ("in", sales_orders), "ready_to_collect_on": ("is", "set")},
		fields=list(ROW_FIELDS),
	)


def _handed_over(order):
	"""Whether the customer has all they collect of this order."""
	row = _sales_order(order)
	return bool(row and row.docstatus == 1 and _is_handed_over(row, collected_part(order)))


def _safely(function, order, *args):
	frappe.db.savepoint(SAVEPOINT)
	try:
		return function(order, *args)
	except Exception:
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.log_error(title=f"Bridge: telling the shop that {order.name} is collected")
		return None
