# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Lines an online shop adds up and answers for itself (customer_requests.py, rules 6 to 8; decision
D75, second part; docs/CUSTOMER_REQUESTS.md), and a customer's requests when the customer is erased.

The shops, the customers and the goods are made up. No store is reached and nothing is sent to anyone.
"""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
import frappe.app
import frappe.handler
from cetech_pim.tests.factories import make_instance, make_item, make_system
from frappe.utils import add_days, getdate, nowdate
from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request

from cetech_commerce_bridge import customer_requests as requests
from cetech_commerce_bridge import erasing, simple
from cetech_commerce_bridge.commerce_bridge.report.what_customers_asked_for import what_customers_asked_for
from cetech_commerce_bridge.customer_requests import (
	ARRIVED,
	ARRIVED_SHOP,
	CLOSED,
	IN_STOCK,
	IN_STOCK_SHOP,
	ON_REQUEST,
	REQUEST,
	TOLD,
	WAITS_FOR_PRODUCT,
)
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import CONNECTION, MR, RequestsCase, as_user
from cetech_commerce_bridge.tests.test_erasing import EMAIL, ErasingCase, person_order
from cetech_commerce_bridge.tests.test_orders import OrdersCase
from cetech_commerce_bridge.woocommerce.orders import ORDER, make_sales_order

FOLDER = Path(requests.__file__).parent / "commerce_bridge" / "doctype" / "bridge_customer_request"
NOBODY_RINGS = "nobody here has to ring anyone"


class LinesCase(RequestsCase):
	def setUp(self):
		super().setUp()
		system = make_system("line_shop", "Line Shop")
		self.store = make_instance(
			"line_store", "Line Store", system.name, base_url="https://shop.example.test"
		).name
		requests.ensure_role()
		self.sender = self.login("line-shop@example.test")
		self.connection = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store,
				"order_company": erp.COMPANY,
				"order_warehouse": self.shop,
				"receive_customer_requests": 1,
				"customer_requests_from": self.sender.name,
			}
		).insert(ignore_permissions=True)

	def login(self, email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Shop", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles(requests.ROLE)
		return user

	def line(self, by=None, **extra):
		"""A line as a shop sends it: added up, with no name and no contact."""
		body = {"request_id": "line_1", "sku": self.item, "quantity": 3, "customers": 3, **extra}
		return as_user(by or self.sender, requests.receive, **body)

	def made(self, **extra):
		return frappe.get_doc(REQUEST, self.line(**extra)["reference"])

	def standing(self, number="line_1"):
		"""How a line stands, without the numbers on it (`numbers`)."""
		answer = as_user(self.sender, requests.status, number)
		return {key: answer[key] for key in answer if key not in ("quantity", "customers")}

	def numbers(self, number="line_1"):
		"""(pieces, customers) as the shop reads them back."""
		answer = as_user(self.sender, requests.status, number)
		return answer.get("quantity"), answer.get("customers")

	def day_on_the_row(self, name):
		return frappe.get_all("Material Request Item", filters={"parent": name}, pluck="schedule_date")[0]

	def tell_group(self, user=None):
		groups = as_user(user or self.seller, simple.home)["groups"]
		return next((group for group in groups if group["key"] == "tell"), None)


class TestALineWithoutNames(LinesCase):
	def test_a_line_comes_in_with_how_many_customers_and_no_name(self):
		body = {
			"request_id": "line_1",
			"sku": self.item,
			"missing": "sold_out",
			"quantity": 3,
			"customers": 3,
			"needed_by": add_days(nowdate(), 9),
			"town": "Kumasi",
			"buying_as": ["retail", "wholesale"],
		}
		answer = as_user(self.sender, requests.receive, **body)
		self.assertEqual(answer, {"received": True, "reference": answer["reference"]})
		doc = frappe.get_doc(REQUEST, answer["reference"])
		self.assertEqual((doc.customers, doc.quantity, doc.item), (3, 3, self.item))
		self.assertEqual((doc.customer_name, doc.phone, doc.email, doc.customer), (None, None, None, None))
		self.assertEqual(doc.missing, "It was sold out")
		self.assertEqual(
			(doc.buying_as, doc.buying_kinds), ("In several of these ways", "For themselves, For a business")
		)
		self.assertEqual((doc.company, doc.warehouse, doc.town), (erp.COMPANY, self.shop, "Kumasi"))
		self.assertEqual((doc.asked_through, doc.external_instance), ("At the online shop", self.store))
		# Its goods are asked for as any request's are.
		self.assertEqual(doc.status, ON_REQUEST)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 3)])
		self.assertEqual(self.day_on_the_row(doc.material_request), getdate(add_days(nowdate(), 9)))

	def test_a_name_and_a_contact_sent_empty_are_not_kept(self):
		doc = self.made(customer_name="", phone="  ", email="", buying_as="wholesale", missing="version")
		self.assertEqual((doc.customer_name, doc.phone, doc.email), (None, None, None))
		self.assertEqual((doc.buying_as, doc.buying_kinds), ("For a business", None))
		self.assertEqual(doc.missing, "The version they wanted is not there")
		# One way of buying sent as a list is that one way.
		doc = self.made(
			request_id="line_2", buying_as=["bulk", "bulk"], missing="unknown", asked_for="A kiln"
		)
		self.assertEqual((doc.buying_as, doc.buying_kinds), ("In bulk", None))
		self.assertEqual(doc.missing, "The shop does not have this product")
		self.assertEqual(self.made(request_id="line_3").buying_as, "For themselves")

	def test_without_customers_the_rule_of_this_morning_holds(self):
		for extra, said in (
			({"customers": None}, "customer_name, phone or email"),
			({"customers": "", "customer_name": "Ama Mensah"}, "phone or email"),
			({"customers": None, "phone": "0200000000"}, "customer_name"),
		):
			with self.assertRaises(frappe.ValidationError) as refused:
				self.line(**extra)
			self.assertIn(said, str(refused.exception), extra)
		self.assertEqual(frappe.db.count(REQUEST), 0)
		doc = self.made(customers=None, customer_name="Ama Mensah", phone="0200000000")
		self.assertEqual((doc.customers, doc.customer_name, doc.status), (0, "Ama Mensah", ON_REQUEST))

	def test_what_is_wrong_is_refused_and_named(self):
		for extra, said in (
			({"customers": 0}, "customers is a whole number"),
			({"customers": -2}, "customers is a whole number"),
			({"customers": 2.5}, "customers is a whole number"),
			({"customers": "several"}, "customers is a whole number"),
			({"customers": True}, "customers is a whole number"),
			({"missing": "gone"}, "missing is sold_out, version or unknown"),
			({"buying_as": ["retail", "gift"]}, "retail, bulk or business"),
			({"buying_as": "everyone"}, "retail, bulk or business"),
			({"sku": ""}, "sku or asked_for"),
			({"quantity": None}, "quantity"),
		):
			with self.assertRaises(frappe.ValidationError) as refused:
				self.line(**extra)
			self.assertIn(said, str(refused.exception), extra)
		self.assertEqual(frappe.db.count(REQUEST), 0)
		self.assertEqual(self.made(customers="4").customers, 4)

	def test_it_is_only_for_the_shop_s_login_and_only_while_switched_on(self):
		self.line()
		calls = (
			lambda: requests.receive(request_id="line_9", sku=self.item, quantity=1, customers=1),
			lambda: requests.status("line_1"),
			lambda: requests.statuses(["line_1"]),
			lambda: requests.told("line_1"),
		)
		stranger = self.login("another-shop@example.test")
		for user in (self.seller, self.buyer, stranger, frappe._dict(name="Guest")):
			for call in calls:
				with self.assertRaises(frappe.PermissionError):
					as_user(user, call)
		self.connection.receive_customer_requests = 0
		self.connection.save(ignore_permissions=True)
		for call in calls:
			with self.assertRaises(frappe.PermissionError):
				as_user(self.sender, call)

	def test_a_person_cannot_type_what_only_the_shop_sends(self):
		doc = self.ask(customers=5, missing="It was sold out", buying_kinds="For themselves, In bulk")
		self.assertEqual((doc.customers, doc.missing, doc.buying_kinds), (0, None, None))
		# So a request written down by staff always names its customer.
		with self.assertRaises(frappe.ValidationError) as refused:
			self.ask(customers=5, customer_name=None)
		self.assertIn("customer's name", str(refused.exception))
		line = self.made()
		line.customers = 99
		as_user(self.seller, line.save)
		self.assertEqual(self.again(line).customers, 3)


class TestNobodyHereRingsAnyone(LinesCase):
	def test_goods_that_arrive_stand_for_the_shop_to_read_and_nobody_gets_a_note(self):
		doc = self.made()
		# Even if a person at a desk stood as the one who wrote it down.
		frappe.db.set_value(REQUEST, doc.name, "owner", self.seller.name)
		named = self.ask(quantity=1)
		erp.stock(self.item, self.shop, 4)
		self.assertEqual(requests.mark_arrived(self.item, self.shop), [doc.name, named.name])
		self.assertEqual((self.again(doc).status, self.again(named).status), (ARRIVED_SHOP, ARRIVED))
		self.assertIn(NOBODY_RINGS, self.words(doc))
		self.assertNotIn("press Customer Told", self.words(doc))
		notes = frappe.get_all("Notification Log", filters={"document_type": REQUEST}, pluck="document_name")
		self.assertEqual(notes, [named.name])
		# Customers to Tell counts the customer staff tell, and never the shop's line.
		group = self.tell_group()
		self.assertEqual(group["count"], 1)
		self.assertEqual(group["filters"], {"status": ["in", [IN_STOCK, ARRIVED]]})
		self.assertEqual(self.standing(), {"status": "arrived"})

	def test_goods_that_are_in_stock_already_say_the_same(self):
		erp.stock(self.item, self.shop, 5)
		doc = self.made()
		self.assertEqual(doc.status, IN_STOCK_SHOP)
		self.assertFalse(doc.material_request)
		self.assertIn(NOBODY_RINGS, self.words(doc))
		self.assertIsNone(self.tell_group())
		self.assertEqual(self.standing(), {"status": "in_stock"})
		# What stands ready for the shop's customers is not promised to the next one who asks.
		self.assertEqual(self.ask(quantity=3).status, ON_REQUEST)
		self.assertEqual(self.ask(quantity=2, customer_name="Kofi Boateng").status, IN_STOCK)

	def test_the_shop_says_when_it_has_told_its_customers(self):
		doc = self.made()
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.told, "line_1")
		self.assertIn("on_order", str(refused.exception))
		erp.stock(self.item, self.shop, 3)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(as_user(self.sender, requests.told, "line_1"), {"status": "told"})
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.told_by), (TOLD, self.sender.name))
		self.assertTrue(doc.told_on)
		self.assertIn("The shop said that it has told its customers", self.words(doc))
		self.assertEqual(self.standing(), {"status": "told"})
		# Said again, it answers the same. Its pieces are free for the next customer.
		self.assertEqual(as_user(self.sender, requests.told, "line_1"), {"status": "told"})
		self.assertEqual(requests.free_pieces(self.item, self.shop), 3)

	def test_the_shop_cannot_finish_what_is_not_its_own_to_tell(self):
		erp.stock(self.item, self.shop, 9)
		self.line(request_id="named_1", customers=None, customer_name="Ama Mensah", phone="0200000000")
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.told, "named_1")
		self.assertIn("whom staff tell", str(refused.exception))
		for number in ("nothing", "", None):
			with self.assertRaises(frappe.DoesNotExistError):
				as_user(self.sender, requests.told, number)
		# Another shop's line is not found, whatever its number.
		system = make_system("line_shop_two", "Line Shop Two")
		second = make_instance(
			"line_store_two", "Line Store Two", system.name, base_url="https://two.example.test"
		)
		other = self.login("second-line-shop@example.test")
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": second.name,
				"order_company": erp.COMPANY,
				"order_warehouse": self.stores,
				"receive_customer_requests": 1,
				"customer_requests_from": other.name,
			}
		).insert(ignore_permissions=True)
		self.line()
		with self.assertRaises(frappe.DoesNotExistError):
			as_user(other, requests.told, "line_1")
		self.assertEqual(as_user(other, requests.statuses, ["line_1", "named_1"]), {})

	def test_a_person_may_finish_the_line_or_close_it(self):
		erp.stock(self.item, self.shop, 3)
		doc = self.made()
		self.assertEqual(as_user(self.keeper, requests.customer_told, doc.name), {"status": TOLD})
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.told_by), (TOLD, self.keeper.name))
		self.assertIn("A person here said that the shop has told its customers", self.words(doc))
		erp.stock(self.item, self.shop, 0)
		second = self.made(request_id="line_2")
		answer = as_user(
			self.seller, requests.close_without_goods, second.name, "The shop stopped selling it"
		)
		self.assertEqual(answer["status"], CLOSED)
		self.assertFalse(frappe.db.exists(MR, second.material_request))

	def test_the_form_and_the_list_say_plainly_that_nobody_here_rings(self):
		fields = {
			row["fieldname"]: row
			for row in json.loads((FOLDER / "bridge_customer_request.json").read_text())["fields"]
		}
		hint = fields["shop_tells_hint"]
		self.assertIn("nobody here has to ring anyone", hint["options"])
		self.assertEqual(hint["depends_on"], "eval:doc.customers")
		for box in ("customers", "missing", "buying_kinds", "details_erased_on"):
			self.assertEqual(fields[box]["read_only"], 1, box)
		self.assertNotIn("reqd", fields["customer_name"])
		statuses = fields["status"]["options"].split("\n")
		for status in (IN_STOCK_SHOP, ARRIVED_SHOP):
			self.assertIn(status, statuses)
			self.assertIn("the shop tells its customers", status)


class TestMoreCustomersJoined(LinesCase):
	def test_new_numbers_are_taken_and_the_row_of_the_draft_follows(self):
		first = self.line(quantity=2, customers=2)
		doc = frappe.get_doc(REQUEST, first["reference"])
		draft = doc.material_request
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 2)])
		day = add_days(nowdate(), 6)
		more = {"quantity": 5, "customers": 4, "needed_by": day, "buying_as": ["retail", "business"]}
		self.assertEqual(self.line(**more), {"received": True, "reference": doc.name, "changed": True})
		doc = self.again(doc)
		self.assertEqual((doc.quantity, doc.stock_qty, doc.customers), (5, 5, 4))
		self.assertEqual((doc.needed_by, doc.buying_kinds), (getdate(day), "For themselves, For a business"))
		self.assertEqual((doc.status, doc.material_request, doc.added_qty), (ON_REQUEST, draft, 5))
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 5)])
		self.assertEqual(self.day_on_the_row(draft), getdate(day))
		self.assertEqual(frappe.db.count(REQUEST), 1)
		self.assertIn(
			"The shop sent new numbers for this line: 5 for 4 customers. It had 2 for 2", self.words(doc)
		)
		self.assertIn("has new numbers: 5 of", self.words(frappe.get_doc(MR, draft)))
		# Sent again unchanged, it answers as it always did, and so does a message that leaves the day
		# and the ways of buying out: they stay.
		changed = frappe.db.get_value(MR, draft, "modified")
		for again in (more, {"quantity": 5, "customers": 4}):
			self.assertEqual(self.line(**again), {"received": True, "reference": doc.name})
		self.assertEqual(frappe.db.get_value(MR, draft, "modified"), changed)
		self.assertEqual(self.again(doc).needed_by, getdate(day))

	def test_other_customers_on_the_same_row_keep_their_pieces(self):
		doc = self.made(quantity=4, customers=4)
		named = self.ask(quantity=3)
		draft = doc.material_request
		self.assertEqual((named.material_request, self.rows(draft)), (draft, [(self.item, self.shop, 7)]))
		self.assertEqual(self.line(quantity=1, customers=1)["changed"], True)
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 4)])
		self.assertEqual((self.again(doc).added_qty, self.again(named).added_qty), (1, 3))
		self.assertEqual(self.line(quantity=6, customers=5)["changed"], True)
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 9)])
		# Only the count of customers: the draft is not touched.
		before = frappe.db.get_value(MR, draft, "modified")
		self.assertEqual(self.line(quantity=6, customers=6)["changed"], True)
		self.assertEqual(frappe.db.get_value(MR, draft, "modified"), before)
		self.assertEqual(self.again(doc).customers, 6)

	def test_what_an_order_already_covers_is_not_asked_for_twice(self):
		self.on_order(self.stores, ordered=4)
		doc = self.made(quantity=3)
		self.assertEqual((doc.status, doc.added_qty, doc.material_request), (ON_REQUEST, 0, None))
		# Six now: four are on order, two go on a draft.
		self.assertEqual(self.line(quantity=6, customers=6)["changed"], True)
		doc = self.again(doc)
		self.assertEqual(doc.added_qty, 2)
		draft = doc.material_request
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 2)])
		# Two now: the order covers them, and nothing is left on the draft, which goes.
		self.assertEqual(self.line(quantity=2, customers=2)["changed"], True)
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.added_qty, doc.material_request), (ON_REQUEST, 0, None))
		self.assertFalse(frappe.db.exists(MR, draft))
		self.assertIn("2 taken off the draft Material Request", self.words(doc))

	def test_fewer_pieces_that_are_in_the_shop_need_no_material_request_any_more(self):
		doc = self.made(quantity=5, customers=5)
		draft = doc.material_request
		erp.stock(self.item, self.shop, 2)
		self.assertEqual(self.line(quantity=2, customers=2)["changed"], True)
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.material_request, doc.added_qty), (IN_STOCK_SHOP, None, 0))
		self.assertFalse(frappe.db.exists(MR, draft))
		self.assertEqual(self.standing(), {"status": "in_stock"})

	def test_a_line_that_waits_for_its_product_takes_new_numbers_too(self):
		doc = self.made(sku="NO-SUCH-CODE", asked_for="A blue wheelbarrow", missing="unknown")
		self.assertEqual(doc.status, WAITS_FOR_PRODUCT)
		self.assertEqual(self.line(sku="NO-SUCH-CODE", quantity=7, customers=5)["changed"], True)
		doc = self.again(doc)
		self.assertEqual((doc.quantity, doc.customers, doc.status), (7, 5, WAITS_FOR_PRODUCT))
		self.assertEqual(self.drafts(), [])

	def test_once_a_buyer_has_submitted_the_material_request_nothing_changes(self):
		doc = self.made(quantity=2, customers=2)
		frappe.get_doc(MR, doc.material_request).submit()
		before = frappe.db.get_value(MR, doc.material_request, "modified")
		answer = self.line(quantity=5, customers=4, buying_as="bulk")
		stand = {"quantity": 2, "customers": 2}
		self.assertEqual(
			answer, {"received": True, "reference": doc.name, "changed": False, "why": "ordered", **stand}
		)
		doc = self.again(doc)
		self.assertEqual((doc.quantity, doc.customers, doc.buying_as), (2, 2, "For themselves"))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])
		self.assertEqual(frappe.db.get_value(MR, doc.material_request, "modified"), before)
		self.assertEqual(self.drafts(), [])
		# The same numbers again are no change, and answer as always.
		self.assertEqual(self.line(quantity=2, customers=2), {"received": True, "reference": doc.name})

	def test_goods_that_are_here_and_a_finished_line_keep_their_numbers(self):
		doc = self.made()
		erp.stock(self.item, self.shop, 3)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(self.line(quantity=9, customers=9)["why"], "ordered")
		as_user(self.sender, requests.told, "line_1")
		self.assertEqual(
			self.line(quantity=9, customers=9),
			{
				"received": True,
				"reference": doc.name,
				"changed": False,
				"why": "finished",
				"quantity": 3,
				"customers": 3,
			},
		)
		closed = self.made(request_id="line_2", quantity=4)
		as_user(self.seller, requests.close_without_goods, closed.name, "The shop stopped selling it")
		self.assertEqual(self.line(request_id="line_2", quantity=9)["why"], "finished")
		self.assertEqual((self.again(doc).quantity, self.again(closed).quantity), (3, 4))

	def test_a_request_for_one_named_customer_stays_as_it_was_first_sent(self):
		named = {"request_id": "named_1", "customer_name": "Ama Mensah", "phone": "0200000000", "quantity": 2}
		answer = self.line(**named, customers=None)
		for again in ({"customers": None, "quantity": 9}, {"customers": 4, "quantity": 9}):
			self.assertEqual(self.line(**{**named, **again}), answer)
		doc = frappe.get_doc(REQUEST, answer["reference"])
		self.assertEqual((doc.quantity, doc.customers, doc.customer_name), (2, 0, "Ama Mensah"))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])
		# And a line stays the shop's own: a later message without `customers` changes nothing.
		line = self.made()
		self.assertEqual(
			self.line(customers=None, customer_name="Ama Mensah", phone="0200000000", quantity=9),
			{"received": True, "reference": line.name},
		)
		self.assertEqual(self.again(line).quantity, 3)

	def test_a_request_number_stays_with_its_product(self):
		doc = self.made()
		other = make_item("ASK-SAW", item_name="Hand Saw").name
		with self.assertRaises(frappe.ValidationError) as refused:
			self.line(sku=other, quantity=9)
		self.assertIn("first sent for", str(refused.exception))
		self.assertEqual(self.again(doc).quantity, 3)

	def test_a_person_at_the_screen_still_cannot_change_how_many(self):
		doc = self.made()
		doc.quantity = 20
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.seller, doc.save)
		self.assertIn("Close Without Goods", str(refused.exception))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 3)])

	def test_a_day_that_passed_since_it_was_sent_is_no_new_number(self):
		day = add_days(nowdate(), 3)
		doc = self.made(needed_by=day)
		frappe.db.set_value(REQUEST, doc.name, "needed_by", add_days(nowdate(), -2))
		same = self.line(needed_by=add_days(nowdate(), -2))
		self.assertEqual(same, {"received": True, "reference": doc.name})
		# Sent empty, the day is taken away, and the row asks for ERPNext's own day again.
		frappe.db.set_value(REQUEST, doc.name, "needed_by", day)
		self.assertEqual(self.line(needed_by="")["changed"], True)
		self.assertIsNone(self.again(doc).needed_by)
		self.assertEqual(self.day_on_the_row(doc.material_request), getdate(nowdate()))


class TestTheShopReadsWhatStands(LinesCase):
	"""An answer can be lost on the way. The shop reads back which of its numbers were taken (asked by the
	Matlao team, CETECH-ERPNext issue 202, 28 Dec 2026)."""

	def test_the_numbers_that_stand_are_the_last_ones_that_were_taken(self):
		doc = self.made(quantity=3, customers=2)
		self.assertEqual(self.numbers(), (3, 2))
		# The answer to this one is lost, and a buyer orders the goods meanwhile.
		self.line(quantity=5, customers=4)
		frappe.get_doc(MR, self.again(doc).material_request).submit()
		self.assertEqual(self.numbers(), (5, 4))
		# The same message once more is no change; another one is refused with what stands.
		self.assertEqual(self.line(quantity=5, customers=4), {"received": True, "reference": doc.name})
		answer = self.line(quantity=9, customers=8)
		self.assertEqual((answer["changed"], answer["quantity"], answer["customers"]), (False, 5, 4))
		self.assertEqual(self.numbers(), (5, 4))

	def test_a_pack_is_read_back_as_the_shop_counts_it(self):
		frappe.db.set_value(CONNECTION, self.connection.name, "store_kind", "medusa")
		with patch("cetech_commerce_bridge.medusa.packs.sold_item", return_value=(self.item, 6)):
			doc = self.made(quantity=2, customers=1)
			self.assertEqual((doc.quantity, self.numbers()), (12, (2, 1)))
			self.assertTrue(self.line(quantity=3, customers=1)["changed"])
		self.assertEqual((self.again(doc).quantity, self.numbers()), (18, (3, 1)))
		self.assertEqual(
			self.line(quantity=2.5, customers=1, request_id="line_9", sku="", asked_for="Sand")["received"],
			True,
		)
		self.assertEqual(self.numbers("line_9"), (2.5, 1))

	def test_a_pack_that_is_no_longer_sold_is_still_counted_as_it_was(self):
		frappe.db.set_value(CONNECTION, self.connection.name, "store_kind", "medusa")
		with patch("cetech_commerce_bridge.medusa.packs.sold_item", return_value=(self.item, 6)):
			doc = self.made(quantity=2, customers=1)
		with patch("cetech_commerce_bridge.medusa.packs.sold_item", return_value=(None, 1)):
			self.assertEqual(self.line(quantity=2, customers=1), {"received": True, "reference": doc.name})
			self.assertEqual(self.again(doc).quantity, 12)
			self.assertTrue(self.line(quantity=3, customers=2)["changed"])
		self.assertEqual((self.again(doc).quantity, self.numbers()), (18, (3, 2)))

	def test_a_line_from_before_the_number_was_kept_has_it_once_it_is_sent_again(self):
		doc = self.made(quantity=3, customers=2)
		frappe.db.set_value(REQUEST, doc.name, "shop_quantity", 0, update_modified=False)
		self.assertEqual(self.numbers(), (None, 2))
		before = frappe.db.get_value(REQUEST, doc.name, "modified")
		self.assertEqual(self.line(quantity=3, customers=2), {"received": True, "reference": doc.name})
		self.assertEqual(self.numbers(), (3, 2))
		self.assertEqual(frappe.db.get_value(REQUEST, doc.name, "modified"), before)

	def test_one_named_customer_s_request_says_no_numbers(self):
		self.line(customers=None, customer_name="Ama Mensah", phone="0200000000")
		self.assertEqual(self.numbers(), (None, None))

	def test_the_same_numbers_are_never_refused_when_the_product_is_switched_off_later(self):
		doc = self.made()
		frappe.db.set_value("Item", self.item, "disabled", 1)
		self.assertEqual(self.line(), {"received": True, "reference": doc.name})
		self.assertEqual(self.standing()["status"], "on_order")

	def test_what_a_shop_sent_is_closed_before_it_is_deleted(self):
		doc = self.made()
		with self.assertRaises(frappe.ValidationError) as refused:
			frappe.delete_doc(REQUEST, doc.name)
		self.assertIn("Close Without Goods", str(refused.exception))
		self.assertEqual(self.standing()["status"], "on_order")
		as_user(self.seller, requests.close_without_goods, doc.name, "Written twice")
		frappe.delete_doc(REQUEST, doc.name)
		# Of a deleted one the shop is told nothing, and its number is free for a new line.
		self.assertEqual(as_user(self.sender, requests.statuses, ["line_1"]), {})
		self.assertNotEqual(self.line()["reference"], doc.name)
		# A request that no shop sent is deleted as before.
		named = self.ask(quantity=1)
		frappe.delete_doc(REQUEST, named.name)
		self.assertFalse(frappe.db.exists(REQUEST, named.name))


class TestAShopTakesALineBack(LinesCase):
	"""Nobody of the shop's customers wants it any more: the same ``request_id`` with ``quantity`` 0
	(agreed with the Matlao team, CETECH-ERPNext issue 202)."""

	def take_back(self, number="line_1", **extra):
		return as_user(self.sender, requests.receive, request_id=number, quantity=0, **extra)

	def test_the_line_is_closed_and_its_pieces_come_off_the_draft(self):
		doc = self.made(quantity=5, customers=4)
		named = self.ask(quantity=3)
		draft = doc.material_request
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 8)])
		answer = self.take_back()
		self.assertEqual(answer, {"received": True, "reference": doc.name, "changed": True})
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.added_qty), (CLOSED, 0))
		self.assertIn("The shop took this line back", doc.closed_why)
		# What it was is kept as the record; the other customer's pieces stay on the draft.
		self.assertEqual((doc.quantity, doc.customers), (5, 4))
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 3)])
		self.assertEqual(self.again(named).status, ON_REQUEST)
		self.assertIn("5 taken off the draft Material Request", self.words(doc))
		self.assertIn(doc.name, self.words(frappe.get_doc(MR, draft)))
		self.assertEqual(self.standing(), {"status": "closed"})
		# Said again, it is finished, and nothing more happens.
		stand = {"quantity": 5, "customers": 4}
		self.assertEqual(
			self.take_back(),
			{"received": True, "reference": doc.name, "changed": False, "why": "finished", **stand},
		)
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 3)])

	def test_nought_is_taken_however_the_shop_writes_it_and_with_whatever_else_it_sends(self):
		for number, body in enumerate(
			(
				{"quantity": 0},
				{"quantity": "0", "customers": 0},
				{"quantity": 0.0, "customers": 2, "sku": self.item, "needed_by": ""},
			)
		):
			line = f"line_{number + 10}"
			doc = self.made(request_id=line)
			answer = as_user(self.sender, requests.receive, request_id=line, **body)
			self.assertEqual(answer, {"received": True, "reference": doc.name, "changed": True}, body)
			self.assertEqual(self.again(doc).status, CLOSED)
		# The last one took the draft's last pieces with it: the empty draft is gone.
		self.assertEqual(self.drafts(), [])

	def test_a_line_that_waits_for_its_product_or_is_covered_is_closed_too(self):
		waiting = self.made(sku="NOT-AN-ITEM")
		self.assertEqual(waiting.status, WAITS_FOR_PRODUCT)
		self.assertTrue(self.take_back()["changed"])
		self.assertEqual(self.again(waiting).status, CLOSED)
		self.on_order(self.shop, ordered=9)
		covered = self.made(request_id="line_2")
		self.assertEqual((covered.status, covered.added_qty), (ON_REQUEST, 0))
		self.assertTrue(self.take_back("line_2")["changed"])
		self.assertEqual(self.again(covered).status, CLOSED)

	def test_once_the_goods_are_ordered_nothing_changes(self):
		doc = self.made(quantity=2, customers=2)
		request = frappe.get_doc(MR, doc.material_request)
		request.submit()
		before = frappe.db.get_value(MR, request.name, "modified")
		answer = self.take_back()
		stand = {"quantity": 2, "customers": 2}
		self.assertEqual(
			answer, {"received": True, "reference": doc.name, "changed": False, "why": "ordered", **stand}
		)
		after = self.again(doc)
		self.assertEqual(
			(after.status, after.quantity, after.customers, after.added_qty, after.closed_why),
			(ON_REQUEST, 2, 2, 2, None),
		)
		self.assertEqual(self.rows(request.name), [(self.item, self.shop, 2)])
		self.assertEqual(frappe.db.get_value(MR, request.name, ["modified", "docstatus"]), (before, 1))
		# A person here reads why the goods will be nobody's, once, however often the shop says it.
		self.take_back()
		self.assertEqual(self.words(after).count("none of its customers wants this any more"), 1)
		self.assertIn("sold as stock", self.words(after))

	def test_goods_that_are_here_stay_as_they_are_too(self):
		doc = self.made()
		erp.stock(self.item, self.shop, 3)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(self.take_back()["why"], "ordered")
		self.assertEqual(self.again(doc).status, ARRIVED_SHOP)
		# So do goods that were on the shelf from the start: they stand ready until somebody says so.
		erp.stock(self.item, self.shop, 9)
		in_stock = self.made(request_id="line_2", quantity=2)
		self.assertEqual(in_stock.status, IN_STOCK_SHOP)
		self.assertEqual(self.take_back("line_2")["why"], "ordered")
		self.assertEqual(self.again(in_stock).status, IN_STOCK_SHOP)

	def test_a_request_that_names_a_customer_is_not_closed_this_way(self):
		named = {"request_id": "named_1", "customer_name": "Ama Mensah", "phone": "0200000000", "quantity": 2}
		answer = self.line(**named, customers=None)
		for body in ({}, {"customers": 3}, {"customer_name": "Ama Mensah", "phone": "0200000000"}):
			with self.assertRaises(frappe.ValidationError) as refused:
				self.take_back("named_1", **body)
			self.assertIn("names a customer", str(refused.exception))
			self.assertIn("staff close it", str(refused.exception))
		doc = frappe.get_doc(REQUEST, answer["reference"])
		self.assertEqual((doc.status, doc.quantity), (ON_REQUEST, 2))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])

	def test_only_a_line_the_shop_sent_is_taken_back(self):
		was = frappe.db.count(REQUEST)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.take_back("line_never_sent")
		self.assertIn("has sent no line with that request_id", str(refused.exception))
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.receive, quantity=0)
		self.assertIn("Missing: request_id.", str(refused.exception))
		self.assertEqual(frappe.db.count(REQUEST), was)
		# Another shop's line, and a login that is no shop's.
		doc = self.made()
		system = frappe.db.get_value("PIM External Instance", self.store, "external_system")
		other_store = make_instance(
			"line_other", "Other Line Store", system, base_url="https://other.example.test"
		).name
		other = self.login("line-other@example.test")
		frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": other_store,
				"order_company": erp.COMPANY,
				"order_warehouse": self.shop,
				"receive_customer_requests": 1,
				"customer_requests_from": other.name,
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(other, requests.receive, request_id="line_1", quantity=0)
		self.assertIn("belongs to another shop", str(refused.exception))
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, requests.receive, request_id="line_1", quantity=0)
		frappe.db.set_value(CONNECTION, self.connection.name, "receive_customer_requests", 0)
		with self.assertRaises(frappe.PermissionError):
			self.take_back()
		self.assertEqual(self.again(doc).status, ON_REQUEST)

	def test_a_new_line_still_needs_a_quantity_above_nought(self):
		with self.assertRaises(frappe.ValidationError) as refused:
			self.line(request_id="line_9", quantity=-1)
		self.assertIn("quantity is a number above 0", str(refused.exception))


class TestALineWhoseGoodsCameOnlyInPart(LinesCase):
	"""Rule 11, from the storefront team's question on CETECH-ERPNext issue 206 (26 Dec 2026): the last
	pieces of a line never come, and the shop has served its customers from the rest."""

	def ordered(self, **extra):
		"""A line for ten pieces whose Material Request a buyer has submitted."""
		doc = self.made(quantity=10, customers=2, **extra)
		frappe.get_doc(MR, doc.material_request).submit()
		return self.again(doc)

	def came(self, pieces, looked_at=True):
		"""Goods that really come into the shop's warehouse, then the round of every minute."""
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": erp.COMPANY,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"items": [
					{
						"item_code": self.item,
						"qty": pieces,
						"t_warehouse": self.shop,
						"basic_rate": 10,
						"allow_zero_valuation_rate": 1,
					}
				],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()
		return requests.look_at_arrivals(commit=False) if looked_at else None

	def said_on(self, name):
		"""What the Material Request was told about a line finished early (it also holds one comment
		for each request that was put on it)."""
		said = frappe.get_all(
			"Comment",
			filters={"reference_doctype": MR, "reference_name": name, "comment_type": "Comment"},
			pluck="content",
		)
		return [text for text in said if "finished this line" in text]

	def test_the_shop_finishes_a_line_it_served_from_the_part_that_came(self):
		doc = self.ordered()
		# Eight of ten come: the line is not marked, because not all its pieces are there.
		self.assertEqual(self.came(8), [])
		self.assertEqual(self.standing()["status"], "on_order")
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 10)
		before = frappe.db.get_value(MR, doc.material_request, "modified")
		self.assertEqual(as_user(self.sender, requests.told, "line_1"), {"status": "told"})
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.told_by), (TOLD, self.sender.name))
		self.assertTrue(doc.told_on)
		self.assertIn("although not all 10 pieces of this line had come: 8 are free", self.words(doc))
		self.assertIn("What still comes for it is sold as stock", self.words(doc))
		self.assertEqual(self.standing(), {"status": "told"})
		# Nobody waits for it any more, and what its Material Request still asks for is not counted
		# as on the way. The Material Request itself is not changed: it gets one comment.
		self.assertEqual(requests.waiting_pieces(self.item, erp.COMPANY), 0)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 0)
		self.assertEqual(
			frappe.db.get_value(MR, doc.material_request, ["modified", "docstatus"]), (before, 1)
		)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 10)])
		[comment] = self.said_on(doc.material_request)
		self.assertIn("finished this line before all its goods had come", comment)
		self.assertIn(f"10 of {self.item} are still asked for here", comment)
		# Said again, it answers the same and writes nothing more.
		self.assertEqual(as_user(self.sender, requests.told, "line_1"), {"status": "told"})
		self.assertEqual(len(self.said_on(doc.material_request)), 1)
		# The pieces that came are free for the next customer, and the rest is not waited for.
		self.assertEqual(requests.free_pieces(self.item, self.shop), 8)
		self.assertEqual(self.came(5), [])
		self.assertEqual(self.again(doc).status, TOLD)

	def test_goods_that_all_came_a_moment_ago_are_seen_before_the_round_has_looked(self):
		doc = self.ordered()
		self.came(10, looked_at=False)
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		self.assertEqual(as_user(self.sender, requests.told, "line_1"), {"status": "told"})
		doc = self.again(doc)
		self.assertEqual(doc.status, TOLD)
		self.assertIn("The shop said that it has told its customers that the goods are here", self.words(doc))
		self.assertNotIn("although not all", self.words(doc))
		self.assertEqual(self.said_on(doc.material_request), [])

	def test_the_pieces_that_came_may_all_be_sold_by_then(self):
		doc = self.ordered()
		self.came(8)
		# The shop's customers bought every piece: the shelf is empty again.
		erp.stock(self.item, self.shop, 0)
		self.assertEqual(as_user(self.sender, requests.told, "line_1"), {"status": "told"})
		self.assertIn("0 are free", self.words(self.again(doc)))

	def test_with_none_of_its_goods_here_the_line_is_not_finished(self):
		doc = self.ordered()
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.told, "line_1")
		self.assertIn("on_order", str(refused.exception))
		self.assertIn("none of them has come yet", str(refused.exception))
		self.assertIn("tell CETECH's staff", str(refused.exception))
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		self.assertEqual(self.said_on(doc.material_request), [])

	def test_goods_that_came_before_the_line_was_written_do_not_count(self):
		self.came(1)
		doc = self.ordered()
		self.assertEqual(doc.status, ON_REQUEST)
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.told, "line_1")
		self.assertIn("none of them has come yet", str(refused.exception))

	def test_goods_in_another_warehouse_do_not_count(self):
		doc = self.ordered()
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": erp.COMPANY,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"items": [
					{
						"item_code": self.item,
						"qty": 8,
						"t_warehouse": self.stores,
						"basic_rate": 10,
						"allow_zero_valuation_rate": 1,
					}
				],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()
		with self.assertRaises(frappe.ValidationError):
			as_user(self.sender, requests.told, "line_1")
		self.assertEqual(self.again(doc).status, ON_REQUEST)

	def test_a_line_that_is_not_ordered_yet_is_told_what_it_can_do_instead(self):
		doc = self.made(quantity=10, customers=2)
		self.came(8)
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.told, "line_1")
		self.assertIn("can still be changed", str(refused.exception))
		self.assertIn("quantity 0", str(refused.exception))
		self.assertEqual(self.again(doc).status, ON_REQUEST)

	def test_one_customers_request_is_still_staffs_to_finish(self):
		self.line(
			request_id="named_1", quantity=10, customers=None, customer_name="Ama Mensah", phone="0200000000"
		)
		doc = frappe.get_doc(REQUEST, {"request_id": "named_1"})
		frappe.get_doc(MR, doc.material_request).submit()
		self.came(8)
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sender, requests.told, "named_1")
		self.assertIn("whom staff tell", str(refused.exception))
		self.assertEqual(self.again(doc).status, ON_REQUEST)


class TestWhereALineStands(LinesCase):
	def test_the_shop_is_told_the_material_request_and_the_day_while_it_waits_on_one(self):
		day = add_days(nowdate(), 12)
		doc = self.made(needed_by=day)
		self.assertEqual(
			self.standing(),
			{
				"status": "on_order",
				"material_request": doc.material_request,
				"expected_by": str(getdate(day)),
			},
		)
		# A submitted Material Request is still named: the goods are on it.
		frappe.get_doc(MR, doc.material_request).submit()
		self.assertEqual(self.standing()["material_request"], doc.material_request)
		# Goods that are here, or a line with nothing on a Material Request, name neither.
		erp.stock(self.item, self.shop, 3)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(self.standing(), {"status": "arrived"})
		self.on_order(self.stores, ordered=50)
		self.line(request_id="line_2")
		self.assertEqual(self.standing("line_2"), {"status": "on_order"})
		self.line(request_id="line_3", sku="", asked_for="A kiln")
		self.assertEqual(self.standing("line_3"), {"status": "waiting"})

	def test_many_lines_are_asked_about_at_once(self):
		day = add_days(nowdate(), 12)
		doc = self.made(needed_by=day)
		self.line(request_id="line_2", sku="", asked_for="A kiln")
		wanted = ["line_1", "line_2", "never_sent"]
		answer = {
			"line_1": {
				"status": "on_order",
				"quantity": 3,
				"customers": 3,
				"material_request": doc.material_request,
				"expected_by": str(getdate(day)),
			},
			"line_2": {"status": "waiting", "quantity": 3, "customers": 3},
		}
		self.assertEqual(as_user(self.sender, requests.statuses, wanted), answer)
		# As the address of a GET carries it: a JSON list in text.
		self.assertEqual(as_user(self.sender, requests.statuses, json.dumps(wanted)), answer)
		self.assertEqual(as_user(self.sender, requests.statuses, []), {})
		for wrong in (None, "line_1", '{"a": 1}', [f"line_{count}" for count in range(101)]):
			with self.assertRaises(frappe.ValidationError) as refused:
				as_user(self.sender, requests.statuses, wrong)
			self.assertIn("at most 100", str(refused.exception))
		self.assertEqual(
			len(as_user(self.sender, requests.statuses, [f"line_{count}" for count in range(100)])), 2
		)

	def test_the_form_and_the_report_count_the_customers_behind_a_line(self):
		self.made(quantity=6, customers=4)
		self.ask(quantity=2)
		asked = as_user(self.seller, requests.already_asked_for, self.item, erp.COMPANY)
		self.assertEqual((asked["customers"], asked["waiting"]), (5, 8))
		erp.stock(self.item, self.shop, 6)
		requests.mark_arrived(self.item, self.shop)
		_columns, rows, *_rest = as_user(self.buyer, what_customers_asked_for.execute, {})
		[line] = rows
		self.assertEqual((line["customers"], line["quantity"]), (5, 8))
		self.assertEqual((line["still_wait"], line["to_tell"], line["shop_tells"]), (1, 0, 1))


class TestTheCallsAsAShopMakesThem(LinesCase):
	"""Each call as a shop's program sends it: Frappe reads the JSON body or the address, checks the
	method and calls the function. The request and the answer of each are the ones in the document."""

	def call(self, method, name, body=None, query=None):
		cmd = f"cetech_commerce_bridge.customer_requests.{name}"
		builder = EnvironBuilder(
			method=method,
			path=f"/api/method/{cmd}",
			query_string=query,
			data=None if body is None else json.dumps(body).encode(),
			headers={} if body is None else {"Content-Type": "application/json"},
		)
		frappe.local.request = Request(builder.get_environ())
		self.addCleanup(setattr, frappe.local, "request", None)

		def passed_on():
			# After the login is known, as the web server does it: naming the user empties what was read.
			frappe.app.make_form_dict(frappe.local.request)
			frappe.local.form_dict.cmd = cmd
			return frappe.handler.execute_cmd(cmd)

		return as_user(self.sender, passed_on)

	def test_a_line_is_sent_changed_asked_about_and_finished(self):
		line = {
			"request_id": "line_0042",
			"sku": self.item,
			"missing": "sold_out",
			"quantity": 3,
			"customers": 3,
			"needed_by": add_days(nowdate(), 20),
			"town": "Kumasi",
			"buying_as": ["retail", "wholesale"],
		}
		answer = self.call("POST", "receive", line)
		name = answer["reference"]
		self.assertEqual(answer, {"received": True, "reference": name})
		doc = frappe.get_doc(REQUEST, name)
		self.assertEqual((doc.customers, doc.quantity, doc.customer_name), (3, 3, None))
		self.assertEqual(doc.buying_kinds, "For themselves, For a business")
		draft = doc.material_request

		# Two more customers joined.
		more = {**line, "quantity": 5, "customers": 5}
		self.assertEqual(
			self.call("POST", "receive", more), {"received": True, "reference": name, "changed": True}
		)
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 5)])

		stand = {"quantity": 5, "customers": 5}
		standing = {
			"status": "on_order",
			**stand,
			"material_request": draft,
			"expected_by": str(getdate(add_days(nowdate(), 20))),
		}
		self.assertEqual(self.call("GET", "status", query={"request_id": "line_0042"}), standing)
		self.assertEqual(
			self.call("GET", "statuses", query={"request_ids": json.dumps(["line_0042", "line_0043"])}),
			{"line_0042": standing},
		)

		# A buyer submits the Material Request: the numbers stay from then on.
		frappe.get_doc(MR, draft).submit()
		self.assertEqual(
			self.call("POST", "receive", {**line, "quantity": 9, "customers": 8}),
			{"received": True, "reference": name, "changed": False, "why": "ordered", **stand},
		)

		# The goods come in. The shop reads it, tells its customers and says so.
		erp.stock(self.item, self.shop, 5)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(
			self.call("GET", "status", query={"request_id": "line_0042"}), {"status": "arrived", **stand}
		)
		self.assertEqual(self.call("POST", "told", {"request_id": "line_0042"}), {"status": "told"})
		self.assertEqual(self.again(doc).status, TOLD)

	def test_a_line_is_taken_back_with_quantity_nought(self):
		line = {"request_id": "line_0050", "sku": self.item, "quantity": 3, "customers": 3}
		name = self.call("POST", "receive", line)["reference"]
		draft = frappe.db.get_value(REQUEST, name, "material_request")
		self.assertEqual(
			self.call("POST", "receive", {"request_id": "line_0050", "quantity": 0}),
			{"received": True, "reference": name, "changed": True},
		)
		self.assertEqual(
			self.call("GET", "status", query={"request_id": "line_0050"}),
			{"status": "closed", "quantity": 3, "customers": 3},
		)
		self.assertFalse(frappe.db.exists(MR, draft))

	def test_each_call_takes_only_its_own_method(self):
		self.line()
		for method, name, body, query in (
			(
				"GET",
				"receive",
				None,
				{"request_id": "line_2", "sku": self.item, "quantity": 1, "customers": 1},
			),
			("GET", "told", None, {"request_id": "line_1"}),
			("POST", "status", {"request_id": "line_1"}, None),
			("POST", "statuses", {"request_ids": ["line_1"]}, None),
		):
			with self.assertRaises(frappe.PermissionError):
				self.call(method, name, body, query)
		self.assertEqual(frappe.db.count(REQUEST), 1)
		self.assertEqual(self.again(frappe.get_doc(REQUEST, {"request_id": "line_1"})).status, ON_REQUEST)


class TestErasingReachesRequests(ErasingCase, OrdersCase):
	"""A customer who is erased is erased from their requests too (erasing.py, docs/PERSONAL_DATA.md)."""

	def setUp(self):
		super().setUp()
		self.system = self.person("erase.requests@example.test", "System Manager")
		self.shop = erp.warehouse("Requests Shop")

	def ask(self, close=True, **values):
		doc = frappe.get_doc(
			{
				"doctype": REQUEST,
				"customer_name": "Kwaku Boafo",
				"phone": "0244123456",
				"email": EMAIL,
				"town": "Tamale",
				"asked_for": "A blue wheelbarrow with a steel tray",
				"quantity": 2,
				"company": erp.COMPANY,
				"warehouse": self.shop,
				"note": "Kwaku rings back on Friday",
				**values,
			}
		).insert(ignore_permissions=True)
		if close:
			requests.close_without_goods(doc.name, "Mr Boafo bought it elsewhere, 0244 123 456")
		return doc.name

	def test_a_request_loses_who_asked_and_keeps_what_was_asked_for(self):
		self.read(person_order(5201))
		order = f"{self.store}-o-5201"
		make_sales_order(order)
		mine = self.ask()
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"for_user": self.system,
				"type": "Alert",
				"subject": "The goods Kwaku Boafo asked for are here. Tell the customer.",
				"document_type": REQUEST,
				"document_name": mine,
			}
		).insert(ignore_permissions=True)
		# The same phone and another email may be somebody else of the household: named, and left.
		maybe = self.ask(customer_name="Efua Boafo", email="efua@example.test", note=None, close=False)
		before = frappe.db.get_value(REQUEST, maybe, "*", as_dict=True)
		with self.acting(self.system):
			shown = erasing.look(ORDER, order)
			self.assertEqual([row["name"] for row in shown["requests"]], [mine])
			self.assertEqual([row["name"] for row in shown["maybe_requests"]], [maybe])
			self.assertIn("1 customer request", shown["words"])
			self.assertEqual(shown["blocked"], [])
			done = erasing.erase(ORDER, order, shown["seen"], "ERASE")
		after = frappe.db.get_value(REQUEST, mine, "*", as_dict=True)
		self.assertEqual(
			(after.customer_name, after.phone, after.email, after.town), (None, None, None, None)
		)
		self.assertEqual((after.asked_for, after.quantity), ("A blue wheelbarrow with a steel tray", 2))
		self.assertEqual((after.status, after.warehouse), (CLOSED, self.shop))
		self.assertTrue(after.details_erased_on)
		self.assertEqual(after.note, "(erased) rings back on Friday")
		self.assertIn("bought it elsewhere", after.closed_why)
		self.assertFalse(frappe.db.exists("Notification Log", {"document_name": mine}))
		kept = json.dumps(
			[
				frappe.get_all(REQUEST, filters={"name": mine}, fields=["*"]),
				frappe.get_all("Comment", filters={"reference_name": mine}, fields=["content"]),
				frappe.get_all("Version", filters={"docname": mine}, fields=["data"]),
			],
			default=str,
		).lower()
		for trace in ("kwaku", "boafo", "0244123456", "0244 123 456", EMAIL, "tamale"):
			self.assertNotIn(trace, kept, trace)
		self.assertEqual(frappe.db.get_value(REQUEST, maybe, "*", as_dict=True), before)
		self.assertEqual(frappe.db.get_value(erasing.LOG, done["log"], "customer_requests"), 1)
		self.assertIn("1 customer request", done["words"])
		# Staff may still write on it: no name is asked for again.
		doc = frappe.get_doc(REQUEST, mine)
		doc.note = "Nothing more to do"
		doc.save(ignore_permissions=True)

	def test_a_request_that_is_still_open_is_finished_first(self):
		waiting = self.ask(close=False)
		with self.acting(self.system):
			shown = erasing.look(REQUEST, waiting)
			self.assertIn("Customer requests still open", " ".join(shown["blocked"]))
			self.assertIn(waiting, " ".join(shown["blocked"]))
			with self.assertRaises(frappe.ValidationError):
				erasing.erase(REQUEST, waiting, shown["seen"], "ERASE")
		self.assertEqual(frappe.db.get_value(REQUEST, waiting, "customer_name"), "Kwaku Boafo")
		requests.close_without_goods(waiting, "The customer asked to be erased")
		with self.acting(self.system):
			self.erase(REQUEST, waiting)
		self.assertIsNone(frappe.db.get_value(REQUEST, waiting, "customer_name"))

	def test_a_line_without_names_has_nothing_to_erase(self):
		line = frappe.get_doc(
			{
				"doctype": REQUEST,
				"asked_for": "A kiln",
				"quantity": 4,
				"company": erp.COMPANY,
				"warehouse": self.shop,
				"customers": 4,
			}
		)
		line.flags.from_the_door = True
		line.insert(ignore_permissions=True)
		mine = self.ask()
		before = frappe.db.get_value(REQUEST, line.name, "*", as_dict=True)
		with self.acting(self.system):
			with self.assertRaises(frappe.ValidationError) as refused:
				erasing.look(REQUEST, line.name)
			self.assertIn("names no customer", str(refused.exception))
			shown = erasing.look(REQUEST, mine)
			self.assertEqual([row["name"] for row in shown["requests"]], [mine])
			self.assertEqual(shown["maybe_requests"], [])
			self.erase(REQUEST, mine)
		self.assertEqual(frappe.db.get_value(REQUEST, line.name, "*", as_dict=True), before)

	def test_only_a_system_manager_erases_from_a_request(self):
		mine = self.ask()
		manager = self.person("erase.sales.manager@example.test", "Sales Manager")
		with self.acting(manager):
			for work in (
				lambda: erasing.look(REQUEST, mine),
				lambda: erasing.erase(REQUEST, mine, "x", "ERASE"),
			):
				with self.assertRaises(frappe.PermissionError):
					work()
		self.assertEqual(frappe.db.get_value(REQUEST, mine, "customer_name"), "Kwaku Boafo")
