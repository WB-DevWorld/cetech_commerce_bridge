# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that stops because its shop's settings lack an account, a company or a warehouse.

The order's page said what is missing, and offered **Make its draft Sales Order**, which gives the same answer
again until somebody finds the box in the settings. Now that box is one press away for whoever may write it,
the others read who does it, and once it is filled in the page says so. A WooCommerce shop's orders only: a
Medusa store reads its accounts from the stock location too (``medusa/orders.py``).
"""

import json

import frappe
from frappe import _
from frappe.utils import cint

from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of

CASE = "shop_settings"
# The boxes an order cannot do without, whatever it holds.
ALWAYS = ("order_company", "order_warehouse")


def say_so(card, order):
	"""Say on the card which box is empty and lead there. True when the card is about the settings now."""
	if order.sales_order or cint(order.payment_problem) or order.intake_state != "Needs a Person":
		return False
	if kind_of(order.external_instance) == MEDUSA or not order.store_record:
		return False
	from cetech_commerce_bridge.woocommerce.orders import (
		charge_words,
		charges_of,
		no_account_words,
		no_fee_item_words,
		only_a_charge,
		place_of,
	)

	settings = store_values(order.external_instance)
	if not settings:
		return False
	record = json.loads(order.store_record)
	charges = charges_of(order, record, settings)
	alone = only_a_charge(record)
	doctype, name = place_of(settings)
	boxes = (*ALWAYS, *(charge.box for charge in charges), *(["fee_item"] if alone else []))
	labels = {box: _(frappe.get_meta(doctype).get_label(box)) for box in boxes}
	empty = [labels[box] for box in ALWAYS if not settings.get(box)]
	without = [charge for charge in charges if not charge.account]
	no_item = alone and not settings.fee_item
	make = [button for button in card["buttons"] if button.get("action") == "make"]
	rest = [button for button in card["buttons"] if button.get("action") != "make"]
	if not empty and not without and not no_item:
		if not make or not any(label in str(order.problem or "") for label in labels.values()):
			return False
		card.update(
			title=_("The shop's settings are complete now"),
			why=_("What this order lacked is chosen. Make its draft Sales Order."),
			tip=None,
		)
		return True
	may = frappe.has_permission(doctype, "write", doc=name)
	said = [_("{0} is empty in the settings of this shop.").format(", ".join(empty))] if empty else []
	said += [no_account_words(charge, settings, order.currency, may) for charge in without]
	if no_item:
		said.append(charge_words(alone, order.currency))
		said.append(no_fee_item_words(settings, may))
	card.update(
		title=_("The shop's settings lack something"),
		why=" ".join(said),
		tip=_("Once it is chosen, every later order of this shop has it too.") if may else None,
		buttons=[
			*([_there(doctype, name)] if may else []),
			*({**button, "minor": 1} for button in make),
			*rest,
		],
		case=CASE,
	)
	if not may:
		card["who"] = _("A System Manager chooses it in the shop's settings.")
	return True


def _there(doctype, name):
	return {
		"action": "open",
		"label": _("Choose it in the shop's settings"),
		"does": _("Then come back to this order: it goes on from here."),
		"doctype": doctype,
		"name": name,
	}
