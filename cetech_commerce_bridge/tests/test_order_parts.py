# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order sent, invoiced or taken back in parts (order_parts.py, agreed_prices.py). No store is reached."""

import frappe
from cetech_pim.tests.factories import make_item
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice as invoice_from_note
from frappe.utils import add_days, flt, today

from cetech_commerce_bridge import hooks
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import ORDER, OrderCase


class TestPartsOfAStoreOrder(OrderCase):
	"""Three drills and a delivery fee, 930 in all, of which 155 is tax and 25 the fee."""

	def setUp(self):
		super().setUp()
		self.order(paint=False)["items"][0]["quantity"] = 3
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		medusa_orders.make_sales_order(part.name)
		self.sales_order = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		self.sales_order.submit()
		self.assertEqual(flt(self.sales_order.grand_total, 2), 930)

	def invoice(self, quantity, submit=True):
		doc = make_sales_invoice(self.sales_order.name)
		doc.items[0].qty = quantity
		doc.insert()
		doc.save()
		if submit:
			doc.submit()
		return doc

	def test_the_hooks_are_registered(self):
		for doctype in ("Delivery Note", "Sales Invoice"):
			before = hooks.doc_events[doctype]["before_validate"]
			self.assertIn("cetech_commerce_bridge.order_parts.share_fixed_amounts", before)
			self.assertIn("cetech_commerce_bridge.agreed_prices.keep_agreed_prices", before)

	def test_the_parts_add_up_to_what_the_customer_paid(self):
		parts = [self.invoice(1) for _ in range(3)]
		self.assertEqual([flt(part.grand_total, 2) for part in parts[:2]], [310, 310])
		self.assertEqual(flt(sum(part.grand_total for part in parts), 2), 930)
		self.assertEqual(
			flt(sum(part.total_taxes_and_charges for part in parts), 2),
			flt(self.sales_order.total_taxes_and_charges, 2),
		)

	def test_the_whole_order_at_once_is_unchanged(self):
		self.assertEqual(flt(self.invoice(3).grand_total, 2), 930)

	def test_a_delivery_note_carries_its_part(self):
		note = make_delivery_note(self.sales_order.name)
		note.items[0].qty = 1
		note.insert()
		self.assertEqual(flt(note.grand_total, 2), 310)

	def test_a_saved_draft_follows_its_quantity_and_a_typed_amount_stays(self):
		draft = self.invoice(1, submit=False)
		draft.items[0].qty = 2
		draft.save()
		self.assertEqual(flt(draft.grand_total, 2), 620)
		draft.taxes[0].tax_amount = 1
		draft.items[0].qty = 1
		draft.save()
		self.assertEqual(draft.taxes[0].tax_amount, 1)

	def test_a_part_taken_back_gives_back_its_part(self):
		invoice = self.invoice(3)
		back = []
		for quantity in (1, 2):
			credit = make_return_doc("Sales Invoice", invoice.name)
			credit.items[0].qty = -quantity
			credit.items[0].stock_qty = -quantity
			credit.insert()
			credit.submit()
			back.append(flt(credit.grand_total, 2))
		self.assertEqual(back, [-310, -620])

	def test_goods_back_before_their_invoice_leave_the_fee_with_what_was_kept(self):
		"""The parcel was brought to the customer. What is a tax goes with the goods that came back."""
		self.three_on_the_shelf()
		note = make_delivery_note(self.sales_order.name)
		note.insert()
		note.submit()
		back = make_return_doc("Delivery Note", note.name)
		back.items[0].qty = -1
		back.insert()
		back.submit()

		def charged(invoice):
			invoice.insert()
			invoice.submit()
			taxes = {row.account_head: flt(row.tax_amount, 2) for row in invoice.taxes}
			fee = taxes.pop(self.fee_account())
			return fee, flt(sum(taxes.values()), 2), flt(invoice.grand_total, 2)

		fee, taxes, total = charged(invoice_from_note(note.name))
		self.assertEqual((fee, taxes, total), (25, 103.33, 628.33))
		# Sent again, the last piece takes its tax and no second fee, and all of it adds up to what was paid.
		again = make_delivery_note(self.sales_order.name)
		again.insert()
		again.submit()
		self.assertEqual(charged(invoice_from_note(again.name)), (0, 51.67, 301.67))

	def three_on_the_shelf(self):
		row = self.sales_order.items[0]
		came = {"item_code": row.item_code, "qty": 3, "t_warehouse": row.warehouse, "basic_rate": 100}
		frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": self.sales_order.company,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"items": [came],
			}
		).insert().submit()

	def fee_account(self):
		[fee] = [row for row in self.sales_order.taxes if flt(row.tax_amount) == 25]
		return fee.account_head

	def test_an_invoice_with_other_goods_is_left_alone(self):
		doc = make_sales_invoice(self.sales_order.name)
		doc.items[0].qty = 1
		doc.append("items", {"item_code": self.paint, "qty": 1, "rate": 5})
		full = [row.tax_amount for row in doc.taxes]
		doc.insert()
		self.assertEqual([row.tax_amount for row in doc.taxes], full)


class TestAgreedPrices(OrderCase):
	"""Ten at a price for ten or more, sent and invoiced in parts."""

	def setUp(self):
		super().setUp()
		erp.selling_setup()
		self.item = make_item("AGREED-PRICE-DRILL", item_name="Agreed price drill").name
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": self.item,
				"price_list": erp.PRICE_LIST,
				"price_list_rate": 120,
			}
		).insert(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": "Ten or more",
				"apply_on": "Item Code",
				"items": [{"item_code": self.item}],
				"selling": 1,
				"min_qty": 10,
				"price_or_product_discount": "Price",
				"rate_or_discount": "Discount Percentage",
				"discount_percentage": 10,
				"company": erp.COMPANY,
				"currency": erp.currency(),
			}
		).insert(ignore_permissions=True)
		if not frappe.db.exists("Customer", "_Agreed Builders"):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "_Agreed Builders",
					"customer_group": "_Bridge Customers",
					"territory": "_Bridge Territory",
				}
			).insert(ignore_permissions=True)
		self.sales_order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"customer": "_Agreed Builders",
				"company": erp.COMPANY,
				"currency": erp.currency(),
				"selling_price_list": erp.PRICE_LIST,
				"delivery_date": add_days(today(), 1),
				"items": [{"item_code": self.item, "qty": 10, "warehouse": self.front}],
			}
		).insert()
		self.sales_order.submit()
		self.assertEqual(self.sales_order.items[0].rate, 108)

	def test_a_part_keeps_the_price_of_the_order(self):
		for make in (make_sales_invoice, make_delivery_note):
			doc = make(self.sales_order.name)
			doc.items[0].qty = 4
			doc.insert()
			doc.save()
			self.assertEqual((doc.items[0].rate, doc.grand_total), (108, 432), doc.doctype)

	def test_a_price_a_person_typed_stays(self):
		doc = make_sales_invoice(self.sales_order.name)
		doc.items[0].update({"qty": 4, "rate": 100, "discount_percentage": 0, "discount_amount": 20})
		doc.insert()
		self.assertEqual(doc.items[0].rate, 100)

	def test_with_other_goods_the_price_stays_too(self):
		doc = make_sales_invoice(self.sales_order.name)
		doc.items[0].qty = 4
		doc.append("items", {"item_code": self.paint, "qty": 1, "rate": 5})
		doc.insert()
		doc.save()
		self.assertEqual((doc.items[0].rate, doc.ignore_pricing_rule), (108, 0))
