# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Cashiers sell at the till only (tills.py)."""

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.tills import CASHIER_ROLE, refuse_desk_invoice_for_cashier

HOOK = "cetech_commerce_bridge.tills.refuse_desk_invoice_for_cashier"


class TestCashiersSellAtTheTillOnly(PIMTestCase):
	def setUp(self):
		super().setUp()
		for role in (CASHIER_ROLE, "Accounts User"):
			if not frappe.db.exists("Role", role):
				frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert()

	def _user(self, email, roles):
		user = frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
		frappe.set_user(user.name)
		return user

	def _invoice(self, is_pos):
		return frappe._dict(doctype="Sales Invoice", is_pos=is_pos)

	def test_the_hook_is_registered(self):
		self.assertEqual(hooks.doc_events["Sales Invoice"]["validate"], HOOK)

	def test_a_cashier_may_make_a_till_invoice(self):
		self._user("till.cashier@cetech-test.test", [CASHIER_ROLE])
		refuse_desk_invoice_for_cashier(self._invoice(is_pos=1))

	def test_a_cashier_may_not_make_a_desk_invoice(self):
		self._user("desk.cashier@cetech-test.test", [CASHIER_ROLE])
		with self.assertRaises(frappe.ValidationError) as caught:
			refuse_desk_invoice_for_cashier(self._invoice(is_pos=0))
		self.assertIn("till only", str(caught.exception))

	def test_a_cashier_who_also_does_accounts_may_make_a_desk_invoice(self):
		self._user("accounts.cashier@cetech-test.test", [CASHIER_ROLE, "Accounts User"])
		refuse_desk_invoice_for_cashier(self._invoice(is_pos=0))

	def test_someone_without_the_cashier_role_is_untouched(self):
		self._user("desk.clerk@cetech-test.test", ["Accounts User"])
		refuse_desk_invoice_for_cashier(self._invoice(is_pos=0))

	def test_administrator_and_migrations_are_untouched(self):
		refuse_desk_invoice_for_cashier(self._invoice(is_pos=0))
		self._user("migrate.cashier@cetech-test.test", [CASHIER_ROLE])
		frappe.flags.in_migrate = True
		try:
			refuse_desk_invoice_for_cashier(self._invoice(is_pos=0))
		finally:
			frappe.flags.in_migrate = False
