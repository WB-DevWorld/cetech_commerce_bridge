# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that ERPNext refuses for one of its products names the product and does the rest in one press
(guided/line_items.py), and is read from its shop once more before its draft is made."""

import json
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import line_items
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import FLAT_RATE, GuidedCase
from cetech_commerce_bridge.tests.test_orders import order
from cetech_commerce_bridge.woocommerce import orders
from cetech_commerce_bridge.woocommerce.client import StoreUnreachable
from cetech_commerce_bridge.woocommerce.orders import MADE, NEEDS_A_PERSON, ORDER, make_sales_order


def line(sku, name="Garden Rope", total="40.00"):
	return {
		"name": name,
		"product_id": 0,
		"variation_id": 0,
		"quantity": 4,
		"total": total,
		"sku": sku,
	}


class StopsCase(GuidedCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("guided.items@example.test", "Sales Manager")
		self.manager.add_roles("Item Manager")
		# Nothing is asked of a shop here, unless a test gives the shop's answer.
		shop = patch.object(orders, "ReadOnlyClient")
		self.shop = shop.start()
		self.addCleanup(shop.stop)
		self.shop.return_value.get.side_effect = StoreUnreachable("no shop here")

	def new_item(self, code, **more):
		doc = frappe.copy_doc(frappe.get_doc("Item", "PROG-ROPE"))
		doc.update(
			{"item_code": code, "item_name": f"Rope {code}", "barcodes": [], "opening_stock": 0, **more}
		)
		return doc.insert(ignore_permissions=True)

	def refused(self, number, *lines):
		self.read(order(number, total=f"{40 * len(lines)}.00", lines=list(lines), shipping_lines=FLAT_RATE))
		self.assertEqual(make_sales_order(self.name(number)), NEEDS_A_PERSON)

	def card(self, number, user=None):
		return self.path(number, user=user or self.manager)["next"]

	def labels(self, card):
		return [button["label"] for button in card["buttons"]]


class TestAnOrderThatStopsOnAProduct(StopsCase):
	def test_a_product_that_is_switched_off_is_switched_on_in_one_press_and_the_draft_is_made(self):
		self.new_item("ROPE-OFF", disabled=1)
		self.refused(9301, line("ROPE-OFF"))
		card = self.card(9301)
		self.assertEqual(card["title"], "A product of this order is switched off in ERPNext")
		self.assertIn("The shop sold Garden Rope. In ERPNext its code ROPE-OFF is Rope ROPE-OFF", card["why"])
		self.assertEqual(
			self.labels(card),
			["Switch it on in ERPNext", "Read the order from the shop again", "Dealt With by Hand"],
		)
		press = card["buttons"][0]
		self.assertIn("Is Garden Rope at the shop the same product as Rope ROPE-OFF", press["confirm"])
		self.assertEqual(self.first(self.path(9301, user=self.manager))["label"], press["label"])

		made = as_user(self.manager, frappe.get_attr(press["method"]), **press["args"])
		self.assertEqual(made[MADE], 1)
		self.assertFalse(frappe.db.get_value("Item", "ROPE-OFF", "disabled"))
		self.assertTrue(self.kept(9301).sales_order)
		# An old page that offers it once more is refused: the product may be off for a reason by then.
		with self.assertRaises(frappe.ValidationError):
			as_user(self.manager, line_items.switch_on, **press["args"])

	def test_whoever_may_not_change_products_reads_whom_to_ask_and_is_refused(self):
		self.new_item("ROPE-OFF", disabled=1)
		self.refused(9302, line("ROPE-OFF"))
		card = self.card(9302, self.lead)
		self.assertEqual(self.labels(card), ["Read the order from the shop again", "Dealt With by Hand"])
		self.assertIn("Ask whoever looks after the stock items to switch it on", card["tip"])
		with self.assertRaises(frappe.PermissionError):
			as_user(self.lead, line_items.switch_on, order=self.name(9302), item="ROPE-OFF")
		self.assertTrue(frappe.db.get_value("Item", "ROPE-OFF", "disabled"))
		# Somebody who starts no web orders gets no press, and reads who does it.
		card = self.card(9302, self.sales)
		self.assertEqual((card["buttons"], card["who"]), ([], "A Sales Manager does this."))

	def test_only_a_product_that_stops_the_order_is_switched_on_from_it(self):
		self.new_item("ROPE-OFF", disabled=1)
		self.new_item("ROPE-OTHER", disabled=1)
		self.refused(9303, line("ROPE-OFF"))
		with self.assertRaises(frappe.ValidationError):
			as_user(self.manager, line_items.switch_on, order=self.name(9303), item="ROPE-OTHER")
		self.assertTrue(frappe.db.get_value("Item", "ROPE-OTHER", "disabled"))

	def test_a_product_erpnext_does_not_have_is_added_with_the_shops_code_and_name(self):
		self.refused(9304, line("ROPE-NEW"), line("ROPE-NEWER", "Second Rope"))
		card = self.card(9304)
		self.assertEqual(card["title"], "ERPNext does not know this product")
		self.assertIn("Garden Rope with the code ROPE-NEW", card["why"])
		self.assertIn("After it, also: Second Rope.", card["why"])
		add = card["buttons"][0]
		self.assertEqual(
			(add["action"], add["label"], add["item"], add["order"]),
			(
				"add_item",
				"Add it to ERPNext",
				{"item_code": "ROPE-NEW", "item_name": "Garden Rope"},
				self.name(9304),
			),
		)
		self.assertNotIn("Add it to ERPNext", self.labels(self.card(9304, self.lead)))

	def test_a_product_of_the_same_name_is_named_before_a_second_one_is_added(self):
		self.new_item("ROPE-REAL", item_name="Garden Rope")
		self.refused(9305, line("ROPE-WRONG"))
		card = self.card(9305)
		self.assertIn("A product of the same name has the code ROPE-REAL.", card["why"])
		self.assertEqual(self.labels(card)[0], "Read the order from the shop again")
		self.assertIn("give the shop's product that code as its SKU", card["tip"])

	def test_a_product_under_the_shops_own_number_is_named_so_that_nobody_adds_it_twice(self):
		self.new_item("98155-42", item_name="Work boots 42")
		self.new_item("98155-43", item_name="Work boots 43", disabled=1)
		self.refused(9321, {**line("work-boots", "Boots for work"), "product_id": 98155})
		card = self.card(9321)
		self.assertIn(
			"The shop's own number for it is 98155, and ERPNext has: 98155-42 (Work boots 42), 98155-43 (Work boots 43), switched off.",
			card["why"],
		)
		self.assertIn("do not add it a second time", card["tip"])
		# The number may be another product's by chance: adding stays possible, never as the dark press.
		self.assertEqual(
			self.labels(card)[:2], ["Open the product in the shop", "Read the order from the shop again"]
		)
		add = next(button for button in card["buttons"] if button["action"] == "add_item")
		self.assertTrue(add["minor"])
		self.assertFalse(next(b for b in card["buttons"] if b["action"] == "make").get("minor"))

	def test_where_the_code_is_put_right_at_the_shop_its_product_opens_there_in_one_press(self):
		self.new_item("98157", item_name="Boots")
		self.new_item("ROPE-OFF", disabled=1)
		self.refused(9323, {**line("boots", "Boots for work"), "variation_id": 98999, "product_id": 98157})
		self.refused(9324, {**line("ROPE-NEW"), "product_id": 98158})
		self.refused(9325, {**line("ROPE-OFF"), "product_id": 98159})
		card = self.card(9323)
		# The usual press comes first and is the dark one: open the product, type its code there, read again.
		self.assertEqual(
			self.labels(card),
			[
				"Open the product in the shop",
				"Read the order from the shop again",
				"Add it to ERPNext",
				"Dealt With by Hand",
			],
		)
		# The product's page, and not its version's, which has no page of its own at the shop.
		self.assertEqual(
			card["buttons"][0]["url"],
			"https://shop.example.com/wp-admin/post.php?post=98157&action=edit",
		)
		row = as_user(self.manager, lambda: guided.todo(self.kept(9323)))
		self.assertEqual(row["words"], "ERPNext does not know this product")
		# Where something else is the usual press, it is a light button beside it.
		for number, first in ((9324, "Add it to ERPNext"), (9325, "Switch it on in ERPNext")):
			card = self.card(number)
			self.assertEqual(self.labels(card)[0], first)
			shop = next(button for button in card["buttons"] if button["action"] == "shop")
			self.assertTrue(shop["minor"])

	def test_whoever_keeps_the_connection_says_once_which_product_it_is(self):
		self.new_item("98157", item_name="Boots")
		boots = {**line("work-boots", "Boots for work"), "product_id": 98157}
		self.refused(9323, boots)
		keeper = make_user("guided.connections@example.test", "System Manager")
		keeper.add_roles("Sales Manager", "Item Manager")
		card = self.card(9323, user=keeper)
		self.assertEqual(self.labels(card)[0], "It is 98157")
		self.assertIn("do not add it a second time", card["tip"])
		self.assertTrue(next(b for b in card["buttons"] if b["action"] == "add_item")["minor"])
		press = card["buttons"][0]
		self.assertIn("for Boots for work takes 98157 (Boots)", press["confirm"])
		# Who may not write the connection is not offered it, and is refused.
		self.assertNotIn("It is 98157", self.labels(self.card(9323)))
		with self.assertRaises(frappe.PermissionError):
			as_user(self.manager, line_items.it_is, **press["args"])
		with self.assertRaisesRegex(frappe.ValidationError, "does not stop the order"):
			as_user(keeper, line_items.it_is, **{**press["args"], "item": "PROG-ROPE"})
		as_user(keeper, line_items.it_is, **press["args"])
		self.assertEqual(self.kept(9323).intake_state, MADE)
		# The next order of that product needs nobody.
		self.read(order(9324, total="40.00", lines=[boots], shipping_lines=FLAT_RATE))
		self.assertEqual(make_sales_order(self.name(9324)), MADE)

	def test_two_products_for_one_are_named_with_their_stock_and_one_press_decides(self):
		self.new_item("98158", item_name="Boots")
		self.new_item("BOOTS-7", item_name="Boots size 7")
		connection = self.store
		frappe.db.set_value("Bridge Store Connection", connection, "shop_numbers_up_to", 98158)
		erp.stock("BOOTS-7", self.warehouse, 6)
		self.refused(9325, {**line("BOOTS-7", "Boots for work"), "product_id": 98158})
		card = self.card(9325)
		self.assertEqual(card["title"], "ERPNext has two products for this one")
		self.assertIn(
			"98158 (Boots), 0 in stock under its number at the shop, and BOOTS-7 (Boots size 7), 6 in stock under its SKU.",
			card["why"],
		)
		self.assertNotIn("Add it to ERPNext", self.labels(card))
		self.assertIn("tell a System Manager", card["tip"])
		self.assertEqual(card["who"], "A System Manager says which one it is.")
		self.assertTrue(all(button.get("minor") for button in card["buttons"] if button["action"] == "make"))
		keeper = make_user("guided.connections@example.test", "System Manager")
		keeper.add_roles("Sales Manager", "Item Manager")
		presses = self.card(9325, user=keeper)["buttons"]
		self.assertEqual(next(b["label"] for b in presses if not b.get("minor")), "It is BOOTS-7")
		other = next(b for b in presses if b["label"] == "It is 98158")
		self.assertTrue(other["minor"], "the one without stock is the lesser press")
		as_user(keeper, line_items.it_is, **presses[0]["args"])
		self.assertEqual(self.kept(9325).intake_state, MADE)

	def test_a_product_without_a_code_is_found_by_the_shops_number_too(self):
		self.new_item("98156", item_name="Boots")
		self.refused(9322, {**line("", "Boots of the shop"), "variation_id": 98999, "product_id": 98156})
		card = self.card(9322)
		self.assertIn(
			"has no code (SKU) there. The shop's own number for it is 98156, and ERPNext has: 98156 (Boots).",
			card["why"],
		)
		self.assertNotIn("Add it to ERPNext", self.labels(card))

	def test_a_product_with_versions_names_them(self):
		if not frappe.db.exists("Item Attribute", "Rope Colour"):
			frappe.get_doc(
				{
					"doctype": "Item Attribute",
					"attribute_name": "Rope Colour",
					"item_attribute_values": [
						{"attribute_value": "Red", "abbr": "RED"},
						{"attribute_value": "Blue", "abbr": "BLU"},
					],
				}
			).insert(ignore_permissions=True)
		self.new_item("ROPE-ALL", has_variants=1, attributes=[{"attribute": "Rope Colour"}])
		self.new_item(
			"ROPE-ALL-RED",
			variant_of="ROPE-ALL",
			has_variants=0,
			attributes=[{"attribute": "Rope Colour", "attribute_value": "Red"}],
		)
		self.refused(9306, line("ROPE-ALL"))
		card = self.card(9306)
		self.assertEqual(card["title"], "Which version did the customer buy?")
		self.assertIn("ROPE-ALL-RED (", card["why"])
		# The row of the list asks the question too: no press helps before it is answered.
		row = as_user(self.manager, lambda: guided.todo(self.kept(9306)))
		self.assertEqual(row, {"words": card["title"], "mine": True})
		self.assertEqual(self.labels(card)[0], "Read the order from the shop again")

	def test_what_was_put_right_elsewhere_is_said_until_erpnext_has_answered_again(self):
		self.new_item("ROPE-OFF", disabled=1)
		self.refused(9307, line("ROPE-OFF"))
		doc = frappe.get_doc("Item", "ROPE-OFF")
		doc.disabled = 0
		doc.save(ignore_permissions=True)
		card = self.card(9307)
		self.assertEqual(card["title"], "Its products are in order now")
		self.assertEqual(self.labels(card), ["Make its draft Sales Order", "Dealt With by Hand"])
		# ERPNext answered after that and still refuses: its answer is shown, and not our sentence.
		frappe.db.set_value(
			ORDER, self.name(9307), {"problem": "ROPE-OFF: another reason", "modified": "2099-01-01"}
		)
		card = self.card(9307)
		self.assertEqual((card["title"], card["why"]), ("This order needs help", "ROPE-OFF: another reason"))

	def test_reading_the_order_again_does_not_forget_what_was_put_right(self):
		"""The shops are read every five minutes, and each reading made the order look newer than the
		product that somebody had just put right."""
		self.new_item("ROPE-OFF", disabled=1)
		self.refused(9310, line("ROPE-OFF"))
		name = self.name(9310)
		stood = {"modified": "2026-01-01 08:00:00", "last_read_on": "2026-01-01 08:00:00"}
		frappe.db.set_value(ORDER, name, stood, update_modified=False)
		doc = frappe.get_doc("Item", "ROPE-OFF")
		doc.disabled = 0
		doc.save(ignore_permissions=True)
		the_same = order(9310, total="40.00", lines=[line("ROPE-OFF")], shipping_lines=FLAT_RATE)
		self.read(the_same)
		after = frappe.db.get_value(ORDER, name, ["modified", "last_read_on"], as_dict=True)
		self.assertEqual(str(after.modified), stood["modified"])
		self.assertGreater(str(after.last_read_on), stood["last_read_on"])
		self.assertEqual(self.card(9310)["title"], "Its products are in order now")
		# What the shop did change is kept, with its time.
		self.read({**the_same, "customer_note": "Please ring twice"})
		self.assertGreater(str(frappe.db.get_value(ORDER, name, "modified")), stood["modified"])

	def test_the_row_of_the_list_and_the_page_name_the_same_press(self):
		self.new_item("ROPE-OFF", disabled=1)
		self.refused(9308, line("ROPE-OFF"))
		page = as_user(self.manager, simple.order, name=self.name(9308))
		self.assertEqual(page["path"]["next"]["buttons"][0]["label"], "Switch it on in ERPNext")
		home = as_user(self.manager, simple.home)
		rows = [
			row for group in home["groups"] for row in group["rows"] if row.get("name") == self.name(9308)
		]
		self.assertIn("Switch it on in ERPNext", json.dumps(rows, default=str))


class TestTheShopIsReadOnceMore(StopsCase):
	"""A code corrected at the shop does not change its order, so the shop's list never names it again."""

	def answer(self, record):
		self.shop.return_value.get.side_effect = None
		self.shop.return_value.get.return_value = SimpleNamespace(data=record)

	def test_a_code_corrected_at_the_shop_counts_when_the_draft_is_made(self):
		self.refused(9311, line("ROPE-WRONG"))
		self.answer(order(9311, total="40.00", lines=[line("PROG-ROPE")], shipping_lines=FLAT_RATE))
		made = as_user(self.manager, orders.make_sales_orders, names=json.dumps([self.name(9311)]))
		self.shop.return_value.get.assert_called_once_with("orders/9311")
		self.assertEqual(made[MADE], 1)
		sales_order = frappe.get_doc("Sales Order", self.kept(9311).sales_order)
		self.assertEqual([row.item_code for row in sales_order.items], ["PROG-ROPE"])

	def test_an_order_cancelled_at_the_shop_meanwhile_gets_no_draft(self):
		self.refused(9312, line("ROPE-WRONG"))
		self.answer(order(9312, status="cancelled", lines=[line("PROG-ROPE")]))
		made = as_user(self.manager, orders.make_sales_orders, names=json.dumps([self.name(9312)]))
		self.assertEqual(made[MADE], 0)
		self.assertFalse(self.kept(9312).sales_order)

	def test_a_shop_that_does_not_answer_or_answers_something_else_stops_nothing(self):
		self.refused(9313, line("ROPE-LATE"))
		self.new_item("ROPE-LATE")
		for answer in (None, {"id": 1, "line_items": []}):
			if answer:
				self.answer(answer)
			self.assertFalse(orders.read_again(self.name(9313)))
		made = as_user(self.manager, orders.make_sales_orders, names=json.dumps([self.name(9313)]))
		self.assertEqual(made[MADE], 1)

	def test_only_an_order_that_waits_for_a_person_is_read_again(self):
		self.kept_order(9314, shipping_lines=FLAT_RATE)
		self.read(order(9315, lines=[line("PROG-ROPE")]))
		self.assertFalse(orders.read_again(self.name(9314)))
		self.assertFalse(orders.read_again(self.name(9315)))
		self.shop.return_value.get.assert_not_called()
