# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Suppliers' prices on Orders and Shops and on ERPNext's own forms (guided/prices.py).

A buyer writes down whom to ask, a head of buying sends it, the answers are written down as they come,
and the order is made from the one that is chosen. The records are ERPNext's own, made by the functions
that its forms call, as the people who have those roles.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item
from erpnext.buying.doctype.request_for_quotation.request_for_quotation import (
	make_supplier_quotation_from_rfq,
)
from erpnext.stock.doctype.material_request.material_request import make_request_for_quotation
from frappe.email.doctype.email_account.email_account import EmailAccount
from frappe.utils import add_days, getdate, nowdate

from cetech_commerce_bridge.guided import prices
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_buying import MR, PO, BuyingCase
from cetech_commerce_bridge.tests.test_guided_requests import buying_prices, supplier

FIRST, SECOND = "_Bridge Prices Kojo", "_Bridge Prices Efua"


def suppliers():
	supplier()  # its supplier group
	for name in (FIRST, SECOND):
		if not frappe.db.exists("Supplier", name):
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": name,
					"supplier_group": "_Bridge Suppliers",
					"default_currency": erp.currency(),
					"default_price_list": buying_prices(),
				}
			).insert(ignore_permissions=True)


class PricesCase(BuyingCase):
	def setUp(self):
		super().setUp()
		suppliers()
		for doctype in (prices.RFQ, prices.ANSWER):
			frappe.db.sql(f"update `tab{doctype}` set docstatus = 2")
		frappe.db.set_single_value("Buying Settings", "buying_price_list", buying_prices())
		self.other = make_item("ASK-NAILS", item_name="Box of Nails").name

	def asking(self, request, submit=True, by=None):
		"""A buyer writes down which suppliers are asked for the goods of this Material Request."""
		doc = make_request_for_quotation(request)
		for name in (FIRST, SECOND):
			doc.append("suppliers", {"supplier": name})
		as_user(by or self.buyer, doc.insert)
		if submit:
			as_user(self.manager, doc.submit)
		return doc.name

	def two_goods(self):
		"""A submitted Material Request for four hammers and six boxes of nails."""
		doc = frappe.get_doc(MR, self.plain_request(submit=False))
		doc.append(
			"items",
			{
				"item_code": self.other,
				"qty": 6,
				"warehouse": self.shop,
				"schedule_date": doc.schedule_date,
			},
		)
		as_user(self.buyer, doc.save)
		as_user(self.buyer, doc.submit)
		return doc.name

	def answer(self, asking, who, *rates, submit=True, **values):
		"""A buyer writes down what one supplier asks, line by line. A rate of 0 is no price."""
		doc = make_supplier_quotation_from_rfq(asking, for_supplier=who)
		doc.update(
			{
				"currency": erp.currency(),
				"conversion_rate": 1,
				"buying_price_list": buying_prices(),
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
				**values,
			}
		)
		for row, rate in zip(doc.items, rates, strict=True):
			row.rate = rate
		as_user(self.buyer, doc.insert)
		if submit:
			as_user(self.buyer, doc.submit)
		return doc.name

	def order_from(self, answer, submit=False):
		order = as_user(self.buyer, prices.order_from, answer)
		as_user(self.buyer, order.insert)
		if submit:
			as_user(self.buyer, order.submit)
		return order

	def step(self, name, user=None):
		return as_user(user or self.buyer, prices.step, name)


class TestTwoBuyers(PricesCase):
	"""The second one presses on a page that is a few minutes old (guided/once.py)."""

	def test_the_same_goods_are_asked_for_once(self):
		request = self.plain_request()
		self.assertTrue(as_user(self.buyer, prices.ask_for, request).is_new())
		draft = self.asking(request, submit=False)
		self.assertEqual(as_user(self.manager, prices.ask_for, request).name, draft)
		as_user(self.manager, frappe.get_doc(prices.RFQ, draft).submit)
		self.assertEqual(as_user(self.buyer, prices.ask_for, request).name, draft)
		self.order_from(self.answer(draft, FIRST, 20), submit=True)
		with self.assertRaisesRegex(frappe.ValidationError, "Somebody has done it since"):
			as_user(self.buyer, prices.ask_for, request)

	def test_the_same_answer_is_written_down_once(self):
		asking = self.asking(self.plain_request())
		press = self.step(asking)["action"]
		self.assertEqual((press["method"], press["supplier"]), (prices.MAKE_ANSWER, FIRST))
		begun = self.answer(asking, FIRST, 20, submit=False)
		self.assertEqual(as_user(self.manager, prices.write_answer, asking, for_supplier=FIRST).name, begun)
		# The other supplier's is still to write, and a submitted one may be followed by a newer price.
		other = as_user(self.buyer, prices.write_answer, asking, for_supplier=SECOND)
		self.assertEqual((other.is_new(), other.supplier), (True, SECOND))
		as_user(self.buyer, frappe.get_doc(prices.ANSWER, begun).submit)
		self.assertTrue(as_user(self.buyer, prices.write_answer, asking, for_supplier=FIRST).is_new())
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, prices.write_answer, asking, for_supplier=SECOND)


class TestWhatAnotherSupplierAsks(PricesCase):
	def test_no_price_stands_in_a_new_answer_until_somebody_typed_it(self):
		"""ERPNext filled in the price of its price list, where the first supplier's had just landed."""
		asking = self.asking(self.plain_request())
		code = frappe.db.get_value(prices.RFQ + " Item", {"parent": asking}, "item_code")
		frappe.db.delete("Item Price", {"item_code": code, "price_list": buying_prices()})
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": code,
				"price_list": buying_prices(),
				"price_list_rate": 45,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(make_supplier_quotation_from_rfq(asking, for_supplier=SECOND).items[0].rate, 45)
		answer = as_user(self.buyer, prices.write_answer, asking, for_supplier=SECOND)
		self.assertEqual([row.rate for row in answer.items], [0])
		as_user(self.buyer, answer.insert)
		self.assertEqual((answer.items[0].rate, answer.grand_total), (0, 0))
		answer.items[0].rate = 38
		as_user(self.buyer, answer.save)
		self.assertEqual(answer.items[0].rate, 38)


class TestAskingSuppliers(PricesCase):
	def test_the_buyer_writes_it_and_the_head_of_buying_sends_it(self):
		request = self.plain_request()
		self.assertEqual(self.groups(self.buyer)["order"]["count"], 1)
		name = self.asking(request, submit=False)
		# One thing to do, not two: the goods wait for the prices now.
		for user in (self.buyer, self.manager):
			groups = self.groups(user)
			self.assertNotIn("order", groups)
			self.assertEqual(groups["prices"]["count"], 1)
			self.assertEqual(groups["prices"]["rows"][0]["action"]["name"], name)
		self.assertIn("head of buying", self.groups(self.buyer)["prices"]["rows"][0]["stuck"])
		self.assertIsNone(self.groups(self.manager)["prices"]["rows"][0]["stuck"])

		task = self.banner(self.buyer, prices.RFQ, name)["task"]
		self.assertFalse(task["mine"])
		self.assertEqual(task["title"], "It waits for a head of buying")
		self.assertIn("A head of buying", task["who"])
		self.assertEqual([way["label"] for way in task["also"]], ["Order without comparing prices"])
		self.assertEqual((task["also"][0]["doctype"], task["also"][0]["name"]), (MR, request))

		banner = self.banner(self.manager, prices.RFQ, name)
		self.assertEqual(banner["task"]["action"]["kind"], "submit")
		self.assertEqual(banner["back"]["name"], request)
		self.assertEqual(banner["return"]["go"], "")

	def test_whom_erpnext_writes_to_is_said_before_it_is_sent(self):
		name = self.asking(self.plain_request(), submit=False)
		first = frappe.db.get_value(prices.RFQ + " Supplier", {"parent": name, "supplier": FIRST})
		frappe.db.set_value(prices.RFQ + " Supplier", first, "email_id", "kojo@example.test")
		with patch.object(EmailAccount, "find_outgoing", return_value=object()):
			task = self.banner(self.manager, prices.RFQ, name)["task"]
		self.assertEqual(task["action"]["label"], "Send it to the suppliers")
		self.assertEqual(task["action"]["untick"], [])
		self.assertEqual(task["help"][0], f"ERPNext sends an e-mail to {FIRST}.")
		self.assertIn(f"Ask {SECOND} yourself", task["help"][1])
		# Where no e-mail can be sent, ERPNext refuses all of it unless the tick is taken off.
		with patch.object(EmailAccount, "find_outgoing", return_value=None):
			task = self.banner(self.manager, prices.RFQ, name)["task"]
		self.assertEqual(task["action"]["label"], "Start asking for prices")
		self.assertEqual(task["action"]["untick"], [first])
		self.assertIn("does not send e-mail", task["help"][0])
		self.assertIn(f"{FIRST} and {SECOND} yourself", task["help"][1])

	def test_a_new_one_says_what_to_fill_in_and_leads_back(self):
		request = self.plain_request()
		line = {"item_code": self.item, "material_request": request, "warehouse": self.shop}
		banner = as_user(self.buyer, guided.banner, prices.RFQ, None, erp.COMPANY, [line])
		self.assertEqual(banner["task"]["title"], "Choose the suppliers to ask, then save")
		self.assertEqual(banner["task"]["action"]["kind"], "save")
		self.assertEqual(banner["back"]["name"], request)
		# From a new Purchase Order, a buyer who does not know the price can still ask first.
		banner = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line])
		self.assertEqual([way["label"] for way in banner["task"]["also"]], ["Ask suppliers for prices first"])
		self.asking(request)
		banner = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line])
		self.assertEqual(banner["task"]["also"], [])

	def test_it_is_nobody_s_work_who_does_not_buy(self):
		name = self.asking(self.plain_request())
		for user in (self.seller, self.keeper):
			self.assertNotIn("prices", self.groups(user))
		# Stock staff may read it in ERPNext: they are told who has it and get nothing to press.
		task = self.banner(self.keeper, prices.RFQ, name)["task"]
		self.assertFalse(task["mine"])
		self.assertIsNone(task["action"])
		self.assertIn("The suppliers have it now", task["who"])


class TestComparingAndOrdering(PricesCase):
	def test_from_the_first_answer_to_the_order(self):
		request = self.plain_request(4)
		name = self.asking(request)
		said = self.step(name)
		self.assertEqual(said["key"], "to_write")
		self.assertEqual(said["title"], f"Write down the price of {FIRST} and {SECOND} when it comes")
		self.assertEqual((said["action"]["kind"], said["action"]["supplier"]), ("answer", FIRST))
		self.assertEqual(said["also"][0]["supplier"], SECOND)

		draft = self.answer(name, SECOND, 12, submit=False)
		said = self.step(name)
		self.assertEqual((said["key"], said["action"]["name"]), ("to_keep", draft))
		banner = self.banner(self.buyer, prices.ANSWER, draft)
		self.assertEqual(banner["task"]["action"]["kind"], "submit")
		self.assertEqual(banner["back"]["name"], name)
		as_user(self.buyer, frappe.get_doc(prices.ANSWER, draft).submit)

		# One of two: the buyer may go on without the other, and the price stands there already.
		said = self.step(name)
		self.assertEqual(said["key"], "to_write")
		self.assertIn("1 of the 2 suppliers", said["why"])
		self.assertEqual([row["title"] for row in said["answers"]], [SECOND])
		self.assertEqual(said["answers"][0]["action"]["label"], f"Order from {SECOND}")
		# From the answer itself the way leads to all the prices, once and not twice.
		banner = self.banner(self.buyer, prices.ANSWER, draft)
		self.assertEqual(
			(banner["task"]["action"]["label"], banner["task"]["action"]["name"]),
			("See all the prices", name),
		)
		self.assertIsNone(banner["back"])

		cheap = self.answer(name, FIRST, 10)
		said = self.step(name)
		self.assertEqual(said["key"], "to_choose")
		self.assertEqual([row["title"] for row in said["answers"]], [FIRST, SECOND])
		self.assertEqual([row["lowest"] for row in said["answers"]], [True, False])
		self.assertIn(f"{FIRST} asks the least", said["why"])
		self.assertEqual(said["action"]["name"], cheap)
		self.assertIsNone(said["answers"][0]["action"])
		self.assertEqual(said["answers"][1]["action"]["label"], f"Order from {SECOND} instead")
		self.assertEqual(
			self.groups(self.buyer)["prices"]["rows"][0]["action"]["label"], "Compare the prices"
		)

		order = self.order_from(cheap)
		self.assertEqual(as_user(self.manager, prices.order_from, cheap).name, order.name)
		self.assertEqual((order.supplier, order.items[0].rate, order.items[0].qty), (FIRST, 10, 4))
		self.assertEqual(order.items[0].material_request, request)
		said = self.step(name)
		self.assertEqual((said["key"], said["action"]["name"]), ("to_finish", order.name))
		# The draft order is what is next, and stands on the page by itself.
		self.assertNotIn("prices", self.groups(self.buyer))
		self.assertEqual(self.groups(self.buyer)["finish"]["count"], 1)
		self.assertEqual(self.banner(self.buyer, PO, order.name)["back"]["name"], name)

		as_user(self.buyer, order.submit)
		said = self.step(name)
		self.assertEqual(said["key"], "over")
		self.assertIn(order.name, said["why"])
		self.assertFalse(any(row["action"] for row in said["answers"]))
		self.assertNotIn("prices", self.groups(self.buyer))

	def test_what_a_supplier_has_no_price_for_is_not_ordered_from_them(self):
		request = self.two_goods()
		name = self.asking(request)
		some = self.answer(name, FIRST, 10, 0)
		every = self.answer(name, SECOND, 11, 5)
		said = self.step(name)
		# The one with a price for everything stands first, whatever the other asks for less.
		self.assertEqual([row["title"] for row in said["answers"]], [SECOND, FIRST])
		self.assertIn("no price for Box of Nails", said["answers"][1]["line"])
		self.assertFalse(any(row["lowest"] for row in said["answers"]))
		self.assertIn(f"Only {SECOND} has a price for all of it.", said["why"])
		self.assertEqual(said["also"][0]["kind"], "report")

		order = self.order_from(some, submit=True)
		self.assertEqual([(row.item_code, row.qty) for row in order.items], [(self.item, 4)])
		# The rest is still to order, stays on the page, and is compared by itself.
		said = self.step(name)
		self.assertEqual(said["key"], "to_choose")
		self.assertEqual(said["goods"], f"6 {guided.TIMES} Box of Nails")
		self.assertEqual(said["action"]["name"], every)
		self.assertIn("30", said["answers"][0]["price"])
		self.assertEqual(self.groups(self.buyer)["prices"]["count"], 1)
		order = self.order_from(every, submit=True)
		# What the first supplier has in the meantime is not ordered twice.
		self.assertEqual([(row.item_code, row.qty) for row in order.items], [(self.other, 6)])
		self.assertEqual(self.step(name)["key"], "over")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.buyer, prices.order_from, every)

	def test_the_day_the_supplier_names_goes_on_the_order(self):
		request = self.plain_request()
		name = self.asking(request)
		doc = frappe.get_doc(prices.ANSWER, self.answer(name, FIRST, 10, submit=False))
		day = getdate(add_days(nowdate(), 9))
		doc.items[0].expected_delivery_date = day
		as_user(self.buyer, doc.save)
		as_user(self.buyer, doc.submit)
		self.assertIn("brings it by", self.step(name)["answers"][0]["line"])
		order = as_user(self.buyer, prices.order_from, doc.name)
		self.assertEqual((getdate(order.schedule_date), getdate(order.items[0].schedule_date)), (day, day))

	def test_a_day_that_has_passed_is_said_on_the_new_order(self):
		line = {"item_code": self.item, "warehouse": self.shop, "schedule_date": add_days(nowdate(), -1)}
		task = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line])["task"]
		self.assertIn("Required By", task["help"][0])
		# Made straight from a Material Request: ERPNext leaves a day that has passed out.
		request = self.plain_request()
		line.update({"schedule_date": None, "material_request": request})
		task = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line])["task"]
		self.assertIn("Required By", task["help"][0])
		line["material_request"] = None
		line["schedule_date"] = nowdate()
		task = as_user(self.buyer, guided.banner, PO, None, erp.COMPANY, [line])["task"]
		self.assertFalse(task.get("help"))

	def test_a_price_that_ended_is_asked_for_again(self):
		name = self.asking(self.plain_request())
		old = self.answer(name, FIRST, 10)
		self.answer(name, SECOND, 12)
		frappe.db.set_value(prices.ANSWER, old, "valid_till", add_days(nowdate(), -1))
		said = self.step(name)
		self.assertEqual(said["key"], "to_write")
		self.assertEqual(said["action"]["label"], f"Write down the new price of {FIRST}")
		ended = next(row for row in said["answers"] if row["title"] == FIRST)
		self.assertIn("the price ended on", ended["line"])
		self.assertIsNone(ended["action"])

	def test_nobody_has_the_goods(self):
		request = self.plain_request()
		name = self.asking(request)
		self.answer(name, FIRST, 0)
		self.answer(name, SECOND, 0)
		said = self.step(name)
		self.assertEqual(said["key"], "nobody")
		self.assertEqual(said["action"]["label"], "Ask other suppliers")
		self.assertEqual([way["label"] for way in said["also"]], ["Order without comparing prices"])
		self.assertEqual({row["price"] for row in said["answers"]}, {"no price"})

	def test_a_price_nobody_asked_for_is_finished_and_ordered_from(self):
		doc = frappe.get_doc(
			{
				"doctype": prices.ANSWER,
				"company": erp.COMPANY,
				"supplier": (suppliers(), FIRST)[1],
				"currency": erp.currency(),
				"conversion_rate": 1,
				"buying_price_list": buying_prices(),
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
				"items": [{"item_code": self.item, "qty": 3, "rate": 9, "warehouse": self.shop}],
			}
		)
		as_user(self.buyer, doc.insert)
		rows = self.groups(self.buyer)["prices"]["rows"]
		self.assertEqual([row["action"]["name"] for row in rows], [doc.name])
		as_user(self.buyer, doc.submit)
		task = self.banner(self.buyer, prices.ANSWER, doc.name)["task"]
		self.assertEqual((task["action"]["method"], task["action"]["name"]), (prices.MAKE_ORDER, doc.name))
		self.assertNotIn("prices", self.groups(self.buyer))

	def test_an_answer_without_any_price_has_nothing_to_keep(self):
		name = self.asking(self.two_goods())
		task = self.banner(self.buyer, prices.ANSWER, self.answer(name, FIRST, 0, 0, submit=False))["task"]
		self.assertIsNone(task["action"])
		task = self.banner(self.buyer, prices.ANSWER, self.answer(name, SECOND, 4, 0, submit=False))["task"]
		self.assertIn("Box of Nails", task["why"])
		self.assertEqual(task["action"]["kind"], "submit")


class TestForCustomersWhoAsked(PricesCase):
	def test_the_request_says_that_prices_are_asked_for(self):
		doc = self.ask(quantity=2)
		request = self.submit_request(doc)
		name = self.asking(request)
		task = self.task(doc, self.buyer)
		self.assertEqual((task["key"], task["queue"]), ("prices", "order"))
		self.assertEqual(task["action"]["name"], name)
		row = self.groups(self.buyer)["prices"]["rows"][0]
		self.assertEqual(row["mark"], "A customer waits for this")
		ordered = next(step for step in self.page(doc, self.buyer)["steps"] if step["key"] == "ordered")
		self.assertEqual([record["name"] for record in ordered["records"]], [request, name])
		# The person who wrote it down is told who has it, and presses nothing.
		task = self.task(doc, self.seller)
		self.assertFalse(task["mine"])
		self.assertIsNone(task["action"])
		# On the Material Request itself the prices come first, and the order is one light press away.
		task = self.banner(self.buyer, MR, request)["task"]
		self.assertEqual(task["action"]["name"], name)
		self.assertEqual([way["label"] for way in task["also"]], ["Order without comparing prices"])
		self.answer(name, FIRST, 10)
		self.order_from(self.answer(name, SECOND, 9), submit=True)
		self.assertEqual(self.task(doc, self.keeper)["key"], "to_receive")
