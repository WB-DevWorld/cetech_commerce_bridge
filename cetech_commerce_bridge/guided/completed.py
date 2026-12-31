# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods have all gone while its shop still calls it Processing.

A WooCommerce shop is told that an order is delivered only where **Tell the Store When an Order Is
Delivered** is ticked on its connection (``woocommerce/order_progress.py``). Everywhere else somebody sets
the order to Completed in the shop's own admin, and until 31 Dec 2026 the order's page said "Nothing more
needs doing" there (found in the role-played business day before the staff test).

So the page says it, with one press to the order at the shop:

- once ERPNext has delivered all of a paid order, and no run or Shipment says that the goods are still on
  their way or came back;
- only while the shop's own word, as it was read last, is Processing or On hold: the same two that the
  send list would change;
- never for an order the shop took back, nor where the shop is told by itself: a change that waits or was
  refused stands on the send list, with its reason;
- not for cash on delivery that nobody has marked as paid at the shop: Completed there means paid too.

Nothing is sent and nothing is changed here. Who may change an order at the shop is not known in ERPNext, so
the page tells whoever checks orders or sends goods, names the login that it takes, and offers the next order
of a list all the same.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt

from cetech_commerce_bridge.store_kinds import CONNECTION, WOOCOMMERCE, kind_of
from cetech_commerce_bridge.woocommerce import admin_pages

# The words of WooCommerce's own admin, which the person looks for there.
STILL_OPEN = {"processing": "Processing", "on-hold": "On hold"}
# The kind of work on the order's page (``orders._whose_work``): it is on none of the lists of ERPNext.
AT_THE_SHOP = "shop"


def waits(order, facts, on_the_way):
	"""Whether somebody still has to set this order to Completed at its shop."""
	sales_order = facts.sales_order
	return bool(
		_status(order) in STILL_OPEN
		and order.get("date_paid")
		and not facts.get("withdrawn")
		and not facts.get("back")
		and not on_the_way
		and sales_order
		and sales_order.docstatus == 1
		and not cint(sales_order.skip_delivery_note)
		and flt(sales_order.per_delivered) >= 100
		and kind_of(order.external_instance) == WOOCOMMERCE
		and not cint(frappe.db.get_value(CONNECTION, order.external_instance, "tell_store_completed"))
	)


def _status(order):
	return str(order.get("store_status") or "").lower()


def _deals_with_orders():
	"""Whoever checks a shop's orders or sends their goods. Accounts have no part in it."""
	return any(frappe.has_permission(doctype, "submit") for doctype in ("Sales Order", "Delivery Note"))


def say_so(card, also, order, facts, on_the_way):
	"""Beside whatever else is open on the order, or in place of "Nothing more needs doing"."""
	if not waits(order, facts, on_the_way) or not _deals_with_orders():
		return
	words = _(
		'All of its goods have gone, and the shop still says "{0}". Open the order there, set its status to Completed and press Update. ERPNext reads that within a few minutes.'
	).format(STILL_OPEN[_status(order)])
	buttons = admin_pages.order_button(order)
	who = _("Somebody with a login at the shop does this.")
	if card.get("buttons") or also or card.get("tone") != "green":
		also.append(
			{"title": _("Set it to Completed at the shop"), "why": f"{words} {who}", "buttons": buttons}
		)
		return
	card.update(tone="blue", why=words, who=who, buttons=buttons, work=AT_THE_SHOP)
