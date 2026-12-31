# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer comes back about an order (guided/after_sale.py).

What the customer wants is written down on the order's page, by anybody who may read its Sales Order.
These tests hold what follows for each answer and for whom: the order stopped while nothing has left,
the goods taken back with ERPNext's own return of just what was named, the Warranty Claim, and what
sales staff are asked afterwards. Sales Orders, Delivery Notes and Warranty Claims are ERPNext's own.
"""

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import simple, wording
from cetech_commerce_bridge.guided import after_sale, once
from cetech_commerce_bridge.tests.many import copies
from cetech_commerce_bridge.tests.test_collection import as_user
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase, submit
from cetech_commerce_bridge.woocommerce.orders import accept_payment

BENT = "It isn't <b>straight</b>"
# What a person does at the shop opens there in one press: the first button, and the dark one.
AT_THE_SHOP = ("Open this order in the shop", False)


class TestWhatACustomerComesBackAbout(GuidedCase):
	def sent(self, number, quantity=4):
		"""An order whose goods left with one Delivery Note, by the storekeeper."""
		sales_order = self.pick_up(number, quantity)
		return sales_order, self.deliver(sales_order)

	def wants(self, sales_order, wants, pieces=None, words=BENT, user=None):
		lines = (
			{row["key"]: pieces for row in after_sale.with_the_customer(sales_order.name)} if pieces else {}
		)
		return as_user(
			user or self.sales, after_sale.about, sales_order.name, wants, words, frappe.as_json(lines)
		)

	def groups(self, user):
		return {group["key"]: group["rows"] for group in as_user(user, simple.home)["groups"]}

	def status(self, sales_order):
		return frappe.db.get_value("Sales Order", sales_order.name, "status")

	def labels(self, found):
		return [(button["label"], bool(button.get("minor"))) for button in found["next"]["buttons"]]

	def test_an_order_the_customer_wants_cancelled_is_stopped_before_the_goods_go(self):
		sales_order = self.pick_up(9101)
		asks = self.path(9101)["asks"]
		self.assertEqual([one["key"] for one in asks["wants"]], ["cancel", "words"])
		self.assertEqual((asks["lines"], asks["wants"][0]["press"]), ([], "Stop the goods"))

		self.wants(sales_order, "cancel", words="She found it cheaper")
		self.assertEqual(self.status(sales_order), "On Hold")
		found = self.path(9101)
		self.assertEqual(found["next"]["title"], "Cancel it at the shop")
		self.assertIn("She found it cheaper", found["next"]["why"])
		self.assertEqual(self.labels(found), [AT_THE_SHOP, ("The customer wants it after all", True)])
		self.assertTrue(found["next"]["buttons"][0]["url"].startswith("https://"))
		self.assertEqual(found["queue"]["key"], "asked")
		# Sales staff have it on a list; the storekeeper is not asked to pack it.
		rows = [row for row in self.groups(self.sales)["asked"] if row["number"] == "9101"]
		self.assertEqual([row["todo"]["words"] for row in rows], ["Cancel it at the shop"])
		self.assertEqual(
			[row["number"] for row in as_user(self.sales, simple.orders, "asked")["rows"]], ["9101"]
		)
		self.assertNotIn(sales_order.name, [row["name"] for row in self.groups(self.keeper).get("pack", [])])

		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, after_sale.not_after_all, sales_order.name, "She wants it")
		as_user(self.sales, after_sale.not_after_all, sales_order.name, "She wants it")
		self.assertEqual(self.status(sales_order), "To Deliver and Bill")
		found = self.path(9101)
		self.assertNotEqual(found["next"].get("case"), after_sale.STOP_CASE)
		self.assertNotIn("asked", self.groups(self.sales))
		self.assertTrue(any("wants the order after all" in line for line in found["did"]), found["did"])
		with self.assertRaises(frappe.ValidationError):
			as_user(self.sales, after_sale.not_after_all, sales_order.name, "Twice")

	def test_whoever_waits_longest_stays_on_the_list_behind_five_hundred_others(self):
		sales_order = self.pick_up(9121)
		self.wants(sales_order, "cancel")
		said = frappe.get_all("Comment", {"reference_name": sales_order.name, "subject": ("is", "set")})[
			0
		].name
		frappe.db.set_value("Comment", said, "creation", "2001-01-01")
		for number, name in enumerate(copies("Comment", said, 501, creation="2001-01-02")):
			frappe.db.set_value("Comment", name, "reference_name", f"GONE-{number}", update_modified=False)
		self.assertIn(self.name(9121), after_sale.waiting())

	def test_who_may_not_stop_it_writes_it_down_and_sales_staff_stop_it(self):
		sales_order = self.pick_up(9102)
		self.wants(sales_order, "cancel", user=self.keeper)
		self.assertEqual(self.status(sales_order), "To Deliver and Bill")
		waits = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual((waits["next"]["title"], waits["next"]["buttons"]), ("Do not send this order", []))
		self.assertIn("Do not send the goods", waits["next"]["tip"])
		self.assertIn("Sales User", waits["next"]["who"])
		self.assertNotIn(sales_order.name, [row["name"] for row in self.groups(self.keeper).get("pack", [])])
		self.assertEqual(self.first(self.path(9102))["action"], "hold")
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, after_sale.hold, sales_order.name)
		as_user(self.sales, after_sale.hold, sales_order.name)
		self.assertEqual(self.status(sales_order), "On Hold")

	def test_goods_that_come_back_are_taken_in_as_named_and_sent_again(self):
		sales_order, note = self.sent(9103)
		asks = self.path(9103)["asks"]
		self.assertEqual(
			[one["key"] for one in asks["wants"]], ["same", "money", "other", "warranty", "keeps", "words"]
		)
		self.assertEqual([(row["pieces"], row["note"]) for row in asks["lines"]], [(4, note.name)])
		self.wants(sales_order, "same", 1)

		# The storekeeper has it on a list, and the form it opens says why and takes the goods back.
		rows = [row for row in self.groups(self.keeper)["asked"] if row["name"] == note.name]
		self.assertEqual(rows[0]["doctype"], "Delivery Note")
		form = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertIn(BENT, form["next"]["why"])
		self.assertEqual(
			self.labels(form), [("Take the goods back", False), ("The customer keeps them after all", True)]
		)
		self.assertEqual((self.first(form)["action"], self.first(form)["name"]), ("goods_back", note.name))
		back = as_user(self.keeper, once.goods_back, note.name)
		self.assertEqual([(row.qty, row.stock_qty) for row in back.items], [(-1, -1)])
		draft = as_user(self.keeper, back.insert)
		self.assertEqual(
			self.first(self.on_form(self.keeper, "Delivery Note", note.name))["label"],
			"Finish booking the goods back",
		)
		as_user(self.keeper, submit, "Delivery Note", draft.name)
		self.assertNotIn("asked", self.groups(self.keeper))

		# Now sales staff are asked, with what the customer wanted, and the answer that fits it leads.
		found = self.path(9103)
		self.assertEqual(found["next"]["title"], "Send the same again")
		self.assertIn("wants the same again", found["next"]["tip"])
		self.assertEqual(self.labels(found)[0], ("Send it again", False))
		self.assertEqual(
			self.labels(self.on_form(self.keeper, "Sales Order", sales_order.name)),
			[("Send it again", False)],
		)
		self.assertTrue(any(BENT in line for line in found["did"]), found["did"])

	def test_only_what_the_customer_has_can_come_back_and_words_are_needed(self):
		sales_order, _note = self.sent(9104)
		for wants, pieces, words in (("money", 5, BENT), ("money", None, BENT), ("money", 1, "  ")):
			with self.assertRaises(frappe.ValidationError):
				self.wants(sales_order, wants, pieces, words)
		# Goods that left are not stopped any more.
		with self.assertRaises(frappe.ValidationError):
			self.wants(sales_order, "cancel")
		self.assertEqual(after_sale.says([sales_order.name]), {})
		outsider = make_user("guided.outsider@example.test", "PIM Editor")
		with self.assertRaises(frappe.PermissionError):
			self.wants(sales_order, "words", user=outsider)

	def test_a_customer_who_keeps_the_goods_after_all(self):
		sales_order, _note = self.sent(9105)
		self.wants(sales_order, "money", 2)
		self.assertEqual(self.path(9105)["next"]["case"], after_sale.TAKE_CASE)
		as_user(self.sales, after_sale.not_after_all, sales_order.name, "He repaired it")
		self.assertIsNone(self.path(9105)["next"].get("case"))
		self.assertNotIn("asked", self.groups(self.sales))
		# A complaint leaves nothing open here, and stays on the order.
		self.wants(sales_order, "words", words="The parcel was late")
		found = self.path(9105)
		self.assertIsNone(found["next"].get("case"))
		self.assertTrue(any("The parcel was late" in line for line in found["did"]))

	def test_part_of_the_money_waits_until_the_shop_gave_it_back(self):
		sales_order, _note = self.sent(9108)
		name = self.name(9108)
		self.assertTrue(self.kept(9108).date_paid)
		frappe.db.set_value("Bridge Store Order", name, "refunded_total", 5)
		self.wants(sales_order, "keeps", words="10.00 for the scratch", user=self.keeper)
		waits = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertIn("Give part of the money back at", waits["next"]["title"])
		self.assertIn("Sales User", waits["next"]["who"])
		self.assertEqual(waits["next"]["buttons"], [])
		# It is no goods to take back: the storekeeper's list does not hold it, and that of sales does.
		self.assertNotIn("asked", self.groups(self.keeper))
		self.assertEqual([row["number"] for row in self.groups(self.sales)["asked"]], ["9108"])
		found = self.path(9108)
		self.assertEqual((found["next"]["case"], found["next"]["who"]), (after_sale.MONEY_CASE, None))
		self.assertIn("10.00 for the scratch", found["next"]["why"])
		self.assertEqual(self.labels(found), [AT_THE_SHOP, ("Nothing goes back at the shop", True)])
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, after_sale.not_after_all, sales_order.name, "No")
		# More went back at the shop than when the customer asked: nobody is asked for it any more.
		frappe.db.set_value("Bridge Store Order", name, "refunded_total", 15)
		self.assertNotEqual(self.path(9108)["next"].get("case"), after_sale.MONEY_CASE)
		self.assertNotIn("asked", self.groups(self.sales))
		# And money that goes back another way is said here.
		self.wants(sales_order, "keeps", words="Another 5.00")
		self.assertEqual(self.path(9108)["next"]["case"], after_sale.MONEY_CASE)
		as_user(self.sales, after_sale.not_after_all, sales_order.name, "She took 5.00 in cash")
		found = self.path(9108)
		self.assertNotEqual(found["next"].get("case"), after_sale.MONEY_CASE)
		self.assertTrue(any("no money back at the shop" in line for line in found["did"]), found["did"])

	def refunded(self, number, amount):
		"""The shop gave part of the money back, as the next reading writes it down."""
		order = self.kept(number)
		order.db_set(
			{
				"refunded_total": amount,
				"intake_state": "Needs a Person",
				"payment_problem": 1,
				"payment_checked_on": None,
				"problem": wording.refunded_after_its_sales_order(f"{amount:.2f} GHS", order.sales_order),
			}
		)

	def test_money_back_that_nobody_wrote_down_is_said_as_such(self):
		sales_order, _note = self.sent(9110)
		self.refunded(9110, 5)
		found = self.path(9110, self.lead)
		self.assertEqual(found["next"]["title"], "Look at the money the shop gave back")
		self.assertIn("All the goods were sent. Nobody wrote down on this order why.", found["next"]["why"])
		# Something of the next one never left: the person says whether the customer still gets it all.
		self.pick_up(9111)
		self.refunded(9111, 5)
		card = self.path(9111, self.lead)["next"]
		self.assertEqual(card["title"], "Does the customer still get all the goods?")
		self.assertIn("The shop gave GHS 5.00 back", card["why"])
		self.assertEqual(
			[
				(button["label"], button["action"], bool(button.get("minor")))
				for button in card["buttons"][:2]
			],
			[("The payment is right", "accept_payment", False), ("Change the Sales Order", "open", True)],
		)
		self.assertEqual(self.status(sales_order), "To Bill")

	def test_goods_for_their_money_lead_to_the_money_and_then_to_the_end(self):
		sales_order, note = self.sent(9109)
		self.wants(sales_order, "money", 4)
		back = as_user(self.keeper, once.goods_back, note.name)
		as_user(self.keeper, back.insert)
		as_user(self.keeper, submit, "Delivery Note", back.name)
		found = self.path(9109)
		self.assertIn("Give the money back at", found["next"]["title"])
		self.assertIn(BENT, found["next"]["why"])
		self.assertEqual(self.labels(found)[0], AT_THE_SHOP)
		self.assertTrue(all(minor for _label, minor in self.labels(found)[1:]))
		rows = as_user(self.sales, simple.orders, "back")["rows"]
		[row] = [row for row in rows if row["number"] == "9109"]
		self.assertEqual((row["todo"]["words"], row["todo"]["mine"]), (found["next"]["title"], True))
		waits = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertIn("Sales User", waits["next"]["who"])
		# Whoever may not do it reads who does, and gets no way into the shop.
		self.assertNotIn(AT_THE_SHOP, self.labels(waits))

		# The shop's refund is looked at by whoever checks payments. What is known is said, and nobody is sent
		# to change the Sales Order or to pack the goods again.
		self.refunded(9109, 40)
		found = self.path(9109, self.lead)
		self.assertEqual(found["next"]["title"], "Look at the money the shop gave back")
		self.assertIn("40.00 back", found["next"]["why"])
		self.assertIn("came back into stock on", found["next"]["why"])
		self.assertIn(BENT, found["next"]["why"])
		self.assertEqual(self.labels(found), [("The payment is right", False), ("Dealt With by Hand", False)])
		as_user(self.lead, accept_payment, self.name(9109), "The amount is right")

		found = self.path(9109)
		self.assertEqual(found["next"]["title"], "Say that nothing more is sent")
		self.assertIn("40.00 back", found["next"]["why"])
		self.assertEqual(self.labels(found), [("Nothing more is sent", False), ("Send it again", True)])
		press = self.first(found)
		self.assertEqual(press["action"], "post")
		as_user(self.sales, frappe.get_attr(press["method"]), **press["args"])
		self.assertEqual(self.status(sales_order), "Closed")
		self.assertTrue(any("40.00 back" in line for line in self.path(9109)["did"]))

	def test_a_warranty_claim_leads_back_to_its_order(self):
		sales_order, note = self.sent(9106)
		frappe.db.set_value("Item", note.items[0].item_code, "warranty_period", 30)
		# Without the right to make one, the words stay on the order.
		self.assertIsNone(self.wants(sales_order, "warranty", 1)["open"])
		self.assertFalse(frappe.db.exists("Warranty Claim", {"customer": sales_order.customer}))

		repairs = make_user("guided.repairs@example.test", "Sales User")
		repairs.add_roles("Maintenance User")
		opened = self.wants(sales_order, "warranty", 1, user=repairs)["open"]
		claim = frappe.get_doc("Warranty Claim", opened["name"])
		self.assertEqual(
			(claim.status, claim.item_code, claim.customer, claim.company, claim.warranty_amc_status),
			("Open", note.items[0].item_code, sales_order.customer, sales_order.company, "Under Warranty"),
		)
		self.assertNotIn("<b>", claim.complaint)
		form = self.on_form(repairs, "Warranty Claim", claim.name)
		self.assertEqual((form["number"], form["next"]["title"]), ("9106", "Settle this claim"))
		self.assertEqual((self.first(form)["field"], self.first(form)["value"]), ("status", "Closed"))
		self.assertEqual(
			(self.first(form)["asks_into"], self.first(form)["also"]),
			("resolution_details", {"resolved_by": repairs.name}),
		)
		self.assertEqual(form["also"], [])
		self.assertIn(claim.name, [row["name"] for row in self.groups(repairs)["claims"]])
		# Beside the claim stands the press that leads to the shop, which names no record of ERPNext.
		also = [card["buttons"][0].get("name") for card in self.path(9106, repairs)["also"]]
		self.assertIn(claim.name, also)
		self.assertTrue(any(claim.name in line for line in self.path(9106)["others"]))

		claim.update({"status": "Closed", "resolution_details": "Replaced & sent"})
		claim.save()
		self.assertEqual(
			self.on_form(repairs, "Warranty Claim", claim.name)["next"]["title"], "This claim is settled"
		)
		self.assertNotIn("claims", self.groups(repairs))
		self.assertTrue(
			any("was settled on" in line and "Replaced & sent" in line for line in self.path(9106)["did"])
		)
		# A claim that did not come from an order has no line of ours.
		other = frappe.copy_doc(claim)
		other.status = "Open"
		other.insert()
		self.assertIsNone(self.on_form(repairs, "Warranty Claim", other.name))

	def test_broken_pieces_go_to_the_warehouse_nobody_sells_from(self):
		sales_order, note = self.sent(9107)
		company = sales_order.company
		for name in frappe.get_all(
			"Warehouse", {"company": company, "is_rejected_warehouse": 1}, pluck="name"
		):
			frappe.db.set_value("Warehouse", name, "is_rejected_warehouse", 0)
		self.assertIsNone(after_sale.broken(company))
		place = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Broken, after sale",
				"company": company,
				"is_rejected_warehouse": 1,
			}
		).insert(ignore_permissions=True)
		self.wants(sales_order, "money", 2)
		new = self.on_form(self.keeper, "Delivery Note", None, return_against=note.name)
		self.assertTrue(self.on_form(self.keeper, "Delivery Note", note.name)["where_to"])
		self.assertIsNone(new["where_to"], "goods that come back go nowhere from here")
		self.assertEqual(
			[(button["action"], button.get("place")) for button in new["next"]["buttons"]],
			[("save_here", None), ("broken_here", place.name)],
		)
		back = as_user(self.keeper, once.goods_back, note.name)
		draft = as_user(self.keeper, back.insert)
		form = self.on_form(self.keeper, "Delivery Note", draft.name)
		self.assertIsNone(form["where_to"])
		self.assertIn("where they can be sold again", form["next"]["tip"])
		self.assertEqual(self.labels(form)[1], ("Some are broken", True))

		# What the window does: the row is split, one part of it for that warehouse.
		draft.reload()
		apart = frappe.copy_doc(draft.items[0])
		draft.items[0].qty = -1
		# A copied row keeps its number, and two rows numbered 1 come back in any order.
		apart.update({"qty": -1, "warehouse": place.name, "idx": 2})
		draft.append("items", apart)
		draft.save(ignore_permissions=True)
		form = self.on_form(self.keeper, "Delivery Note", draft.name)
		self.assertIn(f"Broken, for {place.name}: 1 x", form["next"]["tip"])
		as_user(self.keeper, submit, "Delivery Note", draft.name)
		self.assertIsNone(self.on_form(self.keeper, "Delivery Note", draft.name)["where_to"])
		self.assertEqual(
			frappe.get_all(
				"Delivery Note Item",
				{"parent": draft.name, "docstatus": 1},
				["qty", "warehouse"],
				as_list=True,
				order_by="idx",
			)[1],
			(-1, place.name),
		)
		self.assertEqual(self.path(9107)["next"]["title"], "Give the money back at Orders Store")
