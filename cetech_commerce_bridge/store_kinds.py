# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Which kind of store a connection is for, so that each kind's hourly work takes only its own stores.

The kind is the System Code of the store's PIM External System (``woocommerce``, ``medusa``),
kept on the Store Connection as Kind of Store. WooCommerce came first: a store of any kind that
has no folder of its own here is taken as a WooCommerce store, as it always was.
"""

import frappe

from cetech_commerce_bridge.one_page import once_a_page

CONNECTION = "Bridge Store Connection"
INSTANCE = "PIM External Instance"
SYSTEM = "PIM External System"
MEDUSA = "medusa"
WOOCOMMERCE = "woocommerce"
# The kinds that have a folder of their own besides WooCommerce.
OWN_FOLDER = (MEDUSA,)
# The line of jobs in which orders are read, paid orders are submitted and payments are looked up. Both
# workers serve it, so an order never waits behind a long job, such as bringing in a shop's products
# (staging, 2 Jan 2027: 26 minutes).
READING_LINE = "default"


@once_a_page
def kind_of(store):
	"""The kind of store a store (its External Instance) is: its System Code, or None."""
	kind = (
		frappe.db.get_value(CONNECTION, store, "store_kind") if frappe.db.exists(CONNECTION, store) else None
	)
	if kind:
		return kind
	system = frappe.db.get_value(INSTANCE, store, "external_system")
	return frappe.db.get_value(SYSTEM, system, "system_code") if system else None


def stores(filters, kind=WOOCOMMERCE):
	"""The stores whose connections match these filters and are of this kind."""
	found = frappe.get_all(CONNECTION, filters=filters, pluck="external_instance")
	if kind in OWN_FOLDER:
		return [store for store in found if kind_of(store) == kind]
	return [store for store in found if kind_of(store) not in OWN_FOLDER]
