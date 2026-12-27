# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each person's own buying and receiving on Orders and Shops (guided/buying.py).

Goods are bought and received whether or not a customer asked for them. These tests make Material
Requests, Purchase Orders and Purchase Receipts that no customer's request stands behind, and ask
the first page as a storekeeper, a buyer, a head of buying, a sales person and accounts. The records
are ERPNext's own, made as their forms make them.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user

from cetech_commerce_bridge import simple
from cetech_commerce_bridge.guided import addresses, buying, checking
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_requests import PathCase, buying_prices, supplier

MR = "Material Request"
PO = "Purchase Order"
PR = "Purchase Receipt"
PACK = "_Bridge Pack"
X = guided.TIMES


class BuyingCase(PathCase):
	def setUp(self):
		super().setUp()
		self.accounts = make_user("buy.accounts@example.test", "Accounts User")
		# These tests count rows. Buying records that other work left on the site are put aside for
		# the length of one test, which is rolled back with everything else.
		for doctype in (MR, PO, PR):
			frappe.db.sql(f"update `tab{doctype}` set docstatus = 2 where docstatus = 0")
		frappe.db.sql(f"update `tab{PO}` set status = 'Closed' where docstatus = 1")
		frappe.db.sql(f"update `tab{MR}` set status = 'Stopped' where docstatus = 1")
		frappe.db.delete("Authorization Rule", {"transaction": PO})

	def groups(self, user):
		return {group["key"]: group for group in as_user(user, simple.home)["buying"]}

	def plain_request(self, quantity=4, submit=True):
		"""A Material Request for buying that no customer asked for, as a buyer writes it."""
		doc = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Purchase",
				"company": erp.COMPANY,
				"transaction_date": frappe.utils.nowdate(),
				"schedule_date": frappe.utils.add_days(frappe.utils.nowdate(), 2),
				"items": [
					{
						"item_code": self.item,
						"qty": quantity,
						"warehouse": self.shop,
						"schedule_date": frappe.utils.add_days(frappe.utils.nowdate(), 2),
					}
				],
			}
		)
		as_user(self.buyer, doc.insert)
		if submit:
			as_user(self.buyer, doc.submit)
		return doc.name

	def plain_order(self, quantity=4, submit=True):
		return self.order(self.plain_request(quantity), submit=submit)

	def packs(self, how_many=12, in_each=6):
		"""A submitted Purchase Order for packs of the Item, written without a Material Request."""
		if not frappe.db.exists("UOM", PACK):
			frappe.get_doc({"doctype": "UOM", "uom_name": PACK, "must_be_whole_number": 1}).insert(
				ignore_permissions=True
			)
		item = frappe.get_doc("Item", self.item)
		item.append("uoms", {"uom": PACK, "conversion_factor": in_each})
		item.save(ignore_permissions=True)
		frappe.db.set_single_value("Buying Settings", "buying_price_list", buying_prices())
		day = frappe.utils.add_days(frappe.utils.nowdate(), 3)
		order = frappe.get_doc(
			{
				"doctype": PO,
				"company": erp.COMPANY,
				"supplier": supplier(),
				"currency": erp.currency(),
				"conversion_rate": 1,
				"buying_price_list": buying_prices(),
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
				"schedule_date": day,
				"items": [
					{
						"item_code": self.item,
						"qty": how_many,
						"uom": PACK,
						"conversion_factor": in_each,
						"rate": 30,
						"warehouse": self.shop,
						"schedule_date": day,
					}
				],
			}
		)
		as_user(self.buyer, order.insert)
		as_user(self.buyer, order.submit)
		return order.name

	def rule(self, above, approver):
		"""ERPNext's own rule: a Purchase Order above this Grand Total is approved by this person."""
		frappe.get_doc(
			{
				"doctype": "Authorization Rule",
				"transaction": PO,
				"based_on": "Grand Total",
				"company": erp.COMPANY,
				"value": above,
				"approving_user": approver.name,
			}
		).insert(ignore_permissions=True)


class TestGoodsToReceive(BuyingCase):
	def test_a_storekeeper_sees_a_delivery_that_no_customer_asked_for(self):
		order = self.plain_order()
		found = self.groups(self.keeper)
		self.assertEqual(list(found), ["receive"])
		group = found["receive"]
		self.assertEqual((group["title"], group["count"], group["more"]), ("Goods to receive", 1, 0))
		[row] = group["rows"]
		self.assertEqual(row["title"], "Receive the goods from _Bridge Path Supplier")
		self.assertEqual(row["line"], f"Purchase Order {order} · 4 {X} Claw Hammer")
		self.assertTrue(row["needed"].startswith("Expected by "))
		self.assertEqual(
			(row["action"]["kind"], row["action"]["method"], row["action"]["name"]),
			("make", guided.MAKE_RECEIPT, order),
		)
		self.assertNotIn("mark", row)

		# It is nobody else's turn: a buyer, sales staff and accounts are not shown it.
		for user in (self.buyer, self.seller):
			self.assertNotIn("receive", self.groups(user), user.name)
		self.assertEqual(as_user(self.accounts, buying.home), [])

		# Once its count is started, the draft Purchase Receipt is the row, and the order is not a second one.
		receipt = self.receipt(order)
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertEqual(row["title"], "Check the count, then put the goods into stock")
		self.assertIn(f"Purchase Receipt {receipt}", row["line"])
		self.assertEqual(
			(row["action"]["kind"], row["action"]["doctype"], row["action"]["name"]), ("open", PR, receipt)
		)

		# All of it received: nothing is left to do.
		as_user(self.keeper, frappe.get_doc(PR, receipt).submit)
		self.assertEqual(self.groups(self.keeper), {})

	def test_a_login_erpnext_would_refuse_for_the_suppliers_address_is_told_who_receives(self):
		"""ERPNext refuses a Purchase Receipt to a login that may not read the supplier's address. The
		answer of ``guided/addresses.py`` is given here; its own tests ask it with real addresses."""
		order = self.plain_order()
		refused = patch.object(addresses, "closed", return_value=["an address"])
		with refused:
			[row] = self.groups(self.keeper)["receive"]["rows"]
			on_order = self.banner(self.keeper, PO, order)["task"]
		# The row opens the order and makes nothing; the words say who does it.
		self.assertEqual(
			(row["action"]["kind"], row["action"]["doctype"], row["action"]["name"]), ("open", PO, order)
		)
		self.assertEqual(row["stuck"], addresses.purchase_receipt_words())
		self.assertFalse(on_order["mine"])
		self.assertIsNone(on_order["action"])
		self.assertEqual(on_order["who"], addresses.purchase_receipt_words())

		# A draft somebody else counted: the row says it, and the form offers no submit.
		receipt = self.receipt(order)
		with refused:
			[row] = self.groups(self.keeper)["receive"]["rows"]
			on_receipt = self.banner(self.keeper, PR, receipt)["task"]
		self.assertEqual(row["stuck"], addresses.purchase_receipt_words())
		self.assertIsNone(on_receipt["action"])
		self.assertEqual(on_receipt["who"], addresses.purchase_receipt_words())

		# Without that refusal nothing of it is said, and the press is theirs.
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertIsNone(row["stuck"])
		self.assertEqual(self.banner(self.keeper, PR, receipt)["task"]["action"]["kind"], "submit")
		# A buyer, whose turn it is not, is told what was said before: the address is not their matter.
		with refused:
			self.assertEqual(
				self.banner(self.buyer, PO, order)["task"]["who"],
				"A storekeeper receives the goods when they come.",
			)

	def test_what_a_customer_waits_for_is_marked_and_first_and_stands_once(self):
		asked = self.ask(quantity=2)
		for_customer = self.order(self.submit_request(asked))
		plain = self.plain_order()
		page = as_user(self.keeper, simple.home)
		[group] = page["buying"]
		self.assertEqual((group["key"], group["count"]), ("receive", 2))
		first, second = group["rows"]
		self.assertEqual(first["mark"], "A customer waits for this")
		self.assertEqual(first["action"]["name"], for_customer)
		self.assertIn("for 1 customer", first["line"])
		self.assertNotIn("mark", second)
		self.assertEqual(second["action"]["name"], plain)
		# The customers' own list of it is not drawn a second time on the page.
		self.assertNotIn("receive", [found["key"] for found in page["requests"]["groups"]])
		self.assertEqual(page["requests"]["mine"], 0)

	def test_a_list_shows_its_first_rows_and_leads_to_erpnexts_own_list(self):
		before = guided.ROWS_ON_HOME
		guided.ROWS_ON_HOME = 2
		self.addCleanup(setattr, guided, "ROWS_ON_HOME", before)
		orders = [self.plain_order() for _each in range(3)]
		group = self.groups(self.keeper)["receive"]
		self.assertEqual((group["count"], len(group["rows"]), group["more"]), (3, 2, 1))
		self.assertEqual(
			group["lists"],
			[
				{
					"label": "All Purchase Orders with goods still to come",
					"doctype": PO,
					"filters": {"docstatus": 1, "status": ["in", ["To Receive and Bill", "To Receive"]]},
					"count": 3,
				}
			],
		)
		# The same filter, asked of ERPNext, finds the same orders.
		self.assertEqual(
			set(frappe.get_all(PO, filters=group["lists"][0]["filters"], pluck="name")), set(orders)
		)


class TestTheNextOne(BuyingCase):
	"""Whoever is through with one delivery is led to the next one of the list they opened it from."""

	def came(self, order, quantity):
		"""The storekeeper counts what one delivery of this order brought, and puts it into stock."""
		receipt = frappe.get_doc(PR, self.receipt(order))
		receipt.items[0].qty = receipt.items[0].received_qty = quantity
		as_user(self.keeper, receipt.save)
		as_user(self.keeper, receipt.submit)

	def next_in(self, group, record, following=None, made=0, user=None):
		return as_user(
			user or self.keeper, buying.next_in, group, record, frappe.as_json(following or []), made
		)

	def test_the_next_one_is_named_once_the_first_has_left_the_list(self):
		first, second, third = (self.plain_order() for _each in range(3))
		rows = self.groups(self.keeper)["receive"]["rows"]
		self.assertEqual({row["record"] for row in rows}, {first, second, third})
		# Its goods still wait: it is the work.
		self.assertIsNone(self.next_in("receive", first, [second, third]))
		self.came(first, 4)
		found = self.next_in("receive", first, [second, third], made=1)
		self.assertEqual((found["title"], found["left"]), ("Goods to receive", 2))
		self.assertEqual(found["next"]["record"], second)
		self.assertEqual(found["next"]["action"]["name"], second)
		self.assertEqual(
			found["next"]["title"], next(row for row in rows if row["record"] == second)["title"]
		)
		# From where the person was, and from the top when none of those waits any more.
		self.assertEqual(self.next_in("receive", first, [third], made=1)["next"]["record"], third)
		self.assertIn(self.next_in("receive", first, [first], made=1)["next"]["record"], (second, third))

	def test_a_part_that_came_leads_on_and_the_rest_goes_on_waiting(self):
		first, second = self.plain_order(), self.plain_order()
		self.came(first, 1)
		found = self.next_in("receive", first, [second], made=1)
		self.assertEqual((found["left"], found["next"]["record"]), (1, second))
		self.came(second, 4)
		# Only the rest of the first still waits, for the supplier: nothing is named, nor called finished.
		self.assertIsNone(self.next_in("receive", first, [], made=1))
		self.came(first, 3)
		self.assertEqual(
			self.next_in("receive", first, [], made=1),
			{"title": "Goods to receive", "left": 0, "next": None},
		)

	def test_what_a_customer_waits_for_is_named_too(self):
		for_customer = self.order(self.submit_request(self.ask(quantity=2)))
		plain = self.plain_order()
		self.came(plain, 4)
		following = self.next_in("receive", plain, [for_customer], made=1)["next"]
		self.assertEqual(
			(following["record"], following["mark"]), (for_customer, "A customer waits for this")
		)

	def test_nobody_is_led_to_work_that_is_not_theirs(self):
		first, second = self.plain_order(), self.plain_order()
		self.came(first, 4)
		found = self.next_in("receive", first, [second], user=self.accounts)
		self.assertEqual((found["left"], found["next"]), (0, None))
		self.assertIsNone(self.next_in("no such list", first))


class TestTheReceiptSaysHowUnitsAreCounted(BuyingCase):
	def test_twelve_packs_of_six_are_seventy_two_pieces(self):
		order = self.packs(12, 6)
		piece = frappe.db.get_value("Item", self.item, "stock_uom")
		[row] = self.groups(self.keeper)["receive"]["rows"]
		self.assertEqual(row["line"], f"Purchase Order {order} · 12 {PACK} {X} Claw Hammer")

		# The new Purchase Receipt, as the row's press opens it: not saved yet.
		rows = [
			{
				"item_code": self.item,
				"warehouse": self.shop,
				"purchase_order": order,
				"qty": 12,
				"uom": PACK,
				"stock_uom": piece,
				"conversion_factor": 6,
			}
		]
		banner = as_user(self.keeper, guided.banner, PR, None, erp.COMPANY, frappe.as_json(rows))
		says = f"Claw Hammer: 12 {PACK} with 6 {piece} in each make 72 {piece} in stock."
		self.assertEqual(banner["task"]["help"][0], says)
		self.assertEqual(len(banner["task"]["help"]), 1 + len(guided._counting()))
		self.assertEqual(banner["task"]["title"], "Count what came, then save")
		self.assertEqual(banner["task"]["action"]["label"], "Save the count")
		self.assertEqual((banner["about"], banner["requests"]), (None, []))
		self.assertEqual(banner["back"]["label"], f"Back to Purchase Order {order}")
		self.assertEqual(banner["return"], {"go": "", "label": "Return to Orders and Shops"})

		# Ten came: the saved draft says what it holds now.
		receipt = frappe.get_doc(PR, self.receipt(order))
		receipt.items[0].qty = 10
		receipt.items[0].received_qty = 10
		as_user(self.keeper, receipt.save)
		banner = self.banner(self.keeper, PR, receipt.name)
		self.assertEqual(
			banner["task"]["help"][0],
			f"Claw Hammer: 10 {PACK} with 6 {piece} in each make 60 {piece} in stock.",
		)
		self.assertEqual(banner["task"]["action"]["label"], "Put the goods into stock")
		self.assertNotIn("ustomer", banner["task"]["why"])

	def test_a_row_in_the_items_own_unit_adds_no_sentence(self):
		order = self.plain_order()
		banner = self.banner(self.keeper, PR, self.receipt(order))
		self.assertEqual(banner["task"]["help"], guided._counting())

	def test_what_came_damaged_goes_to_the_warehouse_for_it_where_that_is_clear(self):
		order = self.plain_order()
		name = self.receipt(order)
		task = self.banner(self.keeper, PR, name)["task"]
		self.assertIsNone(task["damaged"])
		self.assertIn("choose the Rejected Warehouse", " ".join(task["help"]))
		places = [erp.warehouse(label) for label in ("Returns Quarantine", checking.DAMAGED)]
		for place in places:
			frappe.db.set_value("Warehouse", place, "is_rejected_warehouse", 1)
		task = self.banner(self.keeper, PR, name)["task"]
		self.assertEqual(task["damaged"], places[1])
		self.assertIn(f"It goes to {places[1]} and is never free to sell.", " ".join(task["help"]))
		# Two of them and neither is the one for arrivals: a person chooses.
		frappe.db.set_value("Warehouse", places[1], "warehouse_name", "Broken Things")
		self.assertIsNone(self.banner(self.keeper, PR, name)["task"]["damaged"])


class TestABuyersOwnWork(BuyingCase):
	def test_requests_to_check_to_order_and_orders_to_finish(self):
		draft_request = self.plain_request(submit=False)
		request = self.plain_request(quantity=7)
		draft_order = self.order(self.plain_request(quantity=3), submit=False)
		found = self.groups(self.buyer)
		self.assertEqual(list(found), ["check", "order", "finish"])

		[row] = found["check"]["rows"]
		self.assertEqual(row["title"], "Check each line, then pass it to buying")
		self.assertEqual(row["line"], f"Material Request {draft_request} · 4 {X} Claw Hammer")
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", draft_request))

		[row] = found["order"]["rows"]
		self.assertEqual(row["title"], "Order these goods")
		self.assertEqual(row["line"], f"Material Request {request} · 7 {X} Claw Hammer")
		self.assertEqual(
			(row["action"]["kind"], row["action"]["method"], row["action"]["name"]),
			("make", guided.MAKE_ORDER, request),
		)

		[row] = found["finish"]["rows"]
		self.assertEqual(row["title"], "Check it, then place the order")
		self.assertIn(f"Purchase Order {draft_order}", row["line"])
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", draft_order))
		self.assertIsNone(row["late"])

		# A storekeeper, sales staff and accounts have none of it.
		for user in (self.keeper, self.seller):
			self.assertEqual(self.groups(user), {}, user.name)
		self.assertEqual(as_user(self.accounts, buying.home), [])

	def test_the_forms_lead_a_buyer_without_speaking_of_customers(self):
		request = self.plain_request()
		on_request = self.banner(self.buyer, MR, request)
		self.assertEqual(on_request["task"]["title"], "Order these goods")
		self.assertEqual(on_request["task"]["action"]["label"], "Make the Purchase Order")
		draft = self.order(request, submit=False)
		on_order = self.banner(self.buyer, PO, draft)
		self.assertEqual(on_order["task"]["title"], "Check it, then place the order")
		self.assertEqual(on_order["task"]["action"]["label"], "Place the order")
		self.assertEqual(on_order["back"]["label"], f"Back to Material Request {request}")
		for banner in (on_request, on_order):
			self.assertEqual((banner["about"], banner["requests"]), (None, []))
			self.assertNotIn("ustomer", banner["task"]["why"])
			self.assertEqual(banner["return"], {"go": "", "label": "Return to Orders and Shops"})
		as_user(self.buyer, frappe.get_doc(PO, draft).submit)
		placed = self.banner(self.keeper, PO, draft)
		self.assertEqual(placed["task"]["action"]["label"], "Receive the goods")

	def test_an_order_above_the_approval_rule_waits_for_who_approves(self):
		self.rule(above=50, approver=self.manager)
		small = self.order(self.plain_request(quantity=2), submit=False)
		large = self.order(self.plain_request(quantity=9), submit=False)
		name = frappe.db.get_value("User", self.manager.name, "full_name")

		# The buyer has both to finish, and is told who approves the large one.
		rows = {row["action"]["name"]: row for row in self.groups(self.buyer)["finish"]["rows"]}
		self.assertEqual(set(rows), {small, large})
		self.assertIsNone(rows[small]["late"])
		self.assertEqual(rows[large]["late"], f"It is above what you may place: {name} approves it.")
		self.assertEqual(
			(rows[small]["title"], rows[large]["title"]),
			("Check it, then place the order", "Waits for approval"),
		)
		on_form = self.banner(self.buyer, PO, large)
		self.assertEqual(on_form["task"]["title"], "This order waits for approval")
		self.assertIsNone(on_form["task"]["action"])
		self.assertIn(f"{name} checks it and places the order", on_form["task"]["who"])
		self.assertEqual(self.banner(self.buyer, PO, small)["task"]["action"]["label"], "Place the order")

		# The head of buying has the large one under what waits for their approval, and not twice.
		found = self.groups(self.manager)
		[row] = found["approve"]["rows"]
		self.assertEqual(row["title"], "Check it, then approve and place the order")
		self.assertEqual(row["action"]["name"], large)
		self.assertEqual([row["action"]["name"] for row in found["finish"]["rows"]], [small])
		self.assertEqual(self.banner(self.manager, PO, large)["task"]["action"]["label"], "Place the order")
		self.assertEqual(as_user(self.manager, buying.approval, erp.COMPANY, 40), None)


class TestTheFirstPagesOrder(BuyingCase):
	def test_whose_work_leads_is_read_from_the_roles(self):
		for user, lead in (
			(self.keeper, "stock"),
			(self.buyer, "buying"),
			(self.manager, "buying"),
			(self.seller, "sales"),
			(self.accounts, "accounts"),
		):
			self.assertEqual(as_user(user, simple._lead), lead, user.name)
		self.assertEqual(as_user(self.keeper, simple.home)["lead"], "stock")

	def test_looking_changes_nothing(self):
		request = self.plain_request()
		order = self.plain_order()
		draft = self.order(self.plain_request(), submit=False)

		def stamps():
			return [
				frappe.db.get_value(doctype, name, ["modified", "docstatus", "status"])
				for doctype, name in ((MR, request), (PO, order), (PO, draft))
			] + [frappe.db.count(doctype) for doctype in (MR, PO, PR, "Version", "Comment")]

		before = stamps()
		for user in (self.keeper, self.buyer, self.manager, self.seller):
			as_user(user, simple.home)
		as_user(self.accounts, buying.home)
		self.banner(self.buyer, MR, request)
		self.banner(self.buyer, PO, draft)
		self.banner(self.keeper, PO, order)
		as_user(self.keeper, guided.banner, PR, None, erp.COMPANY, "[]")
		self.assertEqual(stamps(), before)
