# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sales Region: the market's region on every draft Sales Order the store app makes (regions.py).

Frank's answer 19 (5 Dec 2026): revenue, cost and profit for each place a sale is made. Switched off
until a market names a region: with no region on the market, or no Sales Region tag in ERPNext, or
the tag switched off, nothing is written and nothing fails.

ERPNext's accounting dimension on Sales Region is made once on the test site, as the go-live set-up
makes it on a real one, and kept: making it changes ERPNext's tables, which saves. A test that needs
it gone removes it inside its own transaction; the rollback brings it back, and the cached record
types are forgotten afterwards. The stores and orders are the market tests' stand-ins; nothing
reaches a store.
"""

from pathlib import Path
from unittest import mock

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import permissions, regions
from cetech_commerce_bridge.markets import store_values
from cetech_commerce_bridge.permissions import has_app_permission
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import (
	CONNECTION,
	MARKET,
	MarketCase,
	tax_template,
)
from cetech_commerce_bridge.woocommerce.orders import MADE, make_sales_order

REGION = "Sales Region"
DIMENSION = "Accounting Dimension"


def sales_region_tag():
	"""ERPNext's accounting dimension on Sales Region, made once and kept on the test site, switched
	on and required on no entry. Returns the name of its box."""
	name = frappe.db.get_value(DIMENSION, {"document_type": REGION}, "name")
	if not name:
		# In tests ERPNext adds the boxes at once (`frappe.in_test`), not in the background.
		frappe.get_doc({"doctype": DIMENSION, "document_type": REGION, "label": REGION}).insert(
			ignore_permissions=True
		)
	else:
		frappe.db.set_value(DIMENSION, name, "disabled", 0)
	frappe.db.commit()
	return frappe.db.get_value(DIMENSION, {"document_type": REGION}, "fieldname")


def region(name):
	if not frappe.db.exists(REGION, name):
		frappe.get_doc({"doctype": REGION, "region_name": name}).insert(ignore_permissions=True)
	return name


def forget_cached_boxes():
	"""After a test took the tag or a box away inside its transaction: the rollback brought them back
	in the database, and the record types ERPNext and Frappe keep in memory are read again."""
	for doctype in frappe.get_hooks("accounting_dimension_doctypes"):
		frappe.clear_cache(doctype=doctype)


def without_the_tag(testcase):
	"""The Sales Region tag removed for this test only (ERPNext removes its boxes with it)."""
	name = frappe.db.get_value(DIMENSION, {"document_type": REGION}, "name")
	testcase.addCleanup(forget_cached_boxes)
	frappe.delete_doc(DIMENSION, name, ignore_permissions=True, force=True)


def tags(field, sales_order):
	"""The region on a Sales Order, its lines and its delivery and tax rows, read from the tables
	themselves (a box ERPNext took away leaves its column)."""
	order = frappe.db.sql(f"select `{field}` from `tabSales Order` where name = %s", sales_order)[0][0]
	lines = [
		row[0]
		for row in frappe.db.sql(
			f"select `{field}` from `tabSales Order Item` where parent = %s order by idx", sales_order
		)
	]
	rows = [
		row[0]
		for row in frappe.db.sql(
			f"select `{field}` from `tabSales Taxes and Charges` where parent = %s "
			"and parenttype = 'Sales Order' order by idx",
			sales_order,
		)
	]
	return order, lines, rows


class RegionCase(MarketCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.field = sales_region_tag()

	def setUp(self):
		super().setUp()
		self.region = region("_Bridge Region Ghana")
		doc = frappe.get_doc(MARKET, self.ghana)
		doc.sales_region = self.region
		doc.save(ignore_permissions=True)

	def make(self, number, **amounts):
		name = self.order(self.ghana_store, number, self.home, 701, f"region.{number}@example.com", **amounts)
		self.assertEqual(make_sales_order(name), MADE, self.state(name).problem)
		return self.state(name).sales_order


class TestEveryDraftCarriesTheMarketsRegion(RegionCase):
	def test_the_tag_is_on_the_order_each_line_and_each_delivery_and_tax_row(self):
		self.assertEqual(self.field, "sales_region")
		sales_order = self.make(
			5101, line="200.00", total="225.00", shipping_total="10.00", total_tax="15.00"
		)
		order, lines, rows = tags(self.field, sales_order)
		self.assertEqual(order, self.region)
		self.assertEqual(lines, [self.region])
		# The delivery charge and the store's tax, each as a row of its own.
		self.assertEqual(rows, [self.region, self.region])
		doc = frappe.get_doc("Sales Order", sales_order)
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual(doc.grand_total, 225)

	def test_the_rows_of_the_markets_tax_template_carry_it_too(self):
		template = tax_template("_Bridge Region VAT inclusive", 15, inclusive=True)
		frappe.db.set_value(MARKET, self.ghana, "sales_tax_template", template)
		sales_order = self.make(5102, line="230.00", shipping_total="0.00")
		order, lines, rows = tags(self.field, sales_order)
		self.assertEqual((order, lines), (self.region, [self.region]))
		self.assertEqual(rows, [self.region])
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order, "grand_total"), 230)

	def test_a_store_takes_the_region_from_its_market(self):
		self.assertEqual(store_values(self.ghana_store).sales_region, self.region)
		self.assertEqual(store_values(self.ghana_store, "sales_region"), self.region)
		self.assertIsNone(store_values(self.training_store).sales_region)

	def test_erpnext_carries_it_to_a_delivery_note_and_an_invoice_made_from_the_order(self):
		"""The store app makes a Delivery Note only through ERPNext's own mapping (delivery.py), and
		no invoice: ERPNext copies the tag itself. Nothing in the store app is needed for it."""
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice

		sales_order = self.make(5103, line="200.00", total="210.00", shipping_total="10.00")
		doc = frappe.get_doc("Sales Order", sales_order)
		doc.submit()
		for made in (make_delivery_note(sales_order), make_sales_invoice(sales_order)):
			self.assertEqual(made.get(self.field), self.region, made.doctype)
			self.assertEqual([row.get(self.field) for row in made.items], [self.region], made.doctype)
			self.assertEqual([row.get(self.field) for row in made.taxes], [self.region], made.doctype)


class TestSwitchedOffUntilAMarketNamesARegion(RegionCase):
	def test_a_market_with_no_region_tags_nothing(self):
		frappe.db.set_value(MARKET, self.ghana, "sales_region", None)
		sales_order = self.make(5201, line="200.00", total="215.00", total_tax="15.00")
		self.assertEqual(tags(self.field, sales_order), (None, [None], [None]))

	def test_a_store_with_no_market_tags_nothing(self):
		frappe.db.set_value(
			CONNECTION,
			self.ghana_connection,
			{
				"market": None,
				"order_company": erp.COMPANY,
				"order_warehouse": self.ghana_orders,
				"order_price_list": erp.PRICE_LIST,
				"tax_account": erp.account("Bridge Market Ghana Tax", "Tax"),
			},
		)
		self.assertIsNone(store_values(self.ghana_store).sales_region)
		sales_order = self.make(5202, line="200.00", total="215.00", total_tax="15.00")
		self.assertEqual(tags(self.field, sales_order), (None, [None], [None]))

	def test_nothing_is_written_and_nothing_fails_without_the_tag(self):
		without_the_tag(self)
		self.assertIsNone(regions.tag_field())
		self.assertFalse(frappe.get_meta("Sales Order").has_field(self.field))
		sales_order = self.make(5203, line="200.00", total="215.00", total_tax="15.00")
		self.assertEqual(tags(self.field, sales_order), (None, [None], [None]))

	def test_nothing_is_written_while_the_tag_is_switched_off(self):
		frappe.db.set_value(DIMENSION, {"document_type": REGION}, "disabled", 1)
		self.assertIsNone(regions.tag_field())
		sales_order = self.make(5204, line="200.00", total="215.00", total_tax="15.00")
		self.assertEqual(tags(self.field, sales_order), (None, [None], [None]))

	def test_a_table_erpnext_has_not_given_the_box_yet_is_left_out(self):
		"""ERPNext adds the box to its record types one by one, in the background: an order made
		meanwhile is tagged where the box is, and nothing fails where it is not yet."""
		real = regions.has_tag

		def not_on_tax_rows(doctype, field):
			return doctype != "Sales Taxes and Charges" and real(doctype, field)

		with mock.patch.object(regions, "has_tag", not_on_tax_rows):
			sales_order = self.make(5205, line="200.00", total="215.00", total_tax="15.00")
		self.assertEqual(tags(self.field, sales_order), (self.region, [self.region], [None]))

	def test_the_store_app_never_makes_the_tag_itself(self):
		"""Making the tag changes about fifty of ERPNext's record types: it is the site's set-up, run
		on purpose by the go-live script, never on install or migrate, and never from the app."""
		root = Path(frappe.get_app_path("cetech_commerce_bridge"))
		for path in root.rglob("*.py"):
			if "tests" in path.parts:
				continue
			text = path.read_text(encoding="utf-8")
			self.assertNotIn("make_dimension_in_accounting_doctypes", text, path.name)
			if path.name != "regions.py":
				self.assertNotIn("Accounting Dimension", text, path.name)
		text = (root / "regions.py").read_text(encoding="utf-8")
		for writing in (".insert(", ".save(", "db.set_value", "delete_doc", "db.sql"):
			self.assertNotIn(writing, text)
		self.assertNotIn("Accounting Dimension", (root / "hooks.py").read_text(encoding="utf-8"))


class TestWhoMayReadAndChangeRegions(RegionCase):
	def test_only_a_system_manager_changes_a_region_and_those_who_meet_the_box_may_pick_one(self):
		# Read, as for Markets, by those who open the store app's markets; nobody else gains its tile.
		for role, write in (("System Manager", True), ("PIM Manager", False), ("Sales Manager", False)):
			user = make_user(f"region.{role.lower().replace(' ', '.')}@example.com", role).name
			self.assertTrue(frappe.has_permission(REGION, "read", user=user), role)
			self.assertEqual(bool(frappe.has_permission(REGION, "write", user=user)), write, role)
			self.assertEqual(bool(frappe.has_permission(REGION, "create", user=user)), write, role)
		for role in ("Sales User", "Accounts Manager", "Accounts User", "Purchase User", "Stock User"):
			user = make_user(f"region.{role.lower().replace(' ', '.')}@example.com", role).name
			self.assertTrue(frappe.has_permission(REGION, "select", user=user), role)
			self.assertFalse(frappe.has_permission(REGION, "read", user=user), role)
			# A Sales User has the tile for Store Orders already, and stock and buying staff have it
			# for Customer Requests (26 Dec 2026), accounts for suppliers' bills (27 Dec 2026). A region
			# gives it to nobody: without the bills, accounts have none.
			if role in ("Accounts Manager", "Accounts User"):
				frappe.set_user(user)
				try:
					with mock.patch.object(permissions, "books_suppliers_bills", return_value=False):
						self.assertFalse(has_app_permission(), role)
				finally:
					frappe.set_user("Administrator")
		editor = make_user("region.pim.editor@example.com", "PIM Editor").name
		self.assertFalse(frappe.has_permission(REGION, "select", user=editor))

	def test_a_region_keeps_its_name_tidy_and_unique(self):
		name = region("  _Bridge   Region Togo ")
		self.assertFalse(frappe.db.exists(REGION, name))
		self.assertTrue(frappe.db.exists(REGION, "_Bridge Region Togo"))
		self.assertFalse(frappe.get_meta(REGION).allow_rename)
		with self.assertRaises(frappe.DuplicateEntryError):
			frappe.get_doc({"doctype": REGION, "region_name": "_Bridge Region Togo"}).insert(
				ignore_permissions=True
			)

	def test_a_market_names_only_a_region_that_exists(self):
		doc = frappe.get_doc(MARKET, self.ghana)
		doc.sales_region = "_Bridge No Such Region"
		with self.assertRaises(frappe.LinkValidationError):
			doc.save(ignore_permissions=True)
