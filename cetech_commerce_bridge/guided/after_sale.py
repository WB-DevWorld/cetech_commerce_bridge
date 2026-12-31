# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer comes back about an order: cancel it, take goods back, send the same again, claim the
warranty, give part of the money back, or only a complaint.

Until 27 Dec 2026 the page of an order whose goods had left said "Nothing more needs doing", and a
person who had the customer on the phone found ERPNext's Create, Sales Return by themselves or not at
all. Nobody else could read why the goods came back, and broken goods were booked onto the shelf. So the
order's page asks two things, what the customer wants and in which words, and says who takes it from
there.

**No record of its own.** What the customer said is a comment on the Sales Order, which whoever opens
that order reads in ERPNext too. Its subject holds what a list needs: what was wanted, and how many
pieces of which line of which Delivery Note. What follows is what follows anyway:

- **cancel**, while nothing has left: ERPNext's own On Hold, by whoever may submit the Sales Order, so
  that nobody sends the goods. The order itself is cancelled at the shop, which the store app reads;
- **goods that come back** (money back, the same again, something else): ERPNext's own return against the
  Delivery Note, filled in with the pieces that were named, by whoever may make one. Afterwards sales
  staff say whether it is sent again (guided/came_back.py), and money goes back at the shop;
- **the warranty**: ERPNext's Warranty Claim, by whoever may make one;
- **part of the money back** and the goods stay: sales staff give it at the shop, and the order says so
  until the store app reads there that it went back;
- **a complaint or a question**: the words stay on the order. Nobody is told, and the page says so.

What is still open is worked out from the records each time: goods named here whose return is not booked
since, money the shop has not given back since, and a cancellation the shop has not said yet. Nothing here
gives anyone a right.
"""

import json
from html import unescape

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, getdate, nowdate, strip_html

from cetech_commerce_bridge import sold_by
from cetech_commerce_bridge.guided import addresses
from cetech_commerce_bridge.one_page import once_a_page
from cetech_commerce_bridge.woocommerce import admin_pages

SALES_ORDER = "Sales Order"
NOTE = "Delivery Note"
CLAIM = "Warranty Claim"
ORDER = "Bridge Store Order"

MARK = "cetech_came_back_about:"
CANCEL, MONEY, SAME, OTHER = "cancel", "money", "same", "other"
WARRANTY, KEEPS, WORDS = "warranty", "keeps", "words"
NOT_AFTER_ALL = "not_after_all"
GOODS = (MONEY, SAME, OTHER)
NAMES_GOODS = (*GOODS, WARRANTY)
FOR_MONEY = (MONEY, OTHER, KEEPS)
# These leave nothing open here: what follows is on a record of its own, or in the customer's own words.
LEAVES_NOTHING_OPEN = (WARRANTY, WORDS)

STOP_CASE, TAKE_CASE = "asked_to_cancel", "asked_to_bring_back"
MONEY_CASE = "asked_for_money"
CLAIM_CASE = "warranty_claim"
CASES = (STOP_CASE, TAKE_CASE, MONEY_CASE, CLAIM_CASE)
UNSETTLED = ("Open", "Work In Progress")
MOST_WORDS = 500
MOST_LOOKED_AT = 500
A_BIT = 0.0001


# What was said
# -------------


def says(sales_orders):
	"""``{sales order: [what a customer said about it, oldest first]}``: ``when``, ``who``, ``words`` (the
	whole sentence), ``wants``, ``lines`` ({line of a Delivery Note: pieces}), ``claims``, and ``refunded``,
	what the shop had given back by then."""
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
		fields=["reference_name", "creation", "comment_email", "owner", "content", "subject"],
		order_by="creation asc",
	):
		about = json.loads(row.subject[len(MARK) :])
		found.setdefault(row.reference_name, []).append(
			frappe._dict(
				when=row.creation,
				who=row.comment_email or row.owner,
				words=plain(row.content),
				wants=about.get("wants"),
				lines=about.get("lines") or {},
				claims=about.get("claims") or [],
				refunded=flt(about.get("refunded")),
			)
		)
	return found


def plain(content):
	"""The words of a comment as they were typed. A comment is kept as HTML, so what was typed was escaped."""
	return " ".join(unescape(strip_html(content or "")).split())


def money_went_back(order, say):
	"""Whether the shop gave money back since the customer said this. ``order``: ``refunded_total``."""
	return flt(order.refunded_total) > flt(say.refunded) + A_BIT


def still_open(said, returns, notes, order=None):
	"""The last thing a customer said that somebody still has to act on, or None: goods to take back, with
	the lines whose return is not booked since (``left``), part of the money to give back, or an order to
	cancel while nothing has left.

	``returns`` and ``notes``: the submitted returns and the Delivery Notes of the order, each with
	``name``, ``creation`` and, for a return, ``return_against``. ``order``: ``date_paid`` and
	``refunded_total`` of the store order, where money matters."""
	for say in reversed(said or []):
		if say.wants in LEAVES_NOTHING_OPEN:
			continue
		if say.wants == NOT_AFTER_ALL:
			return None
		if say.wants == CANCEL:
			return None if any(cint(note.docstatus) == 1 for note in notes) else say
		if say.wants == KEEPS:
			if order and order.date_paid and not money_went_back(order, say):
				return say
			continue
		booked = {row.return_against for row in returns if row.creation > say.when}
		on = _notes_of(say.lines)
		say.left = {line: pieces for line, pieces in say.lines.items() if on.get(line) not in booked}
		return say if any(on.get(line) for line in say.left) else None
	return None


def _notes_of(lines):
	"""``{line: its submitted Delivery Note}``."""
	if not lines:
		return {}
	rows = frappe.get_all(
		"Delivery Note Item",
		filters={"name": ("in", list(lines)), "parenttype": NOTE, "docstatus": 1},
		fields=["name", "parent"],
	)
	return {row.name: row.parent for row in rows}


def read(order, facts):
	"""Puts what was said, and what of it is open, into the facts of an order (guided/orders.py)."""
	sales_order = facts.sales_order
	facts.says = says([sales_order.name]).get(sales_order.name, []) if sales_order else []
	facts.asked = still_open(facts.says, facts.returns, facts.notes, order)


def about_goods(facts):
	"""The last thing a customer said about goods they brought back, for the answer that follows it."""
	last = next(
		(say for say in reversed(facts.get("says") or []) if say.wants not in LEAVES_NOTHING_OPEN), None
	)
	return last if last and last.wants in GOODS else None


@once_a_page
def waiting():
	"""``{store order: what is open}`` for the orders a customer came back about, the newest say first.
	Whether one is still open shows only below, so all of them are read: a number of the newest ones lost
	the customer who had waited longest."""
	names = frappe.db.sql_list(
		"""select reference_name from `tabComment`
		where reference_doctype = %s and subject like %s
		group by reference_name order by max(creation) desc""",
		(SALES_ORDER, f"{MARK}%"),
	)
	if not names:
		return {}
	orders = {
		row.sales_order: row
		for row in frappe.get_all(
			ORDER,
			filters={"sales_order": ("in", names)},
			fields=["name", "sales_order", "intake_state", "date_paid", "refunded_total"],
		)
	}
	live = set(
		frappe.get_all(SALES_ORDER, filters={"name": ("in", names), "docstatus": ("<", 2)}, pluck="name")
	)
	said, notes, returns = says(names), {}, {}
	for row in frappe.db.sql(
		"""select distinct line.against_sales_order, dn.name, dn.docstatus, dn.is_return, dn.return_against,
			dn.creation
		from `tabDelivery Note Item` line join `tabDelivery Note` dn on dn.name = line.parent
		where line.against_sales_order in %s and dn.docstatus < 2""",
		(tuple(names),),
		as_dict=True,
	):
		if not cint(row.is_return):
			notes.setdefault(row.against_sales_order, []).append(row)
		elif row.docstatus == 1:
			returns.setdefault(row.against_sales_order, []).append(row)
	found = {}
	for name in names:
		order = orders.get(name)
		if not order or name not in live:
			continue
		say = still_open(said.get(name), returns.get(name, []), notes.get(name, []), order)
		if not say or (say.wants == CANCEL and order.intake_state not in _going_on()):
			# Once the shop said that it is cancelled, the order asks what comes next in its own words.
			continue
		found[order.name] = say
	return found


def _going_on():
	from cetech_commerce_bridge.collection import DELIVERABLE

	return DELIVERABLE


# The question on the order's page
# --------------------------------


def to_cancel():
	"""The store orders that a customer wants cancelled and that are not cancelled yet: nobody packs them,
	and nobody books their payment meanwhile."""
	return {order for order, say in waiting().items() if say.wants == CANCEL}


def wants_to_cancel(facts):
	say = facts.get("asked")
	return bool(say and say.wants == CANCEL and not facts.get("withdrawn"))


def offer(order, facts, here=None):
	"""What the window over an order asks for the person who looks, or None where there is nothing to ask:
	``label`` and ``line`` for its button, ``wants`` (each ``key``, ``label``, ``next``, ``press``) and
	``lines``, the goods the customer still has."""
	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus == 2 or facts.get("withdrawn") or wants_to_cancel(facts):
		return None
	if here and (here[0] not in (SALES_ORDER, NOTE) or not here[1]):
		return None
	if not frappe.has_permission(SALES_ORDER, "read", doc=sales_order.name):
		return None
	lines = with_the_customer(sales_order.name)
	sent = any(note.docstatus == 1 for note in facts.notes)
	if lines:
		keys = (SAME, MONEY, OTHER, WARRANTY, KEEPS, WORDS)
	elif not sent and not cint(sales_order.skip_delivery_note):
		keys = (CANCEL, WORDS)
	else:
		keys = (WORDS,)
	shop = order.store_name or order.external_instance
	return {
		"sales_order": sales_order.name,
		"line": _("Does the customer come back about this order?")
		if sent
		else _("Does the customer ring about this order?"),
		"label": _("Write down what the customer wants"),
		"wants": [{"key": key, **_choice(key, sales_order, shop)} for key in keys],
		"lines": lines,
	}


def with_the_customer(sales_order):
	"""The lines of this order's Delivery Notes that the customer has and did not bring back: ``key`` (the
	line), ``item``, ``title``, ``pieces``, ``uom``, ``note``."""
	return [
		{
			"key": row.name,
			"item": row.item_code,
			"title": sold_by.title(row),
			"pieces": flt(row.qty - row.returned_qty),
			"uom": row.uom,
			"note": row.parent,
		}
		for row in frappe.db.sql(
			"""select line.name, line.parent, line.item_code, line.item_name, line.uom, line.stock_uom,
				line.qty, line.returned_qty
			from `tabDelivery Note Item` line join `tabDelivery Note` dn on dn.name = line.parent
			where line.against_sales_order = %s and dn.docstatus = 1 and dn.is_return = 0
				and line.qty - line.returned_qty > %s
			order by dn.creation, line.idx""",
			(sales_order, A_BIT),
			as_dict=True,
		)
	]


def _choice(key, sales_order, shop):
	down = _("Write it down")
	if key == CANCEL:
		if _may_hold(sales_order):
			return {
				"label": _("Cancel the order"),
				"next": _(
					"It puts the Sales Order on hold, so that nobody sends the goods. Then cancel the order at {0} and give the money back there."
				).format(shop),
				"press": _("Stop the goods"),
			}
		return {
			"label": _("Cancel the order"),
			"next": _(
				"The order's page then says that the customer wants it cancelled. Someone with the Sales User role stops the goods and cancels it at {0}. Nobody is told by this: say it to them."
			).format(shop),
			"press": down,
		}
	if key in GOODS:
		first = (
			_("The order's page then asks you to take the goods back.")
			if may_take(sales_order)
			else _("It then waits on the list of whoever keeps the stock, to take the goods back.")
		)
		return {
			SAME: {
				"label": _("Bring goods back and get the same again"),
				"next": f"{first} "
				+ _("Once they are booked in, sales staff press Send it again on this order."),
			},
			MONEY: {
				"label": _("Bring goods back and get the money back"),
				"next": f"{first} "
				+ _(
					"Give the money back at {0} once the goods are here: the store app never sends money."
				).format(shop),
			},
			OTHER: {
				"label": _("Bring goods back and have something else"),
				"next": f"{first} "
				+ _(
					"The customer orders the other goods at {0} as a new order, and gets the money for these back there."
				).format(shop),
			},
		}[key] | {"press": down}
	if key == WARRANTY:
		if frappe.has_permission(CLAIM, "create"):
			return {
				"label": _("Have it repaired or replaced under its warranty"),
				"next": _(
					"It makes a Warranty Claim for this customer with these words. You say there how it ended."
				),
				"press": _("Make the Warranty Claim"),
			}
		return {
			"label": _("Have it repaired or replaced under its warranty"),
			"next": _(
				"The words stay on this order. Someone with the Maintenance User role makes the Warranty Claim. Nobody is told by this: say it to them."
			),
			"press": down,
		}
	if key == KEEPS:
		return {
			"label": _("Keep the goods and get part of the money back"),
			"next": _(
				"The order's page then says to give the money back at {0}, until the store app reads there that it went back. The store app never sends money."
			).format(shop),
			"press": down,
		}
	return {
		"label": _("Something else: a question or a complaint"),
		"next": _(
			"The words stay on this order for whoever opens it. Nobody is told by this: ring or write to whoever answers the customer."
		),
		"press": down,
	}


def _may_hold(sales_order):
	return bool(
		sales_order.docstatus == 1 and frappe.has_permission(SALES_ORDER, "submit", doc=sales_order.name)
	)


def may_take(sales_order):
	"""Whether this login may book goods back: a return is a Delivery Note too, and ERPNext reads the
	customer's address for it with the rights of whoever makes it."""
	return bool(frappe.has_permission(NOTE, "create") and not addresses.of_selling(sales_order))


# The answers
# -----------


@frappe.whitelist(methods=["POST"])
def about(sales_order, wants, words, lines=None):
	"""Write down what the customer wants. Returns ``open``: the record to go to, or None for the order's own
	page, which then says what comes next."""
	words = _typed(words)
	order, facts = _order(sales_order)
	offered = offer(order, facts)
	if not offered or wants not in [choice["key"] for choice in offered["wants"]]:
		frappe.throw(
			_("This order has moved on since you opened its page. Reload it and look again."),
			frappe.ValidationError,
		)
	named = _named(lines, offered["lines"]) if wants in NAMES_GOODS else []
	pieces = {row["key"]: row["pieces"] for row in named}
	goods = ", ".join(f"{row['pieces']:g} x {row['title']}" for row in named)
	claims = []
	if wants == WARRANTY and frappe.has_permission(CLAIM, "create"):
		claims = [_claim(order, facts.sales_order, row, words) for row in named]
	_write(
		facts.sales_order.name,
		wants,
		{
			CANCEL: _("The customer wants to cancel the order."),
			SAME: _("The customer brings back {0} and wants the same again.").format(goods),
			MONEY: _("The customer brings back {0} and wants the money back.").format(goods),
			OTHER: _("The customer brings back {0} and wants something else.").format(goods),
			WARRANTY: _("The customer wants {0} repaired or replaced under its warranty.").format(goods),
			KEEPS: _("The customer keeps the goods and wants part of the money back."),
			WORDS: _("The customer said something about the order."),
		}[wants],
		words,
		lines=pieces,
		claims=claims,
		refunded=flt(order.refunded_total) if wants in FOR_MONEY else 0,
	)
	if wants == CANCEL and _may_hold(facts.sales_order):
		_hold(facts.sales_order.name)
	return {"open": {"doctype": CLAIM, "name": claims[0]} if len(claims) == 1 else None}


@frappe.whitelist(methods=["POST"])
def hold(sales_order):
	"""The goods of an order the customer wants cancelled are stopped by ERPNext's own On Hold."""
	_store_order, facts = _order(sales_order)
	if not facts.asked or facts.asked.wants != CANCEL:
		_moved_on()
	_hold(sales_order)
	return sales_order


@frappe.whitelist(methods=["POST"])
def not_after_all(sales_order, note):
	"""The customer keeps the goods, or wants the order after all: what was open is closed with these words,
	and an order that was held for it goes on."""
	note = _typed(note)
	_store_order, facts = _order(sales_order)
	say = facts.asked
	if not say:
		_moved_on()
	if say.wants == CANCEL:
		doc = frappe.get_doc(SALES_ORDER, sales_order)
		doc.check_permission("submit")
		if doc.status == "On Hold":
			# What ERPNext's own Resume sends: it works the status out afresh.
			doc.update_status("Draft")
	elif say.wants == KEEPS:
		frappe.has_permission(SALES_ORDER, "submit", sales_order, throw=True)
	elif not (may_take(facts.sales_order) or frappe.has_permission(SALES_ORDER, "submit", doc=sales_order)):
		frappe.throw(
			_("Someone with the Sales User or the Stock User role says this."), frappe.PermissionError
		)
	_write(
		sales_order,
		NOT_AFTER_ALL,
		{
			CANCEL: _("The customer wants the order after all."),
			KEEPS: _("The customer gets no money back at the shop."),
		}.get(say.wants, _("The customer keeps the goods after all.")),
		note,
	)
	return sales_order


def _order(sales_order):
	from cetech_commerce_bridge import simple
	from cetech_commerce_bridge.guided import orders

	frappe.has_permission(SALES_ORDER, "read", sales_order, throw=True)
	name = orders.order_of(SALES_ORDER, sales_order)
	if not name:
		frappe.throw(_("This Sales Order is not from an order of a shop."), frappe.ValidationError)
	order = frappe.get_doc(ORDER, name)
	facts = orders._facts(order)
	facts.withdrawn = simple.next_step(order).get("case") == simple.WITHDRAWN_AFTER
	return order, facts


def _moved_on():
	frappe.throw(_("Nothing of this order waits for that any more. Reload the page."), frappe.ValidationError)


def _hold(sales_order):
	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("submit")
	if doc.docstatus == 1 and doc.status not in ("On Hold", "Closed"):
		doc.update_status("On Hold")


def _typed(words):
	words = " ".join(str(words or "").split())[:MOST_WORDS]
	if not words:
		frappe.throw(_("Write what the customer said, in a few words."), frappe.ValidationError)
	return words


def _named(lines, offered):
	"""The goods the person named, as many as the customer has at most."""
	lines = frappe.parse_json(lines) if isinstance(lines, str) else (lines or {})
	named = []
	for row in offered:
		pieces = flt(lines.get(row["key"]))
		if pieces <= 0:
			continue
		if pieces > row["pieces"] + A_BIT:
			frappe.throw(
				_("The customer has {0} of {1}. Type that many or fewer.").format(
					f"{row['pieces']:g}", row["title"]
				),
				frappe.ValidationError,
			)
		named.append({**row, "pieces": pieces})
	if not named:
		frappe.throw(_("Say which goods it is about: type how many."), frappe.ValidationError)
	return named


def _write(sales_order, wants, sentence, words, **more):
	about = {"wants": wants, **{key: value for key, value in more.items() if value}}
	_comment(SALES_ORDER, sales_order, f"{sentence} \u201c{escape_html(words)}\u201d", about)


def _comment(doctype, name, content, about):
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Comment",
			"comment_email": frappe.session.user,
			"comment_by": frappe.utils.get_fullname(),
			"reference_doctype": doctype,
			"reference_name": name,
			"content": content,
			"subject": MARK + json.dumps(about),
		}
	).insert(ignore_permissions=True)


# The Warranty Claim
# ------------------


def _claim(order, sales_order, row, words):
	"""ERPNext's own Warranty Claim for one product of the order, saved as Open."""
	claim = frappe.new_doc(CLAIM)
	claim.update(
		{
			"customer": sales_order.customer,
			"company": sales_order.company,
			"item_code": row["item"],
			"item_name": row["title"],
			"description": _("{0} x {1}, sent with {2}").format(
				f"{row['pieces']:g}", row["title"], row["note"]
			),
			"complaint": escape_html(words),
			"complaint_date": nowdate(),
			"status": "Open",
			"serial_no": _number(row),
		}
	)
	claim.warranty_expiry_date = _covered_until(claim, row)
	claim.insert()
	_comment(
		CLAIM,
		claim.name,
		_("From order {0} of {1}.").format(
			escape_html(order.order_number), escape_html(order.store_name or order.external_instance)
		),
		{"order": order.name},
	)
	return claim.name


def _number(row):
	"""The serial number of the piece, where only one piece with one number went out on that line."""
	line = frappe.db.get_value(
		"Delivery Note Item", row["key"], ["serial_no", "serial_and_batch_bundle"], as_dict=True
	)
	went = [one for one in str(line.serial_no or "").split("\n") if one.strip()]
	if not went and line.serial_and_batch_bundle:
		went = frappe.get_all(
			"Serial and Batch Entry", filters={"parent": line.serial_and_batch_bundle}, pluck="serial_no"
		)
	return went[0] if len(went) == 1 else None


def _covered_until(claim, row):
	if claim.serial_no:
		return frappe.db.get_value("Serial No", claim.serial_no, "warranty_expiry_date")
	days = cint(frappe.db.get_value("Item", row["item"], "warranty_period"))
	if not days:
		return None
	return add_days(getdate(frappe.db.get_value(NOTE, row["note"], "posting_date")), days)


def order_of_claim(name):
	"""The store order a Warranty Claim was made from here, or None."""
	subject = frappe.db.get_value(
		"Comment",
		{"reference_doctype": CLAIM, "reference_name": name, "subject": ("like", f"{MARK}%")},
		"subject",
	)
	order = json.loads(subject[len(MARK) :]).get("order") if subject else None
	return order if order and frappe.db.exists(ORDER, order) else None


def claims_of(facts):
	"""The Warranty Claims of the order that are not settled."""
	names = [name for say in facts.says for name in say.claims]
	if not names:
		return []
	return frappe.get_all(
		CLAIM,
		filters={"name": ("in", names), "status": ("in", UNSETTLED)},
		fields=["name", "item_name", "status"],
		order_by="creation asc",
	)


def settled(facts):
	"""``[(when, sentence)]``: how each settled claim of the order ended, for what happened with it."""
	names = [name for say in facts.says for name in say.claims]
	if not names:
		return []
	found = []
	for row in frappe.get_all(
		CLAIM,
		filters={"name": ("in", names), "status": ("not in", UNSETTLED)},
		fields=["name", "item_name", "item_code", "resolution_date", "resolution_details", "modified"],
	):
		when, done = row.resolution_date or row.modified, plain(row.resolution_details)
		words = _("The Warranty Claim for {0} was settled on {1}.").format(
			row.item_name or row.item_code, frappe.utils.format_datetime(when, "d MMM, HH:mm")
		)
		found.append((when, f"{words} \u201c{done}\u201d" if done else words))
	return found


def claims(facts):
	"""``(also, others)``: each unsettled claim, as a task for whoever may write it, else as a sentence."""
	also, others = [], []
	for row in claims_of(facts):
		if frappe.has_permission(CLAIM, "write", doc=row.name):
			also.append(
				{
					"tone": "blue",
					"title": _("Settle the Warranty Claim"),
					"why": f"{row.item_name}.",
					"buttons": [
						{
							"action": "open",
							"label": _("Open the Warranty Claim"),
							"doctype": CLAIM,
							"name": row.name,
							"ask": None,
							"does": _("It opens the claim. Opening it changes nothing."),
						}
					],
				}
			)
		else:
			others.append(
				_("Warranty Claim {0} is open. Someone with the Maintenance User role settles it.").format(
					row.name
				)
			)
	return also, others


def on_its_claim(card, here):
	"""On the form of a Warranty Claim that came from an order, the card is about that claim."""
	doctype, name = here
	if doctype != CLAIM:
		return card
	row = frappe.db.get_value(CLAIM, name, ["status", "warranty_amc_status"], as_dict=True)
	if not row:
		return card
	if row.status not in UNSETTLED:
		return {
			"tone": "green",
			"case": CLAIM_CASE,
			"title": _("This claim is settled"),
			"why": _("Nothing more needs doing here."),
			"tip": None,
			"who": None,
			"buttons": [],
		}
	mine = bool(frappe.has_permission(CLAIM, "write", doc=name))
	return {
		"tone": "blue",
		"case": CLAIM_CASE,
		"title": _("Settle this claim"),
		"why": _("Look at the goods. Then say what was done: repaired, replaced, or turned down and why."),
		"tip": {
			"Under Warranty": _("Its warranty still runs."),
			"Out of Warranty": _("Its warranty has ended."),
		}.get(row.warranty_amc_status, _("ERPNext does not know until when its warranty runs."))
		+ " "
		+ _(
			"This claim moves no stock. Does the customer get another piece? Go back to the order and write down that they bring this one back and get the same again."
		),
		"who": None if mine else _("Someone with the Maintenance User role does this."),
		"buttons": [
			{
				"action": "set_here",
				"field": "status",
				"value": "Closed",
				"also": {"resolved_by": frappe.session.user},
				"asks_into": "resolution_details",
				"label": _("Say that it is settled"),
				"ask": _("What was done?"),
				"does": _(
					"It asks what was done, writes that under Resolution Details, sets Status to Closed and saves."
				),
			}
		]
		if mine
		else [],
	}


# The cards
# ---------


def card(order, facts):
	"""What comes next while something a customer said is open, or None."""
	say = facts.get("asked")
	if not say or facts.get("withdrawn"):
		return None
	return {CANCEL: _cancel, KEEPS: _part_of_the_money}.get(say.wants, _take_back)(order, facts, say)


def _part_of_the_money(order, facts, say):
	"""The goods stay and part of the money goes back, at the shop. Until 27 Dec 2026 the words alone stood
	on the order, and nobody was asked for the money any more once the page was closed."""
	mine = bool(frappe.has_permission(SALES_ORDER, "submit", doc=facts.sales_order.name))
	return {
		"tone": "orange",
		"case": MONEY_CASE,
		"title": _("Give part of the money back at {0}").format(order.store_name or order.external_instance),
		"why": say.words,
		"tip": _(
			"The store app never sends money. It reads at the shop that the money went back, and this page then says what comes next."
		),
		"who": None if mine else _("Someone with the Sales User or Sales Manager role does this."),
		"buttons": [
			*admin_pages.order_button(order),
			{
				"action": NOT_AFTER_ALL,
				"minor": 1,
				"label": _("Nothing goes back at the shop"),
				"ask": _("What did you agree with the customer?"),
				"does": _("Nobody is asked for the money any more, and your words stay on the order."),
			},
		]
		if mine
		else [],
	}


def _cancel(order, facts, say):
	sales_order = facts.sales_order
	mine = bool(frappe.has_permission(SALES_ORDER, "submit", doc=sales_order.name))
	held = sales_order.status == "On Hold"
	shop = order.store_name or order.external_instance
	at_the_shop = _(
		"Cancel order {0} at {1} and give the money back there. The store app reads that, and this page then says what comes next."
	).format(order.order_number, shop)
	buttons = []
	if mine and not held and sales_order.docstatus == 1:
		buttons.append(
			{
				"action": "hold",
				"label": _("Stop the goods"),
				"ask": None,
				"does": _("It puts the Sales Order on hold: ERPNext then takes no Delivery Note for it."),
			}
		)
	elif mine:
		buttons += admin_pages.order_button(order)
	if mine:
		buttons.append(
			{
				"action": NOT_AFTER_ALL,
				"minor": 1,
				"label": _("The customer wants it after all"),
				"ask": _("What did the customer say?"),
				"does": _("The order goes on where it stood, and your words stay on it."),
			}
		)
	stands = (
		_("The Sales Order is on hold, so nobody can send the goods.")
		if held
		else _("Do not send the goods.")
	)
	if not mine:
		return {
			"tone": "orange",
			"case": STOP_CASE,
			"title": _("Do not send this order"),
			"why": say.words,
			"tip": f"{stands} "
			+ _("Sales staff cancel it at {0}. This line then says what comes next.").format(shop),
			"who": _("Someone with the Sales User or Sales Manager role does this."),
			"buttons": [],
		}
	return {
		"tone": "orange",
		"case": STOP_CASE,
		"title": _("Stop the goods")
		if buttons and buttons[0]["action"] == "hold"
		else _("Cancel it at the shop"),
		"why": say.words,
		"tip": f"{stands} {at_the_shop}",
		"who": None,
		"buttons": buttons,
	}


def _take_back(order, facts, say):
	on = _notes_of(say.left)
	note = next((on[line] for line in say.left if on.get(line)), None)
	begun = next((row for row in facts.return_drafts if row.return_against == note), None)
	mine = may_take(facts.sales_order)
	buttons = []
	if begun and frappe.has_permission(NOTE, "read", doc=begun.name):
		buttons.append(
			{
				"action": "open",
				"label": _("Finish booking the goods back"),
				"doctype": NOTE,
				"name": begun.name,
				"ask": None,
				"does": _("It opens the draft return. Nothing is booked until you submit it."),
			}
		)
	elif mine:
		buttons.append(
			{
				"action": "goods_back",
				"label": _("Take the goods back"),
				"doctype": NOTE,
				"name": note,
				"ask": None,
				"does": _(
					"It opens a return against Delivery Note {0} with the goods named here. Nothing is booked until you submit it."
				).format(note),
			}
		)
	if mine or frappe.has_permission(SALES_ORDER, "submit", doc=facts.sales_order.name):
		buttons.append(
			{
				"action": NOT_AFTER_ALL,
				"minor": 1,
				"label": _("The customer keeps them after all"),
				"ask": _("What did the customer say?"),
				"does": _("Nothing comes back then, and your words stay on the order."),
			}
		)
	return {
		"tone": "blue",
		"case": TAKE_CASE,
		"title": _("Take the goods back when they are here"),
		"why": say.words,
		"tip": _("Look at the goods and count them first."),
		"who": None if mine else _("Someone with the Stock User role takes them back."),
		"buttons": buttons,
	}


# The return
# ----------


def only_what_comes_back(doc):
	"""A new return holds the goods the customer named, not all of the Delivery Note. ERPNext's own return
	named every line in full, and whoever overlooked it booked goods in that never came."""
	order = next((row.against_sales_order for row in doc.items if row.get("against_sales_order")), None)
	if not order:
		return doc
	say = _open_of(order)
	if not say or say.wants == CANCEL:
		return doc
	kept = [row for row in doc.items if flt(say.left.get(row.get("dn_detail")))]
	if not kept:
		return doc
	for index, row in enumerate(kept, start=1):
		row.idx = index
		pieces = min(abs(flt(row.qty)), flt(say.left[row.dn_detail]))
		row.qty = -pieces
		row.stock_qty = -pieces * (flt(row.conversion_factor) or 1)
	doc.set("items", kept)
	doc.run_method("calculate_taxes_and_totals")
	return doc


def _open_of(sales_order):
	from cetech_commerce_bridge.guided import orders

	names = orders._notes_of(sales_order)
	rows = (
		frappe.get_all(
			NOTE,
			filters={"name": ("in", names), "docstatus": ("<", 2)},
			fields=["name", "docstatus", "is_return", "return_against", "creation"],
		)
		if names
		else []
	)
	return still_open(
		says([sales_order]).get(sales_order),
		[row for row in rows if cint(row.is_return) and row.docstatus == 1],
		[row for row in rows if not cint(row.is_return)],
	)


def broken(company):
	"""The press for a return with broken goods on it, or None where the company has no one warehouse for
	them. The page script splits the lines; nothing is written before the person saves."""
	from cetech_commerce_bridge.guided.checking import damaged_place

	place = damaged_place(company) if company else None
	if not place:
		return None
	return {
		"action": "broken_here",
		"minor": 1,
		"label": _("Some are broken"),
		"place": place,
		"ask": None,
		"does": None,
	}


def where_they_go(name, apart):
	"""Into which warehouses the goods of a draft return go, in a sentence. ``apart``: the press for broken
	goods, as ``broken`` gives it."""
	rows = frappe.get_all(
		"Delivery Note Item",
		filters={"parent": name, "parenttype": NOTE},
		fields=[*sold_by.FIELDS, "qty", "warehouse"],
		order_by="idx asc",
	)
	broken_ones = [row for row in rows if apart and row.warehouse == apart["place"]]
	if len(broken_ones) == len(rows):
		return _("All of them are broken and go to {0}. Nobody can sell them from there.").format(
			apart["place"]
		)
	if broken_ones:
		return _("Broken, for {0}: {1}. Nobody can sell them from there.").format(
			apart["place"],
			", ".join(f"{abs(flt(row.qty)):g} x {sold_by.title(row)}" for row in broken_ones),
		)
	places = list(dict.fromkeys(row.warehouse for row in rows if row.warehouse))
	if len(places) != 1:
		return None
	if apart:
		return _(
			"All of them go to {0}, where they can be sold again. Press Some are broken for the ones that cannot."
		).format(places[0])
	return _(
		"All of them go to {0}, where they can be sold again. For broken ones choose another warehouse in their line."
	).format(places[0])


# The lists
# ---------


def for_the_storekeeper():
	"""Rows for somebody who may take goods back and does not read store orders: ``(store order, say, Delivery
	Note)`` of the goods that customers bring back."""
	if not frappe.has_permission(NOTE, "create"):
		return []
	found = []
	for name, say in waiting().items():
		if say.wants not in GOODS:
			continue
		on = _notes_of(say.left)
		note = next((on[line] for line in say.left if on.get(line)), None)
		if note and frappe.has_permission(NOTE, "read", doc=note):
			found.append((frappe.get_doc(ORDER, name), say, note))
	return found


def open_claims():
	"""ERPNext's Warranty Claims that are not settled, for whoever may write them, the oldest first."""
	if not frappe.has_permission(CLAIM, "write"):
		return []
	return frappe.get_list(
		CLAIM,
		filters={"status": ("in", UNSETTLED)},
		fields=["name", "item_name", "customer_name", "complaint_date"],
		order_by="complaint_date asc, creation asc",
		limit_page_length=MOST_LOOKED_AT,
	)
