# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The report Daily Sales and Profit (storefront team's request E7): a day's sales, cost of goods and
gross profit by company, shop and storefront, read from ERPNext's ledger; and the goods running low.

Ledger lines are written straight into GL Entry for the test, as ERPNext books them from invoices and
deliveries; the report only reads. Nothing reaches a store.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_item
from frappe.utils import add_days, getdate

from cetech_commerce_bridge.commerce_bridge.report.daily_sales_and_profit import (
	daily_sales_and_profit as report,
)
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_sales_channel import belongs_to, sales_channel, sales_channel_tag, shop

DAY = getdate("2026-02-03")


def ledger(account, cost_center, debit=0, credit=0, channel=None, day=DAY, cancelled=0, field=None):
	"""One ledger line of the tests' company, as ERPNext books it."""
	doc = frappe.get_doc(
		{
			"doctype": "GL Entry",
			"company": erp.COMPANY,
			"posting_date": day,
			"account": account,
			"cost_center": cost_center,
			"debit": debit,
			"credit": credit,
			"debit_in_account_currency": debit,
			"credit_in_account_currency": credit,
			"voucher_type": "Journal Entry",
			"voucher_no": "_daily-sales-test",
			"is_cancelled": cancelled,
		}
	)
	if field and channel:
		doc.set(field, channel)
	doc.name = frappe.generate_hash(length=12)
	doc.db_insert()


def account_of(**filters):
	return frappe.db.get_value("Account", {"company": erp.COMPANY, "is_group": 0, **filters}, "name")


class TestDailySalesAndProfit(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		cls.field = sales_channel_tag()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.income = account_of(root_type="Income")
		self.cogs = account_of(account_type="Cost of Goods Sold")
		self.paint = shop("_Bridge Paint Shop")
		self.hardware = shop("_Bridge Hardware Shop")
		self.web = sales_channel("_Bridge CETECH web store")
		self.app = sales_channel("_Bridge Matlao app")

	def run_report(self, **filters):
		values = {"company": erp.COMPANY, "from_date": DAY, "to_date": DAY, **filters}
		return report.execute(values)

	def test_sales_cost_and_profit_by_shop_and_storefront(self):
		ledger(self.income, self.paint, credit=200, channel=self.web, field=self.field)
		ledger(self.cogs, self.paint, debit=120, channel=self.web, field=self.field)
		ledger(self.income, self.paint, credit=50, channel=self.app, field=self.field)
		ledger(self.cogs, self.paint, debit=20, channel=self.app, field=self.field)
		ledger(self.income, self.hardware, credit=100, channel=self.web, field=self.field)
		# A return takes its sale back; a cancelled line and another day are left out.
		ledger(self.income, self.hardware, debit=10, channel=self.web, field=self.field)
		ledger(self.income, self.hardware, credit=999, channel=self.web, field=self.field, cancelled=1)
		ledger(
			self.income, self.hardware, credit=999, channel=self.web, field=self.field, day=add_days(DAY, -1)
		)
		columns, rows = self.run_report()
		self.assertEqual(
			[column["fieldname"] for column in columns],
			["company", "shop", "storefront", "sales", "cost", "gross_profit", "margin"],
		)
		got = {
			(row.shop, row.storefront): (row.sales, row.cost, row.gross_profit, row.margin) for row in rows
		}
		self.assertEqual(
			got,
			{
				(self.paint, self.web): (200, 120, 80, 40.0),
				(self.hardware, self.web): (90, 0, 90, 100.0),
				(self.paint, self.app): (50, 20, 30, 60.0),
			},
		)
		self.assertEqual([row.sales for row in rows], [200, 90, 50])

	def test_grouped_by_storefront_or_shop_only(self):
		ledger(self.income, self.paint, credit=200, channel=self.web, field=self.field)
		ledger(self.income, self.hardware, credit=100, channel=self.web, field=self.field)
		ledger(self.income, self.paint, credit=50, channel=self.app, field=self.field)
		_columns, rows = self.run_report(group_by="Storefront")
		self.assertEqual({row.storefront: row.sales for row in rows}, {self.web: 300, self.app: 50})
		_columns, rows = self.run_report(group_by="Shop")
		self.assertEqual({row.shop: row.sales for row in rows}, {self.paint: 250, self.hardware: 100})

	def test_without_the_sales_channel_tag_the_storefront_is_empty(self):
		ledger(self.income, self.paint, credit=200, channel=self.web, field=self.field)
		with patch.object(report, "channel_field", return_value=None):
			_columns, rows = self.run_report()
		self.assertEqual([(row.shop, row.storefront, row.sales) for row in rows], [(self.paint, None, 200)])

	def test_a_company_the_person_may_not_open_is_refused(self):
		with patch.object(frappe, "get_list", return_value=["Another company"]):
			with self.assertRaises(frappe.PermissionError):
				self.run_report()
		self.assertRaises(frappe.ValidationError, self.run_report, from_date=DAY, to_date=add_days(DAY, -1))

	def test_low_stock_lists_items_at_or_below_their_reorder_level(self):
		store = erp.warehouse("Daily Report Stores")
		low = make_item("DAILY-LOW", item_name="Daily low").name
		fine = make_item("DAILY-FINE", item_name="Daily fine").name
		for item in (low, fine):
			doc = frappe.get_doc("Item", item)
			doc.append(
				"reorder_levels",
				{
					"warehouse": store,
					"warehouse_reorder_level": 10,
					"warehouse_reorder_qty": 20,
					"material_request_type": "Purchase",
				},
			)
			doc.save(ignore_permissions=True)
		belongs_to(low, self.paint)
		erp.stock(low, store, actual=6, reserved=2)
		frappe.db.set_value("Bin", {"item_code": low, "warehouse": store}, "projected_qty", 4)
		erp.stock(fine, store, actual=30)
		frappe.db.set_value("Bin", {"item_code": fine, "warehouse": store}, "projected_qty", 30)
		columns, rows = self.run_report(view="Low stock")
		self.assertIn("short_by", [column["fieldname"] for column in columns])
		mine = [row for row in rows if row.warehouse == store]
		self.assertEqual(
			[(row.item_code, row.projected_qty, row.short_by, row.shop) for row in mine],
			[(low, 4, 6, self.paint)],
		)
