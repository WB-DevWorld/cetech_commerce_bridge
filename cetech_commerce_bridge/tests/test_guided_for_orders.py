# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods are not in the store: the buyer is asked for them, and the order says how far they
are until they stand on the shelf (guided/for_orders.py)."""

import frappe
from cetech_pim.tests.factories import make_user
from frappe.utils import add_days, flt, nowdate

from cetech_commerce_bridge import customer_requests, simple
from cetech_commerce_bridge.guided import bring as bring_module
from cetech_commerce_bridge.guided import buying, for_orders, withdrawn
from cetech_commerce_bridge.guided import requests as buying_side
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase
from cetech_commerce_bridge.tests.test_guided_requests import PathCase

GONE = "The goods are not on the shelf"
WAITS = "Waits for its goods"
COUNT = "They are there: count them"
ASK = "They are not there: ask for them"
MR = "Material Request"
ROPE = "PROG-ROPE"


def rope(pieces):
	return f"{pieces} {buying_side.TIMES} Progress Rope"


class ForOrders(GuidedCase):
	buy = PathCase.order
	receipt = PathCase.receipt

	def setUp(self):
		super().setUp()
		frappe.db.set_value("Item", ROPE, {"is_stock_item": 1, "valuation_rate": 6})
		self.buyer = make_user("guided.buyer@example.test", "Purchase User")
		self.buyer.add_roles("Purchase Manager")
		self.keeper.add_roles("Stock Manager")
		self.order = self.pick_up(7961)
		self.place = self.order.items[0].warehouse

	def card(self, number=7961, user=None):
		return self.path(number, user or self.sales)["next"]

	def ask(self, order=None, user=None):
		return as_user(user or self.sales, for_orders.ask, sales_order=(order or self.order).name)

	def labels(self, card):
		return [button["label"] for button in card["buttons"] if not button.get("minor")]

	def rows(self, request):
		return [
			(row.item_code, row.warehouse, row.sales_order, flt(row.qty))
			for row in frappe.get_doc(MR, request).items
		]

	def banner(self, user, doctype, name):
		return as_user(user, buying_side.banner, doctype, name)


class TestAsking(ForOrders):
	def test_from_the_order_to_the_buyer_to_the_shelf(self):
		card = self.card()
		self.assertEqual((card["title"], self.labels(card)), (GONE, [ASK]))
		self.assertIn("If they are not there, ask for them here", card["why"])
		press = card["buttons"][0]
		self.assertIn(f"ask for {rope(4)}", press["confirm"])
		self.assertEqual(press["args"], {"sales_order": self.order.name})

		answer = self.ask()
		request = frappe.get_doc(MR, answer["made"])
		self.assertEqual((request.docstatus, request.material_request_type), (0, "Purchase"))
		self.assertEqual(self.rows(request.name), [(ROPE, self.place, self.order.name, 4)])
		self.assertEqual(request.items[0].sales_order_item, self.order.items[0].name)

		# The order waits, and says for whom. Nothing on it is dark for somebody who can only wait.
		card = self.card()
		self.assertEqual((card["title"], card["tone"], self.labels(card)), (WAITS, "blue", []))
		self.assertIn(
			f"Progress Rope: on Material Request {request.name}, which a buyer checks first.", card["why"]
		)
		self.assertIn("A buyer checks the draft", card["who"])
		rows = as_user(self.sales, simple.orders, "deliver")["rows"]
		self.assertEqual([row["todo"] for row in rows], [{"words": WAITS, "mine": False}])
		with self.assertRaisesRegex(frappe.ValidationError, "asked for already"):
			self.ask()

		# The buyer finds it on the first page, marked, and the form names the order.
		check = as_user(self.buyer, buying.home)
		check = next(group for group in check if group["key"] == "check")
		row = next(row for row in check["rows"] if row["action"]["name"] == request.name)
		self.assertEqual(row["mark"], "An order waits for this")
		found = self.banner(self.buyer, MR, request.name)
		self.assertEqual(found["about"], f"Order 7961 waits for {rope(4)}.")
		self.assertEqual(found["heading"], "For orders that wait.")
		self.assertEqual(found["requests"][0]["status"], WAITS)
		self.assertEqual(found["task"]["action"]["label"], "Pass it to buying")

		as_user(self.buyer, request.submit)
		self.assertIn("still to be ordered", self.card()["why"])
		order = self.buy(request.name, submit=False)
		self.assertIn(f"on the draft Purchase Order {order}, not placed yet", self.card()["why"])
		as_user(self.buyer, frappe.get_doc("Purchase Order", order).submit)
		card = self.card()
		self.assertIn(f"on order with Purchase Order {order}. They are expected by", card["why"])
		self.assertIn("A storekeeper receives the goods", card["who"])
		self.assertIn("Order 7961 waits for", self.banner(self.buyer, "Purchase Order", order)["about"])

		# The storekeeper's own next press stands on the order, and in the list to pack its day.
		on_form = self.on_form(self.keeper, "Sales Order", self.order.name)["next"]
		self.assertEqual((on_form["title"], self.labels(on_form)), (WAITS, []), "nothing came yet")
		self.assertIn("When they come, count them", on_form["why"])
		press = on_form["buttons"][0]
		self.assertEqual(
			(press["action"], press["label"], press["name"]), ("make", "Receive the goods", order)
		)
		pack = as_user(self.keeper, simple.home)["groups"]
		pack = next(group for group in pack if group["key"] == "pack")
		self.assertEqual(pack["rows"][0]["title"], "Order 7961: waits for its goods")
		self.assertIn("on order, expected", pack["rows"][0]["line"])

		receipt = self.receipt(order)
		as_user(self.keeper, frappe.get_doc("Purchase Receipt", receipt).submit)
		found = self.banner(self.keeper, "Purchase Receipt", receipt)
		self.assertEqual(found["requests"][0]["status"], "Its goods are there")
		self.assertIn("Order 7961 has all its goods now and can be packed.", found["task"]["why"])
		self.assertEqual(
			(found["task"]["action"]["label"], found["task"]["action"]["name"]),
			("Go on to order 7961", self.order.name),
		)
		self.assertNotIn(self.card()["title"], (GONE, WAITS))

	def test_whoever_may_count_reads_both_answers_and_counting_leads(self):
		card = self.on_form(self.keeper, "Sales Order", self.order.name)["next"]
		self.assertEqual([button["label"] for button in card["buttons"]][:2], [COUNT, ASK])
		self.assertEqual(self.labels(card), [COUNT])
		self.ask(user=self.keeper)
		card = self.on_form(self.keeper, "Sales Order", self.order.name)["next"]
		self.assertEqual((card["title"], self.labels(card)), (WAITS, []))
		self.assertIn(COUNT, [button["label"] for button in card["buttons"]], "the books can still be wrong")

	def test_nobody_asks_who_does_not_work_with_orders_or_goods(self):
		with self.assertRaises(frappe.PermissionError):
			self.ask(user=self.accounts)
		draft = self.kept_order(7962)
		with self.assertRaisesRegex(frappe.ValidationError, "does not wait for goods now"):
			self.ask(draft)


class TestHowMany(ForOrders):
	def test_only_what_the_shelf_lacks_is_asked_for(self):
		erp.stock(ROPE, self.place, 3, reserved=4)
		self.assertIn(f"ask for {rope(1)}", self.card()["buttons"][0]["confirm"])
		self.assertEqual(self.rows(self.ask()["made"]), [(ROPE, self.place, self.order.name, 1)])

	def test_two_orders_share_a_draft_and_together_ask_for_what_is_missing(self):
		second = self.pick_up(7963, 4)
		# Three are there and eight are wanted: five are missing. The first gets the three, and the other
		# knows it at once, not when it is to be packed.
		erp.stock(ROPE, self.place, 3, reserved=8)
		self.assertIn(f"ask for {rope(1)}", self.card()["buttons"][0]["confirm"])
		card = self.card(7963)
		self.assertEqual((card["title"], self.labels(card)), (GONE, [ASK]))
		self.assertIn("Those for order 7961 go first, which leaves none for this one.", card["why"])
		self.assertIn(f"ask for {rope(4)}", card["buttons"][0]["confirm"])
		# The one asks before the other: it makes no difference to what each of them is short of.
		first, other = self.ask(second)["made"], self.ask()["made"]
		self.assertEqual(first, other)
		self.assertEqual([row[2:] for row in self.rows(first)], [(second.name, 4), (self.order.name, 1)])
		self.assertEqual(for_orders.missing(ROPE, self.order.company), 0)

	def test_what_came_for_an_order_is_that_orders(self):
		"""An older order that nobody asked anything for does not take what a later one was bought."""
		erp.stock(ROPE, self.place, 0, reserved=4)
		second = self.pick_up(7963, 4)
		erp.stock(ROPE, self.place, 0, reserved=8)
		request = frappe.get_doc(MR, self.ask(second)["made"])
		as_user(self.buyer, request.submit)
		receipt = self.receipt(self.buy(request.name))
		as_user(self.keeper, frappe.get_doc("Purchase Receipt", receipt).submit)
		erp.stock(ROPE, self.place, 4, reserved=8)
		task = self.banner(self.keeper, "Purchase Receipt", receipt)["task"]
		self.assertIn("Order 7963 has all its goods now and can be packed.", task["why"])
		card = self.card()
		self.assertEqual(
			(card["title"], self.labels(card)), ("Other orders come first for these goods", ["Ask for more"])
		)
		self.assertIn(f"ask for {rope(4)}", card["buttons"][0]["confirm"])

	def test_what_is_on_order_anyway_is_not_asked_for_again(self):
		reorder = self.request_of(6)
		card = self.card()
		self.assertEqual((card["title"], self.labels(card)), (WAITS, []))
		self.assertIn(reorder, card["why"])

	def test_goods_that_wait_to_be_checked_are_on_their_way(self):
		area = erp.warehouse("To Check For Orders")
		if not frappe.db.exists("Warehouse Type", "Receiving"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Receiving"}).insert(ignore_permissions=True)
		frappe.db.set_value("Warehouse", area, "warehouse_type", "Receiving")
		erp.stock(ROPE, area, 4)
		card = self.card()
		self.assertEqual(card["title"], WAITS)
		self.assertIn("here, and to be checked before they go on the shelf", card["why"])
		card = self.on_form(self.keeper, "Sales Order", self.order.name)["next"]
		self.assertEqual(self.labels(card), ["Put them on the shelf"])

	def test_a_customers_request_is_not_covered_by_the_goods_of_an_order(self):
		request = frappe.get_doc(MR, self.ask()["made"])
		self.assertEqual(for_orders.spoken_for(ROPE, self.order.company), 0, "on a draft: counted nowhere")
		request.submit()
		asked = frappe.get_doc(
			{
				"doctype": customer_requests.REQUEST,
				"customer_name": "Ama Mensah",
				"phone": "0200000000",
				"item": ROPE,
				"quantity": 4,
				"warehouse": self.place,
				"company": self.order.company,
			}
		).insert(ignore_permissions=True)
		asked.reload()
		self.assertEqual((flt(asked.added_qty), asked.status), (4, customer_requests.ON_REQUEST))
		self.assertNotEqual(asked.material_request, request.name)
		# And the order's draft is never the one that collects customers' requests.
		self.assertIsNone(self.rows(asked.material_request)[0][2])

	def test_a_stopped_request_is_said_and_not_asked_for_twice(self):
		request = frappe.get_doc(MR, self.ask()["made"])
		request.submit()
		request.update_status("Stopped")
		card = self.card()
		self.assertEqual((card["title"], card["tone"]), ("Its goods are not coming", "orange"))
		self.assertIn(f"Material Request {request.name} asked for this", card["why"])
		self.assertNotIn(ASK, [button["label"] for button in card["buttons"]])
		press = self.banner(self.buyer, MR, request.name)["task"]["action"]
		self.assertEqual(press["label"], "Open it again")
		as_user(self.buyer, frappe.get_attr(press["method"]), **press["args"])
		self.assertEqual(self.card()["title"], WAITS)

	def request_of(self, pieces):
		"""Goods that somebody asked for, for the shelf."""
		request = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Purchase",
				"company": self.order.company,
				"transaction_date": nowdate(),
				"schedule_date": nowdate(),
				"items": [
					{
						"item_code": ROPE,
						"qty": pieces,
						"warehouse": self.place,
						"schedule_date": add_days(nowdate(), 2),
					}
				],
			}
		).insert(ignore_permissions=True)
		request.submit()
		return request.name


class TestBroughtFromAnotherStore(ForOrders):
	def setUp(self):
		super().setUp()
		self.other = erp.warehouse("Second Shelf")
		self.book_in(self.other, 9)
		frappe.db.set_value("Bin", {"item_code": ROPE, "warehouse": self.other}, "reserved_qty", 2)
		self.from_there = f"Have them brought from {self.title_of(self.other)}"

	def book_in(self, warehouse, pieces):
		"""ERPNext books them in, because these pieces are moved afterwards."""
		row = {"item_code": ROPE, "qty": pieces, "t_warehouse": warehouse, "basic_rate": 5}
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": self.order.company,
				"items": [row],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()

	def title_of(self, warehouse):
		return frappe.db.get_value("Warehouse", warehouse, "warehouse_name")

	def bring(self, order=None):
		return as_user(self.sales, for_orders.bring, sales_order=(order or self.order).name)["made"]

	def row_of(self, name):
		groups = {group["key"]: group for group in as_user(self.keeper, buying.home)}
		rows = groups.get("bring", {}).get("rows", [])
		return next((row for row in rows if row["action"].get("name") == name), None)

	def test_what_stands_free_elsewhere_is_brought_and_not_bought(self):
		card = self.card()
		self.assertEqual(self.labels(card), [self.from_there])
		self.assertEqual([button["label"] for button in card["buttons"][:2]], [self.from_there, ASK])
		self.assertIn("Nothing has to be bought", card["why"])
		self.assertIn(f"have {rope(4)} from", card["buttons"][0]["confirm"])
		move = frappe.get_doc(MR, self.bring())
		self.assertEqual((move.docstatus, move.material_request_type), (1, "Material Transfer"))
		line = move.items[0]
		self.assertEqual(
			(line.from_warehouse, line.warehouse, line.stock_qty, line.sales_order),
			(self.other, self.place, 4, self.order.name),
		)
		# The order waits, and nobody buys them as well.
		card = self.card()
		self.assertEqual((card["title"], self.labels(card)), (WAITS, []))
		self.assertIn(f"Progress Rope: to be brought from {self.other}.", card["why"])
		self.assertEqual(for_orders.missing(ROPE, self.order.company), 0)
		with self.assertRaisesRegex(frappe.ValidationError, "asked for already"):
			self.ask()
		# The storekeeper finds it on the first page, marked, and the form names the order.
		row = self.row_of(move.name)
		self.assertEqual(row["mark"], "An order waits for this")
		found = self.banner(self.keeper, MR, move.name)
		self.assertEqual(found["about"], f"Order 7961 waits for {rope(4)}.")
		self.assertEqual(found["task"]["action"]["label"], "Book the move")
		self.assertEqual([also["label"] for also in found["task"]["also"]], ["They cannot be brought"])

		entry = as_user(self.keeper, bring_module.to_bring, move.name)
		as_user(self.keeper, entry.insert)
		found = self.banner(self.keeper, "Stock Entry", entry.name)
		self.assertEqual(found["task"]["action"]["label"], "They are there: book the move")
		as_user(self.keeper, entry.submit)
		found = self.banner(self.keeper, "Stock Entry", entry.name)
		self.assertIn("Order 7961 has all its goods now and can be packed.", found["task"]["why"])
		self.assertEqual(found["task"]["action"]["label"], "Go on to order 7961")
		self.assertNotIn(self.card()["title"], (GONE, WAITS))

		# The till sells them before anybody packs the order. A finished move is not opened again.
		erp.stock(ROPE, self.place, 0, 4)
		card = self.card()
		self.assertEqual((card["title"], self.labels(card)), ("Its goods are not coming", []))
		self.assertIn("was sold or sent to somebody else since", card["why"])
		self.assertNotIn("opens it again", card["why"])

	def test_the_list_of_orders_to_pack_says_that_they_are_brought(self):
		self.bring()
		pack = next(g for g in as_user(self.keeper, simple.home)["groups"] if g["key"] == "pack")
		row = next(row for row in pack["rows"] if row["title"].startswith("Order 7961"))
		self.assertIn("to be brought from another store: Progress Rope", row["line"])

	def test_what_is_promised_to_one_order_is_not_free_for_the_next(self):
		self.bring()
		second = self.pick_up(7971)
		card = self.card(7971)
		# Seven stood free and four are promised, so three are left of the four it needs.
		self.assertIn(f"{self.other} (3)", card["why"])
		self.assertIn("What is missing after that is asked for here", card["why"])
		store = self.title_of(self.other)
		self.assertEqual(self.labels(card), [f"Have {rope(3)} brought from {store}"])
		self.assertIn(ASK, [button["label"] for button in card["buttons"]])
		move = frappe.get_doc(MR, self.bring(second))
		self.assertEqual([(row.stock_qty, row.sales_order) for row in move.items], [(3, second.name)])

		# The fourth is still to be asked for, and nothing stands free elsewhere any more.
		card = self.card(7971)
		self.assertEqual((card["title"], self.labels(card)), (GONE, [ASK]))
		self.assertIn(f"{rope(3)}: to be brought from {self.other}.", card["why"])
		self.assertIn(f"ask for {rope(1)}", card["buttons"][0]["confirm"])
		request = self.ask(second)["made"]
		self.assertEqual([row[3] for row in self.rows(request)], [1])

		# Now it waits for both, and each is named with its own record.
		card = self.card(7971)
		self.assertEqual(card["title"], WAITS)
		self.assertIn(f"{rope(3)}: to be brought from {self.other}.", card["why"])
		self.assertIn(f"{rope(1)}: on Material Request {request}", card["why"])

	def test_goods_that_cannot_be_brought_are_asked_for_in_another_way(self):
		move = self.bring()
		card = self.card()
		press = next(button for button in card["buttons"] if button["label"] == "They cannot be brought")
		self.assertEqual((press["action"], press["args"]), ("post", {"name": move}))
		as_user(self.sales, frappe.get_attr(press["method"]), **press["args"])
		self.assertEqual(frappe.db.get_value(MR, move, "docstatus"), 2)
		self.assertIn(ASK, [button["label"] for button in self.card()["buttons"]])
		# ERPNext counts nothing of it against the order: all of it can be bought now.
		request = self.ask()["made"]
		self.assertEqual([row[3] for row in self.rows(request)], [4])

	def test_an_order_that_is_cancelled_takes_its_move_back(self):
		move = self.bring()
		self.assertEqual(withdrawn._way(self.order, []), withdrawn.CANCEL)
		self.order.reload()
		self.order.cancel()
		self.assertEqual(frappe.db.get_value(MR, move, "docstatus"), 2)

	def take_back(self, number):
		name = frappe.db.get_value("Bridge Store Order", {"order_number": str(number)})
		frappe.db.set_value("Bridge Store Order", name, "store_status", "cancelled")

	def test_an_order_the_shop_takes_back_needs_nothing_brought_while_its_sales_order_still_stands(self):
		move = self.bring()
		entry = as_user(self.keeper, bring_module.to_bring, move)
		as_user(self.keeper, entry.insert)
		self.take_back(7961)
		row = self.row_of(move)
		self.assertEqual(row["title"], "Nobody waits for these goods any more")
		self.assertNotIn("mark", row)
		for doctype, name in ((MR, move), ("Stock Entry", entry.name)):
			found = self.banner(self.keeper, doctype, name)
			self.assertIn("Order 7961 was taken back", found["about"])
			self.assertEqual(found["task"]["title"], "Nobody waits for these goods any more")
			self.assertEqual(found["task"]["action"]["label"], "Stop the move")
		press = found["task"]["action"]
		as_user(self.keeper, frappe.get_attr(press["method"]), **press["args"])
		self.assertIsNone(self.row_of(move))
		# The draft somebody began says so too, and offers no booking.
		found = self.banner(self.keeper, "Stock Entry", entry.name)["task"]
		self.assertEqual(found["title"], "These goods are not to be brought any more")
		self.assertIsNone(found["action"])

	def test_a_move_for_an_order_that_was_closed_in_erpnext_is_stopped_by_a_person(self):
		move = self.bring()
		self.order.reload()
		self.order.update_status("Closed")
		press = self.banner(self.keeper, MR, move)["task"]["action"]
		self.assertEqual(press["label"], "Stop the move")
		as_user(self.keeper, frappe.get_attr(press["method"]), **press["args"])
		self.assertEqual(frappe.db.get_value(MR, move, "docstatus"), 2)

	def test_goods_that_wait_to_be_checked_are_offered_by_nobody(self):
		frappe.db.set_value("Warehouse", self.other, "warehouse_type", "Transit")
		card = self.card()
		self.assertEqual(self.labels(card), [ASK])
		self.assertNotIn("Another store has some", card["why"])


class TestAnOrderThatIsTakenBack(ForOrders):
	def test_a_cancelled_order_takes_its_goods_off_the_draft(self):
		second = self.pick_up(7964)
		request = self.ask()["made"]
		self.ask(second)
		self.order.reload()
		self.order.cancel()
		self.assertEqual([row[2] for row in self.rows(request)], [second.name])
		second.reload()
		second.cancel()
		self.assertFalse(frappe.db.exists(MR, request))

	def test_a_closed_one_is_taken_off_by_the_buyer(self):
		second = self.pick_up(7965)
		request = self.ask()["made"]
		self.ask(second)
		self.order.reload()
		self.order.update_status("Closed")
		found = self.banner(self.buyer, MR, request)
		self.assertIn("Order 7961 was taken back", found["about"])
		press = found["task"]["action"]
		self.assertEqual((press["kind"], press["label"]), ("call", "Take its goods off this list"))
		self.assertEqual(as_user(self.buyer, for_orders.take_off, **press["args"]), {"kept": True})
		self.assertEqual([row[2] for row in self.rows(request)], [second.name])
		self.assertEqual(self.banner(self.buyer, MR, request)["task"]["action"]["label"], "Pass it to buying")

	def test_goods_that_another_order_counts_on_are_still_to_be_ordered(self):
		request = frappe.get_doc(MR, self.ask()["made"])
		request.submit()
		self.order.reload()
		self.order.update_status("Closed")
		self.assertTrue(for_orders.nobody_waits(request.name))
		self.pick_up(7966)
		# It asks for nothing of its own, because these goods come already.
		self.assertNotIn(ASK, [button["label"] for button in self.card(7966)["buttons"]])
		self.assertFalse(for_orders.nobody_waits(request.name))
		self.assertNotIn("Stop it", self.banner(self.buyer, MR, request.name)["task"]["action"]["label"])

	def test_goods_that_are_with_buying_close_the_order_instead_of_cancelling_it(self):
		request = frappe.get_doc(MR, self.ask()["made"])
		request.submit()
		store_order = self.kept(7961)
		facts = frappe._dict(sales_order=self.order, notes=[])
		self.assertEqual(withdrawn._way(self.order, facts.notes), withdrawn.CLOSE)
		self.assertTrue(for_orders.is_with_buying(self.order.name))
		self.order.reload()
		self.order.update_status("Closed")
		found = self.banner(self.buyer, MR, request.name)
		press = found["task"]["action"]
		self.assertEqual(press["label"], "Stop it: nothing is bought")
		order = next(group for group in as_user(self.buyer, buying.home) if group["key"] == "order")
		row = next(row for row in order["rows"] if row["action"]["name"] == request.name)
		self.assertEqual(row["title"], "Nobody waits for these goods any more")
		as_user(self.buyer, frappe.get_attr(press["method"]), **press["args"])
		self.assertEqual(frappe.db.get_value(MR, request.name, "status"), "Stopped")
		self.assertEqual(found["requests"][0]["status"], "Taken back")
		self.assertEqual(store_order.sales_order, self.order.name)
