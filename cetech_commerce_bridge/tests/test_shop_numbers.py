# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Items brought in under the shop's product number: an order line finds them by it, once a person
wrote on the connection up to which number the Item Codes are the shop's. No store is reached."""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item

from cetech_commerce_bridge import paid_orders, simple
from cetech_commerce_bridge.dispatch import board
from cetech_commerce_bridge.guided import changed
from cetech_commerce_bridge.tests.test_orders import CONNECTION, OrdersCase, order
from cetech_commerce_bridge.woocommerce.orders import (
	NEEDS_A_PERSON,
	ORDER,
	_line_item,
	make_sales_order,
	make_sales_orders,
)

UP_TO = "shop_numbers_up_to"


def line(sku, product, variation=0):
	return {
		"name": "Goods",
		"sku": sku,
		"product_id": product,
		"variation_id": variation,
		"quantity": 1,
		"total": "250.00",
	}


class TestItemsWithTheShopsNumbers(OrdersCase):
	def setUp(self):
		super().setUp()
		for code in ("770001", "770002", "770003", "770003-WEB", "770009", "SHOP-NUMBERS-OLD"):
			make_item(code)

	def on(self, up_to=770005):
		frappe.db.set_value(CONNECTION, self.connection, UP_TO, up_to)

	def found(self, *args):
		return _line_item(self.store, line(*args))[0]

	def test_off_a_line_goes_by_its_sku_as_before(self):
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, UP_TO), 0)
		self.assertIsNone(self.found("a-word", 770001))
		self.assertEqual(self.found("770003", 770003), "770003")
		self.assertEqual(self.found("SHOP-NUMBERS-OLD", 770001), "SHOP-NUMBERS-OLD")

	def test_on_the_number_finds_the_item_before_the_sku_does(self):
		self.on()
		for sku in ("a-word", "", None, "770001"):
			self.assertEqual(self.found(sku, 770001), "770001", sku)
		# The plain number belonged to other goods: the shop's product was brought in beside it.
		self.assertEqual(self.found("770003", 770003), "770003-WEB")

	def test_where_number_and_sku_lead_to_two_items_that_can_be_sold_a_person_decides(self):
		self.on()
		self.assertIsNone(self.found("SHOP-NUMBERS-OLD", 770001))
		self.read(order(7703, lines=[line("SHOP-NUMBERS-OLD", 770001)]))
		make_sales_order(f"{self.store}-o-7703")
		stopped = self.state(7703)
		self.assertEqual(stopped.intake_state, NEEDS_A_PERSON)
		self.assertIn("may be Item 770001", stopped.problem)
		self.assertIn("SHOP-NUMBERS-OLD", stopped.problem)
		# Also where the numbered Item is switched off: the order names both.
		frappe.db.set_value("Item", "770001", "disabled", 1)
		self.assertIsNone(self.found("SHOP-NUMBERS-OLD", 770001))
		frappe.db.set_value("Item", "770001", "disabled", 0)
		# The Item under the SKU can't be sold: there is nothing to choose.
		for field in ("disabled", "has_variants"):
			frappe.db.set_value("Item", "SHOP-NUMBERS-OLD", field, 1)
			self.assertEqual(self.found("SHOP-NUMBERS-OLD", 770001), "770001", field)
			frappe.db.set_value("Item", "SHOP-NUMBERS-OLD", field, 0)
		# The number's Item is a template: the SKU, as before.
		frappe.db.set_value("Item", "770001", "has_variants", 1)
		self.assertEqual(self.found("SHOP-NUMBERS-OLD", 770001), "SHOP-NUMBERS-OLD")

	def rows(self, *rows):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.set("shop_numbers", [{"shop_number": number, "item": item} for number, item in rows])
		connection.save()

	def test_a_line_on_the_connection_goes_before_the_number_and_the_sku(self):
		self.rows((770001, "SHOP-NUMBERS-OLD"), (880001, "770002"))
		for up_to in (0, 770005):
			self.on(up_to)
			self.assertEqual(self.found("770001", 770001), "SHOP-NUMBERS-OLD")
			self.assertEqual(self.found("a-word", 5, 880001), "770002")
			# Its parent's number is not its own.
			self.assertIsNone(self.found("a-word", 880001, 880002))

	def test_a_number_stands_once_and_never_for_a_template(self):
		with self.assertRaises(frappe.ValidationError):
			self.rows((770001, "770001"), (770001, "770002"))
		frappe.db.set_value("Item", "770002", "has_variants", 1)
		with self.assertRaises(frappe.ValidationError):
			self.rows((770001, "770002"))

	def test_a_choice_goes_by_its_own_number_and_never_by_its_parent_s(self):
		self.on()
		# WooCommerce sends the parent's SKU for a choice that has none.
		frappe.db.set_value("Item", "770001", "has_variants", 1)
		self.assertEqual(self.found("770001", 770001, 770002), "770002")
		self.assertIsNone(self.found("a-word", 770001, 770004))

	def test_a_number_without_an_item_or_above_the_last_one_brought_in_goes_by_the_sku(self):
		self.on()
		self.assertEqual(self.found("SHOP-NUMBERS-OLD", 770004), "SHOP-NUMBERS-OLD")
		self.assertIsNone(self.found("a-word", 770009))
		self.assertEqual(self.found("SHOP-NUMBERS-OLD", 770009), "SHOP-NUMBERS-OLD")

	def test_the_number_the_pim_keeps_still_goes_first(self):
		make_item("901")
		self.on()
		self.assertEqual(self.found("a-word", 901), self.item)

	def test_an_order_whose_sku_is_a_word_becomes_a_draft_and_a_switched_off_item_stops_it(self):
		self.on()
		frappe.db.set_value("Item", "770002", "disabled", 1)
		self.read(
			order(7701, lines=[line("a-word", 770001)]),
			order(7702, lines=[line("another-word", 770002)], email="esi@example.com"),
		)
		for number in (7701, 7702):
			make_sales_order(f"{self.store}-o-{number}")
		made = self.state(7701)
		self.assertTrue(made.sales_order, made.problem)
		self.assertEqual(
			frappe.db.get_value("Sales Order Item", {"parent": made.sales_order}, "item_code"), "770001"
		)
		stopped = self.state(7702)
		self.assertEqual(stopped.intake_state, NEEDS_A_PERSON)
		self.assertFalse(stopped.sales_order)
		self.assertIn("770002", stopped.problem)

	def test_a_pim_code_as_sku_finds_its_item_with_the_setting_off_and_above_the_last_number(self):
		code = frappe.db.get_value("PIM SKU", {"erp_item": self.item, "enabled": 1}, "sku_code")
		self.assertTrue(code)
		self.assertNotEqual(code, self.item)
		self.assertEqual(self.found(code, 880009), self.item)
		self.on()
		self.assertEqual(self.found(code, 880009), self.item)
		# The number still goes first, whatever code the shop is given as SKU.
		self.assertEqual(self.found("CODE-OF-NOTHING", 770001), "770001")

	def test_a_line_with_another_company_s_sku_waits_also_when_its_number_finds_the_item(self):
		self.on()
		ours = frappe.db.get_value(CONNECTION, self.connection, "order_company")
		self.read(
			order(7704, lines=[line("CODE-OF-A-COMPANY", 770001)]),
			order(7705, lines=[line("CODE-OF-A-COMPANY", 770001)], email="esi@example.com"),
		)
		owner = "cetech_commerce_bridge.medusa.packs.whose"

		def whose_code(company):
			return {"item_code": "770001", "company": company, "pack": None, "quantity": 1}

		with patch(owner, return_value=whose_code("Another Company")):
			make_sales_order(f"{self.store}-o-7704")
		stopped = self.state(7704)
		self.assertEqual(stopped.intake_state, NEEDS_A_PERSON)
		self.assertFalse(stopped.sales_order)
		self.assertIn("which is the SKU of Another Company for this item", stopped.problem)
		self.assertIn(f"in the books of {ours}", stopped.problem)
		with patch(owner, return_value=whose_code(ours)):
			make_sales_order(f"{self.store}-o-7705")
		made = self.state(7705)
		self.assertTrue(made.sales_order, made.problem)


BOX = "Shop Numbers Box"
NAILS = "770005"


class TestSoldByTheBox(OrdersCase):
	"""The shop sells a box of 400 nails, ERPNext counts nails: the order takes the box, at its price."""

	def setUp(self):
		super().setUp()
		if not frappe.db.exists("UOM", BOX):
			frappe.get_doc({"doctype": "UOM", "uom_name": BOX, "must_be_whole_number": 1}).insert()
		make_item(NAILS)
		self.pieces_in(400)
		self.row(BOX)

	def pieces_in(self, count):
		item = frappe.get_doc("Item", NAILS)
		item.set("uoms", [row for row in item.uoms if row.uom != BOX])
		if count:
			item.append("uoms", {"uom": BOX, "conversion_factor": count})
		item.save()

	def row(self, unit, item=NAILS):
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.set("shop_numbers", [{"shop_number": 770005, "item": item, "unit": unit}])
		connection.save()

	def boxes(self, number, quantity=2, total="50.00"):
		sold = {**line("nails", 770005), "quantity": quantity, "total": total, "subtotal": total}
		self.read(order(number, total=total, lines=[sold]))
		make_sales_order(f"{self.store}-o-{number}")
		return self.state(number)

	def test_an_order_takes_the_box_from_the_stock_at_the_price_of_the_box(self):
		state = self.boxes(7710)
		sales_order = frappe.get_doc("Sales Order", state.sales_order)
		[row] = sales_order.items
		self.assertEqual((row.item_code, row.qty, row.uom, row.conversion_factor), (NAILS, 2, BOX, 400))
		# 25 for 400 nails is no price of one nail that two decimals can hold.
		self.assertEqual((row.rate, row.amount, row.stock_qty), (25, 50, 800))
		self.assertEqual(_line_item(self.store, line("nails", 770005)), (NAILS, 400))
		self.assertEqual((state.intake_state, sales_order.grand_total), ("Made", 50))
		self.assertFalse(sales_order.taxes, "nothing was lost by rounding")
		# Whoever compares the shop's order with the draft counts both in pieces.
		doc = frappe.get_doc(ORDER, f"{self.store}-o-7710")
		self.assertEqual(changed._at_the_shop(doc), ({NAILS: 800}, []))
		self.assertEqual(
			paid_orders._woocommerce_lines(doc, frappe.parse_json(doc.store_record))[0], {NAILS: 800}
		)

	def test_an_empty_unit_and_the_item_s_own_change_nothing(self):
		for unit in (None, frappe.db.get_value("Item", NAILS, "stock_uom")):
			self.row(unit)
			self.assertEqual(_line_item(self.store, line("nails", 770005)), (NAILS, 1))
		sales_order = frappe.get_doc("Sales Order", self.boxes(7711).sales_order)
		self.assertEqual((sales_order.items[0].qty, sales_order.items[0].stock_qty), (2, 2))

	def test_a_unit_the_item_does_not_have_is_refused_and_its_units_are_named(self):
		self.pieces_in(None)
		with self.assertRaisesRegex(frappe.ValidationError, "row 1: 770005 has no unit Shop Numbers Box"):
			self.row(BOX)

	def test_a_unit_that_is_gone_stops_the_order_and_says_so(self):
		self.pieces_in(None)
		state = self.boxes(7712)
		self.assertEqual(state.intake_state, NEEDS_A_PERSON)
		self.assertIn(f"has no unit {BOX} any more", state.problem)
		doc = frappe.get_doc(ORDER, f"{self.store}-o-7712")
		card = simple.order(doc.name)["path"]["next"]
		self.assertEqual(card["title"], f"ERPNext does not know how many are in one {BOX}")
		self.assertEqual(
			(card["buttons"][0]["action"], card["buttons"][0]["doctype"], card["buttons"][0]["name"]),
			("open", "Item", NAILS),
		)
		self.pieces_in(400)
		make_sales_orders(names=json.dumps([doc.name]))
		self.assertEqual(self.state(7712).intake_state, "Made")

	def test_a_box_goes_out_and_is_billed_as_a_box(self):
		from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

		sales_order = frappe.get_doc("Sales Order", self.boxes(7713).sales_order)
		warehouse = sales_order.items[0].warehouse
		came = {"item_code": NAILS, "qty": 1200, "t_warehouse": warehouse, "basic_rate": 0.02}
		frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"company": sales_order.company,
				"items": [came],
			}
		).submit()
		sales_order.submit()
		note = make_delivery_note(sales_order.name)
		self.assertEqual((note.items[0].qty, note.items[0].stock_qty), (2, 800))
		note.insert().submit()
		left = frappe.db.get_value("Bin", {"item_code": NAILS, "warehouse": warehouse}, "actual_qty")
		self.assertEqual(left, 400)
		self.assertEqual(board._goods([note.name])[note.name], f"2 x {note.items[0].item_name} ({BOX})")
		bill = make_sales_invoice(note.name)
		self.assertEqual((bill.items[0].qty, bill.items[0].uom, bill.items[0].rate), (2, BOX, 25))
		self.assertEqual(bill.net_total, 50)
