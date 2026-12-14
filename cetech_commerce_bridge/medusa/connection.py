# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Test a Medusa store's connection: read three small things from the store, and write down what came back.

Reads the store's regions (their currency), the number of its products and its stock locations,
and says how many locations name an ERPNext company and warehouse that may be used. Changes
nothing at the store. A test that could not read leaves what was known before.
"""

import frappe
from cetech_pim.publication.sync_log import safe_error_message
from frappe import _
from frappe.utils import now_datetime

from cetech_commerce_bridge.medusa.client import (
	CONNECTION,
	MedusaClient,
	NoKey,
	StoreRefused,
	StoreUnreachable,
	no_key_words,
	why_unreachable,
)
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.wording import in_words

WORKS = "Works"
REFUSED = "Refused"
UNREACHABLE = "Could Not Reach"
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

	values = {}
	try:
		client = MedusaClient(name)
		regions = client.get("regions", {"fields": "id,currency_code", "limit": 50}).data or {}
		products = client.get("products", {"fields": "id", "limit": 1})
		locations = location_map(client)
		currencies = sorted(
			{str(row.get("currency_code") or "").upper() for row in regions.get("regions") or []} - {""}
		)
		usable = [row for row in locations.values() if not row.problem]
		values.update(
			store_currency=", ".join(currencies)[:10] or None,
			products_at_store=products.count,
		)
		if len(currencies) == 1:
			values["store_main_currency"] = currencies[0]
		note = _("The store answered and accepted the key. {0}; {1}.").format(
			in_words(len(locations), _("1 stock location"), _("{0} stock locations")),
			in_words(
				len(usable),
				_("1 names an ERPNext company and warehouse that can be used"),
				_("{0} name an ERPNext company and warehouse that can be used"),
			),
		)
		problems = [row.problem for row in locations.values() if row.problem]
		if problems:
			note += " " + " ".join(problems)
		result = WORKS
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
				"The store did not accept the key ({0}). Check that the whole secret API key was copied and that it was not revoked at Medusa."
			).format(exc)
		elif exc.status == 0:
			note = _(
				"The store's address does not start with https://. A System Manager corrects the Base URL on the store's External Instance."
			)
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
