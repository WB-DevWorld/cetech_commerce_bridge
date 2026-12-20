# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Commerce platform and store order number (order_tags.py), and orders to the businesses that supply
the shop per online order (supply_orders.py). Frank, 20 Dec 2026.

The fields are made once on the test site, as the site's set-up (CETECH-ERPNext
``erpnext/bridge/order_tags.py``) makes them on a real one, and kept. Nothing reaches a store.
The whole chain with a second company (the shop's Purchase Order, the business's draft Sales Order,
taxes on both sides) was tried on a throwaway site: see docs/ORDER_TAGS.md.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.utils import nowdate

from cetech_commerce_bridge import order_tags, supply_orders
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import ORDER as MEDUSA_ORDER
from cetech_commerce_bridge.tests.test_medusa import OrderCase
from cetech_commerce_bridge.tests.test_orders import order
from cetech_commerce_bridge.tests.test_payments import PaymentsCase
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order

TAGGED = ("Sales Order", "Delivery Note", "Sales Invoice", "Payment Entry", "Purchase Order")


def tag_fields():
	"""The two order tags, the Item's Owning business and the Company's switch, made once and kept."""
	made = False
	for doctype in TAGGED:
		if not frappe.get_meta(doctype).has_field(order_tags.PLATFORM):
			create_custom_field(
				doctype,
				{
					"fieldname": order_tags.PLATFORM,
					"label": "Commerce platform",
					"fieldtype": "Select",
					"options": "\nERPNext till\nERPNext desk\nMedusa\nWooCommerce",
				},
			)
			made = True
		if not frappe.get_meta(doctype).has_field(order_tags.ORDER_NUMBER):
			create_custom_field(
				doctype,
				{"fieldname": order_tags.ORDER_NUMBER, "label": "Store order number", "fieldtype": "Data"},
			)
			made = True
	if not frappe.get_meta("Item").has_field(supply_orders.OWNER):
		create_custom_field(
			"Item",
			{
				"fieldname": supply_orders.OWNER,
				"label": "Owning business",
				"fieldtype": "Link",
				"options": "Company",
			},
		)
		made = True
	if not frappe.get_meta("Company").has_field(supply_orders.SUPPLIES):
		create_custom_field(
			"Company",
			{
				"fieldname": supply_orders.SUPPLIES,
				"label": "Supplies the shop per online order",
				"fieldtype": "Check",
			},
		)
		made = True
	if made:
		frappe.db.commit()


class TestWooCommerceOrders(PaymentsCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		tag_fields()

	def make(self, number, **extra):
		self.read(order(number, **extra))
		name = f"{self.store}-o-{number}"
		self.assertEqual(make_sales_order(name), MADE, frappe.db.get_value(ORDER, name, "problem"))
		return frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, name, "sales_order"))

	def test_a_store_order_says_woocommerce_and_its_number(self):
		sales_order = self.make(5401)
		self.assertEqual(sales_order.get(order_tags.PLATFORM), order_tags.WOOCOMMERCE)
		self.assertEqual(sales_order.get(order_tags.ORDER_NUMBER), "5401")

	def test_its_delivery_note_invoice_and_payment_keep_both_tags(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note, make_sales_invoice

		erp.stock(self.item, erp.warehouse("Stores"), 10)
		sales_order = self.make(5402)
		sales_order.submit()
		note = make_delivery_note(sales_order.name)
		invoice = make_sales_invoice(sales_order.name)
		for doc in (note, invoice):
			self.assertEqual(
				(doc.get(order_tags.PLATFORM), doc.get(order_tags.ORDER_NUMBER)),
				(order_tags.WOOCOMMERCE, "5402"),
				doc.doctype,
			)
		entry = get_payment_entry("Sales Order", sales_order.name)
		entry.reference_no, entry.reference_date = "x", nowdate()
		order_tags.fill_platform(entry)
		self.assertEqual(
			(entry.get(order_tags.PLATFORM), entry.get(order_tags.ORDER_NUMBER)),
			(order_tags.WOOCOMMERCE, "5402"),
		)

	def test_an_order_typed_in_erpnext_says_erpnext_desk_and_a_till_sale_erpnext_till(self):
		desk = frappe.new_doc("Sales Invoice")
		order_tags.fill_platform(desk)
		self.assertEqual(desk.get(order_tags.PLATFORM), order_tags.DESK)
		till = frappe.new_doc("Sales Invoice")
		till.is_pos = 1
		till.set(order_tags.PLATFORM, order_tags.DESK)
		order_tags.fill_platform(till)
		self.assertEqual(till.get(order_tags.PLATFORM), order_tags.TILL)
		online = frappe.new_doc("Sales Invoice")
		online.set(order_tags.PLATFORM, order_tags.MEDUSA)
		order_tags.fill_platform(online)
		self.assertEqual(online.get(order_tags.PLATFORM), order_tags.MEDUSA)

	def test_no_business_is_ordered_from_unless_its_switch_is_on(self):
		sales_order = self.make(5403)
		self.assertEqual(supply_orders.lines_by_owner(sales_order), {})
		other = frappe.db.get_value("Company", {"name": ["!=", sales_order.company]}, "name")
		if not other:
			return
		frappe.db.set_value("Item", self.item, supply_orders.OWNER, other)
		self.assertEqual(supply_orders.lines_by_owner(sales_order), {})
		frappe.db.set_value("Company", other, supply_orders.SUPPLIES, 1)
		frappe.clear_document_cache("Company", other)
		self.assertEqual(list(supply_orders.lines_by_owner(sales_order)), [other])

	def test_the_shop_s_own_goods_are_never_ordered_from_anyone(self):
		sales_order = self.make(5404)
		frappe.db.set_value("Item", self.item, supply_orders.OWNER, sales_order.company)
		frappe.db.set_value("Company", sales_order.company, supply_orders.SUPPLIES, 1)
		frappe.clear_document_cache("Company", sales_order.company)
		self.assertEqual(supply_orders.lines_by_owner(sales_order), {})

	def test_a_business_with_no_internal_supplier_is_noted_not_ordered_from(self):
		sales_order = self.make(5405)
		result, why = supply_orders.order_from(sales_order, "_no such business", list(sales_order.items))
		self.assertIsNone(result)
		self.assertIn("no internal Supplier", why)


class TestMedusaOrders(OrderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		tag_fields()

	def test_a_medusa_order_says_medusa_and_its_number(self):
		record = self.order(paint=False)
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = [part for part in self.parts(record["id"]) if part.order_company == erp.COMPANY]
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		sales_order = frappe.get_doc(
			"Sales Order", frappe.db.get_value(MEDUSA_ORDER, part.name, "sales_order")
		)
		self.assertEqual(sales_order.get(order_tags.PLATFORM), order_tags.MEDUSA)
		self.assertEqual(sales_order.get(order_tags.ORDER_NUMBER), str(record["display_id"]))
