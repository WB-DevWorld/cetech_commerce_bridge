"""Goods of a shop's order that a customer had and that came back into stock.

ERPNext takes what came back off what was delivered, so its Sales Order says "To Deliver" again, and a
storekeeper would be asked to pack the same goods a second time. Sometimes that is right (another
piece for a broken one, a parcel that never reached the customer), and mostly it is not: the customer
gets the money back. Nothing in ERPNext says which. So the order leaves the lists of what is to be
packed, and sales staff say it, in one press:

- **Nothing more is sent** closes the Sales Order with ERPNext's own Close, and keeps what was agreed
  as a comment on it. It can be opened again there.
- **Send it again** makes a new Delivery Note, and from its draft on the order goes its usual way.

A parcel whose courier said that it failed is not asked about here: its order leads to a second try
by itself (guided/courier.py). Nothing is kept for all this: it is read from ERPNext's own numbers.
"""

import re

import frappe
from frappe import _
from frappe.utils import cint, flt, format_date, strip_html

from cetech_commerce_bridge import sold_by
from cetech_commerce_bridge.collection import DELIVERABLE
from cetech_commerce_bridge.guided import addresses, after_sale, lowered
from cetech_commerce_bridge.woocommerce import admin_pages

SALES_ORDER = "Sales Order"
NOTE = "Delivery Note"
CLOSED = "Closed"
CASE = "came_back"
OVER = "came_back_and_closed"
NOTHING_MORE = "nothing_more"
SAID = "Nothing more is sent."
MOST_NAMED = 3
A_BIT = 0.0001


def pieces(sales_orders):
	"""``{sales order: [{item, pieces}]}`` of the submitted Sales Orders where all that is not delivered
	was delivered once and came back. An order of which something never left is not among them: it goes on
	being packed."""
	names = [name for name in sales_orders if name]
	if not names:
		return {}
	found, unsent = {}, set()
	for row in frappe.db.sql(
		"""select line.parent, line.item_name, line.item_code, line.uom, line.stock_uom, line.returned_qty,
			line.qty - line.delivered_qty as missing
		from `tabSales Order Item` line join `tabSales Order` so on so.name = line.parent
		where line.parent in %s and so.docstatus = 1 and so.skip_delivery_note = 0
			and line.delivered_by_supplier = 0
			and line.qty - line.delivered_qty > %s
		order by line.parent, line.idx""",
		(tuple(names), A_BIT),
		as_dict=True,
	):
		if flt(row.missing) > flt(row.returned_qty) + A_BIT:
			unsent.add(row.parent)
			continue
		found.setdefault(row.parent, []).append(
			frappe._dict(item=sold_by.title(row), pieces=flt(row.missing), uom=row.uom)
		)
	return {name: rows for name, rows in found.items() if name not in unsent}


def undecided(sales_orders):
	"""The same for the open Sales Orders where nobody has said yet what happens: no new Delivery Note
	is made, and no courier said that the delivery failed."""
	found = pieces(sales_orders)
	if not found:
		return {}
	names = tuple(found)
	decided = set(
		frappe.db.sql_list(
			f"""select name from `tab{SALES_ORDER}` where name in %s and status in ('On Hold', 'Closed')""",
			(names,),
		)
	)
	decided.update(
		frappe.db.sql_list(
			"""select distinct line.against_sales_order from `tabDelivery Note Item` line
			join `tabDelivery Note` dn on dn.name = line.parent
			where line.against_sales_order in %s and dn.docstatus = 0 and dn.is_return = 0""",
			(names,),
		)
	)
	decided |= _failed(names)
	return {name: rows for name, rows in found.items() if name not in decided}


def waits(sales_order):
	"""Whether this Sales Order (its row, as guided/orders.py read it) waits for that answer."""
	return bool(
		sales_order
		and sales_order.docstatus == 1
		and flt(sales_order.per_delivered) < 100
		and undecided([sales_order.name])
	)


def _failed(sales_orders):
	"""Those whose last return is of a delivery that failed, as the courier's Shipment or our own rider's
	run says it."""
	from cetech_commerce_bridge.dispatch import board
	from cetech_commerce_bridge.guided.orders import FAILED_DELIVERY

	last = {}
	for order, delivered, _when in frappe.db.sql(
		"""select distinct line.against_sales_order, back.return_against, back.creation
		from `tabDelivery Note Item` line join `tabDelivery Note` back on back.name = line.parent
		where line.against_sales_order in %s and back.docstatus = 1 and back.is_return = 1
		order by back.creation""",
		(tuple(sales_orders),),
	):
		last[order] = delivered
	if not last:
		return set()
	failed = set(
		frappe.db.sql_list(
			"""select distinct carried.delivery_note from `tabShipment Delivery Note` carried
			join `tabShipment` parcel on parcel.name = carried.parent
			where carried.delivery_note in %s and parcel.docstatus = 1 and parcel.tracking_status in %s""",
			(tuple(last.values()), tuple(FAILED_DELIVERY)),
		)
	)
	failed |= set(board.failures(last.values())) - board.delivered_by_riders(last.values())
	return {order for order, delivered in last.items() if delivered in failed}


def words(rows):
	"""What came back, in a few words: "2 x Cordless drill, 1 x Bulb"."""
	said = [f"{flt(row.pieces):g} x {row.item}" for row in rows[:MOST_NAMED]]
	if len(rows) > MOST_NAMED:
		said.append(_("{0} more").format(len(rows) - MOST_NAMED))
	return ", ".join(said)


def say_so(card, order, facts):
	"""The card of an order whose goods came back. Returns True where goods came back, so that nothing is
	said about goods to pack; ``facts.back`` says whether somebody decided what happens with them."""
	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus != 1:
		return False
	if facts.get("withdrawn") and sales_order.status != CLOSED:
		# The shop took the whole order back: guided/withdrawn.py says what comes next.
		return False
	if flt(sales_order.per_delivered) >= 100 or not facts.returns:
		return False
	name = sales_order.name
	over = sales_order.status == CLOSED
	rows = (pieces if over else undecided)([name]).get(name)
	if not rows:
		return False
	facts.back = OVER if over else CASE
	if order.intake_state in DELIVERABLE:
		if over:
			_over(card, facts, rows)
		else:
			_ask(card, order, facts, rows)
	# Else a payment to check or a question of the shop comes first.
	return True


def _ask(card, order, facts, rows):
	sales_order = facts.sales_order
	# What the customer wanted when the goods came (guided/after_sale.py): the answer that fits it is first.
	asked = after_sale.about_goods(facts)
	decides = bool(frappe.has_permission(SALES_ORDER, "submit", doc=sales_order.name))
	last = facts.returns[-1]
	first = _before_it_is_closed(facts)
	card.update(
		tone="orange",
		case=CASE,
		title=_("Say whether it is sent again"),
		why=_("{0} came back on {1}. Nobody is asked to pack it again until somebody says so.").format(
			words(rows), format_date(last.posting_date, "d MMM yyyy")
		),
		tip=_("{0} Money goes back at the shop: the store app never sends any.").format(asked.words)
		if asked
		else _(
			"Does the customer get money back? Give it back at the shop: the store app never sends money."
		),
		who=None,
		buttons=[],
	)
	if not decides:
		card["who"] = _("Someone with the Sales User or Sales Manager role says it.")
		card["waits_for"] = _("for sales staff to say whether it is sent again")
	elif first:
		card["who"] = first
		card["waits_for"] = _("for its invoice, by accounts")
		# Whoever writes the invoice too starts with that.
		card["aside"] = True
	else:
		card["buttons"].append(
			{
				"action": NOTHING_MORE,
				"label": _("Nothing more is sent"),
				"ask": _("What did you agree with the customer?"),
				"does": _(
					"It closes the Sales Order and keeps your words on it. No stock and no money moves. It can be opened again there."
				),
			}
		)
	if frappe.has_permission(NOTE, "create") and not addresses.of_selling(sales_order):
		card["buttons"].append(
			{
				"action": "make_note",
				"make_note": 1,
				"minor": 1,
				"label": _("Send it again"),
				"doctype": SALES_ORDER,
				"name": sales_order.name,
				"ask": None,
				"does": _(
					"It opens a new Delivery Note with what came back. It is a draft: nothing leaves stock yet."
				),
			}
		)
	if asked and asked.wants == after_sale.SAME:
		_the_same_again(card, asked, rows, last)
	elif asked and (order.get("date_paid") or (facts.payment and facts.payment.docstatus == 1)):
		# Cash that was collected at the door is in the books before the shop knows that it is paid.
		_the_money_back(card, order, facts, asked, rows)


def _the_same_again(card, asked, rows, last):
	"""The customer said already that they want the same again: whoever makes Delivery Notes sends it, and
	nobody has to answer that question first. Closing the order stays the other way out."""
	again = [button for button in card["buttons"] if button["action"] == "make_note"]
	card.update(
		title=_("Send the same again"),
		why=_("{0} came back on {1}.").format(words(rows), format_date(last.posting_date, "d MMM yyyy")),
		tip=asked.words,
		who=None if again else _("Someone with the Stock User role packs it and makes its Delivery Note."),
		buttons=again + [{**button, "minor": 1} for button in card["buttons"] if button not in again],
	)
	for button in again:
		button.pop("minor", None)
	card.pop("aside", None)
	card.pop("waits_for", None)


def _the_money_back(card, order, facts, asked, rows):
	"""The customer said already that they want their money: nobody has to answer whether it is sent again.
	First the money goes back, at the shop, and once the shop says so the order is closed. Both ways out stay:
	money can go back another way, and a customer can change their mind."""
	from cetech_commerce_bridge.simple import _money

	shop = order.store_name or order.external_instance
	last = facts.returns[-1]
	decides = bool(frappe.has_permission(SALES_ORDER, "submit", doc=facts.sales_order.name))
	came = _("{0} came back on {1}.").format(words(rows), format_date(last.posting_date, "d MMM yyyy"))
	given = _given_back(order, asked)
	if not given:
		for button in card["buttons"]:
			button["minor"] = 1
		if decides:
			card["buttons"] = [*admin_pages.order_button(order), *card["buttons"]]
		card.update(
			title=_("Give the money back at {0}").format(shop),
			why=f"{came} {asked.words}",
			tip=" ".join(
				filter(
					None,
					(
						_("The customer orders the other goods there as a new order.")
						if asked.wants == after_sale.OTHER
						else None,
						_(
							"The shop had given {0} back before that. If it was for these goods, press Nothing more is sent."
						).format(_money(asked.refunded, order.currency))
						if asked.refunded
						else None,
						_(
							"The store app never sends money. It reads at the shop that the money went back, and this page then says what comes next."
						),
					),
				)
			),
			who=None if decides else _("Someone with the Sales User or Sales Manager role does this."),
			waits_for=_("for the money to go back at {0}").format(shop),
		)
		card.pop("aside", None)
		return
	card.update(
		title=_("Say that nothing more is sent"),
		why=f"{came} {given}",
		tip=asked.words,
	)
	for button in card["buttons"]:
		if button["action"] == NOTHING_MORE:
			# What was agreed stands on the order already: nobody types it a second time.
			button.update(
				action="post",
				method="cetech_commerce_bridge.guided.came_back.nothing_more",
				args={"sales_order": facts.sales_order.name, "note": given},
				ask=None,
				does=_(
					"It closes the Sales Order. No stock and no money moves. It can be opened again there."
				),
			)


def after_a_refund(order, facts):
	"""Part of the money went back at the shop, and nothing of the order is left to be sent: what is known of
	the goods and of what the customer wanted, in a few sentences for whoever checks it. None where something
	never left: then ``before_all_is_sent`` asks."""
	from cetech_commerce_bridge.guided.orders import _refunded_on
	from cetech_commerce_bridge.simple import _money

	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus != 1 or flt(order.refunded_total) <= 0:
		return None
	if not _says_a_refund(order) or not (facts.get("back") or flt(sales_order.per_delivered) >= 100):
		return None
	amount, when = _money(order.refunded_total, order.currency), _refunded_on(order)
	said = [
		_("The shop gave {0} back on {1}.").format(amount, format_date(when, "d MMM yyyy"))
		if when
		else _("The shop gave {0} back.").format(amount)
	]
	if facts.get("back"):
		said.append(
			_("{0} came back into stock on {1}.").format(
				words(pieces([sales_order.name]).get(sales_order.name) or []),
				format_date(facts.returns[-1].posting_date, "d MMM yyyy"),
			)
		)
	else:
		said.append(_("All the goods were sent."))
	wanted = next(
		(say for say in reversed(facts.get("says") or []) if say.wants in after_sale.FOR_MONEY), None
	)
	said.append(wanted.words if wanted else _("Nobody wrote down on this order why."))
	return " ".join(said)


def before_all_is_sent(card, order, facts):
	"""Part of the money went back at the shop while goods are still to be sent. Whoever checks it is asked
	the one thing that only a person knows: whether the customer still gets all of them. Until 27 Dec 2026 the
	card said to change the Sales Order, whatever the money was for, beside a button that made its Delivery
	Note. Returns whether it is such an order."""
	from cetech_commerce_bridge.guided.orders import _refunded_on
	from cetech_commerce_bridge.simple import _money

	sales_order = facts.sales_order
	if not sales_order or sales_order.docstatus > 1 or not _says_a_refund(order) or not card.get("buttons"):
		return False
	amount, when = _money(order.refunded_total, order.currency), _refunded_on(order)
	went = (
		_("The shop gave {0} back on {1}.").format(amount, format_date(when, "d MMM yyyy"))
		if when
		else _("The shop gave {0} back.").format(amount)
	)
	draft = sales_order.docstatus == 0
	if smaller := lowered.taken_off(order):
		# Somebody changed the Sales Order first: the question is answered, and only the check is left.
		card.update(
			title=_("The shop gave money back, and the Sales Order is smaller already"),
			why=" ".join(
				[
					went,
					_("Sales Order {0} is now {1}, so nobody packs too much.").format(
						sales_order.name, _money(sales_order.grand_total, order.currency)
					),
					_("Is that right? Then press The payment is right."),
				]
			),
			tip=None,
		)
	else:
		card.update(
			title=_("Does the customer still get all the goods?"),
			why=" ".join(
				[
					went,
					_(
						"Yes: press The payment is right. Accounts credit the money once the order is invoiced."
					),
					_("No: change the Sales Order first, so that nobody packs too much."),
				]
			),
			tip=None if draft else _("On the Sales Order, Update Items changes how many are sent."),
		)
	for button in card["buttons"]:
		if button.get("doctype") in ("Sales Order", "Delivery Note"):
			button.pop("make_note", None)
			button.update(
				action="open",
				doctype="Sales Order",
				name=sales_order.name,
				minor=1,
				label=_("Open the Sales Order") if smaller else _("Change the Sales Order"),
				does=_("It opens the draft: take out there what the customer does not get, then save it.")
				if draft
				else _("It opens the Sales Order. Opening it changes nothing."),
			)
	return True


def _says_a_refund(order):
	"""Whether the order waits for a person over a refund, and not over a changed total or another payment
	question: the sentence it waits with names what went back (``wording.refunded_after_its_sales_order``).
	The amount is looked for as a whole: 0.00 stands in "60.00" too, and an order that was only changed at the
	shop was told that the shop gave 0.00 back."""
	went = flt(order.refunded_total)
	return went > 0 and bool(re.search(rf"(?<![\d.,]){went:.2f}(?!\d)", str(order.problem or "")))


def _given_back(order, asked):
	"""That the shop gave money back since the customer asked, in a sentence, or None."""
	from cetech_commerce_bridge.guided.orders import _refunded_on
	from cetech_commerce_bridge.simple import _money

	if not after_sale.money_went_back(order, asked):
		return None
	amount, when = _money(flt(order.refunded_total) - asked.refunded, order.currency), _refunded_on(order)
	if when:
		return _("The shop gave {0} back on {1}.").format(amount, format_date(when, "d MMM yyyy"))
	return _("The shop gave {0} back.").format(amount)


def _before_it_is_closed(facts):
	"""What accounts do first, in a sentence: ERPNext takes no invoice for a closed Sales Order."""
	found = facts.get("invoices")
	if not found:
		return None
	if found.to_write or any(not cint(row.is_return) for row in found.drafts):
		return _(
			"Accounts first book the invoice for what the customer kept. After that you can say that nothing more is sent."
		)
	return None


def _over(card, facts, rows):
	card.update(
		tone="green",
		case=OVER,
		title=_("Nothing more is sent"),
		why=_("{0} came back, and the Sales Order is closed.").format(words(rows)),
		tip=None,
		who=None,
	)
	for button in card.get("buttons") or []:
		button.update(
			minor=1,
			does=_(
				"It opens the Sales Order. Is it sent again after all? Choose Status, then Re-open, there."
			),
		)
	card["aside"] = True


@frappe.whitelist(methods=["POST"])
def nothing_more(sales_order, note):
	"""What came back is not sent again: ERPNext's own Close on the Sales Order, by whoever ERPNext lets
	do it (the right to submit it), with what was agreed as a comment on it."""
	from cetech_commerce_bridge.woocommerce.orders import _what_was_done

	note = _what_was_done(note)
	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("submit")
	if doc.name not in undecided([doc.name]):
		frappe.throw(
			_("Nothing of this order came back that waits for an answer. Reload the page."),
			frappe.ValidationError,
		)
	doc.update_status(CLOSED)
	doc.add_comment("Comment", f"{_(SAID)} {frappe.utils.escape_html(note)}")
	return doc.name


def said(sales_order):
	"""``[(when, who, words)]``: each time somebody said that nothing more is sent."""
	return [
		(row.creation, row.comment_email or row.owner, after_sale.plain(row.content))
		for row in frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": SALES_ORDER,
				"reference_name": sales_order,
				"comment_type": "Comment",
				"content": ("like", f"%{_(SAID)}%"),
			},
			fields=["creation", "comment_email", "owner", "content"],
			order_by="creation asc",
		)
	]
