# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order whose goods are not on the shelf says so before it is promised or packed (guided/shelf.py).

The case it was written for: the last piece goes at the till while a web order for it still waits.
"""

from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.guided import part, shelf
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase
from cetech_commerce_bridge.tests.test_medusa_trade_prices import item

GONE = "The goods are not on the shelf"


class TestGoodsThatAreNotThere(GuidedCase):
	def setUp(self):
		super().setUp()
		self.draft = self.kept_order(7901)
		self.shelf = self.draft.items[0].warehouse
		self.rope = self.draft.items[0].item_code
		frappe.db.set_value("Item", self.rope, "is_stock_item", 1)

	def count(self, held, reserved=0, ordered=0, warehouse=None):
		name = erp.stock(self.rope, warehouse or self.shelf, held, reserved)
		frappe.db.set_value("Bin", name, "ordered_qty", ordered)

	def card(self, user=None, number=7901):
		return self.path(number, user)["next"]

	def test_enough_on_the_shelf_says_nothing_new(self):
		self.count(4)
		card = self.card()
		self.assertEqual((card["title"], card["tone"]), ("Check the Sales Order", "blue"))
		self.assertIn("holds the goods for this customer", card["buttons"][0]["does"])

	def test_a_draft_counts_what_submitted_orders_asked_for_as_taken(self):
		self.count(5, reserved=3)
		card = self.card()
		self.assertEqual((card["title"], card["tone"]), (GONE, "orange"))
		self.assertIn(f"This order needs 4 of Progress Rope. {self.shelf} has 2 that", card["why"])
		self.assertIn("cancel or refund the order at the shop", card["why"])
		button = card["buttons"][0]
		self.assertEqual(button["label"], "Check and submit the Sales Order")
		self.assertNotIn("holds the goods", button["does"])
		self.assertFalse(button.get("minor"), "the goods can still come: the draft stays the thing to do")
		rows = as_user(self.sales, simple.orders, "submit")["rows"]
		self.assertEqual([row["todo"]["words"] for row in rows if row["number"] == "7901"], [GONE])

	def test_it_says_what_a_supplier_still_brings_and_which_other_store_has_some(self):
		other = erp.warehouse("Second Shelf")
		self.count(0, ordered=12)
		self.count(9, reserved=2, warehouse=other)
		why = self.card()["why"]
		self.assertIn("12 more of Progress Rope are on order from a supplier.", why)
		self.assertIn(f"Another store has some: {other} (7).", why)

	def test_once_submitted_its_own_shelf_is_looked_at_and_asking_for_the_goods_leads(self):
		self.count(4)
		self.draft.submit()
		# The order itself reserves its four pieces: that is no reason to say that they are gone.
		self.assertEqual(self.card()["title"], "Get it ready to collect")
		self.count(1, reserved=4)
		for user in (self.sales, self.keeper):
			card = self.path(7901, self.sales)["next"] if user == self.sales else self.on_the_order(user)
			self.assertEqual(card["title"], GONE, user)
			self.assertIn("By the books", card["why"])
			self.assertIn("ask for them here", card["why"])
			leads = [button["label"] for button in card["buttons"] if not button.get("minor")]
			self.assertEqual(leads, ["They are not there: ask for them"])
			self.assertGreater(len(card["buttons"]), 1, "the count can be wrong: nothing is taken away")

	def on_the_order(self, user):
		return self.on_form(user, "Sales Order", self.draft.name)["next"]

	def test_the_packing_list_puts_it_last_and_names_the_goods(self):
		self.draft.submit()
		second = self.kept_order(7902, 1)
		second.submit()
		self.count(2)
		pack = next(group for group in as_user(self.keeper, simple.home)["groups"] if group["key"] == "pack")
		self.assertEqual([row["name"] for row in pack["rows"]], [second.name, self.draft.name])
		self.assertIn("not on the shelf: Progress Rope", pack["rows"][1]["line"])
		self.assertNotIn("not on the shelf", pack["rows"][0]["line"])

	def test_goods_that_are_not_kept_in_stock_or_come_from_the_supplier_are_not_looked_for(self):
		self.count(0)
		self.assertEqual(list(shelf.short([self.draft.name])), [self.draft.name])
		frappe.db.set_value("Item", self.rope, "is_stock_item", 0)
		self.assertEqual(shelf.short([self.draft.name]), {})
		frappe.db.set_value("Item", self.rope, "is_stock_item", 1)
		frappe.db.set_value("Sales Order Item", self.draft.items[0].name, "delivered_by_supplier", 1)
		self.assertEqual(shelf.short([self.draft.name, None]), {})

	def test_a_question_of_the_shop_comes_first(self):
		self.count(0)
		frappe.db.set_value(
			"Bridge Store Order",
			self.name(7901),
			{"payment_problem": 1, "problem": "The amounts differ."},
		)
		self.assertEqual(self.card()["title"], "Check the payment")


class TestWhoseTurnItIs(GuidedCase):
	"""Several orders wait for the same goods, and the shelf cannot serve them all (guided/turns.py)."""

	def setUp(self):
		super().setUp()
		self.first = self.pick_up(7911, 3)
		self.place, self.rope = self.first.items[0].warehouse, self.first.items[0].item_code
		frappe.db.set_value("Item", self.rope, "is_stock_item", 1)

	def shelf_has(self, held, reserved):
		erp.stock(self.rope, self.place, held, reserved)

	def pack(self):
		groups = as_user(self.keeper, simple.home)["groups"]
		return next(group for group in groups if group["key"] == "pack")["rows"]

	def card(self, number, user=None):
		return self.path(number, user or self.sales)["next"]

	def test_who_came_first_comes_first_and_the_other_asks_for_more_in_time(self):
		second = self.pick_up(7912, 2)
		# Four are there and five are wanted. Each of the two could be packed if the other were not there.
		self.shelf_has(4, 5)
		rows = self.pack()
		self.assertEqual(
			[row["title"] for row in rows],
			["Order 7911: pack it and set it aside", "Order 7912: other orders come first for its goods"],
		)
		self.assertIn("for other orders first: Progress Rope", rows[1]["line"])
		self.assertEqual(self.card(7911)["title"], "Get it ready to collect")
		card = self.card(7912)
		self.assertEqual(card["title"], "Other orders come first for these goods")
		self.assertIn(
			f"This order needs 2 of Progress Rope. By the books {self.place} has 4. Those for order 7911 go "
			"first, which leaves 1 for this one.",
			card["why"],
		)
		self.assertIn("Ask for more here: a buyer finds them", card["why"])
		self.assertEqual(
			[button["label"] for button in card["buttons"] if not button.get("minor")], ["Ask for more"]
		)
		self.assertIn("ask for 1 ", card["buttons"][0]["confirm"])
		# Once the first has left, what is missing is missing, and nobody comes first any more.
		self.first.reload()
		self.first.update_status("Closed")
		self.shelf_has(1, 2)
		self.assertEqual(self.card(7912)["title"], GONE)
		self.assertNotIn("come first", self.card(7912)["why"])
		self.shelf_has(2, 2)
		self.assertEqual(shelf.short([second.name]), {})

	def test_the_next_one_named_after_packing_is_one_that_can_be_packed(self):
		second = self.pick_up(7912, 2)
		self.shelf_has(4, 5)
		following = frappe.as_json([f"Sales Order/{second.name}"])
		ask = (simple.next_in, "tasks/pack", "Sales Order/just packed", following)
		found = as_user(self.keeper, *ask)
		self.assertEqual((found["left"], found["next"]["name"]), (2, self.first.name))
		# With the first one packed there is no other: then the one that waits is named, as it is.
		make_delivery_note(self.first.name).insert()
		found = as_user(self.keeper, *ask)
		self.assertEqual((found["left"], found["next"]["name"]), (1, second.name))
		self.assertEqual(found["next"]["title"], "Order 7912: other orders come first for its goods")

	def test_whoever_may_count_can_say_that_there_are_more(self):
		self.pick_up(7912, 2)
		self.shelf_has(4, 5)
		self.keeper.add_roles("Stock Manager")
		order = frappe.db.get_value("Bridge Store Order", self.name(7912), "sales_order")
		buttons = self.on_form(self.keeper, "Sales Order", order)["next"]["buttons"]
		self.assertEqual(
			[button["label"] for button in buttons[:2]], ["Ask for more", "There are more: count them"]
		)
		self.assertTrue(buttons[1]["minor"])
		from cetech_commerce_bridge.guided import counting

		line = as_user(self.keeper, counting.to_count, order)["lines"][0]
		self.assertEqual((line["needs"], line["books"]), (2, 4))
		self.assertIn("order 7911", line["after"])

	def test_an_order_that_has_to_wait_anyway_holds_nobody_back(self):
		self.pick_up(7912, 2)
		# The first needs three and two are there: a supplier has to bring one in any case.
		self.shelf_has(2, 5)
		self.assertEqual(
			[row["title"] for row in self.pack()],
			["Order 7912: pack it and set it aside", "Order 7911: its goods are not on the shelf"],
		)
		self.assertIn("Those for order 7912 go first, which leaves none", self.card(7911)["why"])

	def test_what_is_set_aside_for_a_customer_is_not_packed_for_another(self):
		later = self.pick_up(7912, 2)
		self.shelf_has(4, 5)
		frappe.db.set_value(
			"Bridge Store Order", self.name(7912), "ready_to_collect_on", frappe.utils.now_datetime()
		)
		self.assertEqual(list(shelf.short([self.first.name, later.name])), [self.first.name])

	def test_an_order_packed_all_the_same_has_its_goods(self):
		"""Nothing keeps a person from packing the later order. From then on its pieces are gone for the first."""
		later = self.pick_up(7912, 2)
		self.shelf_has(4, 5)
		button = next(
			button
			for button in self.on_form(self.keeper, "Sales Order", later.name)["next"]["buttons"]
			if button["label"] == "Make its Delivery Note"
		)
		self.assertIn("the orders that come first wait longer", button["does"])
		self.draft_note(later)
		self.assertEqual(list(shelf.short([self.first.name, later.name])), [self.first.name])

	def test_an_order_the_shop_took_back_holds_nothing(self):
		later = self.pick_up(7912, 2)
		self.shelf_has(4, 5)
		self.assertEqual(list(shelf.short([self.first.name, later.name])), [later.name])
		frappe.db.set_value("Bridge Store Order", self.name(7911), "store_status", "cancelled")
		self.assertEqual(shelf.short([later.name]), {})

	def test_nobody_is_asked_where_the_books_have_enough_for_everybody(self):
		later = self.pick_up(7912, 2)
		self.shelf_has(5, 5)
		with patch.object(shelf.turns, "_waiting") as waiting:
			self.assertEqual(shelf.short([self.first.name, later.name]), {})
		waiting.assert_not_called()

	def test_a_list_asks_once_whose_turn_it_is(self):
		for number in range(7912, 7916):
			self.pick_up(number, 2)
		self.shelf_has(4, 11)
		with patch.object(shelf.turns, "_waiting", wraps=shelf.turns._waiting) as waiting:
			rows = as_user(self.sales, simple.orders, "deliver")["rows"]
		self.assertEqual(waiting.call_count, 1)
		self.assertEqual(
			[row["number"] for row in rows if row["todo"]["words"].startswith("Other orders")],
			["7912", "7913", "7914", "7915"],
		)


class TestThePartThatIsThere(GuidedCase):
	"""What the shelf holds for an order goes now, and the rest follows (guided/part.py)."""

	def setUp(self):
		super().setUp()
		self.order = self.kept_order(7921)
		self.place, self.rope = self.order.items[0].warehouse, self.order.items[0].item_code
		frappe.db.set_value("Item", self.rope, "is_stock_item", 1)

	def shelf_has(self, held, item=None):
		erp.stock(item or self.rope, self.place, held, 4)

	def with_a_second_product(self):
		hook = item("PART-HOOK")
		self.order.append(
			"items",
			{
				"item_code": hook,
				"qty": 2,
				"rate": 5,
				"warehouse": self.place,
				"delivery_date": self.order.delivery_date,
			},
		)
		self.order.save()
		return hook

	def card(self):
		return self.on_form(self.keeper, "Sales Order", self.order.name)["next"]

	def press(self):
		return next(button for button in self.card()["buttons"] if button.get("make_note"))

	def pack(self):
		return as_user(self.keeper, part.pack, self.order.name)

	def goods(self, note):
		return [(row.item_code, row.qty, row.stock_qty) for row in note.items]

	def test_some_of_the_pieces_go_and_the_draft_names_what_follows(self):
		self.order.submit()
		self.shelf_has(3)
		press = self.press()
		self.assertEqual((press["label"], press["part"]), ("Hand over what is there", part.PACK))
		self.assertIn("a new Delivery Note with 3 of Progress Rope, and nothing else", press["does"])
		self.assertIn("What is there can go now, if the customer wants to come twice", self.card()["why"])
		note = self.pack()
		self.assertTrue(note.is_new(), "nothing is saved before the storekeeper says so")
		self.assertEqual(self.goods(note), [(self.rope, 3, 3)])
		self.assertEqual(note.total, 30)
		as_user(self.keeper, note.insert)
		card = self.on_form(self.keeper, "Delivery Note", note.name)["next"]
		self.assertNotEqual(card["title"], GONE)
		self.assertIn("The rest of the order follows later: 1 of Progress Rope.", card["why"])
		self.assertEqual(self.pack().name, note.name, "a draft that is begun is opened, never a second one")

	def test_the_product_that_is_missing_stays_off_the_note(self):
		hook = self.with_a_second_product()
		self.order.submit()
		self.shelf_has(0)
		self.shelf_has(2, hook)
		self.assertIn("with 2 of", self.press()["does"])
		note = self.pack()
		self.assertEqual(self.goods(note), [(hook, 2, 2)])
		self.assertEqual([row.idx for row in note.items], [1])

	def test_an_order_that_is_delivered_is_sent_in_two_deliveries(self):
		order = self.kept_order(7922, shipping_lines=FLAT_RATE)
		order.submit()
		self.shelf_has(1)
		card = self.on_form(self.keeper, "Sales Order", order.name)["next"]
		self.assertIn("if the customer wants it in two deliveries", card["why"])
		self.assertIn("Send what is there", [button["label"] for button in card["buttons"]])

	def test_where_nothing_is_there_the_press_is_the_old_one(self):
		self.order.submit()
		self.shelf_has(0)
		press = self.press()
		self.assertEqual((press["label"], press.get("part")), ("Make its Delivery Note", None))
		with self.assertRaisesRegex(frappe.ValidationError, "Nothing of .* is on the shelf any more"):
			self.pack()

	def test_once_everything_came_all_of_it_goes(self):
		self.order.submit()
		self.shelf_has(4)
		self.assertEqual(self.goods(self.pack()), [(self.rope, 4, 4)])

	def test_a_draft_with_more_than_is_there_still_says_so(self):
		self.order.submit()
		self.shelf_has(3)
		note = self.draft_note(self.order)
		card = self.on_form(self.keeper, "Delivery Note", note.name)["next"]
		self.assertEqual(card["title"], GONE)
		self.assertIn("lower the quantities on the draft", card["why"])

	def test_of_a_pack_only_whole_ones_go(self):
		self.order.submit()
		frappe.db.set_value(
			"Sales Order Item", self.order.items[0].name, {"conversion_factor": 3, "stock_qty": 12}
		)
		self.shelf_has(7)
		lines = shelf.short([self.order.name])[self.order.name]
		self.assertEqual([row.now for row in part._to_send(self.order.name, lines)], [2])
