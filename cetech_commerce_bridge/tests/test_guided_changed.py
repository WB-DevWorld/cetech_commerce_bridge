# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that the shop's staff changed after its Sales Order was made (guided/changed.py).

The orders are read from a stand-in for the shop; Sales Orders are ERPNext's own."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user
from erpnext.controllers.accounts_controller import update_child_qty_rate

from cetech_commerce_bridge import simple, wording
from cetech_commerce_bridge.guided import came_back, changed
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit
from cetech_commerce_bridge.tests.test_orders import order
from cetech_commerce_bridge.woocommerce.orders import MADE, accept_payment

SALES_ORDER = "Sales Order"


class TestAnOrderTheShopChanged(GuidedCase):
	def setUp(self):
		super().setUp()
		# Whoever decides on an order sells too: ERPNext's Sales Manager role alone reads no Item.
		self.lead = make_user("changed.lead@example.test", "Sales User")
		self.lead.add_roles("Sales Manager")

	def changed_at_the_shop(self, number, pieces, price=10, total=None):
		"""The shop's staff change how many are ordered, and the next reading takes it over."""
		amount = f"{pieces * price}.00"
		line = {
			"name": "Progress Rope",
			"product_id": 950,
			"variation_id": 0,
			"quantity": pieces,
			"total": amount,
			"sku": "PROG-ROPE",
		}
		self.read(order(number, total=total or amount, lines=[line], shipping_lines=FLAT_RATE))

	def labels(self, found):
		return [(button["label"], bool(button.get("minor"))) for button in found["next"]["buttons"]]

	def test_a_draft_is_made_again_from_the_shops_order_in_one_press(self):
		draft = self.kept_order(9701, 2, 30, shipping_lines=FLAT_RATE)
		self.changed_at_the_shop(9701, 5, 30)
		card = self.path(9701, self.lead)["next"]
		self.assertEqual(card["title"], "The shop changed this order")
		self.assertIn("5 at the shop, 2 on the Sales Order", card["why"])
		self.assertIn("150.00 now", card["why"])
		# The total was 60.00, and "0.00" stands in that: no money went back.
		self.assertNotIn("back", card["why"])
		self.assertEqual(
			self.labels(self.path(9701, self.lead))[:3],
			[
				("Make the Sales Order again", False),
				("The payment is right", True),
				("Open the Sales Order", True),
			],
		)
		# Whoever makes it again says what they checked, because the order costs something else now.
		name = self.kept(9701).name
		with self.assertRaises(frappe.ValidationError):
			as_user(self.lead, changed.make_again, name, " ")
		made = as_user(self.lead, changed.make_again, name, "She paid the other 90.00 by Mobile Money")
		self.assertEqual((made["Made"], made["state"], self.kept(9701).problem), (1, MADE, None))
		self.assertEqual(frappe.db.count(SALES_ORDER, {"po_no": draft.po_no}), 1)
		again = frappe.get_doc(SALES_ORDER, made["sales_order"])
		self.assertEqual((again.docstatus, again.items[0].qty, again.grand_total), (0, 5, 150))
		kept = self.kept(9701)
		self.assertEqual((kept.sales_order, kept.payment_problem, kept.problem), (again.name, 0, None))
		self.assertEqual(kept.payment_check_note, "She paid the other 90.00 by Mobile Money")
		self.assertEqual(self.labels(self.path(9701, self.lead))[0][0], "Check and submit the Sales Order")
		# Pressed a second time, from a page that was open: nothing is deleted.
		with self.assertRaises(frappe.ValidationError):
			as_user(self.lead, changed.make_again, name, "Again")
		self.assertTrue(frappe.db.exists(SALES_ORDER, again.name))

	def test_a_submitted_sales_order_is_changed_first_and_then_the_payment_is_right(self):
		sales_order = self.kept_order(9702, 2, 30, shipping_lines=FLAT_RATE)
		submit(SALES_ORDER, sales_order.name)
		self.changed_at_the_shop(9702, 3, 30)
		found = self.path(9702, self.lead)
		self.assertEqual(
			self.labels(found)[:2], [("Change the Sales Order", False), ("The payment is right", True)]
		)
		self.assertIn("3 at the shop, 2 on the Sales Order", found["next"]["why"])
		with self.assertRaises(frappe.ValidationError):
			as_user(self.lead, changed.make_again, self.kept(9702).name, "Paid")
		self.assertEqual(frappe.db.get_value(SALES_ORDER, sales_order.name, "docstatus"), 1)
		row = frappe.get_doc(SALES_ORDER, sales_order.name).items[0]
		update_child_qty_rate(
			SALES_ORDER,
			frappe.as_json([{"docname": row.name, "item_code": row.item_code, "qty": 3, "rate": row.rate}]),
			sales_order.name,
		)
		found = self.path(9702, self.lead)
		self.assertEqual(found["next"]["title"], "The Sales Order says the same as the shop now")
		self.assertEqual(self.labels(found)[0], ("The payment is right", False))
		as_user(self.lead, accept_payment, self.kept(9702).name, "Paid at the counter")
		self.assertFalse(self.kept(9702).problem)

	def test_only_the_amount_differs_and_the_goods_are_the_same(self):
		sales_order = self.kept_order(9703, 2, 30, shipping_lines=FLAT_RATE)
		submit(SALES_ORDER, sales_order.name)
		self.changed_at_the_shop(9703, 2, 30, total="70.00")
		found = self.path(9703, self.lead)
		self.assertIn("The goods are the same.", found["next"]["why"])
		self.assertIn("on the customer's invoice", found["next"]["why"])
		self.assertEqual(self.labels(found)[0], ("The payment is right", False))

	def test_the_first_page_and_the_form_offer_the_same_press(self):
		draft = self.kept_order(9704, 1, 30, shipping_lines=FLAT_RATE)
		self.changed_at_the_shop(9704, 4, 30)
		rows = {row["number"]: row for row in as_user(self.lead, simple.orders, "payments")["rows"]}
		self.assertEqual(rows["9704"]["todo"]["words"], "Make the Sales Order again")
		# Who may not decide it reads what happened and whose turn it is, without a press.
		theirs = self.path(9704, self.sales)["next"]
		self.assertEqual((theirs["title"], theirs["buttons"]), ("The shop changed this order", []))
		self.assertIn("4 at the shop, 1 on the Sales Order", theirs["why"])
		form = self.on_form(self.lead, SALES_ORDER, draft.name)
		self.assertEqual(form["next"]["buttons"][0]["action"], "make_again")
		# The form keeps the reason, and offers no submit of a draft that is not what the shop has.
		self.assertIn("4 at the shop, 1 on the Sales Order", form["next"]["why"])
		self.assertEqual(
			[button["action"] for button in form["next"]["buttons"]],
			["make_again", "accept_payment", "deal_with"],
		)

	def test_an_amount_that_only_ends_like_the_refund_is_no_refund(self):
		said = wording.refunded_after_its_sales_order("60.00 GHS", "SAL-1")
		for refunded, answer in ((0, False), (60, True), (0.0, False), (6, False)):
			waiting = frappe._dict(refunded_total=refunded, problem=said)
			self.assertEqual(came_back._says_a_refund(waiting), answer, refunded)
		# 5.00 stands at the end of 15.00 too.
		self.assertFalse(
			came_back._says_a_refund(frappe._dict(refunded_total=5, problem="its total was 15.00 GHS"))
		)

	def test_a_medusa_stores_pack_counts_as_its_pieces(self):
		record = {
			"items": [
				{"title": "Rope", "variant_sku": "ROPE-6", "quantity": 2},
				{"title": "Odd", "quantity": 1},
			]
		}
		waiting = frappe._dict(external_instance="m", store_record=frappe.as_json(record))
		with (
			patch.object(changed, "kind_of", return_value=changed.MEDUSA),
			patch(
				"cetech_commerce_bridge.medusa.packs.sold_item",
				side_effect=lambda sku: ("ROPE", 6) if sku else (None, 1),
			),
		):
			self.assertEqual(changed._at_the_shop(waiting), ({"ROPE": 12}, [("Odd", 1)]))

	def test_which_sentences_say_that_the_shop_changed_an_order(self):
		for was, now in (("60.00 GHS", "150.00 GHS"), ("60.00 GHS", "60.00 GHS")):
			said = wording.changed_after_its_sales_order("SAL-1", was, now)
			self.assertIn("SAL-1", said)
			self.assertTrue(wording.says_it_was_changed(said))
		for other in (None, "", wording.refunded_after_its_sales_order("60.00 GHS", "SAL-1")):
			self.assertFalse(wording.says_it_was_changed(other))
