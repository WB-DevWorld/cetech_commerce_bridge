# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Sales Channel and the shop's cost centre on the draft Sales Orders the store app makes (channels.py).

Frank, 19 Dec 2026: the cost centre is the shop or business that earns the sale, from the Item, the
same on every channel; where the customer placed the order is a Sales Channel, a separate tag in
ERPNext's accounts. The store's or the Medusa location's cost centre is only a fallback, and the
cost centre of the delivery and tax rows.

ERPNext's accounting dimension on Sales Channel is made once on the test site, as the site's set-up
makes it on a real one, and kept. Nothing reaches a store.
"""

import frappe

from cetech_commerce_bridge import channels, hooks
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import ORDER as MEDUSA_ORDER
from cetech_commerce_bridge.tests.test_medusa import OrderCase
from cetech_commerce_bridge.tests.test_orders import CONNECTION, order
from cetech_commerce_bridge.tests.test_payments import PaymentsCase
from cetech_commerce_bridge.tests.test_sales_region import forget_cached_boxes, tags
from cetech_commerce_bridge.woocommerce.orders import MADE, ORDER, make_sales_order

CHANNEL = "Sales Channel"
DIMENSION = "Accounting Dimension"
WEB = "_Bridge CETECH web store"
APP = "_Bridge Matlao app"


def sales_channel_tag():
	"""ERPNext's accounting dimension on Sales Channel, made once and kept, switched on. Its box's name."""
	name = frappe.db.get_value(DIMENSION, {"document_type": CHANNEL}, "name")
	if not name:
		frappe.get_doc({"doctype": DIMENSION, "document_type": CHANNEL, "label": CHANNEL}).insert(
			ignore_permissions=True
		)
	else:
		frappe.db.set_value(DIMENSION, name, "disabled", 0)
	frappe.db.commit()
	return frappe.db.get_value(DIMENSION, {"document_type": CHANNEL}, "fieldname")


def sales_channel(name):
	if not frappe.db.exists(CHANNEL, name):
		frappe.get_doc({"doctype": CHANNEL, "channel_name": name}).insert(ignore_permissions=True)
	return name


def shop(name, company=None):
	"""A cost centre of a shop, under the company's top cost centre."""
	company = company or erp.test_company()
	abbr = frappe.db.get_value("Company", company, "abbr")
	full = f"{name} - {abbr}"
	if not frappe.db.exists("Cost Center", full):
		parent = frappe.db.get_value("Cost Center", {"company": company, "is_group": 1}, "name")
		frappe.get_doc(
			{
				"doctype": "Cost Center",
				"cost_center_name": name,
				"company": company,
				"parent_cost_center": parent,
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
	return full


def belongs_to(item, centre, company=None):
	"""The Item's Selling Cost Center for the company: the shop that earns its sales."""
	company = company or erp.test_company()
	doc = frappe.get_doc("Item", item)
	row = next((row for row in doc.item_defaults if row.company == company), None)
	if not row:
		row = doc.append("item_defaults", {"company": company})
	row.selling_cost_center = centre
	doc.save(ignore_permissions=True)


class TestWooCommerceOrders(PaymentsCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Making the tag changes ERPNext's tables, which saves: made once, before any test's transaction.
		cls.field = sales_channel_tag()

	def make(self, number, **extra):
		self.read(order(number, **extra))
		name = f"{self.store}-o-{number}"
		self.assertEqual(make_sales_order(name), MADE, frappe.db.get_value(ORDER, name, "problem"))
		return frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, name, "sales_order"))

	def test_a_line_takes_its_item_s_shop_and_the_store_s_cost_centre_is_the_fallback(self):
		paint_shop = shop("_Bridge Paint Shop")
		fallback = shop("_Bridge Web Fallback")
		belongs_to(self.item, paint_shop)
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.order_cost_center = fallback
		connection.delivery_account = erp.account("Bridge Delivery Income", "Chargeable")
		connection.save(ignore_permissions=True)
		sales_order = self.make(5301, total="270.00", shipping_total="20.00")
		self.assertEqual({row.cost_center for row in sales_order.items}, {paint_shop})
		self.assertTrue(sales_order.taxes)
		self.assertEqual({row.cost_center for row in sales_order.taxes}, {fallback})
		self.assertEqual(sales_order.cost_center, fallback)

	def test_an_item_of_no_shop_takes_the_store_s_cost_centre(self):
		fallback = shop("_Bridge Web Fallback")
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.order_cost_center = fallback
		connection.save(ignore_permissions=True)
		sales_order = self.make(5302)
		self.assertEqual({row.cost_center for row in sales_order.items}, {fallback})

	def test_a_group_of_cost_centres_on_the_item_is_not_taken(self):
		self.assertEqual(channels.item_cost_centres(erp.test_company(), ["_no such item"]), {})
		belongs_to(self.item, shop("_Bridge Paint Shop"))
		self.assertEqual(
			channels.item_cost_centres(erp.test_company(), [self.item]),
			{self.item: shop("_Bridge Paint Shop")},
		)
		group = frappe.db.get_value("Cost Center", {"company": erp.test_company(), "is_group": 1}, "name")
		frappe.db.set_value(
			"Item Default", {"parent": self.item, "company": erp.test_company()}, "selling_cost_center", group
		)
		self.assertEqual(channels.item_cost_centres(erp.test_company(), [self.item]), {})

	def test_the_connection_s_sales_channel_goes_on_the_order_its_lines_and_rows(self):
		field = self.field
		web = sales_channel(WEB)
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.sales_channel = web
		connection.delivery_account = erp.account("Bridge Delivery Income", "Chargeable")
		connection.save(ignore_permissions=True)
		sales_order = self.make(5303, total="270.00", shipping_total="20.00")
		top, lines, rows = tags(field, sales_order.name)
		self.assertEqual(top, web)
		self.assertEqual(set(lines), {web})
		self.assertTrue(rows)
		self.assertEqual(set(rows), {web})

	def test_without_a_sales_channel_or_the_tag_nothing_is_written(self):
		field = self.field
		sales_order = self.make(5304)
		self.assertEqual(tags(field, sales_order.name)[1], [None])
		name = frappe.db.get_value(DIMENSION, {"document_type": CHANNEL}, "name")
		self.addCleanup(forget_cached_boxes)
		frappe.db.set_value(DIMENSION, name, "disabled", 1)
		self.assertIsNone(channels.tag_field())

	def test_the_draft_carries_the_order_s_sales_channel(self):
		field = channels.tag_field()
		self.switch_on()
		frappe.db.set_value(CONNECTION, self.connection, "sales_channel", sales_channel(WEB))
		sales_order, kept = self.submitted(5110)
		self.assertEqual(sales_order.get(field), WEB)
		entry = frappe.get_doc("Payment Entry", kept.payment_entry)
		self.assertEqual(entry.get(field), WEB)
		# With the tag switched off in ERPNext, nothing is written.
		frappe.db.set_value("Accounting Dimension", {"document_type": "Sales Channel"}, "disabled", 1)
		_sales_order, kept = self.submitted(5111)
		self.assertFalse(frappe.db.get_value("Payment Entry", kept.payment_entry, field))


class TestMedusaOrders(OrderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.field = sales_channel_tag()

	def made(self, record):
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = [part for part in self.parts(record["id"]) if part.order_company == erp.COMPANY]
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		return frappe.get_doc("Sales Order", frappe.db.get_value(MEDUSA_ORDER, part.name, "sales_order"))

	def test_a_line_takes_its_item_s_shop_and_delivery_and_tax_take_the_location_s(self):
		hardware = shop("_Bridge Hardware Shop")
		belongs_to(self.drill, hardware)
		sales_order = self.made(self.order(paint=False))
		[line] = sales_order.items
		self.assertEqual(line.cost_center, hardware)
		self.assertTrue(sales_order.taxes)
		self.assertEqual({row.cost_center for row in sales_order.taxes}, {f"Main - {erp.ABBR}"})

	def test_an_item_of_no_shop_takes_the_location_s_cost_centre(self):
		sales_order = self.made(self.order(paint=False))
		self.assertEqual([row.cost_center for row in sales_order.items], [f"Main - {erp.ABBR}"])

	def test_the_medusa_sales_channel_gives_the_order_its_sales_channel(self):
		field = self.field
		web, app = sales_channel(WEB), sales_channel(APP)
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.sales_channel = web
		connection.append("medusa_channels", {"medusa_sales_channel": "sc_MATLAO", "sales_channel": app})
		connection.save(ignore_permissions=True)
		record = self.order(paint=False)
		record["sales_channel_id"] = "sc_MATLAO"
		sales_order = self.made(record)
		top, lines, rows = tags(field, sales_order.name)
		self.assertEqual((top, set(lines), set(rows)), (app, {app}, {app}))

	def test_a_medusa_sales_channel_not_listed_gets_the_connection_s(self):
		field = self.field
		web = sales_channel(WEB)
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.sales_channel = web
		connection.save(ignore_permissions=True)
		record = self.order(number="order_TWO", paint=False)
		record["sales_channel_id"] = "sc_SOMEWHERE"
		sales_order = self.made(record)
		self.assertEqual(set(tags(field, sales_order.name)[1]), {web})
		self.assertEqual(channels.medusa_channel(self.connection, None), None)


class TestTillSales(OrderCase):
	"""ERPNext keeps a till's Sales Channel on the POS Profile and does not copy it to the sale."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.field = sales_channel_tag()

	def setUp(self):
		super().setUp()
		self.till = frappe.get_doc(
			{
				"doctype": "POS Profile",
				"name": "_Bridge Till",
				"company": erp.COMPANY,
				self.field: sales_channel("_Bridge Shop till"),
			}
		)
		self.till.db_insert()

	def sale(self, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"is_pos": 1,
				"pos_profile": self.till.name,
				"items": [{"item_code": self.drill, "qty": 1}],
				"taxes": [{"charge_type": "Actual", "description": "VAT"}],
				**values,
			}
		)
		channels.tag_till_sale(doc)
		return {row.get(self.field) for row in (doc, *doc.items, *doc.taxes)}

	def test_a_till_sale_and_its_rows_get_the_till_s_channel(self):
		self.assertEqual(self.sale(), {"_Bridge Shop till"})
		for doctype in ("Sales Invoice", "POS Invoice"):
			self.assertIn(
				"cetech_commerce_bridge.channels.tag_till_sale", hooks.doc_events[doctype]["validate"]
			)

	def test_a_channel_that_stands_there_stays_and_a_desk_invoice_gets_none(self):
		self.assertNotIn("_Bridge Shop till", self.sale(**{self.field: sales_channel(APP)}))
		self.assertEqual(self.sale(is_pos=0), {None})
