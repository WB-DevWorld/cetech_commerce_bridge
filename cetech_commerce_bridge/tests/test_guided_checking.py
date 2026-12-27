# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""From the checking area to the shelf (guided/checking.py).

Goods may be received into a warehouse of the type Receiving, where they wait to be looked at and from
which nothing is sold. These tests receive goods there as ERPNext's own forms do and ask, as a
storekeeper, a buyer and sales staff, what every page says until the goods stand on the shelf: the
first page, the Purchase Receipt, the Stock Entry that moves them and the request of a customer who
waits for them. All of it is made up.
"""

import frappe
from frappe.utils import flt

from cetech_commerce_bridge import customer_requests as requests
from cetech_commerce_bridge.customer_requests import ARRIVED, ON_REQUEST
from cetech_commerce_bridge.guided import checking
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_buying import BuyingCase

PR = "Purchase Receipt"
MOVE = "Stock Entry"
AREA = "_Bridge To Check"
X = guided.TIMES


class CheckingCase(BuyingCase):
	def setUp(self):
		super().setUp()
		if not frappe.db.exists("Warehouse Type", "Receiving"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Receiving"}).insert(ignore_permissions=True)
		# What other work left waiting on this site is put aside for the length of one test.
		frappe.db.sql("update `tabWarehouse` set warehouse_type = null where warehouse_type = 'Receiving'")
		self.area = (
			frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": AREA,
					"company": erp.COMPANY,
					"warehouse_type": "Receiving",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def came(self, order, quantity=None):
		"""The storekeeper receives an order into the checking area and submits the count."""
		receipt = frappe.get_doc(PR, self.receipt(order))
		for row in receipt.items:
			row.warehouse = self.area
			if quantity is not None:
				row.received_qty = row.qty = quantity
		as_user(self.keeper, receipt.save)
		as_user(self.keeper, receipt.submit)
		return receipt.name

	def move(self, receipt, submit=True, **changes):
		"""The storekeeper presses the one button and saves what it filled in."""
		move = as_user(self.keeper, checking.to_the_shelf, receipt)
		for row in move.items:
			row.update(changes)
		as_user(self.keeper, move.insert)
		# Pressed again from an older page, the draft that is begun opens.
		self.assertEqual(as_user(self.keeper, checking.to_the_shelf, receipt).name, move.name)
		if submit:
			as_user(self.keeper, move.submit)
		return move

	def held(self, warehouse):
		return flt(frappe.db.get_value("Bin", {"item_code": self.item, "warehouse": warehouse}, "actual_qty"))

	def shelf_rows(self, user=None):
		group = self.groups(user or self.keeper).get("shelf")
		return group["rows"] if group else []


class TestGoodsInTheCheckingArea(CheckingCase):
	def test_received_goods_are_led_to_the_shelf(self):
		order = self.plain_order()
		receipt = frappe.get_doc(PR, self.receipt(order))
		receipt.items[0].warehouse = self.area
		as_user(self.keeper, receipt.save)
		# Before it is submitted the form says that this alone does not put the goods on sale.
		task = self.banner(self.keeper, PR, receipt.name)["task"]
		self.assertIn(f"stand in {self.area}. Nothing is sold from there", task["why"])
		as_user(self.keeper, receipt.submit)

		task = self.banner(self.keeper, PR, receipt.name)["task"]
		self.assertEqual(task["title"], "Next: check the goods, then put them on the shelf")
		self.assertEqual(
			task["why"], f"4 {X} Claw Hammer: they wait in {self.area}. No till and no shop sells from there."
		)
		self.assertTrue(task["mine"])
		self.assertEqual(
			(task["action"]["kind"], task["action"]["method"], task["action"]["name"]),
			("make", checking.TO_THE_SHELF, receipt.name),
		)
		[row] = self.shelf_rows()
		self.assertEqual(row["title"], "Check the goods, then put them on the shelf")
		self.assertIn(f"Purchase Receipt {receipt.name}", row["line"])
		self.assertIn(f"4 {X} Claw Hammer", row["line"])
		self.assertEqual(row["action"]["method"], checking.TO_THE_SHELF)
		# It is the storekeeper's: a buyer and sales staff are told so and are offered nothing.
		self.assertEqual(self.shelf_rows(self.buyer), [])
		self.assertEqual(self.shelf_rows(self.seller), [])
		task = self.banner(self.buyer, PR, receipt.name)["task"]
		self.assertFalse(task["mine"])
		self.assertIsNone(task["action"])
		self.assertIn("A storekeeper checks the goods", task["who"])

	def test_the_move_is_filled_in_and_ends_on_the_shelf(self):
		"""The goods were asked for by the shop, so the shop is the shelf, whatever the receipt named."""
		receipt = self.came(self.plain_order())
		move = as_user(self.keeper, checking.to_the_shelf, receipt)
		[row] = move.items
		self.assertEqual(
			(row.item_code, flt(row.qty), row.s_warehouse, row.t_warehouse, row.reference_purchase_receipt),
			(self.item, 4, self.area, self.shop, receipt),
		)
		self.assertEqual((move.purpose, move.company), ("Material Transfer", erp.COMPANY))
		self.assertEqual((move.from_warehouse, move.to_warehouse), (self.area, self.shop))

		# As the page asks about the new form, before it is saved.
		rows = [
			{
				"item_code": row.item_code,
				"qty": row.qty,
				"s_warehouse": row.s_warehouse,
				"t_warehouse": row.t_warehouse,
				"reference_purchase_receipt": receipt,
			}
		]
		banner = as_user(
			self.keeper, guided.banner, MOVE, None, erp.COMPANY, frappe.as_json(rows), "Material Transfer"
		)
		self.assertEqual(banner["task"]["action"]["kind"], "save")
		self.assertEqual(banner["back"]["name"], receipt)
		self.assertIn(f"4 {X} Claw Hammer go from {self.area} to {self.shop}.", banner["task"]["why"])
		self.assertIn("What you leave out stays in", banner["task"]["help"][0])

		as_user(self.keeper, move.insert)
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertEqual((task["title"], task["action"]["kind"]), ("Put the goods on the shelf", "submit"))
		self.assertIn(self.shop, task["why"])
		# The draft is the row now, and the press on it opens the draft and no second one.
		[row] = self.shelf_rows()
		self.assertEqual(row["title"], "Finish the move to the shelf")
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", move.name))

		self.assertEqual(
			move.items[0].expense_account,
			frappe.db.get_value("Company", erp.COMPANY, "stock_adjustment_account"),
		)
		as_user(self.keeper, move.submit)
		self.assertEqual((self.held(self.area), self.held(self.shop)), (0, 4))
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertIn(f"The goods stand in {self.shop} now.", task["why"])
		self.assertEqual(self.shelf_rows(), [])
		task = self.banner(self.keeper, PR, receipt)["task"]
		self.assertIn(f"were checked and are out of {self.area}", task["why"])
		with self.assertRaisesRegex(frappe.ValidationError, "moved already"):
			as_user(self.keeper, checking.to_the_shelf, receipt)

	def test_a_part_that_was_moved_leaves_the_rest_on_the_list(self):
		receipt = self.came(self.plain_order())
		move = self.move(receipt, qty=3)
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertIn("Some of this delivery still waits", task["why"])
		[row] = self.shelf_rows()
		self.assertIn(f"1 {X} Claw Hammer", row["line"])
		[row] = as_user(self.keeper, checking.to_the_shelf, receipt).items
		self.assertEqual((flt(row.qty), flt(row.conversion_factor)), (1, 1))

	def test_packs_go_to_the_shelf_as_they_came_and_a_rest_is_counted_in_pieces(self):
		receipt = self.came(self.packs(how_many=12, in_each=6))
		[row] = as_user(self.keeper, checking.to_the_shelf, receipt).items
		self.assertEqual((flt(row.qty), flt(row.conversion_factor)), (12, 6))
		self.assertEqual(self.held(self.area), 72)
		self.move(receipt, qty=11)
		self.assertEqual((self.held(self.area), self.held(self.shop)), (6, 66))
		[row] = as_user(self.keeper, checking.to_the_shelf, receipt).items
		self.assertEqual((flt(row.qty), flt(row.conversion_factor), row.uom), (6, 1, row.stock_uom))

	def test_two_deliveries_of_one_item_are_told_apart(self):
		"""What was moved in the name of a receipt is taken off that receipt. What was moved in no
		receipt's name is taken off the oldest delivery."""
		first = self.came(self.plain_order(4))
		second = self.came(self.plain_order(5))
		self.move(second)
		self.assertEqual([row.pieces for row in checking.of_receipt(first).values()], [4])
		self.assertEqual(checking.of_receipt(second), {})
		third = self.came(self.plain_order(6))
		# Three of the ten were moved by hand, in no receipt's name.
		erp.stock(self.item, self.area, 7)
		self.assertEqual([row.pieces for row in checking.of_receipt(third).values()], [6])
		self.assertEqual([row.pieces for row in checking.of_receipt(first).values()], [1])

	def test_goods_that_came_without_a_receipt_are_one_task(self):
		erp.stock(self.item, self.area, 7)
		[row] = self.shelf_rows()
		self.assertEqual(row["line"], f"{self.area} · 7 {X} Claw Hammer")
		self.assertEqual(row["action"]["method"], checking.REST_TO_THE_SHELF)
		move = as_user(self.keeper, checking.rest_to_the_shelf, self.area)
		self.assertEqual([(flt(line.qty), line.s_warehouse) for line in move.items], [(7, self.area)])
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, checking.rest_to_the_shelf, self.area)

	def test_the_shelf_is_left_empty_where_nothing_says_which(self):
		"""A warehouse that nothing is sold from is never filled in as the shelf."""
		self.assertIsNone(checking._usual_shelf(self.item, "_No such company"))
		self.assertFalse(checking._is_shelf(self.area, erp.COMPANY))
		self.assertTrue(checking._is_shelf(self.shop, erp.COMPANY))
		self.assertFalse(checking._is_shelf(None, erp.COMPANY))

	def test_another_stock_entry_is_no_part_of_the_way(self):
		"""A move between two shops, and one inside the checking area, stay as ERPNext has them."""
		rows = [{"item_code": self.item, "qty": 1, "s_warehouse": self.shop, "t_warehouse": self.shop}]
		ask = lambda kind: as_user(  # noqa: E731
			self.keeper, guided.banner, MOVE, None, erp.COMPANY, frappe.as_json(rows), kind
		)
		self.assertIsNone(ask("Material Transfer"))
		rows[0]["s_warehouse"] = self.area
		self.assertIsNone(ask("Material Issue"))
		self.assertIsNotNone(ask("Material Transfer"))


class TestTheCustomerWhoWaits(CheckingCase):
	def test_goods_that_wait_to_be_checked_are_not_nothing_on_order(self):
		doc = self.ask(quantity=2)
		order = self.order(self.submit_request(doc))
		receipt = self.came(order)
		task = self.task(doc, self.keeper)
		self.assertEqual((task["key"], task["step"], task["queue"]), ("to_shelf", "came", "shelf"))
		self.assertIn(f"wait in {self.area}. Nothing is sold from there", task["why"])
		self.assertEqual(task["action"]["name"], receipt)
		# One row for the storekeeper, marked, and no second one for the same receipt.
		[row] = self.shelf_rows()
		self.assertEqual(row["mark"], "A customer waits for this")
		# Whoever wrote it down is told where the goods are and who has them.
		task = self.task(doc, self.seller)
		self.assertFalse(task["mine"])
		self.assertEqual(task["who"], "A storekeeper checks the goods and puts them on the shelf.")
		came = next(step for step in self.page(doc, self.seller)["steps"] if step["key"] == "came")
		self.assertEqual(came["note"], "Waiting to be checked")
		# The receipt names the customer's request although the goods are not in their shop yet.
		self.assertEqual(
			[row["name"] for row in self.banner(self.keeper, PR, receipt)["requests"]], [doc.name]
		)

		self.move(receipt)
		requests.look_at_arrivals(commit=False)
		self.assertEqual(self.again(doc).status, ARRIVED)

	def test_the_next_customer_is_covered_by_them_and_nobody_buys_twice(self):
		first = self.ask(quantity=2)
		request = frappe.get_doc("Material Request", self.again(first).material_request)
		request.items[0].qty = 10
		as_user(self.buyer, request.save)
		self.came(self.order(self.submit_request(first)))
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 10)
		second = self.again(self.ask(quantity=3))
		self.assertEqual((second.status, second.material_request), (ON_REQUEST, None))
		self.assertEqual(second.covered_by, f"10 that came and wait to be checked in {self.area}")
		self.assertEqual(self.task(second, self.keeper)["key"], "to_shelf")
