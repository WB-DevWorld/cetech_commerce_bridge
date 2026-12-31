# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Test a store's connection: read two small things from the store, and write down what came back.

Reads the store's status (its WooCommerce version and currency) and the number of its products.
Changes nothing at the store. Keeps none of what the store sent but those three facts, the store's
main currency, and whether it adds tax on top of its prices. A test that could not read one of them leaves what was known before: with no
key, or a store that cannot be reached or says no, nothing that was known is emptied.
"""

import frappe
from cetech_pim.api import safe_error_message
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce.client import (
	CONNECTION,
	NoKey,
	ReadOnlyClient,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)

WORKS = "Works"
REFUSED = "Refused"
UNREACHABLE = "Could Not Reach"
# No key has been entered: nothing was asked of the store, so it was neither reached nor refused.
NO_KEY = "No Key"


@frappe.whitelist(methods=["POST"])
def test_connection(name):
	"""Try the connection now. Returns the result in the words of the Result box."""
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(
			_("Your login may not test a store's connection. Ask a PIM Manager."), frappe.PermissionError
		)
	if not frappe.db.exists(CONNECTION, name):
		frappe.throw(_("This connection does not exist. Load the page again."), frappe.DoesNotExistError)

	# Only what this test read is written: the staff guide's walk of 30 Nov 2026 saw a test with no
	# key empty the store's currency and main currency that were known before.
	values = {}
	try:
		client = ReadOnlyClient(name)
		status = client.get("system_status").data or {}
		products = client.get("products", {"per_page": 1, "status": "any", "_fields": "id"})
		environment = status.get("environment") or {}
		settings = status.get("settings") or {}
		values.update(
			store_version=str(environment.get("version") or "")[:40] or None,
			store_currency=str(settings.get("currency") or "")[:10] or None,
			products_at_store=products.total,
		)
		if main := main_currency(client):
			values["store_main_currency"] = main
		if (on_top := adds_tax_on_top(client)) is not None:
			values["adds_tax_on_top"] = int(on_top)
		result, note = WORKS, _("The store answered and accepted the key.")
	except StoreUnreachable as exc:
		result, note = (
			UNREACHABLE,
			_("The store could not be reached: {0}. Check its address and that it is up.").format(
				why_unreachable(exc)
			),
		)
	except NoKey:
		result, note = NO_KEY, no_key_words()
	except StoreRefused as exc:
		if exc.status in (401, 403):
			note = _(
				"The store did not accept the key ({0}). Check that it was copied whole and not revoked."
			).format(exc)
		else:
			note = _("The store answered with a refusal: {0}").format(exc)
		result = REFUSED
	doc = frappe.get_doc(CONNECTION, name)
	doc.update(
		{
			**values,
			"last_test_result": result,
			"last_tested_on": now_datetime(),
			"last_tested_by": user,
			"last_test_note": safe_error_message(note),
		}
	)
	doc.flags.from_connection_test = True
	doc.flags.ignore_permissions = True
	doc.save()
	return result


def main_currency(client):
	"""The store's main currency, from its own settings: the one its prices are kept in, or None.

	Read apart from the store's status, because a currency switcher at the store (WOOCS on the
	staging shop) makes the status report the currency it shows the asker, not the store's own.
	None when the store refuses this reading (a key whose user may not read the store's settings).
	"""
	try:
		answer = client.get("settings/general/woocommerce_currency")
	except StoreRefused:
		return None
	data = answer.data if isinstance(answer.data, dict) else {}
	return str(data.get("value") or "")[:10] or None


def adds_tax_on_top(client):
	"""Whether the store adds tax to the prices it holds: taxes are switched on there, and its prices are
	entered without them. None when the store refuses this reading.

	What ERPNext sends is the price the customer pays, tax inside (``prices.no_prices_now``)."""
	try:
		taxes = (client.get("settings/general/woocommerce_calc_taxes").data or {}).get("value")
		inside = (client.get("settings/tax/woocommerce_prices_include_tax").data or {}).get("value")
	except (StoreRefused, AttributeError):
		return None
	if taxes not in ("yes", "no"):
		return None
	return taxes == "yes" and inside == "no"
