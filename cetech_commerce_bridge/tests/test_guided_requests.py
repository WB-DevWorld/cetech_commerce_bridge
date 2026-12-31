# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The way before the product (guided/requests.py): what is next for a request and whose turn it is.

One place decides it, and the first page's rows, the request's own page and the banner on ERPNext's
buying forms all ask it. The tests walk one request through real ERPNext records: the draft Material
Request, the Purchase Order and the Purchase Receipt. The customers, the supplier and the goods are
made up. No store is reached and nothing is sent to anyone.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_item,
	make_model,
	make_sku,
	make_user,
)
from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt
from erpnext.stock.doctype.material_request.material_request import make_purchase_order

from cetech_commerce_bridge import customer_requests as requests
from cetech_commerce_bridge import simple
from cetech_commerce_bridge.customer_requests import (
	ARRIVED,
	CLOSED,
	IN_STOCK,
	NEW,
	ON_REQUEST,
	REQUEST,
	TOLD,
	WAITS_FOR_PRODUCT,
)
from cetech_commerce_bridge.guided import addresses, bring
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.many import copies
from cetech_commerce_bridge.tests.test_customer_requests import RequestsCase, as_user

MR = "Material Request"
PO = "Purchase Order"
PR = "Purchase Receipt"
SUPPLIER = "_Bridge Path Supplier"
BUYING_PRICES = "_Bridge Path Buying"
# The sign between how many and what, as the pages write it.
X = guided.TIMES


def supplier():
	"""A made-up supplier, with the supplier group a site that was never set up lacks."""
	if not frappe.db.exists("Supplier Group", "_Bridge Suppliers"):
		frappe.get_doc({"doctype": "Supplier Group", "supplier_group_name": "_Bridge Suppliers"}).insert(
			ignore_permissions=True
		)
	if not frappe.db.exists("Supplier", SUPPLIER):
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": SUPPLIER,
				"supplier_group": "_Bridge Suppliers",
				"default_currency": erp.currency(),
				"default_price_list": buying_prices(),
			}
		).insert(ignore_permissions=True)
	return SUPPLIER


def buying_prices():
	"""A buying price list in the tests' company's own currency, so that no exchange rate is asked for."""
	if not frappe.db.exists("Price List", BUYING_PRICES):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": BUYING_PRICES,
				"buying": 1,
				"currency": erp.currency(),
			}
		).insert(ignore_permissions=True)
	return BUYING_PRICES


def pim_product(item):
	"""A PIM product whose stock item is this ERPNext Item, as a product that was checked in has."""
	group = make_group("ask_path_group", "Path details")
	note = make_attribute("ask_path_note", "Path note", group.name, "Text")
	family = make_family("ask_path_family", "Path tools", [{"attribute": note.name}])
	model = make_model("ask_path_hammer", "Claw Hammer 16oz", family.name)
	make_sku(model.name, item)
	return model


class PathCase(RequestsCase):
	def setUp(self):
		super().setUp()
		self.manager = make_user("ask.buying.manager@example.test", "Purchase Manager")
		self.manager.add_roles("Purchase User")
		# These tests count the rows of the first page. Requests that other work left on the site are
		# put aside for the length of one test, which is rolled back with everything else.
		frappe.db.sql(
			f"update `tab{REQUEST}` set status = %s where status not in %s",
			(requests.CLOSED, tuple(requests.FINISHED)),
		)

	def task(self, doc, user):
		return as_user(user, guided.next_task, self.again(doc))

	def page(self, doc, user):
		return as_user(user, guided.request, doc.name)

	def banner(self, user, doctype, name):
		return as_user(user, guided.banner, doctype, name)

	def queues(self, user):
		page = as_user(user, guided.home)
		return {group["key"]: group for group in page["groups"]}

	def submit_request(self, doc):
		"""A buyer passes the request's draft Material Request to buying."""
		request = frappe.get_doc(MR, self.again(doc).material_request)
		as_user(self.buyer, request.submit)
		return request.name

	def order(self, request, submit=True):
		"""A buyer makes the Purchase Order from the Material Request, as the form's button does."""
		# A site that was never set up keeps another currency as its own, and ERPNext prices a new
		# order in it: the order is started in the company's currency, as a site set up for it does.
		frappe.db.set_single_value("Buying Settings", "buying_price_list", buying_prices())
		started = frappe.get_doc(
			{
				"doctype": PO,
				"company": erp.COMPANY,
				"supplier": supplier(),
				"currency": erp.currency(),
				"conversion_rate": 1,
				"buying_price_list": buying_prices(),
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
			}
		)
		order = make_purchase_order(request, target_doc=started, args={"supplier": supplier()})
		order.update(
			{
				"currency": erp.currency(),
				"conversion_rate": 1,
				"buying_price_list": buying_prices(),
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
			}
		)
		order.schedule_date = frappe.utils.add_days(frappe.utils.nowdate(), 3)
		for row in order.items:
			row.rate = 10
			row.schedule_date = order.schedule_date
		as_user(self.buyer, order.insert)
		if submit:
			as_user(self.buyer, order.submit)
		return order.name

	def receipt(self, order):
		"""A storekeeper makes the draft Purchase Receipt from the Purchase Order."""
		receipt = make_purchase_receipt(order)
		as_user(self.keeper, receipt.insert)
		return receipt.name


class TestWhoseTurnItIs(PathCase):
	def test_goods_in_stock_are_for_whoever_tells_the_customer(self):
		erp.stock(self.item, self.shop, 5)
		doc = self.ask(quantity=2)
		self.assertEqual(doc.status, IN_STOCK)
		task = self.task(doc, self.seller)
		self.assertEqual(
			(task["key"], task["step"], task["state"], task["queue"]), ("tell", "told", "here", "tell")
		)
		self.assertTrue(task["mine"])
		self.assertEqual(task["title"], "Tell Ama Mensah")
		self.assertEqual(task["action"]["method"], "cetech_commerce_bridge.customer_requests.customer_told")
		self.assertEqual(task["action"]["label"], "Customer Told")
		self.assertIsNone(task["who"])
		# A buyer is told who has it, and is given nothing to press.
		task = self.task(doc, self.buyer)
		self.assertFalse(task["mine"])
		self.assertEqual(task["state"], "waiting")
		self.assertIsNone(task["action"])
		self.assertIn("Sales staff tell the customer.", task["who"])
		self.assertIn("wrote this request down", task["who"])
		# No note under the bell was written for goods that were in stock, so none is claimed.
		self.assertNotIn("bell", task["who"])

	def test_whoever_wrote_it_down_tells_the_customer_whatever_their_role(self):
		erp.stock(self.item, self.shop, 5)
		doc = self.ask(by=self.keeper, quantity=1)
		self.assertTrue(self.task(doc, self.keeper)["mine"])
		self.assertFalse(self.task(doc, self.buyer)["mine"])

	def test_a_request_walks_from_the_draft_to_the_customer(self):
		doc = self.ask(quantity=2)
		self.assertEqual(doc.status, ON_REQUEST)
		draft = doc.material_request

		# 1. The draft Material Request is a buyer's to check and pass on.
		task = self.task(doc, self.buyer)
		self.assertEqual((task["key"], task["step"], task["queue"]), ("request_draft", "ordered", "pass_on"))
		self.assertTrue(task["mine"])
		self.assertEqual(task["action"], {**task["action"], "kind": "open", "doctype": MR, "name": draft})
		self.assertEqual(task["record"], {"doctype": MR, "name": draft})
		seller = self.task(doc, self.seller)
		self.assertFalse(seller["mine"])
		self.assertIsNone(seller["action"])
		self.assertEqual(seller["who"], "A buyer checks the draft Material Request and submits it.")
		# Whoever wrote it down is told how they will know.
		self.assertIn("You get a note under the bell", seller["then"])
		self.assertFalse(self.task(doc, self.keeper)["mine"])

		# 2. Passed to buying: the goods are to be ordered, from that very Material Request.
		self.submit_request(doc)
		task = self.task(doc, self.buyer)
		self.assertEqual((task["key"], task["queue"]), ("to_order", "order"))
		self.assertEqual(
			(task["action"]["kind"], task["action"]["method"], task["action"]["name"]),
			("make", guided.MAKE_ORDER, draft),
		)
		self.assertEqual(task["action"]["label"], "Make the Purchase Order")
		self.assertEqual(task["also"][0]["label"], "Ask suppliers for prices first")

		# 3. A draft Purchase Order is checked and the order placed.
		order = self.order(draft, submit=False)
		task = self.task(doc, self.buyer)
		self.assertEqual((task["key"], task["queue"]), ("order_draft", "order"))
		self.assertEqual((task["action"]["kind"], task["action"]["name"]), ("open", order))

		# 4. On order: the storekeeper's turn, and no longer the buyer's.
		as_user(self.buyer, frappe.get_doc(PO, order).submit)
		task = self.task(doc, self.keeper)
		self.assertEqual((task["key"], task["step"], task["queue"]), ("to_receive", "came", "receive"))
		self.assertTrue(task["mine"])
		self.assertEqual(
			(task["action"]["kind"], task["action"]["method"], task["action"]["name"]),
			("make", guided.MAKE_RECEIPT, order),
		)
		self.assertIn("They are expected by", task["why"])
		buyer = self.task(doc, self.buyer)
		self.assertFalse(buyer["mine"])
		self.assertEqual(buyer["who"], "A storekeeper receives the goods when they come.")
		# A storekeeper whom ERPNext would refuse for the supplier's address gets no press: who does it.
		with patch.object(addresses, "closed", return_value=["an address"]):
			refused = self.task(doc, self.keeper)
		self.assertEqual((refused["mine"], refused["action"]), (False, None))
		self.assertEqual(refused["who"], addresses.purchase_receipt_words())

		# 5. A draft Purchase Receipt is checked before the goods count as here.
		receipt = self.receipt(order)
		task = self.task(doc, self.keeper)
		self.assertEqual(task["key"], "receipt_draft")
		self.assertEqual(
			(task["action"]["kind"], task["action"]["doctype"], task["action"]["name"]), ("open", PR, receipt)
		)

		# 6. The goods are in: sales staff tell the customer, and a note under the bell is named
		# only because it was written.
		erp.stock(self.item, self.shop, 2)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(self.again(doc).status, ARRIVED)
		task = self.task(doc, self.seller)
		self.assertEqual((task["key"], task["mine"]), ("tell", True))
		self.assertEqual(self.task(doc, self.keeper)["who"].split(".")[0], "Sales staff tell the customer")

		# 7. Told: finished for everybody, with nothing to press.
		as_user(self.seller, requests.customer_told, doc.name)
		for user in (self.seller, self.buyer, self.keeper):
			task = self.task(doc, user)
			self.assertEqual((task["key"], task["state"], task["action"]), ("finished", "done", None))

	def test_a_request_that_is_covered_follows_whatever_is_on_order_for_its_company(self):
		first = self.ask(quantity=2)
		request = self.submit_request(first)
		order = self.order(request)
		# ERPNext now says 2 are on order. A buyer orders 3 more on his own account.
		extra = frappe.get_doc(PO, order)
		self.on_order(self.shop, ordered=5)
		second = self.ask(quantity=3, customer_name="Kofi Boateng", phone="0200000001")
		self.assertEqual((second.status, frappe.utils.flt(second.added_qty)), (ON_REQUEST, 0))
		task = self.task(second, self.keeper)
		self.assertEqual((task["key"], task["record"]["name"]), ("to_receive", extra.name))

	def test_nothing_on_order_any_more_is_said_and_one_press_asks_again(self):
		doc = self.ask(quantity=2)
		request = frappe.get_doc(MR, self.submit_request(doc))
		request.update_status("Stopped")
		task = self.task(doc, self.buyer)
		self.assertEqual((task["key"], task["state"], task["queue"]), ("nothing_coming", "open", "again"))
		self.assertEqual(task["action"]["label"], "Ask for the goods again")
		self.assertIn("stopped, closed or cancelled", task["why"])

	def test_goods_that_were_sold_before_anybody_rang_are_asked_for_again(self):
		erp.stock(self.item, self.shop, 5)
		first = self.ask(quantity=3)
		second = self.ask(quantity=2, customer_name="Kofi Boateng", phone="0200000001")
		self.assertEqual([self.task(doc, self.seller)["key"] for doc in (first, second)], ["tell", "tell"])
		# A till sells two of the five: whoever asked first still finds all of theirs.
		erp.stock(self.item, self.shop, 3)
		self.assertEqual(self.task(first, self.seller)["key"], "tell")
		task = self.task(second, self.seller)
		self.assertEqual(
			(task["key"], task["step"], task["state"], task["queue"]), ("gone", "told", "blocked", "tell")
		)
		self.assertEqual(task["title"], "Look before you ring Kofi Boateng")
		self.assertIn("0 of 2 stand free", task["why"])
		self.assertEqual(
			[press["label"] for press in (task["action"], *task["also"])],
			["Ask for the goods again", "Customer Told"],
		)
		# The buyer reads it and has no press, and the one press asks for what is missing.
		self.assertIsNone(self.task(second, self.buyer)["action"])
		as_user(self.seller, bring.ask_again, second.name)
		second.reload()
		self.assertEqual((second.status, second.stock_qty), (ON_REQUEST, 2))
		self.assertTrue(second.material_request)
		with self.assertRaisesRegex(frappe.ValidationError, "are there or on their way"):
			as_user(self.seller, bring.ask_again, first.name)

	def test_a_line_an_online_shop_answers_for_waits_for_the_shop(self):
		erp.stock(self.item, self.shop, 5)
		doc = frappe.get_doc(
			{
				"doctype": REQUEST,
				"item": self.item,
				"quantity": 2,
				"company": erp.COMPANY,
				"warehouse": self.shop,
				"customers": 3,
				"request_id": "line-1",
			}
		)
		doc.flags.from_the_door = True
		doc.insert(ignore_permissions=True)
		for user in (self.seller, self.buyer, self.keeper):
			task = self.task(doc, user)
			self.assertEqual((task["key"], task["state"], task["mine"]), ("shop_tells", "waiting", False))
			self.assertIsNone(task["action"])
			self.assertEqual(task["who"], "The online shop has it now.")


class TestANewProduct(PathCase):
	def new(self):
		return self.ask(item=None, asked_for="A kettle with a whistle")

	def test_the_item_is_chosen_on_the_request_and_it_goes_on_by_itself(self):
		doc = self.new()
		self.assertEqual(doc.status, WAITS_FOR_PRODUCT)
		task = self.task(doc, self.seller)
		# A seller may not add products: no press leads to the PIM, the words say who has it, and the light
		# way out is for a product we turn out to sell already. The way itself: test_new_products.
		self.assertEqual(
			(task["key"], task["step"], task["state"], task["mine"], task["action"]),
			("product", "checked", "waiting", False, None),
		)
		self.assertEqual([way["kind"] for way in task["also"]], ["item"])
		self.assertIn("Somebody who adds products", task["who"])
		page = as_user(self.seller, guided.choose_item, doc.name, self.item)
		self.assertEqual(self.again(doc).item, self.item)
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		self.assertEqual(page["next"]["key"], "request_draft")

	def test_choosing_is_refused_with_words_when_it_cannot_be(self):
		doc = self.new()
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.seller, guided.choose_item, doc.name, "NO-SUCH-ITEM")
		self.assertIn("Choose the Item", str(refused.exception))
		off = make_item("ASK-OFF", disabled=1)
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.seller, guided.choose_item, doc.name, off.name)
		self.assertIn("is switched off in ERPNext", str(refused.exception))
		self.assertEqual(self.again(doc).status, WAITS_FOR_PRODUCT)
		# One that has its Item is not given another this way.
		placed = self.ask(quantity=1)
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.seller, guided.choose_item, placed.name, self.item)
		self.assertIn("has its Item already", str(refused.exception))

	def test_somebody_who_may_not_write_requests_changes_nothing(self):
		doc = self.new()
		editor = make_user("ask.path.editor@example.test", "PIM Editor")
		with self.assertRaises(frappe.PermissionError):
			as_user(editor, guided.choose_item, doc.name, self.item)
		with self.assertRaises(frappe.PermissionError):
			as_user(editor, guided.request, doc.name)
		self.assertIsNone(as_user(editor, guided.home))

	def test_a_request_whose_draft_was_deleted_is_checked_again(self):
		doc = self.ask(quantity=2)
		frappe.delete_doc(MR, doc.material_request)
		self.assertEqual(self.again(doc).status, NEW)
		task = self.task(doc, self.buyer)
		self.assertEqual((task["key"], task["state"], task["queue"]), ("again", "open", "again"))
		self.assertEqual(task["action"]["method"], "cetech_commerce_bridge.guided.requests.check_again")
		page = as_user(self.buyer, guided.check_again, doc.name)
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		self.assertEqual(page["next"]["key"], "request_draft")
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.buyer, guided.check_again, doc.name)
		self.assertIn('stands as "On a Material Request"', str(refused.exception))


class TestTheFirstPage(PathCase):
	def test_each_person_sees_their_own_part_and_one_row_for_one_record(self):
		erp.stock(self.item, self.stores, 3)
		told = self.ask(quantity=1, warehouse=self.stores)
		first = self.ask(quantity=2)
		second = self.ask(quantity=3, customer_name="Kofi Boateng", phone="0200000001")
		other = make_item("ASK-KETTLE", item_name="Kettle").name
		third = self.ask(quantity=1, item=other, customer_name="Esi Owusu", phone="0200000002")
		draft = first.material_request
		self.assertEqual({second.material_request, third.material_request}, {draft})

		# Sales: the customer to tell, and the three that wait for buying counted, not listed as theirs.
		page = as_user(self.seller, guided.home)
		self.assertEqual([group["key"] for group in page["groups"]], ["tell"])
		[row] = page["groups"][0]["rows"]
		self.assertEqual((row["title"], row["go"]), ("Tell Ama Mensah", "request/" + told.name))
		self.assertIn(f"1 {X} Claw Hammer", row["line"])
		self.assertEqual((page["mine"], page["waiting"]["count"]), (1, 3))

		# Buying: one row for the one draft, however many requests stand behind it.
		page = as_user(self.buyer, guided.home)
		self.assertEqual([group["key"] for group in page["groups"]], ["pass_on"])
		[row] = page["groups"][0]["rows"]
		self.assertEqual(row["title"], f"Check Material Request {draft} and pass it to buying")
		self.assertEqual(row["line"], f"5 {X} Claw Hammer, 1 {X} Kettle · for 3 customers")
		self.assertEqual((row["action"]["kind"], row["action"]["name"]), ("open", draft))
		self.assertIsNone(row["go"])
		self.assertEqual((page["mine"], page["waiting"]["count"]), (1, 1))

		# Stock: nothing yet. Once the goods are on order, they are the storekeeper's to receive.
		self.assertEqual(as_user(self.keeper, guided.home)["groups"], [])
		order = self.order(self.submit_request(first))
		queues = self.queues(self.keeper)
		self.assertEqual(list(queues), ["receive"])
		[row] = queues["receive"]["rows"]
		supplier = frappe.db.get_value("Purchase Order", order, "supplier_name")
		self.assertEqual(row["title"], f"Receive the goods from {supplier}")
		self.assertTrue(row["line"].startswith(f"Purchase Order {order} · "), row["line"])
		self.assertEqual((row["action"]["kind"], row["action"]["method"]), ("make", guided.MAKE_RECEIPT))
		self.assertEqual(self.queues(self.buyer), {})

		# The list behind a row is the same rows, in full; one for everything that is not finished.
		answer = as_user(self.keeper, guided.queue, "receive")
		self.assertEqual((answer["title"], len(answer["rows"])), ("Goods to receive for customers", 1))
		waiting = as_user(self.seller, guided.queue, "waiting")
		self.assertEqual(len(waiting["rows"]), 3)
		self.assertIn("A storekeeper receives the goods when they come.", waiting["rows"][0]["line"])
		self.assertEqual(len(as_user(self.seller, guided.queue)["rows"]), 4)

	def test_a_new_request_is_on_its_list_however_many_older_ones_wait_for_goods(self):
		"""The lists read the oldest five hundred requests that are not finished, so the next customer's
		was on nobody's list once that many waited."""
		waits = self.ask(quantity=1)
		copies(REQUEST, waits.name, 501, creation="2001-01-01")
		other = make_item("ASK-FAN", item_name="Fan").name
		erp.stock(other, self.shop, 2)
		told = self.ask(quantity=1, item=other, customer_name="Esi Owusu", phone="0200000002")
		self.assertEqual(told.status, IN_STOCK)
		page = as_user(self.seller, guided.home)
		self.assertEqual([row["title"] for row in page["groups"][0]["rows"]], ["Tell Esi Owusu"])
		self.assertEqual(page["waiting"]["count"], 502)

	def test_the_storekeeper_reads_first_what_comes_first(self):
		orders = []
		for number, days in enumerate((9, 2, 5)):
			item = make_item(f"ASK-DAY-{number}", item_name=f"Lamp {number}").name
			order = self.order(self.submit_request(self.ask(quantity=1, item=item)))
			day = frappe.utils.add_days(frappe.utils.nowdate(), days)
			frappe.db.set_value(PO, order, "schedule_date", day)
			frappe.db.set_value("Purchase Order Item", {"parent": order}, "schedule_date", day)
			orders.append(order)
		# A count that was begun stands before all of them: the goods are here.
		begun = self.receipt(orders[0])
		self.assertEqual(
			[row["about"] for row in as_user(self.keeper, guided.queue, "receive")["rows"]],
			[begun, orders[1], orders[2]],
		)

	def test_the_store_apps_first_page_carries_it(self):
		erp.stock(self.item, self.shop, 2)
		self.ask(quantity=2)
		page = as_user(self.seller, simple.home)
		self.assertEqual(page["requests"]["groups"][0]["key"], "tell")
		# The count of customers to tell stays where it was, for whoever reads it.
		self.assertEqual([group["count"] for group in page["groups"] if group["key"] == "tell"], [1])
		editor = make_user("ask.path.editor@example.test", "PIM Editor")
		self.assertIsNone(as_user(editor, simple.home)["requests"])

	def test_a_late_request_says_so(self):
		erp.stock(self.item, self.shop, 2)
		doc = self.ask(quantity=2, needed_by=frappe.utils.nowdate())
		frappe.db.set_value(REQUEST, doc.name, "needed_by", frappe.utils.add_days(frappe.utils.nowdate(), -2))
		[row] = self.queues(self.seller)["tell"]["rows"]
		self.assertIn("that day has passed", row["late"])
		self.assertIsNone(row["needed"])

	def test_a_day_that_has_not_passed_is_not_a_warning(self):
		erp.stock(self.item, self.shop, 2)
		self.ask(quantity=2, needed_by=frappe.utils.add_days(frappe.utils.nowdate(), 4))
		[row] = self.queues(self.seller)["tell"]["rows"]
		self.assertIsNone(row["late"])
		self.assertTrue(row["needed"].startswith("Needed by "))


class TestTheRequestsOwnPage(PathCase):
	def states(self, page):
		return [(step["key"], step["state"]) for step in page["steps"]]

	def test_the_page_names_the_steps_and_what_happened(self):
		doc = self.ask(quantity=2)
		page = self.page(doc, self.seller)
		self.assertEqual((page["goods"], page["for_whom"]), (f"2 {X} Claw Hammer", "for Ama Mensah"))
		self.assertEqual((page["company"], page["place"]), (erp.COMPANY, self.shop))
		self.assertEqual(
			self.states(page),
			[
				("asked", "done"),
				("checked", "done"),
				("ordered", "waiting"),
				("came", "todo"),
				("told", "todo"),
			],
		)
		ordered = page["steps"][2]
		self.assertEqual((ordered["note"], ordered["shown"]), ("Waiting for buying", True))
		# A seller may not open a Material Request: it is named and not offered as a link.
		[paper] = ordered["records"]
		self.assertEqual((paper["doctype"], paper["name"], paper["open"]), (MR, doc.material_request, False))
		self.assertIn("a draft", paper["words"])
		asked = page["steps"][0]
		self.assertIn("wrote it down on", asked["said"][0])
		self.assertIn({"label": "Phone", "value": "0200000000", "kind": "phone"}, asked["facts"])
		self.assertIn("went on Material Request", " ".join(page["steps"][1]["said"]))
		self.assertTrue(
			any("added to the draft Material Request" in note["text"] for note in page["happened"])
		)
		self.assertEqual(page["queue"], {"key": "waiting", "title": "Requests that wait for someone else"})
		self.assertTrue(page["may_close"])
		# The buyer has the same steps, with the turn being theirs.
		page = self.page(doc, self.buyer)
		self.assertEqual(self.states(page)[2], ("ordered", "here"))
		self.assertTrue(page["steps"][2]["records"][0]["open"])
		self.assertEqual(page["queue"]["key"], "pass_on")

	def test_goods_in_stock_skip_the_buying_in_words(self):
		erp.stock(self.item, self.shop, 5)
		doc = self.ask(quantity=2)
		page = self.page(doc, self.seller)
		self.assertEqual(
			[(step["state"], step["note"]) for step in page["steps"]],
			[
				("done", None),
				("done", None),
				("done", "Not needed"),
				("done", "Was in stock"),
				("here", None),
			],
		)
		as_user(self.seller, requests.customer_told, doc.name)
		page = self.page(doc, self.seller)
		self.assertTrue(page["finished"])
		self.assertEqual({step["state"] for step in page["steps"]}, {"done"})
		self.assertIn("said so on", page["next"]["why"])
		self.assertFalse(page["may_close"])
		self.assertEqual(page["queue"]["key"], "")

	def test_after_one_customer_is_told_the_page_names_the_next(self):
		erp.stock(self.item, self.shop, 5)
		first = self.ask(quantity=2)
		second = self.ask(quantity=1, customer_name="Kofi Boateng", phone="0200000001")
		self.assertIsNone(self.page(first, self.seller)["onward"])
		as_user(self.seller, requests.customer_told, first.name)
		self.assertEqual(
			self.page(first, self.seller)["onward"],
			{"title": "Tell Kofi Boateng", "go": "request/" + second.name},
		)
		# A buyer does not tell customers, so nothing is offered to them.
		self.assertIsNone(self.page(first, self.buyer)["onward"])
		as_user(self.seller, requests.customer_told, second.name)
		self.assertIsNone(self.page(second, self.seller)["onward"])

	def test_a_record_of_the_buying_says_who_made_it_only_to_who_may_open_it(self):
		doc = self.ask(quantity=2)
		[record] = self.page(doc, self.buyer)["steps"][2]["records"]
		self.assertTrue(record["open"])
		self.assertIn("made on", record["made"])
		[record] = self.page(doc, self.seller)["steps"][2]["records"]
		self.assertEqual((record["open"], record["made"]), (False, None))
		self.assertEqual(record["words"], f"Material Request {doc.material_request}: a draft")

	def test_a_closed_request_says_why_and_offers_nothing(self):
		doc = self.ask(quantity=2)
		as_user(self.seller, requests.close_without_goods, doc.name, "The customer bought elsewhere.")
		self.assertEqual(self.again(doc).status, CLOSED)
		page = self.page(doc, self.seller)
		self.assertEqual((page["next"]["key"], page["next"]["action"]), ("closed", None))
		self.assertIn("The customer bought elsewhere.", page["next"]["why"])
		self.assertEqual(
			[(step["state"], step["note"]) for step in page["steps"]][:2],
			[("done", None), ("todo", "Closed without goods")],
		)

	def test_stock_in_another_store_of_the_company_is_said_and_nothing_is_moved(self):
		erp.stock(self.item, self.stores, 4)
		doc = self.ask(quantity=2)
		self.assertEqual(doc.status, ON_REQUEST)
		moved = frappe.db.count("Stock Entry")
		said = " ".join(self.page(doc, self.keeper)["steps"][1]["said"])
		self.assertIn("Free to sell elsewhere", said)
		self.assertIn("4 at Requests Stores", said)
		self.assertEqual(frappe.db.count("Stock Entry"), moved)

	def test_the_product_is_offered_once_the_goods_are_here_to_whoever_may_open_it(self):
		model = pim_product(self.item)
		erp.stock(self.item, self.shop, 5)
		doc = self.ask(quantity=2)
		# A seller has no PIM role: nothing is offered that would end in a refusal.
		self.assertIsNone(self.page(doc, self.seller)["product"])
		self.seller.add_roles("PIM Editor")
		product = self.page(doc, self.seller)["product"]
		self.assertEqual(product["href"], "/desk/pim-home/product/" + model.name)
		self.assertEqual((product["title"], product["approved"]), ("Claw Hammer 16oz", False))


class TestTheBannerOnBuyingForms(PathCase):
	def test_a_material_request_nobody_asked_for_is_led_only_when_it_is_for_buying(self):
		moved = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Material Transfer",
				"company": erp.COMPANY,
				"transaction_date": frappe.utils.nowdate(),
				"schedule_date": frappe.utils.nowdate(),
				"items": [
					{
						"item_code": self.item,
						"qty": 4,
						"warehouse": self.shop,
						"from_warehouse": self.stores,
						"schedule_date": frappe.utils.nowdate(),
					}
				],
			}
		)
		as_user(self.keeper, moved.insert)
		self.assertIsNone(self.banner(self.keeper, MR, moved.name))
		plain = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Purchase",
				"company": erp.COMPANY,
				"transaction_date": frappe.utils.nowdate(),
				"schedule_date": frappe.utils.nowdate(),
				"items": [
					{
						"item_code": self.item,
						"qty": 4,
						"warehouse": self.shop,
						"schedule_date": frappe.utils.nowdate(),
					}
				],
			}
		)
		as_user(self.buyer, plain.insert)
		# A buyer's own request is led in the same words, without a customer named (guided/buying.py).
		banner = self.banner(self.buyer, MR, plain.name)
		self.assertEqual((banner["about"], banner["requests"]), (None, []))
		self.assertEqual(banner["task"]["action"]["label"], "Pass it to buying")
		self.assertNotIn("ustomer", banner["task"]["why"])
		self.assertIsNone(as_user(self.buyer, guided.banner, "Sales Order", "x"))

	def test_each_form_says_the_same_as_the_request(self):
		doc = self.ask(quantity=2)
		draft = doc.material_request

		# The draft: the task the request named, the customers behind it, and the way back to it.
		banner = self.banner(self.buyer, MR, draft)
		self.assertEqual(banner["station"], "request")
		self.assertEqual(banner["about"], f"1 customer waits for 2 {X} Claw Hammer.")
		self.assertEqual(
			banner["task"]["action"],
			{"kind": "submit", "label": "Pass it to buying", "does": "Submits this Material Request."},
		)
		self.assertEqual([row["go"] for row in banner["requests"]], ["request/" + doc.name])
		self.assertEqual(
			banner["return"], {"go": "request/" + doc.name, "label": "Return to the request of Ama Mensah"}
		)
		self.assertIsNone(banner["back"])

		# Submitted: order the goods, with the same press the request's page offers.
		self.submit_request(doc)
		banner = self.banner(self.buyer, MR, draft)
		self.assertEqual(
			(banner["task"]["action"]["kind"], banner["task"]["action"]["method"]),
			("make", self.task(doc, self.buyer)["action"]["method"]),
		)
		self.assertEqual(banner["task"]["also"][0]["method"], guided.MAKE_QUOTATION)

		# A new Purchase Order that is not saved yet is described from what the page sends.
		banner = as_user(
			self.buyer,
			guided.banner,
			PO,
			None,
			erp.COMPANY,
			frappe.as_json([{"item_code": self.item, "warehouse": self.shop, "material_request": draft}]),
		)
		self.assertEqual(banner["task"]["action"]["kind"], "save")
		self.assertEqual(banner["back"]["label"], f"Back to Material Request {draft}")
		self.assertEqual(banner["return"]["go"], "request/" + doc.name)

		order = self.order(draft, submit=False)
		banner = self.banner(self.buyer, PO, order)
		self.assertEqual(
			(banner["station"], banner["task"]["action"]["label"]), ("request", "Place the order")
		)

		# On order: receiving is the station, and the storekeeper's press makes the receipt.
		as_user(self.buyer, frappe.get_doc(PO, order).submit)
		banner = self.banner(self.keeper, PO, order)
		self.assertEqual(banner["station"], "receiving")
		self.assertEqual(
			(banner["task"]["action"]["kind"], banner["task"]["action"]["method"]),
			("make", guided.MAKE_RECEIPT),
		)

		receipt = self.receipt(order)
		banner = self.banner(self.keeper, PR, receipt)
		self.assertEqual(banner["task"]["action"]["label"], "Put the goods into stock")
		self.assertEqual(len(banner["task"]["help"]), 5)
		self.assertTrue(banner["task"]["help"][-1].endswith("can go under Attachments."))
		self.assertIn("Rejected Quantity", " ".join(banner["task"]["help"]))
		self.assertEqual(banner["back"]["label"], f"Back to Purchase Order {order}")
		self.assertEqual(banner["return"]["go"], "request/" + doc.name)
		self.assertIn("within about a minute", banner["task"]["why"])

	def test_several_requests_behind_a_form_return_to_their_list(self):
		first = self.ask(quantity=2)
		self.ask(quantity=3, customer_name="Kofi Boateng", phone="0200000001")
		banner = self.banner(self.buyer, MR, first.material_request)
		self.assertEqual(banner["about"], f"2 customers wait for 5 {X} Claw Hammer.")
		self.assertEqual(len(banner["requests"]), 2)
		self.assertEqual(
			banner["return"],
			{"go": "requests/pass_on", "label": "Return to Material Requests to check for customers"},
		)

	def test_a_request_stands_behind_its_own_records_and_no_others(self):
		first = self.ask(quantity=2)
		request = self.submit_request(first)
		# The first Material Request is with buying, so the next customer's goods go on a new draft.
		second = self.ask(quantity=3, customer_name="Kofi Boateng", phone="0200000001")
		self.assertNotEqual(second.material_request, request)
		banner = self.banner(self.buyer, MR, request)
		self.assertEqual([row["name"] for row in banner["requests"]], [first.name])
		self.assertEqual(banner["about"], f"1 customer waits for 2 {X} Claw Hammer.")
		order = self.order(request)
		banner = self.banner(self.keeper, PO, order)
		self.assertEqual([row["name"] for row in banner["requests"]], [first.name])
		banner = self.banner(self.keeper, PR, self.receipt(order))
		self.assertEqual([row["name"] for row in banner["requests"]], [first.name])
		banner = self.banner(self.buyer, MR, second.material_request)
		self.assertEqual([row["name"] for row in banner["requests"]], [second.name])

	def test_a_form_names_its_customer_behind_a_hundred_older_requests_for_the_same_goods(self):
		first = self.ask(quantity=2)
		self.submit_request(first)
		copies(REQUEST, first.name, 101, creation="2001-01-01")
		second = self.ask(quantity=3, customer_name="Kofi Boateng", phone="0200000001")
		banner = self.banner(self.buyer, MR, second.material_request)
		self.assertEqual([row["name"] for row in banner["requests"]], [second.name])

	def test_a_request_covered_by_what_is_coming_stands_behind_the_record_that_brings_it(self):
		# Ten are asked for by hand before any customer asks: the customer's two are covered by them.
		by_hand = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Purchase",
				"company": erp.COMPANY,
				"schedule_date": frappe.utils.add_days(frappe.utils.nowdate(), 3),
				"items": [
					{
						"item_code": self.item,
						"qty": 10,
						"warehouse": self.shop,
						"schedule_date": frappe.utils.add_days(frappe.utils.nowdate(), 3),
					}
				],
			}
		)
		as_user(self.buyer, by_hand.insert)
		as_user(self.buyer, by_hand.submit)
		doc = self.ask(quantity=2)
		self.assertEqual((doc.status, doc.material_request), (ON_REQUEST, None))
		banner = self.banner(self.buyer, MR, by_hand.name)
		self.assertEqual([row["name"] for row in banner["requests"]], [doc.name])
		self.assertEqual(banner["task"]["action"]["label"], "Make the Purchase Order")
		# Eight are left of the ten, so the next customer's eleven add only three: whoever buys reads
		# three, on their first page and on the form, and not the eleven that this customer waits for.
		second = self.ask(quantity=11, customer_name="Kofi Boateng", phone="0200000001")
		self.assertEqual(second.added_qty, 3)
		rows = [row for group in as_user(self.buyer, guided.home)["groups"] for row in group["rows"]]
		[row] = [row for row in rows if row["about"] == second.material_request]
		self.assertEqual(row["line"], f"3 {X} Claw Hammer · for 1 customer")
		self.assertEqual(
			self.banner(self.buyer, MR, second.material_request)["about"],
			f"1 customer waits for 11 {X} Claw Hammer. Only 3 {X} Claw Hammer had to be asked for here: "
			"the rest was already asked for or on order.",
		)
		# Once it is with buying, three stay three, and the first customer, whose goods come with the ten,
		# is not named there. The ten are for both.
		request = self.submit_request(second)
		self.assertEqual(
			self.banner(self.buyer, MR, request)["about"],
			f"1 customer waits for 11 {X} Claw Hammer. Only 3 {X} Claw Hammer had to be asked for here: "
			"the rest was already asked for or on order.",
		)
		self.assertEqual(
			self.banner(self.buyer, MR, by_hand.name)["about"],
			f"2 customers wait for 13 {X} Claw Hammer.",
		)
		# The three are ordered first: the first customer's page still waits for the ten to be ordered.
		self.order(request)
		self.assertEqual(self.task(doc, self.buyer)["key"], "to_order")
		self.assertEqual(self.task(second, self.buyer)["key"], "to_receive")

	def test_a_person_who_may_not_do_the_step_is_told_who_does(self):
		doc = self.ask(quantity=2)
		# Stock staff may submit a Material Request in ERPNext. The banner still says whose task it
		# is, as the request's own page does: both ask the same table.
		banner = self.banner(self.keeper, MR, doc.material_request)
		self.assertFalse(banner["task"]["mine"])
		self.assertIsNone(banner["task"]["action"])
		self.assertEqual(banner["task"]["who"], self.task(doc, self.keeper)["who"])
		self.assertIn("Nothing for you to do here", banner["task"]["then"])
		order = self.order(self.submit_request(doc), submit=False)
		banner = self.banner(self.keeper, PO, order)
		self.assertFalse(banner["task"]["mine"])
		self.assertIsNone(banner["task"]["action"])
		self.assertEqual(banner["task"]["who"], "A buyer checks the draft Purchase Order and submits it.")

	def test_a_purchase_receipt_nobody_asked_for_still_says_how_to_count(self):
		banner = as_user(
			self.keeper,
			guided.banner,
			PR,
			None,
			erp.COMPANY,
			frappe.as_json([{"item_code": self.item, "warehouse": self.shop}]),
		)
		self.assertEqual((banner["station"], banner["requests"], banner["about"]), ("receiving", [], None))
		self.assertEqual(banner["task"]["action"]["label"], "Save the count")
		self.assertEqual(banner["return"], {"go": "", "label": "Return to Orders and Shops"})


class TestReceivingEndsAtTheProduct(PathCase):
	"""What a submitted Purchase Receipt offers, asked of the part that decides it: making and
	submitting a real receipt needs a company's stock accounts, which is ERPNext's own business."""

	def form(self):
		return frappe._dict(
			doctype=PR,
			name="PR-1",
			new=False,
			docstatus=1,
			company=erp.COMPANY,
			rows=[frappe._dict(item_code=self.item, warehouse=self.shop)],
		)

	def product(self, approved=False):
		model = pim_product(self.item)
		if approved:
			frappe.db.set_value("PIM Product Model", model.name, "editorial_state", "Approved")
		return model.name

	def test_an_unfinished_product_is_the_one_way_on(self):
		name = self.product()
		self.keeper.add_roles("PIM Editor")
		task = as_user(self.keeper, guided._to_the_product, self.form(), [])
		self.assertEqual(task["title"], "Next: prepare the product")
		self.assertEqual(
			(task["action"]["kind"], task["action"]["href"]), ("link", "/desk/pim-home/product/" + name)
		)
		self.assertEqual(task["action"]["label"], "Go on to the product: Claw Hammer 16oz")

	def test_goods_with_no_product_start_from_photos(self):
		self.keeper.add_roles("PIM Editor")
		task = as_user(self.keeper, guided._to_the_product, self.form(), [])
		self.assertEqual(
			(task["action"]["href"], task["action"]["label"]),
			("/desk/pim-home/photos", "Start the product from photos"),
		)
		self.assertIn("Claw Hammer has no product page yet", task["why"])

	def test_a_storekeeper_without_the_pim_is_told_who_goes_on(self):
		self.product()
		task = as_user(self.keeper, guided._to_the_product, self.form(), [])
		self.assertEqual((task["title"], task["action"]), ("Receiving is finished", None))
		self.assertEqual(task["who"], "Somebody with the PIM Editor role prepares the product next.")
		# The product's own name is not given to somebody who may not read it.
		self.assertNotIn("16oz", task["why"])
		# Everything that is unfinished is named, not only the first.
		both = self.form()
		both.rows.append(
			frappe._dict(item_code=make_item("ASK-WEDGE", item_name="Wooden Wedge").name, warehouse=self.shop)
		)
		task = as_user(self.keeper, guided._to_the_product, both, [])
		self.assertRegex(
			task["why"],
			"Still to be prepared for the shops: (Claw Hammer, Wooden Wedge|Wooden Wedge, Claw Hammer)",
		)

	def test_a_product_that_is_approved_needs_nothing_more(self):
		self.product(approved=True)
		# Also for somebody who may not open the PIM: nobody is said to have work with it.
		task = as_user(self.keeper, guided._to_the_product, self.form(), [])
		self.assertEqual((task["action"], task["who"]), (None, None))
		self.assertIn("prepared already", task["why"])
		self.keeper.add_roles("PIM Editor")
		task = as_user(self.keeper, guided._to_the_product, self.form(), [])
		self.assertEqual((task["title"], task["action"], task["who"]), ("Receiving is finished", None, None))
		self.assertIn("prepared already", task["why"])
