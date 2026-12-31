# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods that came damaged or wrong (guided/damaged.py).

A delivery is counted with some pieces turned down, or taken in and found bad when it is checked. These
tests ask who has those pieces afterwards: the buyer's first page, the Purchase Receipt, the return to
the supplier, what the Purchase Order expects after it, and what a customer's request says meanwhile.
The records are ERPNext's own. All of it is made up.
"""

import frappe
from frappe.utils import flt

from cetech_commerce_bridge.customer_requests import ARRIVED
from cetech_commerce_bridge.guided import checking, damaged
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_buying import PACK
from cetech_commerce_bridge.tests.test_guided_checking import CheckingCase

PO = "Purchase Order"
PR = "Purchase Receipt"
MOVE = "Stock Entry"
PLACE = "Damaged on Arrival"
X = guided.TIMES


class DamagedCase(CheckingCase):
	def setUp(self):
		super().setUp()
		# What other work left turned down on this site is put aside for the length of one test.
		frappe.db.sql("update `tabWarehouse` set is_rejected_warehouse = 0 where is_rejected_warehouse = 1")
		name = frappe.db.get_value("Warehouse", {"warehouse_name": PLACE, "company": erp.COMPANY})
		if name:
			frappe.db.set_value("Warehouse", name, {"is_rejected_warehouse": 1, "disabled": 0})
		else:
			name = (
				frappe.get_doc(
					{
						"doctype": "Warehouse",
						"warehouse_name": PLACE,
						"company": erp.COMPANY,
						"is_rejected_warehouse": 1,
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		self.broken = name

	def count(self, order, good, bad, into=None):
		"""The storekeeper counts a delivery: this many good ones, this many turned down."""
		receipt = frappe.get_doc(PR, self.receipt(order))
		[row] = receipt.items
		row.update({"qty": good, "rejected_qty": bad, "received_qty": good + bad})
		row.update({"warehouse": into or self.shop, "rejected_warehouse": self.broken if bad else None})
		as_user(self.keeper, receipt.save)
		as_user(self.keeper, receipt.submit)
		return receipt.name

	def back(self, receipt, submit=True):
		"""The buyer presses the one button, saves what it filled in, and submits it."""
		back = as_user(self.buyer, damaged.send_back, receipt)
		as_user(self.buyer, back.insert)
		self.assertEqual(as_user(self.buyer, damaged.send_back, receipt).name, back.name)
		if submit:
			as_user(self.buyer, back.submit)
		return back

	def found_bad(self, receipt, good, bad, receipt_on_row=True):
		"""What the form writes when a person types how many are bad (store_guided_requests_form.js)."""
		move = as_user(self.keeper, checking.to_the_shelf, receipt)
		[row] = move.items
		row.update({"qty": good, "transfer_qty": good})
		move.append(
			"items",
			{
				"item_code": row.item_code,
				"qty": bad,
				"transfer_qty": bad,
				"uom": row.uom,
				"stock_uom": row.stock_uom,
				"conversion_factor": row.conversion_factor,
				"s_warehouse": row.s_warehouse,
				"t_warehouse": self.broken,
				"reference_purchase_receipt": receipt if receipt_on_row else None,
			},
		)
		as_user(self.keeper, move.insert)
		return move

	def expects(self, order):
		return sum(flt(row.qty) - flt(row.received_qty) for row in frappe.get_doc(PO, order).items)

	def rows(self, user):
		group = self.groups(user).get("damaged")
		return group["rows"] if group else []


class TestTurnedDownAtTheDoor(DamagedCase):
	def test_what_did_not_come_and_what_came_broken_is_said_and_has_an_owner(self):
		order = self.plain_order(10)
		receipt = self.count(order, good=7, bad=1)
		task = self.banner(self.keeper, PR, receipt)["task"]
		self.assertNotEqual(task["title"], "Receiving is finished")
		self.assertIn(f"Still to come on Purchase Order {order}: 2 {X} Claw Hammer.", task["why"])
		self.assertIn(
			f"Came damaged or wrong: 1 {X} Claw Hammer, in {self.broken}. A buyer settles it", task["why"]
		)
		self.assertEqual(self.rows(self.keeper), [])
		self.assertEqual(self.rows(self.seller), [])

		[row] = self.rows(self.buyer)
		self.assertEqual(row["title"], "Settle with _Bridge Path Supplier what came damaged or wrong")
		self.assertEqual(row["line"], f"Purchase Receipt {receipt} · 1 {X} Claw Hammer")
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", receipt))
		task = self.banner(self.buyer, PR, receipt)["task"]
		self.assertEqual(task["title"], "Settle with the supplier what came damaged or wrong")
		self.assertEqual(
			(task["action"]["kind"], task["action"]["method"], task["action"]["name"]),
			("make", damaged.SEND_BACK, receipt),
		)

	def test_a_return_makes_the_purchase_order_expect_them_again(self):
		order = self.plain_order(10)
		receipt = self.count(order, good=7, bad=1)
		self.assertEqual(self.expects(order), 2)
		back = self.back(receipt, submit=False)
		[row] = back.items
		self.assertEqual((flt(row.qty), row.warehouse, back.is_return), (-1, self.broken, 1))
		self.assertEqual(back.return_against, receipt)
		# The draft is the row now, and the press opens the draft itself.
		[row] = self.rows(self.buyer)
		self.assertEqual(row["title"], "Finish the return to _Bridge Path Supplier")
		self.assertEqual(row["action"]["name"], back.name)
		task = self.banner(self.buyer, PR, back.name)["task"]
		self.assertEqual(
			(task["title"], task["action"]["kind"]), ("Give the goods to the supplier, then submit", "submit")
		)

		as_user(self.buyer, back.submit)
		self.assertEqual((self.held(self.broken), self.held(self.shop), self.expects(order)), (0, 7, 3))
		self.assertEqual(self.rows(self.buyer), [])
		task = self.banner(self.buyer, PR, back.name)["task"]
		self.assertIn(f"{order} expects 3 {X} Claw Hammer", task["why"])
		# The storekeeper receives the replacement like any delivery.
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertIn(f"3 {X} Claw Hammer", row["line"])
		with self.assertRaisesRegex(frappe.ValidationError, "settled already"):
			as_user(self.buyer, damaged.send_back, receipt)

	def test_a_delivery_that_came_good_is_finished_and_nobody_is_asked(self):
		receipt = self.count(self.plain_order(4), good=4, bad=0)
		self.assertEqual(damaged.of_receipt(receipt), {})
		self.assertEqual(self.rows(self.buyer), [])
		why = self.banner(self.keeper, PR, receipt)["task"]["why"]
		self.assertNotIn("Still to come", why)
		self.assertNotIn("damaged", why)

	def test_goods_written_off_are_nobodys_task_any_more(self):
		receipt = self.count(self.plain_order(5), good=3, bad=2)
		erp.stock(self.item, self.broken, 0)
		self.assertEqual(self.held(self.broken), 0)
		self.assertEqual(self.rows(self.buyer), [])
		self.assertNotIn("damaged", self.banner(self.keeper, PR, receipt)["task"]["why"])

	def test_goods_that_came_by_no_receipt_are_not_sent_to_a_supplier(self):
		"""What customers brought back broken stands in the same warehouse and is no supplier's."""
		erp.stock(self.item, self.broken, 2)
		self.assertEqual(damaged.standing(erp.COMPANY), {})
		receipt = self.count(self.plain_order(5), good=4, bad=1)
		self.assertEqual([row.pieces for row in damaged.of_receipt(receipt).values()], [1])

	def test_packs_go_back_as_they_came(self):
		receipt = self.count(self.packs(how_many=12, in_each=6), good=11, bad=1)
		[row] = as_user(self.buyer, damaged.send_back, receipt).items
		self.assertEqual((flt(row.qty), row.uom, flt(row.conversion_factor)), (-1, PACK, 6))
		self.assertEqual(self.rows(self.buyer)[0]["line"], f"Purchase Receipt {receipt} · 6 {X} Claw Hammer")

	def test_only_who_may_make_a_return_gets_one(self):
		receipt = self.count(self.plain_order(5), good=4, bad=1)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, damaged.send_back, receipt)


class TestFoundBadInTheCheck(DamagedCase):
	def test_the_move_names_both_places_and_the_buyer_gets_the_broken_one(self):
		order = self.plain_order(3)
		receipt = self.came(order)
		move = self.found_bad(receipt, good=2, bad=1)
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertIn(f"2 {X} Claw Hammer go from {self.area} to {self.shop}.", task["why"])
		self.assertIn(f"Damaged or wrong, to {self.broken}: 1 {X} Claw Hammer.", task["why"])
		self.assertEqual([(way["kind"], way["place"]) for way in task["also"]], [("apart", self.broken)])
		as_user(self.keeper, move.submit)
		self.assertEqual((self.held(self.area), self.held(self.shop), self.held(self.broken)), (0, 2, 1))
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertIn(f"The goods stand in {self.shop} now.", task["why"])
		self.assertIn(f"Came damaged or wrong: 1 {X} Claw Hammer, in {self.broken}.", task["why"])
		[row] = self.rows(self.buyer)
		self.assertEqual(row["action"]["name"], receipt)

		back = self.back(receipt)
		self.assertEqual([(flt(row.qty), row.warehouse) for row in back.items], [(-1, self.broken)])
		self.assertEqual((self.held(self.broken), self.expects(order)), (0, 1))
		# Nothing of the delivery is said to wait in the checking area because a piece went back.
		self.assertEqual(checking.of_receipt(receipt), {})
		self.assertEqual(self.shelf_rows(), [])

	def test_a_return_does_not_shorten_what_still_waits_to_be_checked(self):
		"""One was turned down at the door and went back. The good ones wait in the checking area, all."""
		receipt = self.count(self.plain_order(5), good=4, bad=1, into=self.area)
		self.back(receipt)
		self.assertEqual([row.pieces for row in checking.of_receipt(receipt).values()], [4])
		self.assertIn(f"4 {X} Claw Hammer", self.shelf_rows()[0]["line"])

	def test_turned_down_at_the_door_and_found_bad_later_go_back_together(self):
		order = self.plain_order(5)
		receipt = self.count(order, good=4, bad=1, into=self.area)
		as_user(self.keeper, self.found_bad(receipt, good=3, bad=1).submit)
		[row] = damaged.of_receipt(receipt).values()
		self.assertEqual((row.pieces, row.moved), (2, 1))
		self.back(receipt)
		self.assertEqual((self.held(self.broken), self.held(self.shop), self.expects(order)), (0, 3, 2))
		self.assertEqual(damaged.of_receipt(receipt), {})

	def test_a_row_written_by_hand_still_belongs_to_its_delivery(self):
		receipt = self.came(self.plain_order(3))
		as_user(self.keeper, self.found_bad(receipt, good=2, bad=1, receipt_on_row=False).submit)
		self.assertEqual([row.pieces for row in damaged.of_receipt(receipt).values()], [1])

	def test_when_all_of_it_is_bad_nothing_is_said_to_be_on_the_shelf(self):
		receipt = self.came(self.plain_order(2))
		move = self.move(receipt, submit=False, t_warehouse=self.broken)
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertEqual(
			(task["title"], task["action"]["label"]), ("Put the damaged goods apart", "Put them apart")
		)
		as_user(self.keeper, move.submit)
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertEqual(task["title"], "The damaged goods stand apart")
		self.assertNotIn("The goods stand in", task["why"])


class TestTheCustomerWhoWaits(DamagedCase):
	def test_the_last_piece_came_broken(self):
		"""Nothing is on order for it, and nothing will be until a buyer settled it."""
		doc = self.ask(quantity=3)
		order = self.order(self.submit_request(doc))
		receipt = self.count(order, good=2, bad=1)
		task = self.task(doc, self.buyer)
		self.assertEqual(
			(task["key"], task["queue"], task["action"]["name"]), ("damaged", "damaged", receipt)
		)
		self.assertIn(
			f"1 {X} Claw Hammer came damaged or wrong, and no other is on order for it.", task["why"]
		)
		self.assertIn("2 of the 3 are free", task["why"])
		[row] = self.rows(self.buyer)
		self.assertEqual(
			(row["mark"], row["line"]), ("A customer waits for this", f"1 {X} Claw Hammer · for 1 customer")
		)
		task = self.task(doc, self.seller)
		self.assertFalse(task["mine"])
		self.assertEqual(
			task["who"], "A buyer settles it with the supplier: a replacement, or the money back."
		)

		self.back(receipt)
		task = self.task(doc, self.keeper)
		self.assertEqual((task["key"], task["action"]["name"]), ("to_receive", order))
		self.assertIn("When the rest comes", task["why"])
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertEqual(row["line"], f"Purchase Order {order} · 1 {X} Claw Hammer · for 1 customer")
		self.count(order, good=1, bad=0)
		guided.customer_requests.look_at_arrivals(commit=False)
		self.assertEqual(self.again(doc).status, ARRIVED)

	def test_while_more_is_on_its_way_the_request_waits_for_that(self):
		doc = self.ask(quantity=5)
		order = self.order(self.submit_request(doc))
		self.count(order, good=2, bad=1)
		self.assertEqual(self.task(doc, self.keeper)["key"], "to_receive")
		self.assertEqual(self.task(doc, self.keeper)["pieces"], 2)
		self.assertEqual(len(self.rows(self.buyer)), 1)
