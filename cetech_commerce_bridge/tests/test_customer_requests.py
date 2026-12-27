# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer asks for something we do not have (customer_requests.py, docs/CUSTOMER_REQUESTS.md).

The customers, the goods and the shop are made up. No store is reached and nothing is sent to anyone.
"""

import json
from pathlib import Path
from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import (
	add_item_conversion,
	ensure_uom,
	make_instance,
	make_item,
	make_system,
	make_user,
)
from frappe.utils import add_days, getdate, nowdate

from cetech_commerce_bridge import customer_requests as requests
from cetech_commerce_bridge import hooks, simple
from cetech_commerce_bridge.commerce_bridge.report.what_customers_asked_for import what_customers_asked_for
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
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import SECOND, SECOND_ABBR, second_company
from cetech_commerce_bridge.tests.test_sales_channel import sales_channel

CONNECTION = "Bridge Store Connection"
MR = "Material Request"
FOLDER = Path(requests.__file__).parent / "commerce_bridge" / "doctype" / "bridge_customer_request"


def as_user(user, work, *args, **kwargs):
	frappe.set_user(user.name)
	try:
		return work(*args, **kwargs)
	finally:
		frappe.set_user("Administrator")


class RequestsCase(PIMTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Two companies and their charts of accounts take seconds to make: made once, and kept.
		erp.test_company()
		second_company()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.shop = erp.warehouse("Requests Shop")
		self.stores = erp.warehouse("Requests Stores")
		self.item = make_item("ASK-HAMMER", item_name="Claw Hammer").name
		self.seller = make_user("ask.seller@example.test", "Sales User")
		self.keeper = make_user("ask.keeper@example.test", "Stock User")
		self.buyer = make_user("ask.buyer@example.test", "Purchase User")
		frappe.cache.delete_value(requests.ARRIVALS)

	def ask(self, by=None, **values):
		"""A request as a staff member writes it down. Returns the saved record, read again."""
		doc = frappe.get_doc(
			{
				"doctype": REQUEST,
				"customer_name": "Ama Mensah",
				"phone": "0200000000",
				"item": self.item,
				"quantity": 2,
				"company": erp.COMPANY,
				"warehouse": self.shop,
				**values,
			}
		)
		as_user(by or self.seller, doc.insert)
		return frappe.get_doc(REQUEST, doc.name)

	def again(self, doc):
		return frappe.get_doc(REQUEST, doc.name)

	def drafts(self, company=None):
		return frappe.get_all(
			MR,
			filters={"company": company or erp.COMPANY, "docstatus": 0, "material_request_type": "Purchase"},
			pluck="name",
		)

	def rows(self, name):
		return sorted(
			(row.item_code, row.warehouse, row.qty)
			for row in frappe.get_all(
				"Material Request Item",
				filters={"parent": name},
				fields=["item_code", "warehouse", "qty"],
			)
		)

	def words(self, doc):
		return " ".join(
			frappe.get_all(
				"Comment",
				filters={"reference_doctype": doc.doctype, "reference_name": doc.name},
				pluck="content",
				order_by="creation asc",
			)
		)

	def on_order(self, warehouse, ordered=0, asked=0, item=None):
		"""What ERPNext's Bin says is on order and asked for, as a Purchase Order and a submitted
		Material Request would leave it."""
		frappe.db.set_value(
			"Bin",
			erp.stock(item or self.item, warehouse, 0),
			{"ordered_qty": ordered, "indented_qty": asked},
		)


class TestInStockAlready(RequestsCase):
	def test_goods_in_the_shop_need_no_material_request(self):
		erp.stock(self.item, self.shop, 5, reserved=1)
		doc = self.ask(quantity=4)
		self.assertEqual(doc.status, IN_STOCK)
		self.assertFalse(doc.material_request)
		self.assertEqual(self.drafts(), [])
		self.assertIn("No Material Request was needed", self.words(doc))

	def test_what_a_sales_order_holds_and_goods_in_another_store_do_not_count(self):
		erp.stock(self.item, self.shop, 5, reserved=4)
		erp.stock(self.item, self.stores, 50)
		doc = self.ask(quantity=2)
		self.assertEqual(doc.status, ON_REQUEST)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])

	def test_what_stands_ready_for_one_customer_is_not_promised_to_the_next(self):
		erp.stock(self.item, self.shop, 3)
		first = self.ask(quantity=2)
		second = self.ask(quantity=2, customer_name="Kofi Boateng")
		self.assertEqual((first.status, second.status), (IN_STOCK, ON_REQUEST))
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 2)])
		# One piece is still free for somebody who asks for one.
		self.assertEqual(self.ask(quantity=1, customer_name="Esi Owusu").status, IN_STOCK)

	def test_where_it_is_shows_this_company_s_shops_and_stores_only(self):
		erp.stock(self.item, self.shop, 0)
		erp.stock(self.item, self.stores, 3)
		erp.stock(self.item, f"Medusa Other - {SECOND_ABBR}", 40)
		group = frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": "Requests Group",
				"company": erp.COMPANY,
				"is_group": 1,
			}
		).insert(ignore_permissions=True)
		turned_down = erp.warehouse("Requests Turned Down")
		frappe.db.set_value("Warehouse", turned_down, "is_rejected_warehouse", 1)
		erp.stock(self.item, turned_down, 9)
		found = {
			row["warehouse"]: row
			for row in as_user(self.seller, requests.where_is_it, self.item, erp.COMPANY)
		}
		self.assertEqual((found[self.stores]["pieces"], found[self.shop]["pieces"]), (3, 0))
		self.assertEqual(found[self.stores]["title"], "Requests Stores")
		self.assertNotIn(group.name, found)
		self.assertNotIn(turned_down, found)
		self.assertNotIn(f"Medusa Other - {SECOND_ABBR}", found)
		# Goods that nobody has checked yet are named as that, and not as free to sell.
		self.assertIsNone(found[self.stores]["wait"])
		if not frappe.db.exists("Warehouse Type", "Receiving"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Receiving"}).insert(ignore_permissions=True)
		frappe.db.set_value("Warehouse", self.stores, "warehouse_type", "Receiving")
		found = {row["warehouse"]: row for row in requests.where_is_it(self.item, erp.COMPANY)}
		self.assertEqual((found[self.stores]["pieces"], found[self.stores]["wait"]), (3, "check"))
		# What stands ready for a customer who has not been told is not free.
		erp.stock(self.item, self.shop, 2)
		self.ask(quantity=2)
		found = {row["warehouse"]: row["pieces"] for row in requests.where_is_it(self.item, erp.COMPANY)}
		self.assertEqual(found[self.shop], 0)

	def test_somebody_without_the_right_is_not_told_where_it_is(self):
		editor = make_user("ask.editor@example.test", "PIM Editor")
		with self.assertRaises(frappe.PermissionError):
			as_user(editor, requests.where_is_it, self.item, erp.COMPANY)
		with self.assertRaises(frappe.PermissionError):
			as_user(editor, requests.already_asked_for, self.item, erp.COMPANY)


class TestKnownProductNotInStock(RequestsCase):
	def test_two_customers_and_two_shops_share_one_draft_and_each_adds_once(self):
		first = self.ask(quantity=2)
		second = self.ask(quantity=3, customer_name="Kofi Boateng", by=self.keeper)
		third = self.ask(quantity=4, customer_name="Esi Owusu", warehouse=self.stores, by=self.buyer)
		[draft] = self.drafts()
		self.assertEqual({first.material_request, second.material_request, third.material_request}, {draft})
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 5), (self.item, self.stores, 4)])
		self.assertEqual((first.added_qty, second.added_qty, third.added_qty), (2, 3, 4))
		request = frappe.get_doc(MR, draft)
		self.assertEqual((request.docstatus, request.material_request_type), (0, "Purchase"))
		self.assertEqual(request.company, erp.COMPANY)
		self.assertIn(first.name, self.words(request))
		self.assertNotIn("Ama Mensah", self.words(request))
		self.assertIn("A buyer checks it and submits it", self.words(first))
		# Saving a placed request again adds nothing.
		first.note = "Will pay cash"
		as_user(self.seller, first.save)
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 5), (self.item, self.stores, 4)])

	def test_each_company_has_its_own_draft(self):
		mine = self.ask()
		theirs = self.ask(company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}")
		self.assertNotEqual(mine.material_request, theirs.material_request)
		self.assertEqual(frappe.db.get_value(MR, theirs.material_request, "company"), SECOND)

	def test_nothing_is_added_when_an_order_already_covers_it(self):
		self.on_order(self.stores, ordered=5)
		doc = self.ask(quantity=2)
		self.assertEqual((doc.status, doc.added_qty), (ON_REQUEST, 0))
		self.assertFalse(doc.material_request)
		self.assertEqual(self.drafts(), [])
		self.assertIn("Covered by what is already asked for or on order", self.words(doc))
		# The order covers the next customer in part: only the rest is added.
		second = self.ask(quantity=4, customer_name="Kofi Boateng")
		self.assertEqual(second.added_qty, 1)
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 1)])
		self.assertIn("The other 3 are covered", self.words(second))
		# And nothing of another company's order counts.
		theirs = self.ask(company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}")
		self.assertEqual(theirs.added_qty, 2)

	def test_a_buyer_s_own_submitted_material_request_covers_it_and_is_named(self):
		own = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Purchase",
				"company": erp.COMPANY,
				"transaction_date": nowdate(),
				"schedule_date": nowdate(),
				"items": [
					{
						"item_code": self.item,
						"qty": 10,
						"warehouse": self.shop,
						"schedule_date": nowdate(),
					}
				],
			}
		).insert(ignore_permissions=True)
		# A buyer's draft covers nothing: ERPNext does not count it as asked for.
		first = self.ask(quantity=2)
		self.assertEqual(first.added_qty, 2)
		own.submit()
		second = self.ask(quantity=3, customer_name="Kofi Boateng")
		self.assertEqual((second.status, second.added_qty), (ON_REQUEST, 0))
		self.assertEqual(second.covered_by, f"Material Request {own.name}")
		# Only its number is kept: a buyer's own record is not linked, and stays his to change.
		self.assertNotEqual(second.material_request, own.name)
		self.assertEqual(self.rows(own.name), [(self.item, self.shop, 10)])

	def test_goods_that_came_in_elsewhere_are_not_asked_for_a_second_time(self):
		first = self.ask(quantity=2)
		frappe.get_doc(MR, first.material_request).submit()
		# Ordered, and received at another warehouse: ERPNext no longer says they are on the way.
		self.on_order(self.shop, asked=0)
		second = self.ask(quantity=1, customer_name="Kofi Boateng")
		self.assertEqual(second.added_qty, 1)
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 1)])

	def test_the_earliest_day_a_customer_named_goes_on_the_row(self):
		soon, later = add_days(nowdate(), 4), add_days(nowdate(), 20)
		first = self.ask()
		row = frappe.get_all(
			"Material Request Item", filters={"parent": first.material_request}, fields=["schedule_date"]
		)[0]
		self.assertEqual(row.schedule_date, getdate(nowdate()), "ERPNext's default: no lead time")
		self.ask(needed_by=later, customer_name="Kofi Boateng")
		self.ask(needed_by=soon, customer_name="Esi Owusu")
		self.ask(customer_name="Yaw Darko")
		row = frappe.get_all(
			"Material Request Item", filters={"parent": first.material_request}, fields=["schedule_date"]
		)[0]
		self.assertEqual(row.schedule_date, getdate(soon))
		self.assertEqual(frappe.db.get_value(MR, first.material_request, "schedule_date"), getdate(soon))
		with self.assertRaises(frappe.ValidationError):
			self.ask(needed_by=add_days(nowdate(), -1))

	def test_a_request_in_boxes_is_counted_in_single_pieces(self):
		box = ensure_uom("Ask Box")
		add_item_conversion(self.item, box, 12)
		doc = self.ask(quantity=2, uom=box)
		self.assertEqual(doc.stock_qty, 24)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 24)])
		with self.assertRaises(frappe.ValidationError):
			self.ask(quantity=1, uom=ensure_uom("Ask Drum"))

	def test_after_the_draft_is_submitted_the_next_request_starts_a_new_one(self):
		first = self.ask(quantity=2)
		submitted = frappe.get_doc(MR, first.material_request)
		submitted.submit()
		second = self.ask(quantity=3, customer_name="Kofi Boateng")
		self.assertNotEqual(second.material_request, submitted.name)
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 3)])
		self.assertEqual(self.rows(submitted.name), [(self.item, self.shop, 2)])
		self.assertEqual(frappe.db.get_value(MR, submitted.name, "docstatus"), 1)

	def test_what_erpnext_says_in_passing_of_the_draft_is_not_shown_to_sales(self):
		def saved():
			frappe.msgprint("Before the save", alert=True)
			requests._as_the_store_app(
				lambda: (
					frappe.msgprint("Item rates have been updated", alert=True),
					frappe.msgprint("Read this"),
				)
			)
			return [row["message"] for row in frappe.local.message_log]

		frappe.clear_messages()
		self.assertEqual(as_user(self.seller, saved), ["Before the save", "Read this"])
		frappe.clear_messages()
		# A refusal keeps its words, and the person is back at the screen.
		with self.assertRaises(frappe.ValidationError):
			as_user(self.seller, requests._as_the_store_app, lambda: frappe.throw("No such warehouse"))
		self.assertEqual([row["message"] for row in frappe.local.message_log], ["No such warehouse"])
		frappe.clear_messages()

	def test_a_request_erpnext_refuses_is_kept_and_says_why(self):
		with patch(
			"erpnext.stock.doctype.material_request.material_request.MaterialRequest.validate",
			side_effect=frappe.ValidationError("Not a purchase item."),
		):
			doc = self.ask()
		self.assertEqual(doc.status, NEW)
		self.assertFalse(doc.material_request)
		self.assertIn("Not a purchase item.", self.words(doc))
		self.assertEqual(self.drafts(), [])
		# Saved again once it is put right, it goes on the draft.
		as_user(self.seller, doc.save)
		self.assertEqual(self.again(doc).status, ON_REQUEST)

	def test_a_draft_made_here_can_be_deleted_and_its_requests_say_so(self):
		doc = self.ask()
		as_user(self.buyer, frappe.delete_doc, MR, doc.material_request)
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.material_request, doc.added_qty), (NEW, None, 0))
		self.assertIn("no longer asked for", self.words(doc))
		as_user(self.seller, doc.save)
		self.assertEqual(self.again(doc).status, ON_REQUEST)

	def test_what_cannot_be_asked_for_is_refused_in_plain_words(self):
		for values, said in (
			({"phone": None}, "phone number or email"),
			({"email": "not-an-email"}, "email address"),
			({"item": None}, "what the customer asked for"),
			({"quantity": 0}, "more than nought"),
			({"warehouse": f"Medusa Other - {SECOND_ABBR}"}, "is not a shop or store of"),
		):
			with self.assertRaises(frappe.ValidationError) as refused:
				self.ask(**values)
			self.assertIn(said, str(refused.exception), values)
		frappe.db.set_value("Item", self.item, "disabled", 1)
		with self.assertRaises(frappe.ValidationError):
			self.ask()

	def test_half_a_piece_is_refused_only_where_the_unit_is_counted_whole(self):
		# ERPNext's tick Must be Whole Number on the stock unit decides. The test makes its own two
		# units: what a site holds for a shared one such as "Nos" depends on who made it first.
		# ERPNext's own list ticks it; a test of another app that makes the unit itself, and keeps
		# it, does not, and then one and a half "Nos" is rightly taken.
		piece, metre = ensure_uom("Ask Whole Piece"), ensure_uom("Ask Metre")
		frappe.db.set_value("UOM", piece, "must_be_whole_number", 1)
		frappe.db.set_value("UOM", metre, "must_be_whole_number", 0)
		nail = make_item("ASK-NAIL", item_name="Roofing Nail", stock_uom=piece).name
		rope = make_item("ASK-ROPE", item_name="Rope", stock_uom=metre).name
		with self.assertRaises(frappe.ValidationError) as refused:
			self.ask(item=nail, quantity=1.5)
		self.assertIn(f"counted in whole {piece}", str(refused.exception))
		self.assertEqual(self.drafts(), [])
		doc = self.ask(item=rope, quantity=1.5)
		self.assertEqual((doc.status, doc.stock_qty), (ON_REQUEST, 1.5))
		self.assertEqual(self.rows(doc.material_request), [(rope, self.shop, 1.5)])

	def test_what_is_asked_for_cannot_change_once_it_is_on_a_material_request(self):
		doc = self.ask()
		doc.quantity = 20
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.seller, doc.save)
		self.assertIn("Close Without Goods", str(refused.exception))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])


class TestNewProduct(RequestsCase):
	def test_a_product_we_do_not_have_waits_then_joins_when_its_item_is_put_on(self):
		doc = self.ask(item=None, asked_for="A cordless drill, 18 volts, with two batteries")
		self.assertEqual(doc.status, WAITS_FOR_PRODUCT)
		self.assertEqual(self.drafts(), [])
		doc.note = "Asked again on Tuesday"
		as_user(self.seller, doc.save)
		self.assertEqual(self.again(doc).status, WAITS_FOR_PRODUCT)
		doc = self.again(doc)
		doc.item = make_item("ASK-DRILL", item_name="Cordless Drill").name
		as_user(self.keeper, doc.save)
		doc = self.again(doc)
		self.assertEqual(doc.status, ON_REQUEST)
		self.assertEqual(self.rows(doc.material_request), [("ASK-DRILL", self.shop, 2)])

	def test_an_item_put_on_that_is_in_stock_needs_no_material_request(self):
		doc = self.ask(item=None, asked_for="A cordless drill")
		drill = make_item("ASK-DRILL-2", item_name="Cordless Drill").name
		erp.stock(drill, self.shop, 6)
		doc.item = drill
		as_user(self.seller, doc.save)
		self.assertEqual(self.again(doc).status, IN_STOCK)

	def test_the_form_says_what_happens_with_a_product_that_is_new_to_us(self):
		fields = {
			row["fieldname"]: row
			for row in json.loads((FOLDER / "bridge_customer_request.json").read_text())["fields"]
		}
		hint = fields["new_product_hint"]
		self.assertIn("this request goes on by itself", hint["options"])
		self.assertEqual(hint["depends_on"], "eval:!doc.item && !doc.new_product")
		self.assertEqual(fields["asked_for"]["mandatory_depends_on"], "eval:!doc.item")


class TestArrival(RequestsCase):
	def notes(self, user):
		return frappe.get_all(
			"Notification Log",
			filters={"for_user": user.name, "document_type": REQUEST},
			fields=["subject", "document_name"],
		)

	def test_the_oldest_request_is_marked_first_as_far_as_the_goods_reach(self):
		first = self.ask(quantity=2)
		second = self.ask(quantity=3, customer_name="Kofi Boateng", by=self.keeper)
		third = self.ask(quantity=1, customer_name="Esi Owusu")
		erp.stock(self.item, self.shop, 3)
		marked = requests.mark_arrived(self.item, self.shop)
		# Two for the first; three do not reach for the second; one is left for the third.
		self.assertEqual(marked, [first.name, third.name])
		self.assertEqual(
			[self.again(doc).status for doc in (first, second, third)], [ARRIVED, ON_REQUEST, ARRIVED]
		)
		[note] = self.notes(self.seller)[-1:]
		self.assertIn("Tell the customer", note.subject)
		self.assertEqual(self.notes(self.keeper), [])
		# What stands ready for the two is not counted again when more comes in.
		erp.stock(self.item, self.shop, 5)
		self.assertEqual(requests.mark_arrived(self.item, self.shop), [])
		erp.stock(self.item, self.shop, 6)
		self.assertEqual(requests.mark_arrived(self.item, self.shop), [second.name])
		self.assertEqual(len(self.notes(self.keeper)), 1)

	def test_goods_in_another_warehouse_do_not_count(self):
		doc = self.ask(quantity=2)
		erp.stock(self.item, self.stores, 10)
		requests.on_stock_ledger_entry(
			frappe._dict(item_code=self.item, warehouse=self.stores, actual_qty=10)
		)
		self.assertEqual(requests.look_at_arrivals(commit=False), [])
		self.assertEqual(requests.look_at_all_waiting(commit=False), [])
		self.assertEqual(self.again(doc).status, ON_REQUEST)

	def test_a_real_receipt_is_noted_and_the_round_of_every_minute_marks_it(self):
		doc = self.ask(quantity=2)
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"company": erp.COMPANY,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"items": [
					{
						"item_code": self.item,
						"qty": 2,
						"t_warehouse": self.shop,
						"basic_rate": 10,
						"allow_zero_valuation_rate": 1,
					}
				],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()
		# Posting the goods changed nothing yet: the round does the work.
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		self.assertEqual(requests.look_at_arrivals(commit=False), [doc.name])
		self.assertEqual(self.again(doc).status, ARRIVED)
		self.assertEqual(requests.look_at_arrivals(commit=False), [])

	def test_goods_going_out_are_not_noted_and_a_lost_note_is_found_within_the_hour(self):
		doc = self.ask(quantity=2)
		requests.on_stock_ledger_entry(frappe._dict(item_code=self.item, warehouse=self.shop, actual_qty=-4))
		self.assertFalse(frappe.cache.smembers(requests.ARRIVALS))
		with patch.object(frappe.cache, "sadd", side_effect=ConnectionError("no cache")):
			requests.on_stock_ledger_entry(
				frappe._dict(item_code=self.item, warehouse=self.shop, actual_qty=2)
			)
		erp.stock(self.item, self.shop, 2)
		self.assertEqual(requests.look_at_arrivals(commit=False), [])
		self.assertEqual(requests.look_at_all_waiting(commit=False), [doc.name])

	def test_the_rounds_are_timed_and_the_note_stands_beside_the_stock_figures_note(self):
		noted = hooks.doc_events["Stock Ledger Entry"]["on_submit"]
		self.assertIn("cetech_commerce_bridge.woocommerce.stock.on_stock_ledger_entry", noted)
		self.assertIn("cetech_commerce_bridge.customer_requests.on_stock_ledger_entry", noted)
		self.assertIn(
			"cetech_commerce_bridge.customer_requests.look_at_arrivals",
			hooks.scheduler_events["cron"]["* * * * *"],
		)
		self.assertIn(
			"cetech_commerce_bridge.customer_requests.look_at_all_waiting", hooks.scheduler_events["hourly"]
		)


class TestGoodsBoughtWithoutTheirMaterialRequest(RequestsCase):
	"""Goods on a submitted Material Request are bought at the market with a cash bill, which cannot name
	it: they come in, and ERPNext goes on saying that they are asked for (the walk of 26 Dec 2026)."""

	def bought_for_cash(self, pieces, warehouse=None):
		"""Goods that come in with no word of a Material Request, as a Purchase Invoice with Update Stock
		leaves the stock: here a Material Receipt, which leaves it the same way."""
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
						"t_warehouse": warehouse or self.shop,
						"basic_rate": 10,
						"allow_zero_valuation_rate": 1,
					}
				],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()
		return requests.look_at_arrivals(commit=False)

	def asked_for(self, doc):
		"""A request whose Material Request a buyer has submitted. Returns the Material Request."""
		request = frappe.get_doc(MR, doc.material_request)
		as_user(self.buyer, request.submit)
		return request

	def said_on(self, request):
		return frappe.get_all(
			"Comment",
			filters={"reference_doctype": MR, "reference_name": request.name, "comment_type": "Comment"},
			pluck="content",
			order_by="creation asc",
		)

	def test_they_no_longer_count_as_coming_and_the_next_customer_s_goods_are_all_asked_for(self):
		first = self.ask(quantity=6)
		request = self.asked_for(first)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 6)
		self.assertEqual(self.bought_for_cash(9), [first.name])
		# The Material Request is as it was, and ERPNext still says that its six are asked for.
		self.assertEqual(frappe.db.get_value(MR, request.name, ["docstatus", "status"]), (1, "Pending"))
		self.assertEqual(
			frappe.db.get_value("Bin", {"item_code": self.item, "warehouse": self.shop}, "indented_qty"), 6
		)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 0)
		# Ten wanted, three free on the shelf: all ten are asked for, not four.
		second = self.ask(quantity=10, customer_name="Kofi Boateng")
		self.assertEqual((second.status, second.added_qty, second.covered_by), (ON_REQUEST, 10, None))
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 10)])
		self.assertNotEqual(second.material_request, request.name)
		self.assertEqual(
			as_user(self.seller, requests.already_asked_for, self.item, erp.COMPANY)["coming"], 0
		)

	def test_the_material_request_says_so_once_and_what_a_person_can_do(self):
		first = self.ask(quantity=6)
		request = self.asked_for(first)
		before = frappe.db.get_value(MR, request.name, "modified")
		self.bought_for_cash(6)
		[said] = [words for words in self.said_on(request) if "without this Material Request" in words]
		self.assertIn(first.name, said)
		self.assertIn("6 of", said)
		self.assertIn("stop it", said)
		# Told, and looked at again by every later round: still said once, and still not coming.
		as_user(self.seller, requests.customer_told, first.name)
		requests.look_at_all_waiting(commit=False)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(len([words for words in self.said_on(request) if "without this" in words]), 1)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 0)
		# The buyer's record itself is never changed from here.
		self.assertEqual(frappe.db.get_value(MR, request.name, ["modified", "status"]), (before, "Pending"))

	def test_what_another_customer_still_waits_for_on_it_stays_coming(self):
		first = self.ask(quantity=6)
		second = self.ask(quantity=4, customer_name="Kofi Boateng")
		request = self.asked_for(first)
		self.assertEqual(self.bought_for_cash(6), [first.name])
		self.assertEqual(self.again(second).status, ON_REQUEST)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 4)
		third = self.ask(quantity=5, customer_name="Esi Owusu")
		self.assertEqual(third.added_qty, 5)
		[said] = [words for words in self.said_on(request) if "without this" in words]
		self.assertIn("6 of", said)

	def test_goods_that_came_through_their_purchase_order_are_not_counted_off_twice(self):
		first = self.ask(quantity=6)
		request = self.asked_for(first)
		# A Purchase Order was made from it: ERPNext counts the six as on order, no longer as asked for.
		frappe.db.set_value("Material Request Item", {"parent": request.name}, "ordered_qty", 6)
		self.on_order(self.shop, ordered=6, asked=0)
		erp.stock(self.item, self.shop, 6)
		self.assertEqual(requests.mark_arrived(self.item, self.shop), [first.name])
		# Other goods made the request ready; the order is still open, and its six are still on the way.
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 6)
		self.assertEqual([words for words in self.said_on(request) if "without this" in words], [])

	def test_a_request_closed_after_the_buyer_submitted_is_no_longer_coming_either(self):
		first = self.ask(quantity=6)
		self.asked_for(first)
		as_user(self.seller, requests.close_without_goods, first.name, "Bought it elsewhere")
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 0)
		second = self.ask(quantity=2, customer_name="Kofi Boateng")
		self.assertEqual(second.added_qty, 2)

	def test_a_request_closed_while_it_was_a_draft_counts_nothing_off_later(self):
		first = self.ask(quantity=6)
		second = self.ask(quantity=4, customer_name="Kofi Boateng")
		as_user(self.seller, requests.close_without_goods, first.name, "Changed their mind")
		self.assertEqual(self.again(first).added_qty, 0)
		# The buyer asks for five more of his own on the same row, and submits.
		draft = frappe.get_doc(MR, second.material_request)
		draft.items[0].qty = 9
		as_user(self.buyer, draft.save)
		as_user(self.buyer, draft.submit)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 9)

	def test_a_stopped_material_request_and_a_buyer_s_own_are_left_as_erpnext_counts_them(self):
		first = self.ask(quantity=6)
		request = self.asked_for(first)
		self.bought_for_cash(6)
		request.reload()
		as_user(self.buyer, request.update_status, "Stopped")
		# ERPNext counts nothing for a stopped one: nothing is counted off below nought.
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 0)
		self.on_order(self.shop, ordered=3, asked=0)
		self.assertEqual(requests.coming_pieces(self.item, erp.COMPANY), 3)


class TestToldAndClosed(RequestsCase):
	def test_customer_told_keeps_who_and_when(self):
		erp.stock(self.item, self.shop, 5)
		doc = self.ask()
		self.assertEqual(as_user(self.keeper, requests.customer_told, doc.name), {"status": TOLD})
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.told_by), (TOLD, self.keeper.name))
		self.assertTrue(doc.told_on)
		with self.assertRaises(frappe.ValidationError):
			as_user(self.keeper, requests.customer_told, doc.name)

	def test_customer_told_is_only_for_goods_that_are_here(self):
		doc = self.ask()
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.seller, requests.customer_told, doc.name)
		self.assertIn("On a Material Request", str(refused.exception))

	def test_closing_takes_its_pieces_off_the_draft(self):
		first = self.ask(quantity=2)
		second = self.ask(quantity=3, customer_name="Kofi Boateng")
		draft = first.material_request
		with self.assertRaises(frappe.ValidationError):
			as_user(self.seller, requests.close_without_goods, first.name, "  ")
		answer = as_user(self.seller, requests.close_without_goods, first.name, "Bought it elsewhere")
		self.assertEqual(answer["status"], CLOSED)
		self.assertIn("2 taken off the draft Material Request", answer["said"])
		self.assertEqual(self.rows(draft), [(self.item, self.shop, 3)])
		first = self.again(first)
		self.assertEqual((first.status, first.closed_why), (CLOSED, "Bought it elsewhere"))
		with self.assertRaises(frappe.ValidationError):
			as_user(self.seller, requests.close_without_goods, first.name, "Again")
		# The last one off: the draft holds nothing, and goes.
		answer = as_user(self.seller, requests.close_without_goods, second.name, "No longer needed")
		self.assertIn("was removed", answer["said"])
		self.assertFalse(frappe.db.exists(MR, draft))
		self.assertFalse(self.again(second).material_request)

	def test_a_buyer_s_own_rows_on_the_draft_are_left_alone(self):
		doc = self.ask(quantity=2)
		other = make_item("ASK-NAILS", item_name="Nails").name
		draft = frappe.get_doc(MR, doc.material_request)
		draft.append("items", {"item_code": other, "qty": 7, "warehouse": self.stores})
		draft.items[0].qty = 10
		as_user(self.buyer, draft.save)
		as_user(self.seller, requests.close_without_goods, doc.name, "Changed their mind")
		self.assertEqual(self.rows(draft.name), [(self.item, self.shop, 8), (other, self.stores, 7)])

	def test_a_submitted_material_request_is_never_changed(self):
		doc = self.ask(quantity=2)
		frappe.get_doc(MR, doc.material_request).submit()
		before = frappe.db.get_value(MR, doc.material_request, "modified")
		answer = as_user(self.seller, requests.close_without_goods, doc.name, "Bought it elsewhere")
		self.assertIn("no longer a draft, so nothing was changed on it", answer["said"])
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])
		self.assertEqual(frappe.db.get_value(MR, doc.material_request, "modified"), before)
		self.assertEqual(frappe.db.get_value(MR, doc.material_request, "docstatus"), 1)
		self.assertEqual(self.again(doc).status, CLOSED)

	def test_deleting_a_request_takes_its_pieces_off_the_draft_too(self):
		first = self.ask(quantity=2)
		self.ask(quantity=3, customer_name="Kofi Boateng")
		manager = make_user("ask.stock.manager@example.test", "Stock Manager")
		as_user(manager, frappe.delete_doc, REQUEST, first.name)
		self.assertEqual(self.rows(first.material_request), [(self.item, self.shop, 3)])


class TestWhoMay(RequestsCase):
	def test_those_who_sell_keep_stock_or_buy_write_requests_and_only_managers_delete(self):
		for user in (self.seller, self.keeper, self.buyer):
			doc = self.ask(by=user)
			self.assertEqual(doc.owner, user.name)
			self.assertTrue(frappe.has_permission(REQUEST, "write", doc=doc.name, user=user.name))
			self.assertFalse(frappe.has_permission(REQUEST, "delete", doc=doc.name, user=user.name))
		for role in ("Sales Manager", "Stock Manager", "Purchase Manager"):
			manager = make_user(f"ask.{frappe.scrub(role)}@example.test", role)
			self.assertTrue(frappe.has_permission(REQUEST, "delete", user=manager.name), role)
		editor = make_user("ask.editor@example.test", "PIM Editor")
		with self.assertRaises(frappe.PermissionError):
			self.ask(by=editor)
		for work in (requests.customer_told, lambda name: requests.close_without_goods(name, "x")):
			with self.assertRaises(frappe.PermissionError):
				as_user(editor, work, doc.name)

	def test_what_the_rules_set_cannot_be_typed(self):
		other = self.ask(quantity=1, warehouse=self.stores).material_request
		frappe.get_doc(MR, other).submit()
		doc = self.ask(
			status=TOLD, material_request=other, added_qty=99, told_by="Administrator", request_id="x-1"
		)
		self.assertEqual(
			(doc.status, doc.added_qty, doc.told_by, doc.request_id), (ON_REQUEST, 2, None, None)
		)
		self.assertNotEqual(doc.material_request, other)
		doc.status = ARRIVED
		doc.closed_why = "typed"
		as_user(self.seller, doc.save)
		doc = self.again(doc)
		self.assertEqual((doc.status, doc.closed_why), (ON_REQUEST, None))

	def test_a_person_kept_to_one_company_sees_and_writes_only_its_requests(self):
		mine = self.ask()
		theirs = self.ask(company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}")
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": self.seller.name,
				"allow": "Company",
				"for_value": erp.COMPANY,
			}
		).insert(ignore_permissions=True)
		seen = as_user(self.seller, frappe.get_list, REQUEST, pluck="name")
		self.assertIn(mine.name, seen)
		self.assertNotIn(theirs.name, seen)
		self.assertFalse(frappe.has_permission(REQUEST, "read", doc=theirs.name, user=self.seller.name))
		with self.assertRaises(frappe.PermissionError):
			self.ask(company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}")
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, requests.where_is_it, self.item, SECOND)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, requests.close_without_goods, theirs.name, "Not mine")
		self.assertTrue(as_user(self.seller, requests.where_is_it, self.item, erp.COMPANY))


class TestTheOnlineDoor(RequestsCase):
	def setUp(self):
		super().setUp()
		system = make_system("ask_shop", "Ask Shop")
		self.store = make_instance(
			"ask_store", "Ask Store", system.name, base_url="https://shop.example.test"
		).name
		requests.ensure_role()
		self.sender = self.login("ask-shop@example.test")
		self.connection = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": self.store,
				"order_company": erp.COMPANY,
				"order_warehouse": self.shop,
			}
		).insert(ignore_permissions=True)

	def login(self, email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Shop", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles(requests.ROLE)
		return user

	def switch_on(self):
		self.connection.update({"receive_customer_requests": 1, "customer_requests_from": self.sender.name})
		self.connection.save(ignore_permissions=True)

	def send(self, by=None, **extra):
		body = {
			"request_id": "ask_1",
			"customer_name": "Ama Mensah",
			"phone": "0200000000",
			"sku": self.item,
			"asked_for": "",
			"quantity": 2,
			"buying_as": "bulk",
			"town": "Kumasi",
			**extra,
		}
		return as_user(by or self.sender, requests.receive, **body)

	def test_it_is_off_until_ticked_and_only_for_the_login_named(self):
		self.assertEqual(frappe.get_meta(CONNECTION).get_field("receive_customer_requests").default, "0")
		with self.assertRaises(frappe.PermissionError):
			self.send()
		self.switch_on()
		for stranger in (self.seller, self.login("other-shop@example.test")):
			with self.assertRaises(frappe.PermissionError):
				self.send(by=stranger)
		with self.assertRaises(frappe.PermissionError):
			as_user(frappe._dict(name="Guest"), requests.receive, request_id="ask_1")
		self.assertEqual(frappe.db.count(REQUEST), 0)
		# The shop's login may send, and read nothing.
		self.assertFalse(frappe.has_permission(REQUEST, "read", user=self.sender.name))
		with self.assertRaises(frappe.ValidationError):
			self.connection.update({"customer_requests_from": None})
			self.connection.save(ignore_permissions=True)

	def test_a_request_comes_in_once_for_the_connection_s_company_and_warehouse(self):
		self.switch_on()
		answer = self.send(
			company=SECOND, warehouse=self.stores, status=TOLD, needed_by=add_days(nowdate(), 9)
		)
		self.assertEqual(answer, {"received": True, "reference": answer["reference"]})
		doc = frappe.get_doc(REQUEST, answer["reference"])
		self.assertEqual((doc.company, doc.warehouse), (erp.COMPANY, self.shop))
		self.assertEqual((doc.item, doc.quantity, doc.status), (self.item, 2, ON_REQUEST))
		self.assertEqual((doc.buying_as, doc.asked_through), ("In bulk", "At the online shop"))
		self.assertEqual((doc.external_instance, doc.request_id, doc.town), (self.store, "ask_1", "Kumasi"))
		self.assertEqual(doc.needed_by, getdate(add_days(nowdate(), 9)))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])
		# The same number again answers the same and makes nothing new.
		self.assertEqual(self.send(quantity=50), answer)
		self.assertEqual(frappe.db.count(REQUEST), 1)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])

	def test_another_shop_s_request_number_is_refused(self):
		self.switch_on()
		self.send()
		system = make_system("ask_shop_two", "Ask Shop Two")
		second = make_instance(
			"ask_store_two", "Ask Store Two", system.name, base_url="https://two.example.test"
		)
		other = self.login("second-shop@example.test")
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
		with self.assertRaises(frappe.ValidationError) as refused:
			self.send(by=other)
		self.assertIn("belongs to another shop", str(refused.exception))
		with self.assertRaises(frappe.DoesNotExistError):
			as_user(other, requests.status, "ask_1")
		answer = self.send(by=other, request_id="two_1")
		self.assertEqual(frappe.db.get_value(REQUEST, answer["reference"], "warehouse"), self.stores)

	def test_one_login_is_one_shop_s(self):
		self.switch_on()
		system = make_system("ask_shop_two", "Ask Shop Two")
		second = make_instance(
			"ask_store_two", "Ask Store Two", system.name, base_url="https://two.example.test"
		)
		other = frappe.get_doc(
			{
				"doctype": CONNECTION,
				"external_instance": second.name,
				"order_company": erp.COMPANY,
				"order_warehouse": self.stores,
				# Named and not switched on: nothing holds the connection up.
				"customer_requests_from": self.sender.name,
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError) as refused:
			other.update({"receive_customer_requests": 1})
			other.save(ignore_permissions=True)
		self.assertIn("Give each shop its own login", str(refused.exception))
		self.assertEqual(self.send()["received"], True)

	def test_a_code_erpnext_does_not_know_waits_for_its_product(self):
		self.switch_on()
		answer = self.send(sku="NO-SUCH-CODE", asked_for="A blue wheelbarrow", email="ama@example.test")
		doc = frappe.get_doc(REQUEST, answer["reference"])
		self.assertEqual((doc.item, doc.status), (None, WAITS_FOR_PRODUCT))
		self.assertEqual(doc.asked_for, "A blue wheelbarrow")
		self.assertIn("NO-SUCH-CODE", doc.note)
		answer = self.send(sku="NO-SUCH-CODE", request_id="ask_2")
		self.assertEqual(frappe.db.get_value(REQUEST, answer["reference"], "asked_for"), "NO-SUCH-CODE")

	def test_what_is_missing_or_wrong_is_refused_and_named(self):
		self.switch_on()
		for extra, said in (
			({"customer_name": ""}, "customer_name"),
			({"phone": ""}, "phone or email"),
			({"sku": ""}, "sku or asked_for"),
			({"quantity": None}, "quantity"),
			({"quantity": "many"}, "quantity is a number"),
			({"quantity": -1}, "quantity is a number"),
			({"buying_as": "gift"}, "retail, bulk or business"),
			({"needed_by": "next week"}, "2027-01-31"),
			({"request_id": "ask 1"}, "request_id has letters"),
			({"email": "nobody"}, "email address"),
			({"asked_for": "x" * 1001}, "asked_for is too long"),
			({"town": "x" * 141}, "town is too long"),
		):
			with self.assertRaises(frappe.ValidationError) as refused:
				self.send(**extra)
			self.assertIn(said, str(refused.exception), extra)
		self.assertEqual(frappe.db.count(REQUEST), 0)
		# A day that has passed is taken as "as soon as it can be".
		answer = self.send(needed_by="2020-01-01")
		self.assertIsNone(frappe.db.get_value(REQUEST, answer["reference"], "needed_by"))

	def test_a_connection_with_no_company_and_warehouse_says_so(self):
		self.switch_on()
		frappe.db.set_value(
			CONNECTION, self.connection.name, {"order_company": None, "order_warehouse": None}
		)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.send()
		self.assertIn("Company for Orders", str(refused.exception))

	def test_the_shop_is_told_where_its_request_stands_in_one_word_and_no_more(self):
		self.switch_on()
		name = self.send()["reference"]
		# While it waits on a Material Request the shop is also told its number and day (D75, second
		# part: `test_customer_request_lines`). The word is as it was.
		self.assertEqual(as_user(self.sender, requests.status, "ask_1")["status"], "on_order")
		erp.stock(self.item, self.shop, 2)
		requests.mark_arrived(self.item, self.shop)
		self.assertEqual(as_user(self.sender, requests.status, "ask_1"), {"status": "arrived"})
		# No note under the bell for the shop's login: nobody sits there.
		self.assertFalse(frappe.get_all("Notification Log", filters={"for_user": self.sender.name}))
		as_user(self.seller, requests.customer_told, name)
		self.assertEqual(as_user(self.sender, requests.status, "ask_1"), {"status": "told"})
		for number, said in (("ask_2", "waiting"), ("ask_3", "in_stock"), ("ask_4", "closed")):
			if said == "in_stock":
				erp.stock(self.item, self.shop, 9)
			made = self.send(
				request_id=number, sku="" if said == "waiting" else self.item, asked_for="A ladder"
			)
			if said == "closed":
				as_user(self.seller, requests.close_without_goods, made["reference"], "Not wanted")
			self.assertEqual(as_user(self.sender, requests.status, number), {"status": said})
		for number in ("nothing", "", None):
			with self.assertRaises(frappe.DoesNotExistError):
				as_user(self.sender, requests.status, number)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, requests.status, "ask_1")

	def test_a_medusa_shop_s_code_is_matched_as_its_order_lines_are(self):
		self.switch_on()
		frappe.db.set_value(CONNECTION, self.connection.name, "store_kind", "medusa")
		with patch("cetech_commerce_bridge.medusa.packs.sold_item", return_value=(self.item, 6)) as matched:
			answer = self.send(sku="HAMMER-BOX-6", quantity=2)
		matched.assert_called_once_with("HAMMER-BOX-6")
		doc = frappe.get_doc(REQUEST, answer["reference"])
		self.assertEqual((doc.item, doc.quantity), (self.item, 12))
		self.assertIn("pack of 6", doc.note)


class TestAStoreThatHoldsSeveralShops(RequestsCase):
	"""One Medusa store, two shops of two teams and two companies (the staging store of 26 Dec 2026):
	each shop's line names its own login and the shop or store its requests are for."""

	FIRST, OTHER = "sc_ASK_FIRST", "sc_ASK_OTHER"

	def setUp(self):
		super().setUp()
		system = make_system("ask_medusa", "Ask Medusa")
		self.store = make_instance(
			"ask_medusa_store", "Ask Medusa Store", system.name, base_url="https://medusa.example.test"
		).name
		requests.ensure_role()
		self.first, self.other = self.login("first-shop@example.test"), self.login("other-shop@example.test")
		self.theirs = f"Medusa Other - {SECOND_ABBR}"
		# No Company for Orders and no Warehouse for Order Lines: the store itself has neither.
		self.connection = frappe.get_doc(
			{"doctype": CONNECTION, "external_instance": self.store, "store_kind": "medusa"}
		).insert(ignore_permissions=True)

	def login(self, email):
		user = frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "Shop", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
		user.add_roles(requests.ROLE)
		return user

	def lines(self, *rows, **more):
		"""Save the connection with these lines: (sales channel, login, shop or store)."""
		self.connection.reload()
		self.connection.set(
			"medusa_channels",
			[
				{
					"medusa_sales_channel": channel,
					"sales_channel": sales_channel("Ask shops"),
					"requests_login": login,
					"requests_warehouse": warehouse,
				}
				for channel, login, warehouse in rows
			],
		)
		self.connection.update({"receive_customer_requests": 1, **more})
		self.connection.save(ignore_permissions=True)
		return self.connection

	def both(self, **more):
		return self.lines(
			(self.FIRST, self.first.name, self.shop), (self.OTHER, self.other.name, self.theirs), **more
		)

	def send(self, by, **extra):
		body = {"request_id": "line_1", "customers": 3, "sku": self.item, "quantity": 4, **extra}
		return as_user(by, requests.receive, **body)

	def refused(self, work, *args, **kwargs):
		with self.assertRaises(frappe.ValidationError) as caught:
			work(*args, **kwargs)
		return str(caught.exception)

	def test_each_shop_s_requests_go_to_its_own_shop_and_company(self):
		connection = self.both()
		self.assertFalse(connection.order_company or connection.order_warehouse)
		self.assertFalse(connection.customer_requests_from)
		mine = frappe.get_doc(REQUEST, self.send(self.first)["reference"])
		theirs = frappe.get_doc(REQUEST, self.send(self.other, request_id="line_2")["reference"])
		self.assertEqual(
			(mine.company, mine.warehouse, mine.shop_channel), (erp.COMPANY, self.shop, self.FIRST)
		)
		self.assertEqual(
			(theirs.company, theirs.warehouse, theirs.shop_channel), (SECOND, self.theirs, self.OTHER)
		)
		self.assertEqual((mine.external_instance, theirs.external_instance), (self.store, self.store))
		# Each company has its own draft Material Request, as for requests written down by staff.
		self.assertEqual((mine.status, theirs.status), (ON_REQUEST, ON_REQUEST))
		self.assertNotEqual(mine.material_request, theirs.material_request)
		self.assertEqual(frappe.db.get_value(MR, theirs.material_request, "company"), SECOND)
		# The same number again answers the same and makes nothing new.
		self.assertEqual(self.send(self.first)["reference"], mine.name)
		self.assertEqual(frappe.db.count(REQUEST), 2)

	def test_another_shop_of_the_same_store_is_another_shop(self):
		self.both()
		name = self.send(self.first)["reference"]
		# Its number cannot be sent, changed, taken back, finished or asked about by the other shop.
		for work in (
			lambda: self.send(self.other),
			lambda: self.send(self.other, customers=9, quantity=12),
			lambda: self.send(self.other, quantity=0),
		):
			self.assertIn("belongs to another shop", self.refused(work))
		for work in (requests.status, requests.told):
			with self.assertRaises(frappe.DoesNotExistError):
				as_user(self.other, work, "line_1")
		self.assertEqual(as_user(self.other, requests.statuses, json.dumps(["line_1", "nothing"])), {})
		doc = frappe.get_doc(REQUEST, name)
		self.assertEqual((doc.quantity, doc.customers, doc.status), (4, 3, ON_REQUEST))
		# The shop itself does all of that with its own line.
		self.assertEqual(as_user(self.first, requests.status, "line_1")["status"], "on_order")
		self.assertEqual(list(as_user(self.first, requests.statuses, json.dumps(["line_1"]))), ["line_1"])
		self.assertEqual(self.send(self.first, customers=5, quantity=6).get("changed"), True)
		self.assertEqual(self.send(self.first, quantity=0).get("changed"), True)
		self.assertEqual(frappe.db.get_value(REQUEST, name, "status"), CLOSED)

	def test_the_store_s_own_login_goes_on_working_beside_the_shops(self):
		whole = self.login("whole-store@example.test")
		self.both(customer_requests_from=whole.name, order_company=erp.COMPANY, order_warehouse=self.stores)
		store_s = frappe.get_doc(REQUEST, self.send(whole, request_id="store_1")["reference"])
		self.assertEqual((store_s.warehouse, store_s.shop_channel), (self.stores, None))
		shop_s = self.send(self.first)["reference"]
		# Neither reads the other's: the store's own lines are no one shop's.
		with self.assertRaises(frappe.DoesNotExistError):
			as_user(self.first, requests.status, "store_1")
		with self.assertRaises(frappe.DoesNotExistError):
			as_user(whole, requests.status, "line_1")
		self.assertIn("belongs to another shop", self.refused(self.send, whole))
		self.assertEqual(frappe.db.get_value(REQUEST, shop_s, "shop_channel"), self.FIRST)

	def test_it_is_off_until_the_store_s_box_is_ticked(self):
		self.both()
		self.connection.reload()
		self.connection.receive_customer_requests = 0
		self.connection.save(ignore_permissions=True)
		for work in (lambda: self.send(self.first), lambda: as_user(self.first, requests.status, "line_1")):
			with self.assertRaises(frappe.PermissionError):
				work()
		self.assertEqual(frappe.db.count(REQUEST), 0)
		# Unticked, a half-filled line holds nothing up.
		self.connection.reload()
		self.connection.medusa_channels[0].requests_warehouse = None
		self.connection.save(ignore_permissions=True)

	def test_what_a_line_needs_is_said_when_the_connection_is_saved(self):
		# The box ticked with neither the store's login nor a shop's.
		said = self.refused(self.lines)
		self.assertIn("name each shop's own login on its line", said)
		# A login without its shop or store, and the other way round.
		for row in ((self.FIRST, self.first.name, None), (self.FIRST, None, self.shop)):
			self.assertIn("needs both", self.refused(self.lines, row))
		# One login for two shops, on one store or on two.
		said = self.refused(
			self.lines, (self.FIRST, self.first.name, self.shop), (self.OTHER, self.first.name, self.theirs)
		)
		self.assertIn("named twice", said)
		said = self.refused(self.both, customer_requests_from=self.first.name)
		self.assertIn("named twice", said)
		said = self.refused(
			self.lines, (self.FIRST, self.first.name, self.shop), (self.FIRST, self.other.name, self.theirs)
		)
		self.assertIn("has two lines with a login", said)
		self.both()
		system = make_system("ask_shop_two", "Ask Shop Two")
		second = make_instance(
			"ask_store_two", "Ask Store Two", system.name, base_url="https://two.example.test"
		)
		for taken in (
			{"customer_requests_from": self.other.name},
			{
				"store_kind": "medusa",
				"medusa_channels": [
					{
						"medusa_sales_channel": "sc_ELSEWHERE",
						"sales_channel": sales_channel("Ask shops"),
						"requests_login": self.other.name,
						"requests_warehouse": self.stores,
					}
				],
			},
		):
			said = self.refused(
				frappe.get_doc(
					{
						"doctype": CONNECTION,
						"external_instance": second.name,
						"order_company": erp.COMPANY,
						"order_warehouse": self.stores,
						"receive_customer_requests": 1,
						**taken,
					}
				).insert,
				ignore_permissions=True,
			)
			self.assertIn(f"already sends the customer requests of {self.store}", said)

	def test_a_warehouse_nothing_is_sold_from_is_refused_on_a_line(self):
		group = frappe.db.get_value("Warehouse", {"company": erp.COMPANY, "is_group": 1}, "name")
		self.assertIn("is a group", self.refused(self.lines, (self.FIRST, self.first.name, group)))
		damaged = erp.warehouse("Requests Damaged")
		frappe.db.set_value("Warehouse", damaged, "is_rejected_warehouse", 1)
		said = self.refused(self.lines, (self.FIRST, self.first.name, damaged))
		self.assertIn("goods that were turned down", said)
		self.assertIn("Shop or Store Its Requests Are For", said)
		# One that the line named before the sign came is saved as before.
		frappe.db.set_value("Warehouse", damaged, "is_rejected_warehouse", 0)
		self.lines((self.FIRST, self.first.name, damaged))
		frappe.db.set_value("Warehouse", damaged, "is_rejected_warehouse", 1)
		self.lines((self.FIRST, self.first.name, damaged), drafts_from=nowdate())


class TestStaffsWayIn(RequestsCase):
	def test_the_simple_page_offers_the_request_and_counts_the_customers_to_tell(self):
		erp.stock(self.item, self.shop, 2)
		self.ask(quantity=2)
		self.ask(quantity=1, customer_name="Kofi Boateng")
		self.ask(company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}")
		page = as_user(self.seller, simple.home)
		self.assertTrue(page["takes_requests"])
		[group] = [group for group in page["groups"] if group["key"] == "tell"]
		self.assertEqual((group["title"], group["count"]), ("Customers to tell", 1))
		self.assertEqual((group["kind"], group["list"]), ("list", REQUEST))
		self.assertEqual(group["filters"], {"status": ["in", [IN_STOCK, ARRIVED]]})
		# Goods of a company this person is kept away from are not counted.
		erp.stock(self.item, f"Medusa Other - {SECOND_ABBR}", 2)
		requests.mark_arrived(self.item, f"Medusa Other - {SECOND_ABBR}")
		self.assertEqual(self.count(self.seller), 2)
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": self.seller.name,
				"allow": "Company",
				"for_value": erp.COMPANY,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(self.count(self.seller), 1)

	def count(self, user):
		return next(
			group["count"] for group in as_user(user, simple.home)["groups"] if group["key"] == "tell"
		)

	def test_somebody_who_may_not_write_requests_is_offered_nothing(self):
		erp.stock(self.item, self.shop, 2)
		self.ask(quantity=2)
		editor = make_user("ask.editor@example.test", "PIM Editor")
		page = as_user(editor, simple.home)
		self.assertFalse(page["takes_requests"])
		self.assertNotIn("tell", [group["key"] for group in page["groups"]])


class TestWhatCustomersAskedFor(RequestsCase):
	def lines(self, user=None, **filters):
		_columns, rows, *_rest = as_user(user or self.buyer, what_customers_asked_for.execute, filters)
		return rows

	def test_one_line_for_each_item_and_for_each_thing_we_do_not_have(self):
		erp.stock(self.item, self.stores, 1)
		self.ask(quantity=2)
		self.ask(quantity=3, customer_name="Kofi Boateng", phone="0200000001", warehouse=self.stores)
		self.ask(quantity=1, customer_name="Kofi Boateng", phone="0200000001", warehouse=self.stores)
		self.ask(item=None, asked_for="A blue  wheelbarrow", customer_name="Esi Owusu", phone="0200000002")
		self.ask(item=None, asked_for="a blue wheelbarrow", customer_name="Yaw Darko", phone="0200000003")
		lines = {line["what"]: line for line in self.lines()}
		hammer = lines["Claw Hammer"]
		self.assertEqual((hammer["item"], hammer["customers"], hammer["quantity"]), (self.item, 2, 6))
		self.assertEqual(hammer["shops"], "Requests Shop, Requests Stores")
		# One of Kofi's is in stock at Stores and only waits to be told.
		self.assertEqual((hammer["still_wait"], hammer["to_tell"]), (2, 1))
		self.assertEqual(hammer["oldest"], getdate(nowdate()))
		barrow = lines["A blue  wheelbarrow"]
		self.assertEqual((barrow["item"], barrow["customers"], barrow["still_wait"]), (None, 2, 2))

	def test_it_shows_only_the_companies_a_person_may_see_and_only_to_those_with_the_right(self):
		self.ask()
		self.ask(company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}", quantity=5)
		self.assertEqual([line["quantity"] for line in self.lines()], [7])
		self.assertEqual([line["quantity"] for line in self.lines(company=SECOND)], [5])
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": self.buyer.name,
				"allow": "Company",
				"for_value": erp.COMPANY,
			}
		).insert(ignore_permissions=True)
		self.assertEqual([line["quantity"] for line in self.lines()], [2])
		editor = make_user("ask.editor@example.test", "PIM Editor")
		with self.assertRaises(frappe.PermissionError):
			self.lines(user=editor)
