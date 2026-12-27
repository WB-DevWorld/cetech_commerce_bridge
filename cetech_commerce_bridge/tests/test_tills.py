# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The tills: who sells there, where the change comes from, and a cashier's own till (tills.py)."""

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tills import (
	CASHIER_ROLE,
	change_from_own_cash,
	my_tills,
	refuse_desk_invoice_for_cashier,
)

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
		self.assertIn(HOOK, hooks.doc_events["Sales Invoice"]["validate"])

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


class TestTheChangeOfATillSale(PIMTestCase):
	"""ERPNext's till screen starts from the login's default company, also at another company's till."""

	def setUp(self):
		super().setUp()
		erp.test_company()
		self.cash = frappe.db.get_value(
			"Account", {"company": erp.COMPANY, "account_type": "Cash", "is_group": 0}
		)
		frappe.db.set_value("Company", erp.COMPANY, "default_cash_account", self.cash)
		self.elsewhere = "_Bridge Cash Elsewhere"
		frappe.get_doc(
			{"doctype": "Account", "name": self.elsewhere, "account_name": "Cash", "company": "Another One"}
		).db_insert()

	def _change_account(self, account, **values):
		sale = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"is_pos": 1,
				"company": erp.COMPANY,
				"account_for_change_amount": account,
				**values,
			}
		)
		change_from_own_cash(sale)
		return sale.account_for_change_amount

	def test_the_hook_is_registered(self):
		self.assertIn(
			"cetech_commerce_bridge.tills.change_from_own_cash", hooks.doc_events["Sales Invoice"]["validate"]
		)

	def test_the_account_of_another_company_gives_way_to_the_cash_of_this_sale(self):
		paid = [
			{"mode_of_payment": "Mobile Money", "type": "Phone", "account": "Momo"},
			{"mode_of_payment": "Cash", "type": "Cash", "account": "The drawer"},
		]
		self.assertEqual(self._change_account(self.elsewhere, payments=paid), "The drawer")
		self.assertEqual(self._change_account(self.elsewhere), self.cash, "no cash row: the company's own")

	def test_an_account_nobody_paid_to_gives_way_unless_change_has_lines_of_its_own(self):
		paid = [{"mode_of_payment": "Cash", "type": "Cash", "account": "The drawer"}]
		frappe.db.set_single_value("POS Settings", "post_change_gl_entries", 0)
		self.assertEqual(self._change_account(self.cash, payments=paid), "The drawer")
		frappe.db.set_single_value("POS Settings", "post_change_gl_entries", 1)
		self.assertEqual(self._change_account(self.cash, payments=paid), self.cash)

	def test_the_company_s_own_account_an_empty_one_and_a_desk_invoice_stay(self):
		self.assertEqual(self._change_account(self.cash), self.cash)
		self.assertIsNone(self._change_account(None))
		self.assertEqual(self._change_account(self.elsewhere, is_pos=0), self.elsewhere)


class TestMyTills(PIMTestCase):
	def _till(self, name, user=None, disabled=0):
		till = frappe.get_doc(
			{"doctype": "POS Profile", "name": name, "company": erp.test_company(), "disabled": disabled}
		)
		till.db_insert()
		if user:
			row = till.append("applicable_for_users", {"user": user})
			row.parent, row.name = name, frappe.generate_hash(length=10)
			row.db_insert()

	def test_only_the_tills_in_use_that_name_the_person(self):
		me = frappe.session.user
		self._till("_Bridge Mine", me)
		self._till("_Bridge Old Till", me, disabled=1)
		self._till("_Bridge Somebody Else's", "Guest")
		self._till("_Bridge Everybody's")
		self.assertEqual(my_tills(), [{"name": "_Bridge Mine", "company": erp.COMPANY}])

	def test_a_login_that_may_not_read_tills_gets_none(self):
		self._till("_Bridge Guest's Till", "Guest")
		frappe.set_user("Guest")
		self.assertEqual(my_tills(), [])
