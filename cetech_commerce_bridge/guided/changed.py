# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that somebody at the shop changed after its Sales Order was made.

A shop lets its staff change an order that waits for its payment: a piece more, another product, another
delivery charge. The reading sees it and the order waits for a person (``woocommerce/orders.py``,
``_changed_at_the_store``). Until 31 Dec 2026 its page said **Check the payment**, with **The payment is right**
as its main button, while the Sales Order still had what was first ordered: whoever pressed it sent the
customer too little. And where the new total ended in 0.00 it even said that the shop gave 0.00 back.

- Now the page says what differs, product by product, and the main button follows from that.
- **A draft** is made again from the shop's order in one press, by the same function that made it first, so
  its prices, tax and delivery charge are right without typing. The person says what they checked of the
  payment, because the order costs something else now.
- **A submitted Sales Order** is changed by a person in ERPNext (Update Items). Once it says the same as the
  shop, **The payment is right** is the main button.

Nothing is kept for this: the shop's order and the Sales Order are compared each time.
"""

import json

import frappe
from frappe import _
from frappe.utils import flt, now_datetime

from cetech_commerce_bridge.amounts import amount_said
from cetech_commerce_bridge.guided import once
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of
from cetech_commerce_bridge.wording import says_it_was_changed

SALES_ORDER, ORDER = "Sales Order", "Bridge Store Order"
A_PESEWA = 0.01
# How many products that differ are named before the rest is only counted.
NAMED = 3


def waits(order):
	"""Whether the order waits for a person because the shop changed it, and nothing else happened since."""
	return bool(
		order.payment_problem
		and order.sales_order
		and flt(order.refunded_total) <= 0
		and says_it_was_changed(order.problem)
	)


def say_so(card, order, facts):
	"""The card of such an order: what differs, and the press that puts it right. Returns whether it is one."""
	standing = facts.sales_order
	if not standing or standing.docstatus > 1 or not waits(order):
		return False
	goods = differences(order)
	now, ours = flt(order.total), flt(standing.grand_total)
	amount = abs(now - ours) > A_PESEWA
	draft = standing.docstatus == 0
	said = [
		_("The shop's order is {0} now, and Sales Order {1} is {2}.").format(
			amount_said(now, order.currency), standing.name, amount_said(ours, order.currency)
		)
		if amount
		else _("The shop's order and Sales Order {0} are both {1}.").format(
			standing.name, amount_said(now, order.currency)
		)
	]
	if goods:
		said.append(_("What differs: {0}.").format("; ".join(_named(goods))))
	elif amount:
		if not _only_a_charge(order):
			said.append(_("The goods are the same."))
		if not draft:
			said.append(
				_(
					"ERPNext does not change the delivery charge of a submitted Sales Order: accounts put it right on the customer's invoice."
				)
			)
	same = not goods and not amount
	card.update(
		title=_("The Sales Order says the same as the shop now")
		if same
		else _("The shop changed this order"),
		why=" ".join(said),
		tip=None,
	)
	if not card.get("buttons"):
		return True
	again = draft and not same and frappe.has_permission(SALES_ORDER, "delete", standing.name)
	by_hand = bool(goods or (draft and amount)) and not again
	for button in card["buttons"]:
		if button["action"] == "accept_payment":
			button["minor"] = 1 if again or by_hand else 0
		elif button.get("doctype") in (SALES_ORDER, "Delivery Note"):
			button.pop("make_note", None)
			button.update(
				action="open",
				doctype=SALES_ORDER,
				name=standing.name,
				minor=0 if by_hand else 1,
				label=_("Change the Sales Order") if by_hand else _("Open the Sales Order"),
				does=_("It opens the draft: change it to what the shop's order says, then save it.")
				if draft
				else _("On the Sales Order, Update Items changes what is sent. Opening it changes nothing."),
			)
	if again:
		card["why"] += " " + _("Has the customer paid what it costs now? Then have the draft made again.")
		card["buttons"].insert(
			0,
			{
				"action": "make_again",
				"label": _("Make the Sales Order again"),
				"ask": _("What did you check about the payment of {0}?").format(
					amount_said(now, order.currency)
				),
				"does": _(
					"It deletes the draft and makes a new one from the shop's order as it is now. Nothing is held or booked until you submit that one."
				),
			},
		)
	elif by_hand:
		card["why"] += " " + _("Change the Sales Order first, then press The payment is right.")
	else:
		card["why"] += " " + _("Is the payment right too? Then press The payment is right.")
	# The main button stands first.
	card["buttons"].sort(key=lambda button: bool(button.get("minor")) or button["action"] == "deal_with")
	return True


def differences(order):
	"""``[(name, at the shop, on the Sales Order)]`` for each product whose pieces differ. A line of the shop
	that ERPNext knows no Item for has None on the Sales Order. An order that holds only a charge has no
	goods to compare: its amount says all."""
	if _only_a_charge(order):
		return []
	shop, unknown = _at_the_shop(order)
	ours, names = {}, {}
	for row in frappe.get_all(
		SALES_ORDER + " Item",
		filters={"parent": order.sales_order, "parenttype": SALES_ORDER},
		fields=["item_code", "item_name", "stock_qty"],
		order_by="idx",
	):
		ours[row.item_code] = ours.get(row.item_code, 0) + flt(row.stock_qty)
		names[row.item_code] = row.item_name
	found = []
	for item in dict.fromkeys([*shop, *ours]):
		there, here = flt(shop.get(item), 3), flt(ours.get(item), 3)
		if there != here:
			name = names.get(item) or frappe.db.get_value("Item", item, "item_name") or item
			found.append((name, there, here))
	return found + [(name, pieces, None) for name, pieces in unknown]


def _record(order):
	try:
		return json.loads(order.store_record or "{}")
	except ValueError:
		return {}


def _only_a_charge(order):
	from cetech_commerce_bridge.woocommerce.orders import only_a_charge

	return kind_of(order.external_instance) != MEDUSA and bool(only_a_charge(_record(order)))


def _at_the_shop(order):
	"""``({item: pieces}, [(name, pieces)] that ERPNext does not know)`` of the shop's order as it was last read,
	with the Items found as the draft's own function finds them."""
	from cetech_commerce_bridge.medusa.packs import sold_item
	from cetech_commerce_bridge.woocommerce.orders import _line_item

	record, medusa = _record(order), kind_of(order.external_instance) == MEDUSA
	found, unknown = {}, []
	for line in record.get("items" if medusa else "line_items") or []:
		pieces = flt(line.get("quantity"))
		if medusa:
			item, pack = sold_item(str(line.get("variant_sku") or "").strip())
		else:
			item, pack = _line_item(order.external_instance, line)
		if item:
			found[item] = found.get(item, 0) + pieces * (flt(pack) or 1)
		elif pieces:
			unknown.append((line.get("name") or line.get("title") or line.get("sku"), pieces))
	return found, unknown


def _named(goods):
	said = []
	for name, there, here in goods[:NAMED]:
		if here is None:
			said.append(_("{0} x {1}, which ERPNext does not know").format(f"{there:g}", name))
		else:
			said.append(
				_("{0}: {1} at the shop, {2} on the Sales Order").format(name, f"{there:g}", f"{here:g}")
			)
	if len(goods) > NAMED:
		said.append(_("{0} more").format(len(goods) - NAMED))
	return said


@frappe.whitelist(methods=["POST"])
def make_again(name, note):
	"""The draft Sales Order of an order that the shop changed is deleted and made again from the shop's order.
	``note`` is what the person checked of its payment. ERPNext's rights say who may delete a draft."""
	from cetech_commerce_bridge.woocommerce.orders import READERS, WAITING, _check, _set, make_sales_order

	_check(READERS)
	note = " ".join(str(note or "").split())[:500]
	if not note:
		frappe.throw(_("Say what was checked, in a few words."), frappe.ValidationError)
	order = frappe.get_doc(ORDER, name, for_update=True)
	if not waits(order):
		once.done_already(order.sales_order or name)
	draft = frappe.get_doc(SALES_ORDER, order.sales_order)
	if draft.docstatus:
		frappe.throw(
			_("Sales Order {0} is submitted already. Change it there. Nothing was changed.").format(
				draft.name
			),
			title=_("Not a draft any more"),
		)
	draft.check_permission("delete")
	# ERPNext deletes nothing that another record names, and the store order names its draft.
	order.update(
		{
			"sales_order": None,
			"erpnext_total": 0,
			"payment_problem": 0,
			"payment_checked_by": frappe.session.user,
			"payment_checked_on": now_datetime(),
			"payment_check_note": note,
		}
	)
	_set(order, WAITING, None)
	frappe.delete_doc(SALES_ORDER, draft.name)
	state = make_sales_order(name)
	made = frappe.db.get_value(ORDER, name, "sales_order")
	# ERPNext gives the number of a draft that was the last one to the next: the two can be the same.
	order.add_comment(
		"Comment",
		_(
			"The shop changed this order. Its draft Sales Order was deleted and made again from the shop's order: {0}."
		).format(made)
		if made
		else _("The shop changed this order. Its draft Sales Order {0} was deleted.").format(draft.name),
	)
	return {"Made": 1 if made else 0, "state": state, "sales_order": made}
