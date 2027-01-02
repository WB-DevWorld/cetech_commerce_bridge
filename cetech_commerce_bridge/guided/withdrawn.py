# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The end of an order that the shop cancelled, or refunded in full, after its Sales Order was made.

It left three people with work that no screen named (walked 27 Dec 2026): sales staff read "cancel or change
it with ERPNext's own menu", beside a dark button that closed the matter without cancelling anything; the
storekeeper's packed parcel vanished from every list and stood on the table; and where the payment was
booked already, nobody was asked to write down that the money had gone back, so the books kept it as the
customer's for ever, to be taken off whatever they buy next. Now each has one press:

- ``finish``: sales staff undo the Sales Order, the way ERPNext asks for at the point it had reached: a
  draft is deleted, one that is submitted is cancelled, and one whose goods went out and all came back is
  closed. The order then no longer waits for a person. Goods the customer still has come back first.
- ``parcel``, ``on_the_shelf``: the storekeeper puts the goods back in their place, and the draft Delivery
  Note is deleted.
- ``refund``, ``refund_for``, ``tie``: accounts write down the money that went back, as ERPNext's own
  Payment Entry of the kind Pay. Once it is booked the two payments are set against each other, as
  ERPNext's Payment Reconciliation does it, so that neither is taken for money of the customer's.

- ``still_with_us``: an order that is only cancelled at the shop, where nobody pressed Refund, stays with
  accounts until the customer has their money back.

Whether the shop took the order back is read from what the shop sent, never from this page. ERPNext's own
rights decide who may do what, and its own checks refuse what does not fit. The one thing that is kept is
the name of the Payment Entry with which the money went back, on the store order.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate

from cetech_commerce_bridge import own_limits, sold_by
from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.guided import after_sale, for_orders, lowered, once
from cetech_commerce_bridge.woocommerce import admin_pages

SALES_ORDER, NOTE, PAYMENT = "Sales Order", "Delivery Note", "Payment Entry"
ORDER = "Bridge Store Order"
NEEDS_A_PERSON, DEALT_WITH = "Needs a Person", "Dealt With by Hand"
CASE = "withdrawn"
A_PESEWA = 0.005
MOST_LOOKED_AT = 500
HERE = "cetech_commerce_bridge.guided.withdrawn."
# What `finish` does to a Sales Order.
DELETE, CANCEL, CLOSE = "delete", "cancel", "close"


def is_over(order, sales_order):
	"""Whether the shop took all of this order back and a person here said so too: its Sales Order is
	undone. What is left is the parcel and the money."""
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	return bool(
		order.intake_state == DEALT_WITH
		and (not sales_order or sales_order.docstatus == 2 or sales_order.status == "Closed")
		and withdrawn_at_the_shop(order)
	)


def waits_taken_back(order):
	"""Whether the shop took all of this order back and a person here still has to say what happens: until then
	nothing of it leaves."""
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	return order.intake_state == NEEDS_A_PERSON and withdrawn_at_the_shop(order)


# Sales staff: the Sales Order
# ----------------------------


def say_so(card, order, facts):
	"""The card of an order that waits for a person because the shop took it back: what undoes it here."""
	sales_order = facts.sales_order
	if not facts.get("withdrawn") or order.intake_state != NEEDS_A_PERSON:
		return
	if not sales_order or sales_order.docstatus == 2:
		return
	dealt = [button for button in card.get("buttons") or [] if button.get("action") == "deal_with"]
	for button in dealt:
		button["minor"] = 1
	if still_out := after_sale.with_the_customer(sales_order.name):
		_goods_are_out(card, facts, still_out, dealt)
		return
	way = _way(sales_order, facts.notes)
	words = {
		DELETE: (
			_("Delete the draft Sales Order"),
			_("Delete draft Sales Order {0}? Nothing was held or booked with it."),
			_("It deletes the draft and takes the order off the lists. Nothing was held or booked with it."),
		),
		CANCEL: (
			_("Cancel the Sales Order"),
			_(
				"Cancel Sales Order {0}? Its goods are free for other customers again. ERPNext keeps it as cancelled."
			),
			_(
				"It cancels the Sales Order, so its goods are free for other customers again, and takes the order off the lists."
			),
		),
		CLOSE: (
			_("Close the Sales Order"),
			_("Close Sales Order {0}? The goods are back, and nothing more is sent for it."),
			_(
				"The goods are back in stock. It closes the Sales Order, so that nobody packs them again, and takes the order off the lists."
			),
		),
	}[way]
	if way == CLOSE and not any(note.docstatus == 1 for note in facts.notes):
		# ERPNext cancels no Sales Order whose goods were asked for or ordered in its name.
		words = (
			words[0],
			_("Close Sales Order {0}? Nothing is sent for it."),
			_(
				"Its goods are with buying already, so ERPNext closes it instead of cancelling it. Nobody packs it, what comes for it is sold as stock, and the order goes off the lists."
			),
		)
	first = _accounts_first(way, facts)
	may = frappe.has_permission(SALES_ORDER, _right(way), doc=sales_order.name)
	card.update(
		why=_("The shop says this order is now {0}. Its Sales Order {1} still stands here.").format(
			order.store_status, sales_order.name
		),
		tip=None,
		who=first or (None if may else _("Someone with the Sales User or Sales Manager role does this.")),
		buttons=dealt
		if first or not may
		else [
			_post(
				"finish",
				{"sales_order": sales_order.name},
				words[0],
				words[2],
				confirm=words[1].format(sales_order.name),
				gone=_gone(SALES_ORDER, sales_order.name) if way == DELETE else None,
			),
			*dealt,
		],
	)


def _goods_are_out(card, facts, lines, dealt):
	"""Cancelled or refunded, and the goods left the books: they come back first, or stay with the customer.
	Where the Dispatch Board, a run or a Shipment says that the customer does not have them yet, that is said:
	until 31 Dec 2026 the page offered to send such a parcel, and nothing said that the shop took it back."""
	from cetech_commerce_bridge.guided.orders import goods_on_the_way

	way = goods_on_the_way(facts)
	begun = facts.return_drafts[0].name if facts.return_drafts else None
	may = after_sale.may_take(facts.sales_order)
	buttons = []
	if begun and frappe.has_permission(NOTE, "read", doc=begun):
		buttons.append(
			_button(
				"open",
				_("Finish booking the goods back"),
				_("It opens the draft return. Nothing is booked until you submit it."),
				doctype=NOTE,
				name=begun,
			)
		)
	elif may:
		buttons.append(
			_button(
				"goods_back",
				_("Take the goods back"),
				_(
					"Press it when the goods are here. It opens a return against Delivery Note {0}. Nothing is booked until you submit it."
				).format(lines[0]["note"]),
				doctype=NOTE,
				name=lines[0]["note"],
			)
		)
	for button in dealt:
		button["label"] = (
			_("The customer gets the goods all the same") if way else _("The customer keeps the goods")
		)
		button["does"] = _("It records what you agreed and takes the order off the lists. No stock moves.")
	title, why = (
		_("Ask the customer for the goods"),
		_("The shop cancelled or refunded this order, and the customer has {0}."),
	)
	if way and way.here:
		title, why = (
			_("Keep the parcel here"),
			_(
				"The shop cancelled or refunded this order, and its goods did not go out: {0}. They are out of the books already, so they are booked back."
			),
		)
	elif way:
		title, why = (
			_("Get the goods back"),
			_(
				"The shop cancelled or refunded this order, and the customer does not have its goods yet: {0}."
			),
		)
	card.update(
		title=title,
		why=" ".join(
			filter(
				None,
				(
					why.format(_pieces(lines)),
					way and not way.here and _("They are {0}. Ring whoever has them.").format(way.words),
				),
			)
		),
		tip=None,
		who=None if buttons else _("Someone with the Stock User role takes the goods back."),
		buttons=[*buttons, *dealt],
	)


def _way(sales_order, notes):
	if sales_order.docstatus == 0:
		return DELETE
	if any(note.docstatus == 1 for note in notes) or for_orders.is_with_buying(sales_order.name):
		return CLOSE
	return CANCEL


def _right(way):
	return {DELETE: "delete", CANCEL: "cancel", CLOSE: "submit"}[way]


def _accounts_first(way, facts):
	"""ERPNext takes no credit note for goods of a closed Sales Order, so accounts write theirs first."""
	found = facts.invoices
	if way != CLOSE or not (found.to_credit or found.to_write or found.drafts):
		return None
	return _(
		"Accounts first write what is still open under Customers' invoices. Then the Sales Order is closed."
	)


@frappe.whitelist(methods=["POST"])
def finish(sales_order):
	"""Undo the Sales Order of an order that the shop took back. ERPNext checks the rights, and refuses where
	another document still stands on it."""
	doc = frappe.get_doc(SALES_ORDER, sales_order)
	doc.check_permission("read")
	order = _order_of(sales_order)
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	if not order or not withdrawn_at_the_shop(order):
		frappe.throw(
			_("The shop did not cancel this order or give all of its money back. Nothing was changed."),
			title=_("The order still stands at the shop"),
		)
	if doc.docstatus == 2:
		once.done_already(sales_order)
	if after_sale.with_the_customer(sales_order):
		frappe.throw(_("The customer has goods of this order. Book them back first. Nothing was changed."))
	way = _way(doc, _notes(sales_order))
	if way == DELETE:
		# ERPNext deletes nothing that another record names, and the store order names its draft.
		doc.check_permission("delete")
		frappe.db.set_value(ORDER, order.name, "sales_order", None, update_modified=False)
		frappe.delete_doc(SALES_ORDER, sales_order)
		said = _("Deleted draft Sales Order {0}: the shop cancelled or refunded the order.")
	elif way == CLOSE:
		doc.check_permission("submit")
		if doc.status != "Closed":
			doc.update_status("Closed")
		for_orders.let_go(sales_order)
		said = (
			_("Closed Sales Order {0}: the goods are back, and the shop cancelled or refunded the order.")
			if any(note.docstatus == 1 for note in _notes(sales_order))
			else _("Closed Sales Order {0}: the shop cancelled or refunded the order.")
		)
	else:
		if doc.status == "Closed":
			# ERPNext cancels no closed Sales Order.
			doc.update_status("Draft")
			doc.reload()
		doc.cancel()
		# ERPNext says in a window that the payment no longer names the order. The line says what that means.
		_without_message(_("Payment Entries {0} are un-linked"))
		said = _("Cancelled Sales Order {0}: the shop cancelled or refunded the order.")
	name_no_cancelled_order(order.payment_entry)
	order.reload()
	if order.intake_state == NEEDS_A_PERSON:
		from cetech_commerce_bridge.woocommerce.orders import _deal_with

		_deal_with(order, said.format(sales_order))
	return {"way": way, "order": order.name}


def name_no_cancelled_order(payment):
	"""The store app's own draft Payment Entry stops naming a Sales Order that is cancelled or gone: ERPNext
	books no payment that names one, and the money came in all the same."""
	if not payment or frappe.db.get_value(PAYMENT, payment, "docstatus") != 0:
		return False
	doc = frappe.get_doc(PAYMENT, payment)
	stands = [
		row
		for row in doc.references
		if row.reference_doctype != SALES_ORDER
		or frappe.db.get_value(SALES_ORDER, row.reference_name, "docstatus") == 1
	]
	if len(stands) == len(doc.references):
		return False
	doc.set("references", stands)
	doc.flags.ignore_permissions = True
	doc.save()
	return True


# The storekeeper: the parcel
# ---------------------------


def parcel(order, facts):
	"""The packed goods of an order that is not sent after all, as a task, or None."""
	drafts = [note for note in facts.notes if note.docstatus == 0]
	if not drafts:
		return None
	number = order.order_number
	if after_sale.wants_to_cancel(facts):
		return {
			"mine": False,
			"card": None,
			"sentence": _(
				"Its goods are packed: keep the parcel here until the shop has cancelled the order."
			),
		}
	if not facts.get("withdrawn"):
		return None
	note = drafts[0].name
	mine = bool(
		frappe.has_permission(NOTE, "delete", doc=note) and frappe.has_permission(NOTE, "submit", doc=note)
	)
	return {
		"mine": mine,
		"card": {
			"tone": "orange",
			"case": "parcel",
			"title": _("Put the goods back on the shelf"),
			"why": _("The shop cancelled or refunded order {0}, and its goods are packed: {1}.").format(
				number, _pieces(_lines(note))
			),
			"tip": None,
			"who": None,
			"buttons": [
				_post(
					"on_the_shelf",
					{"delivery_note": note},
					_("The goods are back on the shelf"),
					_(
						"It deletes the draft Delivery Note {0}. No stock moves: the goods never left the store."
					).format(note),
					gone=_gone(NOTE, note),
				)
			],
		},
		"sentence": _("Someone with the Stock User role puts the packed goods back on the shelf."),
	}


@frappe.whitelist(methods=["POST"])
def on_the_shelf(delivery_note):
	"""The storekeeper has put the goods of a draft Delivery Note back: the draft is deleted, with the rights
	of whoever presses it."""
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	doc = frappe.get_doc(NOTE, delivery_note)
	doc.check_permission("read")
	order = _order_of(next((row.against_sales_order for row in doc.items if row.against_sales_order), None))
	if doc.docstatus != 0 or not order or not withdrawn_at_the_shop(order):
		frappe.throw(_("This Delivery Note is not of an order that the shop took back. Nothing was changed."))
	frappe.delete_doc(NOTE, delivery_note)
	return {"order": order.name, "sales_order": order.sales_order}


def parcels():
	"""Rows for whoever packs: ``(store order, its Delivery Note, whether the shop has taken it back)``: packed
	and not submitted yet, or submitted and still here, because no rider and no courier took it."""
	if not frappe.has_permission(NOTE, "submit"):
		return []
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	asked = after_sale.to_cancel()
	rows = frappe.db.sql(
		f"""select straight_join distinct note.name as note, bo.name as store_order
		from `tabDelivery Note` note join `tabDelivery Note Item` line on line.parent = note.name
		join `tabBridge Store Order` bo on bo.sales_order = line.against_sales_order
		where note.docstatus = 0 and note.is_return = 0{own_limits.only(NOTE, "note")}
		order by note.creation asc limit %s""",
		MOST_LOOKED_AT,
		as_dict=True,
	)
	found = []
	for row in rows:
		order = frappe.get_doc(ORDER, row.store_order)
		back = withdrawn_at_the_shop(order)
		if (back or order.name in asked) and frappe.has_permission(NOTE, "read", doc=row.note):
			found.append((order, row.note, back))
	return found + _on_the_board()


def _on_the_board():
	"""The same of parcels that wait on the Dispatch Board. Orders that wait for a person are few, and they are
	read first: a shop's Delivery Notes are not."""
	from cetech_commerce_bridge.dispatch import board

	if not board.is_on():
		return []
	waiting = [
		order
		for order in frappe.get_all(
			ORDER,
			filters={"intake_state": NEEDS_A_PERSON, "sales_order": ("is", "set")},
			fields=["name", "sales_order", "store_status", "intake_state"],
			order_by="date_created asc",
		)
		if waits_taken_back(order)
	]
	if not waiting:
		return []
	notes = frappe.db.sql(
		"""select distinct note.name, line.against_sales_order as sales_order
		from `tabDelivery Note Item` line join `tabDelivery Note` note on note.name = line.parent
		where line.against_sales_order in %s and note.docstatus = 1 and note.is_return = 0
			and line.qty - line.returned_qty > 0 order by note.creation asc""",
		(tuple(order.sales_order for order in waiting),),
		as_dict=True,
	)
	here = board.still_here([note.name for note in notes])
	order_of = {order.sales_order: order.name for order in waiting}
	return [
		(frappe.get_doc(ORDER, order_of[note.sales_order]), note.name, True)
		for note in notes
		if note.name in here and frappe.has_permission(NOTE, "read", doc=note.name)
	]


# Accounts: the money
# -------------------


def payment(order, facts):
	"""The draft Payment Entry of an order that the shop took back, for whoever books payments. The money came
	in and went back: with both in the books the account shows what the payment service shows."""
	draft = facts.payment
	names = _names_a_cancelled_order(draft.name)
	went = flt(order.refunded_total) > A_PESEWA
	card = {
		"tone": "orange",
		"case": "taken_back",
		"title": _("Book this payment, then the money that went back")
		if went
		else _("The order was cancelled: look at its payment"),
		"why": _(
			"The shop was paid and gave {0} back. Book both here, so that the account shows the same as the payment service: first this payment, then the money that went back."
		).format(_money(order.refunded_total, order.currency))
		if went
		else _(
			"The shop shows no money given back. Is the money with us? Book this payment, and give the money back at the shop. Did no money come in? Delete the draft."
		),
		"tip": None,
		"who": None,
		"buttons": [
			_post(
				"payment_alone",
				{"payment": draft.name},
				_("Take it off the cancelled Sales Order"),
				_(
					"ERPNext books no payment that names a cancelled Sales Order. This press changes the draft. Then you book it."
				),
			)
			if names
			else _button(
				"open",
				_("Check and book the payment"),
				_("It opens the draft Payment Entry. Nothing is booked until you submit it."),
				doctype=PAYMENT,
				name=draft.name,
			)
		],
	}
	if frappe.has_permission(PAYMENT, "delete", doc=draft.name):
		card["buttons"].append(
			_post(
				"no_money_came",
				{"payment": draft.name},
				_("No money came in: delete the draft"),
				_("It deletes this draft Payment Entry. Nothing was booked with it."),
				confirm=_("Delete draft Payment Entry {0}? Do this only if no money came in.").format(
					draft.name
				),
				gone=_gone(PAYMENT, draft.name),
				minor=1,
			)
		)
	return {
		"mine": bool(frappe.has_permission(PAYMENT, "submit", doc=draft.name)),
		"card": card,
		"sentence": _("Accounts book its payment and the money that went back.")
		if went
		else _("Accounts look at its draft Payment Entry: book it, or delete it if no money came in."),
		"taken_back": True,
	}


def _names_a_cancelled_order(payment):
	return any(
		frappe.db.get_value(SALES_ORDER, name, "docstatus") != 1
		for name in frappe.get_all(
			"Payment Entry Reference",
			filters={"parent": payment, "parenttype": PAYMENT, "reference_doctype": SALES_ORDER},
			pluck="reference_name",
		)
	)


@frappe.whitelist(methods=["POST"])
def payment_alone(payment):
	"""The press for a draft whose Sales Order was cancelled with ERPNext's own menu."""
	frappe.get_doc(PAYMENT, payment).check_permission("write")
	if not name_no_cancelled_order(payment):
		once.done_already(payment)
	return payment


@frappe.whitelist(methods=["POST"])
def no_money_came(payment):
	"""The draft payment of an order that the shop took back is deleted, with the rights of whoever presses."""
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	doc = frappe.get_doc(PAYMENT, payment)
	doc.check_permission("read")
	name = frappe.db.get_value(ORDER, {"payment_entry": payment}, "name")
	if doc.docstatus != 0 or not name or not withdrawn_at_the_shop(frappe.get_doc(ORDER, name)):
		frappe.throw(
			_("This is not the draft payment of an order that the shop took back. Nothing was changed.")
		)
	frappe.delete_doc(PAYMENT, payment)
	return {"order": name}


def refund(order, facts):
	"""Money that the shop gave back and that is in the books as paid, where no credit note answers for it:
	the order was never invoiced, or less of it was. As a task, or None."""
	begun = _refund_of(order)
	if begun and begun.docstatus == 0:
		return _task(
			{
				"tone": "blue",
				"title": _("Book the money that went back"),
				"why": _("Its draft {0} is made. Check it, then submit it.").format(begun.name),
				"tip": None,
				"who": None,
				"buttons": [
					_button(
						"open",
						_("Check and book the money that went back"),
						_("It opens the draft Payment Entry. Nothing is booked until you submit it."),
						doctype=PAYMENT,
						name=begun.name,
					)
				],
			}
		)
	amount = to_write_down(order, facts.payment, facts.invoices)
	if not amount:
		return _to_give_back(order, facts)
	if by_hand(order, facts.payment):
		return {
			"mine": False,
			"card": None,
			"sentence": _(
				"Accounts write down by hand that {0} went back: this payment was also for another company."
			).format(_money(amount, order.currency)),
		}
	return _task(
		{
			"tone": "blue",
			"title": _("Write down the money that went back"),
			"why": _(
				"The shop gave back {0}, and Payment Entry {1} still counts it as the customer's money here."
			).format(_money(amount, order.currency), facts.payment.name),
			"tip": None,
			"who": None,
			"buttons": [
				{
					"action": "make",
					"method": HERE + "refund_for",
					"name": facts.payment.name,
					"label": _("Write down the money that went back"),
					"ask": None,
					"does": _(
						"It makes a draft Payment Entry with the amount filled in. Nothing is booked until you submit it."
					),
				}
			],
		},
		amount=_money(amount, order.currency),
	)


def _to_give_back(order, facts):
	"""The money of an order that was only cancelled at the shop, for accounts. As a task, or None."""
	amount = still_with_us(order, facts.payment, facts.invoices)
	if not amount:
		return None
	said = _money(amount, order.currency)
	return {
		"mine": _writes(),
		"card": {
			"tone": "orange",
			"case": "give_back",
			"title": _("Give the customer their money back"),
			"why": _(
				"The shop cancelled this order, and cancelling gives no money back. {0} of the customer's is still with us (Payment Entry {1}). Refund it on the order's page at the shop."
			).format(said, facts.payment.name),
			"tip": _(
				"Was it given back another way, such as Mobile Money? Enter it at the shop all the same, as a refund made by hand. Once the shop is read again, you write it down in the books here."
			),
			"who": None,
			"buttons": admin_pages.order_button(order),
		},
		"sentence": _(
			"Accounts give the customer {0} back: the order was cancelled, the money is still here."
		).format(said),
		"note": _("the customer's money is still to be given back"),
	}


def still_with_us(order, payment, found):
	"""How much of the customer's money is here for an order that the shop cancelled, beyond what the shop says
	it gave back, or 0. A shop that cancels an order gives no money back by itself: somebody presses Refund
	there, or nobody does. Goods that are with the customer come first (guided/after_sale.py), and what an
	invoice counts is answered with a credit note (guided/invoices.py)."""
	if not payment or payment.docstatus != 1 or not _cancelled(order) or by_hand(order, payment):
		return 0
	if found.booked or found.drafts or found.to_credit:
		return 0
	if order.sales_order and after_sale.with_the_customer(order.sales_order):
		return 0
	on_the_way = max(flt(order.refunded_total) - _written(payment.name), 0)
	left = held(payment.name) - on_the_way
	if left <= A_PESEWA or _written_by_hand(payment.name, left):
		return 0
	return flt(left, 2)


def _cancelled(order):
	"""Whether the shop says cancelled itself. Medusa's "archived" is an order that is finished with."""
	return str(order.store_status or "").split(" / ", 1)[0].strip() in ("cancelled", "canceled")


def _task(card, amount=None):
	return {
		"mine": _writes(),
		"card": card,
		"sentence": _("Accounts write down the {0} that went back to the customer.").format(amount)
		if amount
		else _("Accounts book the money that went back to the customer."),
		"note": _("the money that went back is still to write down"),
	}


def _writes():
	from cetech_commerce_bridge.guided.invoices import writes

	return bool(
		writes() and frappe.has_permission(PAYMENT, "create") and frappe.has_permission(PAYMENT, "submit")
	)


def to_write_down(order, payment, found):
	"""How much of the money that the shop gave back stands nowhere in the books, or 0. ``payment``: the
	order's Payment Entry. ``found``: its invoices (``invoices.of_order``): what they still count is answered
	with a credit note, and the money of a credit note is asked for there (guided/invoices.py)."""
	from cetech_commerce_bridge.guided import invoices

	if not payment or payment.docstatus != 1 or flt(order.refunded_total) <= A_PESEWA:
		return 0
	if found.to_credit or found.drafts or invoices.money_back(order, found):
		return 0
	if (
		order.intake_state != DEALT_WITH
		and not _stands_no_more(order)
		and not found.booked
		and not lowered.taken_off(order)
	):
		# A part was given back before anything left: the Sales Order is changed first.
		return 0
	credited = sum(abs(invoices.total(row)) for row in found.booked if cint(row.is_return))
	left = min(flt(order.refunded_total) - credited - _written(payment.name), held(payment.name))
	if left <= A_PESEWA or _written_by_hand(payment.name, left):
		return 0
	return flt(left, 2)


def _stands_no_more(order):
	from cetech_commerce_bridge.simple import withdrawn_at_the_shop

	return withdrawn_at_the_shop(order)


def _written(payment):
	"""What was written down already of the money of this payment that went back (``tie``). A shop may give a
	part back, and another part later."""
	return flt(
		frappe.db.sql(
			"""select sum(line.allocated_amount) from `tabPayment Entry Reference` line
			join `tabPayment Entry` back on back.name = line.reference_name
			where line.parent = %s and line.parenttype = %s and line.reference_doctype = %s
			and line.docstatus = 1 and back.docstatus = 1 and back.payment_type = 'Pay'""",
			(payment, PAYMENT, PAYMENT),
		)[0][0]
	)


def held(payment):
	"""What ERPNext still counts of this payment as money of the customer's that nothing was sold for."""
	return -flt(
		frappe.db.sql(
			"""select sum(amount) from `tabPayment Ledger Entry`
			where against_voucher_type = %s and against_voucher_no = %s and delinked = 0""",
			(PAYMENT, payment),
		)[0][0]
	)


def _written_by_hand(payment, amount):
	"""Whether somebody booked the same amount as paid to the same customer without this press, and ERPNext
	still holds it as open. Money that went back for another order is set against that one's payment."""
	came = frappe.db.get_value(
		PAYMENT, payment, ["party_type", "party", "company", "posting_date"], as_dict=True
	)
	paid = frappe.get_all(
		PAYMENT,
		filters={
			"docstatus": 1,
			"payment_type": "Pay",
			"party_type": came.party_type,
			"party": came.party,
			"company": came.company,
			"posting_date": (">=", came.posting_date),
			"unallocated_amount": (">", A_PESEWA),
		},
		fields=["name", "received_amount"],
	)
	return any(
		abs(flt(row.received_amount) - amount) <= A_PESEWA and -held(row.name) > A_PESEWA for row in paid
	)


def by_hand(order, payment):
	"""A payment for goods of two companies, or one whose charges were taken off: its parts are for a person."""
	return bool(
		order.get("owed_entry")
		or frappe.db.exists("Payment Entry Deduction", {"parent": payment.name, "parenttype": PAYMENT})
	)


def _refund_of(order):
	name = order.get("refund_entry")
	return name and frappe.db.get_value(PAYMENT, name, ["name", "docstatus"], as_dict=True)


@frappe.whitelist(methods=["POST"])
def refund_for(source_name, target_doc=None):
	"""A draft Payment Entry of the kind Pay for the money of this payment that the shop gave back: out of the
	account it had come into. Saved at once, with the rights of whoever presses, so that a second press finds
	it. Whoever books it writes the reference of the refund."""
	from cetech_commerce_bridge.guided import orders

	frappe.has_permission(PAYMENT, "create", throw=True)
	came = frappe.get_doc(PAYMENT, source_name)
	came.check_permission("read")
	name = frappe.db.get_value(ORDER, {"payment_entry": source_name}, "name")
	if not name:
		frappe.throw(_("This payment is of no order of a shop. Nothing was made."))
	frappe.db.get_value(ORDER, name, "name", for_update=True)
	order = frappe.get_doc(ORDER, name)
	begun = _refund_of(order)
	if begun and begun.docstatus == 0:
		return once.draft(PAYMENT, begun.name)
	facts = orders._facts(order)
	amount = to_write_down(order, facts.payment, facts.invoices)
	if not amount or by_hand(order, facts.payment):
		once.done_already(source_name)
	entry = _pay_back(came, order, amount)
	entry.insert()
	frappe.db.set_value(ORDER, name, "refund_entry", entry.name, update_modified=False)
	return entry


def _pay_back(came, order, amount):
	from cetech_commerce_bridge import order_tags

	rate = flt(came.target_exchange_rate) or 1
	entry = frappe.get_doc(
		{
			"doctype": PAYMENT,
			"payment_type": "Pay",
			"company": came.company,
			"posting_date": nowdate(),
			"mode_of_payment": came.mode_of_payment,
			"party_type": came.party_type,
			"party": came.party,
			"paid_from": came.paid_to,
			"paid_to": came.paid_from,
			"paid_amount": flt(amount / rate, 2),
			"received_amount": amount,
			"source_exchange_rate": rate,
			"target_exchange_rate": 1,
			"reference_no": _("Refund of {0}").format(came.reference_no or order.order_number)[:140],
			"reference_date": nowdate(),
			"cost_center": came.cost_center,
			"custom_remarks": 1,
			"remarks": _(
				"Given back at the store for store order {0}: the money of Payment Entry {1}."
			).format(order.order_number, came.name),
		}
	)
	for field in (order_tags.PLATFORM, order_tags.ORDER_NUMBER, "sales_channel"):
		if order_tags.has_field(PAYMENT, field) and came.get(field):
			entry.set(field, came.get(field))
	return entry


def tie(doc, method=None):
	"""Payment Entry, on submit: money that went back is set against the payment it had come with, as ERPNext's
	Payment Reconciliation does. Without it both stand as open amounts of the customer's, and ERPNext would
	offer the first as already paid on their next invoice. It never stops the booking."""
	if doc.payment_type != "Pay" or doc.party_type != "Customer":
		return
	came = frappe.db.get_value(ORDER, {"refund_entry": doc.name}, "payment_entry")
	if not came or frappe.db.get_value(PAYMENT, came, "docstatus") != 1:
		return
	frappe.db.savepoint("cetech_tie_refund")
	try:
		_reconcile(doc, came)
	except Exception as error:
		frappe.db.rollback(save_point="cetech_tie_refund")
		frappe.clear_messages()
		doc.log_error(_("Store app: money that went back is not set against its payment"))
		doc.add_comment(
			"Comment",
			_(
				"This money is not set against Payment Entry {0} yet ({1}). Open Payment Reconciliation for this customer and match the two."
			).format(came, " ".join(frappe.utils.strip_html(str(error)).split())[:200]),
		)


def _reconcile(refunded, came):
	matching = frappe.get_doc("Payment Reconciliation")
	matching.update(
		{
			"company": refunded.company,
			"party_type": refunded.party_type,
			"party": refunded.party,
			"receivable_payable_account": refunded.paid_to,
			"payment_name": came,
			"invoice_name": refunded.name,
		}
	)
	matching.get_unreconciled_entries()
	payments = [row.as_dict() for row in matching.payments if row.reference_name == came]
	owed = [row.as_dict() for row in matching.invoices if row.invoice_number == refunded.name]
	if not payments or not owed:
		raise frappe.ValidationError(_("ERPNext does not list both as open"))
	matching.allocate_entries(frappe._dict(invoices=owed, payments=payments))
	matching.reconcile()
	_without_message(_("Successfully Reconciled"))


def _without_message(text):
	"""Leave out a message of ERPNext's that stands in the way of the next step. ``{0}`` stands for anything."""
	parts = [part.strip() for part in text.split("{0}") if part.strip()]
	frappe.local.message_log = [
		row
		for row in frappe.local.message_log or []
		if not all(part in str(row.get("message")) for part in parts)
	]


def forget(doc, method=None):
	"""Payment Entry, on delete: the store order forgets it, so that it can be written again."""
	for name in frappe.get_all(ORDER, filters={"refund_entry": doc.name}, pluck="name"):
		frappe.db.set_value(ORDER, name, "refund_entry", None, update_modified=False)


def refunds():
	"""Rows for the list of accounts (guided/invoices.py): orders whose money went back and stands in the books
	as the customer's still, drafts of it to book, and cancelled orders whose money nobody gave back."""
	from cetech_commerce_bridge.guided import orders

	rows = frappe.db.sql(
		f"""select bo.name from `tabBridge Store Order` bo
		join `tabPayment Entry` came on came.name = bo.payment_entry and came.docstatus = 1
		where (bo.refunded_total > {A_PESEWA} or bo.store_status = 'cancelled' or bo.store_status like 'canceled%%')
		and (select sum(kept.amount) from `tabPayment Ledger Entry` kept
			where kept.against_voucher_type = 'Payment Entry' and kept.against_voucher_no = came.name
			and kept.delinked = 0) < -{A_PESEWA}{own_limits.only(PAYMENT, "came")}
		order by bo.modified asc limit {MOST_LOOKED_AT}""",
		{},
		pluck=True,
	)
	found = []
	for name in rows if _writes() else []:
		order = frappe.get_doc(ORDER, name)
		begun = _refund_of(order)
		facts = orders._facts(order)
		draft = begun and begun.docstatus == 0
		amount = None if draft else to_write_down(order, facts.payment, facts.invoices)
		here = 0 if draft or amount else still_with_us(order, facts.payment, facts.invoices)
		if not draft and not here and (not amount or by_hand(order, facts.payment)):
			continue
		found.append(
			frappe._dict(
				kind="refund_draft" if draft else "give_back" if here else "refund",
				name=begun.name if draft else facts.payment.name,
				store_order=name,
				order_number=order.order_number,
				shop=order.store_name or order.external_instance,
				day=order.modified,
				amount=amount or here or flt(frappe.db.get_value(PAYMENT, begun.name, "received_amount")),
				currency=order.currency,
			)
		)
	return found


# Small things
# ------------


def _order_of(sales_order):
	names = [
		name
		for name in (
			sales_order,
			sales_order and frappe.db.get_value(SALES_ORDER, sales_order, "amended_from"),
		)
		if name
	]
	found = names and frappe.get_all(ORDER, filters={"sales_order": ("in", names)}, pluck="name", limit=1)
	return frappe.get_doc(ORDER, found[0]) if found else None


def _notes(sales_order):
	return frappe.db.sql(
		"""select distinct note.name, note.docstatus from `tabDelivery Note` note
		join `tabDelivery Note Item` line on line.parent = note.name
		where line.against_sales_order = %s and note.docstatus < 2""",
		sales_order,
		as_dict=True,
	)


def _lines(note):
	return [
		{"pieces": row.qty, "title": sold_by.title(row)}
		for row in frappe.get_all(
			NOTE + " Item", filters={"parent": note}, fields=["qty", *sold_by.FIELDS], order_by="idx"
		)
	]


def _pieces(lines):
	said = [f"{flt(row['pieces']):g} x {row['title']}" for row in lines[:3]]
	if len(lines) > 3:
		said.append(_("{0} more").format(len(lines) - 3))
	return ", ".join(said)


def _money(amount, currency):
	return amount_said(amount, currency)


def _gone(doctype, name):
	"""What a press deletes: a form that shows it leads on to the first page of Orders and Shops."""
	return {"doctype": doctype, "name": name}


def _post(function, args, label, does, **more):
	"""A press that calls one of the functions above (public/js/store_guided_orders.js, ``post``)."""
	return _button("post", label, does, method=HERE + function, args=args, **more)


def _button(action, label, does, **more):
	return {"action": action, "label": label, "ask": None, "does": does, **more}
