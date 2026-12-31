# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods brought from another shop or store of the same company (guided/bring.py, rule 14).

A customer asks at one shop for what stands free in another. The records are ERPNext's own: the Material
Request for the move, the Stock Entry that books it and the stock it changes. All made up.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item, make_user
from frappe.utils import add_days, flt, getdate, nowdate

from cetech_commerce_bridge import customer_requests as requests
from cetech_commerce_bridge import simple
from cetech_commerce_bridge.customer_requests import (
	ARRIVED,
	CLOSED,
	IN_STOCK,
	ON_REQUEST,
	REQUEST,
)
from cetech_commerce_bridge.guided import bring
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_requests import PathCase, X

MR = "Material Request"
MOVE = "Stock Entry"


class BringCase(PathCase):
	def setUp(self):
		super().setUp()
		# What other work left to be brought on this site is put aside for the length of one test.
		frappe.db.sql(
			"""update `tabMaterial Request` set status = 'Stopped'
			where docstatus = 1 and material_request_type = 'Material Transfer'"""
		)

	def put(self, place, pieces, item=None, **more):
		"""These pieces really stand there: ERPNext booked them in."""
		entry = frappe.get_doc(
			{
				"doctype": MOVE,
				"stock_entry_type": "Material Receipt",
				"purpose": "Material Receipt",
				"company": erp.COMPANY,
				"items": [
					{
						"item_code": item or self.item,
						"qty": pieces,
						"t_warehouse": place,
						"basic_rate": 5,
						**more,
					}
				],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()

	def held(self, place, item=None):
		return flt(
			frappe.db.get_value("Bin", {"item_code": item or self.item, "warehouse": place}, "actual_qty")
		)

	def bring(self, doc, by=None, place=None):
		page = as_user(by or self.seller, bring.bring, doc.name, place)
		return page, frappe.get_doc(MR, self.again(doc).material_request)

	def book(self, move, submit=True):
		"""The storekeeper presses Book the move, saves what it filled in, and submits it."""
		name = move.name if hasattr(move, "name") else move
		entry = as_user(self.keeper, bring.to_bring, name)
		as_user(self.keeper, entry.insert)
		self.assertEqual(as_user(self.keeper, bring.to_bring, name).name, entry.name)
		if submit:
			as_user(self.keeper, entry.submit)
		return entry

	def ways(self, task):
		return [way["label"] for way in task["also"]]

	def refused(self, words, call, *args, **kwargs):
		with self.assertRaises(frappe.ValidationError) as caught:
			call(*args, **kwargs)
		self.assertIn(words, frappe.utils.strip_html(str(caught.exception)))


class TestTheOffer(BringCase):
	def test_the_page_offers_what_stands_free_in_another_store(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		self.assertEqual(doc.status, ON_REQUEST)
		task = self.page(doc, self.seller)["next"]
		# Whoever wrote it down waits for a buyer, and need not: it is the one thing to press.
		self.assertFalse(task["mine"])
		self.assertIn(
			"Free to sell elsewhere: 5 at Requests Stores. So they need not be bought.", task["why"]
		)
		self.assertEqual(task["title"], "Have them brought, or wait until a buyer orders them")
		self.assertEqual(task["also"], [])
		way = task["action"]
		self.assertEqual((way["kind"], way["label"]), ("bring", "Have them brought from Requests Stores"))
		self.assertEqual(way["places"], [{"value": self.stores, "label": "5 at Requests Stores"}])
		# A buyer has the draft to check as the main thing, and the offer beside it.
		task = self.page(doc, self.buyer)["next"]
		self.assertEqual(task["action"]["label"], "Check the Material Request")
		self.assertIn("Have them brought from Requests Stores", self.ways(task))
		self.assertEqual(
			task["title"], f"Check Material Request {doc.material_request} and pass it to buying"
		)
		# On the draft itself the buyer reads which goods need not be bought.
		banner = self.banner(self.buyer, MR, doc.material_request)
		self.assertEqual(
			banner["task"]["help"],
			[
				f"2 {X} Claw Hammer for Ama Mensah need not be bought: 5 at Requests Stores free. "
				"Open that request above to have them brought."
			],
		)

	def test_with_several_stores_the_person_chooses_and_the_fullest_is_first(self):
		self.put(self.stores, 3)
		third = erp.warehouse("Requests Third")
		self.put(third, 9)
		task = self.page(self.ask(quantity=2), self.seller)["next"]
		way = task["action"]
		self.assertEqual(way["label"], "Have them brought from another store")
		self.assertEqual([place["value"] for place in way["places"]], [third, self.stores])

	def test_a_part_of_it_is_said_and_not_offered(self):
		self.put(self.stores, 1)
		page = self.page(self.ask(quantity=2), self.seller)
		self.assertEqual((page["next"]["action"], page["next"]["also"]), (None, []))
		said = " ".join(page["steps"][1]["said"])
		self.assertIn("1 at Requests Stores. None of them holds all 2 of this request.", said)

	def test_goods_that_wait_to_be_checked_are_offered_to_nobody(self):
		self.put(self.stores, 5)
		frappe.db.set_value("Warehouse", self.stores, "warehouse_type", self.receiving())
		task = self.page(self.ask(quantity=2), self.seller)["next"]
		self.assertEqual((task["action"], task["also"]), (None, []))

	def receiving(self):
		if not frappe.db.exists("Warehouse Type", "Receiving"):
			frappe.get_doc({"doctype": "Warehouse Type", "name": "Receiving"}).insert(ignore_permissions=True)
		return "Receiving"

	def test_a_login_that_only_reads_requests_is_offered_nothing_and_refused(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		reader = make_user("ask.reader@example.test", "Accounts User")
		with self.assertRaises(frappe.PermissionError):
			as_user(reader, bring.bring, doc.name)


class TestTheyAreBrought(BringCase):
	def test_the_move_takes_the_place_of_the_purchase(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2, needed_by=add_days(nowdate(), 3))
		page, move = self.bring(doc)
		self.assertEqual(
			(move.docstatus, move.material_request_type, move.status), (1, "Material Transfer", "Pending")
		)
		[row] = move.items
		self.assertEqual(
			(row.item_code, row.qty, row.from_warehouse, row.warehouse, getdate(row.schedule_date)),
			(self.item, 2, self.stores, self.shop, getdate(add_days(nowdate(), 3))),
		)
		self.assertIn(f"brings the goods from {self.stores}", page["did"])
		# Nothing is asked for to be bought any more: the draft held only this request, and is gone. Its
		# number is not the move's, or the request's history would name one number for both.
		self.assertNotEqual(move.name, doc.material_request)
		self.assertEqual(self.drafts(), [])
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		self.assertEqual(page["next"]["title"], f"Bring 2 {X} Claw Hammer from {self.stores} to {self.shop}")
		self.assertEqual(page["next"]["who"], f"A storekeeper takes them from {self.stores} to {self.shop}.")
		self.assertEqual(self.ways(page["next"]), ["They cannot be brought: buy them instead"])
		ordered = page["steps"][2]
		self.assertEqual(
			(ordered["state"], ordered["note"]), ("done", "Not bought: brought from another store")
		)

	def test_what_others_asked_for_stays_on_the_draft(self):
		self.put(self.stores, 2)
		first = self.ask(quantity=2)
		second = self.ask(quantity=3, customer_name="Kofi Boateng")
		self.bring(first)
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 3)])

	def test_the_storekeeper_finds_it_books_it_and_the_customer_is_told(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		groups = {group["key"]: group for group in as_user(self.keeper, simple.home)["buying"]}
		[row] = groups["bring"]["rows"]
		self.assertEqual(row["mark"], "A customer waits for this")
		self.assertEqual((row["action"]["method"], row["action"]["name"]), (bring.MAKE_MOVE, move.name))

		entry = as_user(self.keeper, bring.to_bring, move.name)
		[line] = entry.items
		self.assertEqual(
			(entry.purpose, line.qty, line.s_warehouse, line.t_warehouse, line.material_request),
			("Material Transfer", 2, self.stores, self.shop, move.name),
		)
		sent = [
			{
				key: line.get(key)
				for key in ("item_code", "qty", "s_warehouse", "t_warehouse", "material_request")
			}
		]
		banner = as_user(
			self.keeper,
			guided.banner,
			MOVE,
			company=erp.COMPANY,
			items=json.dumps(sent),
			kind="Material Transfer",
		)
		self.assertEqual(banner["task"]["title"], "Take the goods from the shelf, then save")
		self.assertIn("Fewer on the shelf than that?", banner["task"]["help"][0])
		# None on the shelf at all: the way out stands beside the main button, for this request.
		[way] = banner["task"]["also"]
		self.assertEqual((way["method"], way["request"]), (bring.BUY_INSTEAD, doc.name))
		self.assertEqual(banner["about"], f"1 customer waits for 2 {X} Claw Hammer.")
		self.assertEqual((banner["back"]["doctype"], banner["back"]["name"]), (MR, move.name))
		self.assertEqual(banner["return"]["go"], "request/" + doc.name)

		as_user(self.keeper, entry.insert)
		task = self.task(doc, self.keeper)
		self.assertEqual((task["action"]["kind"], task["action"]["label"]), ("open", "Finish the move"))
		banner = self.banner(self.keeper, MOVE, entry.name)
		self.assertEqual(banner["task"]["action"]["label"], "They are there: book the move")
		as_user(self.keeper, entry.submit)

		self.assertEqual((self.held(self.stores), self.held(self.shop)), (3, 2))
		self.assertEqual(frappe.db.get_value(MR, move.name, "status"), "Transferred")
		# Until the round has looked, the page says that the goods are there, and asks nobody to act.
		task = self.task(doc, self.seller)
		self.assertEqual((task["key"], task["mine"]), ("marking", False))
		banner = self.banner(self.keeper, MOVE, entry.name)
		self.assertEqual(banner["task"]["title"], f"The goods stand in {self.shop} now")
		requests.look_at_arrivals(commit=False)
		self.assertEqual(self.again(doc).status, ARRIVED)
		page = self.page(doc, self.seller)
		self.assertEqual(page["next"]["key"], "tell")
		self.assertIn(
			f"{MOVE} {entry.name}: submitted", [paper["words"] for paper in page["steps"][3]["records"]]
		)

	def test_fewer_on_the_shelf_leaves_the_rest_asked_for(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=3)
		_page, move = self.bring(doc)
		entry = as_user(self.keeper, bring.to_bring, move.name)
		entry.items[0].qty = 2
		as_user(self.keeper, entry.insert)
		as_user(self.keeper, entry.submit)
		requests.look_at_arrivals(commit=False)
		self.assertEqual(self.again(doc).status, ON_REQUEST)
		task = self.task(doc, self.keeper)
		self.assertIn(f"Bring 1 {X} Claw Hammer", task["title"])
		# The last one is nowhere to be found. All three are asked for, since nothing keeps the two that
		# came, and the buyer reads that they stand there.
		as_user(self.keeper, bring.buy_instead, doc.name)
		doc = self.again(doc)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 3)])
		[line] = self.banner(self.buyer, MR, doc.material_request)["task"]["help"]
		self.assertIn(f"2 of them stand free in {self.shop} already", line)

	def test_pieces_that_stand_free_are_named_once_for_all_who_wait_for_them(self):
		self.put(self.shop, 2)
		first = self.ask(quantity=3, customer_name="Kofi Boateng")
		second = self.ask(quantity=4)
		self.assertEqual(self.again(first).material_request, self.again(second).material_request)
		[line] = self.banner(self.buyer, MR, self.again(first).material_request)["task"]["help"]
		self.assertIn(f"2 of them stand free in {self.shop} already", line)
		self.assertIn("by 2 in all, not on each line", line)

	def test_a_storekeeper_who_may_not_read_material_requests_can_book_the_move(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		allowed = frappe.has_permission

		def without(doctype=None, *args, **kwargs):
			return False if doctype == MR else allowed(doctype, *args, **kwargs)

		with patch.object(frappe, "has_permission", without):
			entry = as_user(self.keeper, bring.to_bring, move.name)
		self.assertEqual(entry.items[0].qty, 2)

	def test_the_form_names_the_customer_the_goods_are_brought_for(self):
		self.put(self.stores, 5)
		# Another customer waits for the same goods from a supplier.
		first = self.ask(quantity=1, customer_name="Kofi Boateng")
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		entry = self.book(move, submit=False)
		banner = self.banner(self.keeper, MOVE, entry.name)
		self.assertEqual([row["name"] for row in banner["requests"]], [doc.name])
		[way] = banner["task"]["also"]
		self.assertEqual(way["request"], doc.name)
		self.assertNotEqual(first.name, doc.name)

	def test_the_pieces_are_promised_once(self):
		self.put(self.stores, 3)
		doc = self.ask(quantity=2)
		self.bring(doc)
		self.assertEqual(requests.free_pieces(self.item, self.stores), 1)
		# Neither to the next customer who asks where they stand, nor to one who asks elsewhere.
		there = self.ask(quantity=2, customer_name="Kofi Boateng", warehouse=self.stores)
		self.assertEqual(there.status, ON_REQUEST)
		other = self.ask(quantity=2, customer_name="Esi Owusu")
		task = self.page(other, self.seller)["next"]
		self.assertEqual((task["action"], task["also"]), (None, []))
		self.refused("No other shop or store", as_user, self.seller, bring.bring, other.name)

	def test_goods_brought_for_one_customer_are_not_given_to_another(self):
		self.put(self.stores, 2)
		first = self.ask(quantity=2, customer_name="Kofi Boateng")
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		self.book(move)
		requests.look_at_arrivals(commit=False)
		self.assertEqual((self.again(first).status, self.again(doc).status), (ON_REQUEST, ARRIVED))

	def test_the_next_customer_is_not_covered_by_what_is_brought_for_this_one(self):
		self.put(self.stores, 2)
		self.bring(self.ask(quantity=2))
		second = self.ask(quantity=2, customer_name="Kofi Boateng")
		self.assertEqual((flt(second.added_qty), second.covered_by), (2, None))
		self.assertEqual(self.rows(second.material_request), [(self.item, self.shop, 2)])

	def test_a_material_request_that_a_buyer_passed_on_is_not_changed_and_says_so(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		bought = self.submit_request(doc)
		self.bring(doc, by=self.buyer)
		self.assertEqual(self.rows(bought), [(self.item, self.shop, 2)])
		self.assertIn("gets its goods from", self.words(frappe.get_doc(MR, bought)))
		# What comes with it is free for the next customer: nothing more is asked for.
		second = self.ask(quantity=2, customer_name="Kofi Boateng")
		self.assertEqual((flt(second.added_qty), second.covered_by), (0, f"Material Request {bought}"))

	def test_goods_that_came_another_way_end_the_move(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		self.put(self.shop, 4)
		requests.look_at_arrivals(commit=False)
		self.assertEqual(self.again(doc).status, ARRIVED)
		self.assertEqual(frappe.db.get_value(MR, move.name, "status"), "Stopped")
		self.assertIn("Nothing more is brought for it", self.words(doc))

	def test_the_shop_still_reads_on_order_and_no_day(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		self.assertEqual(requests.FOR_THE_SHOP[self.again(doc).status], "on_order")
		self.assertIsNone(requests._asked_for_by(move.name, self.item, self.shop))


class TestTheyCannotBeBrought(BringCase):
	def test_one_press_stops_the_move_and_has_them_bought(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		begun = self.book(move, submit=False)
		page = as_user(self.keeper, bring.buy_instead, doc.name)
		self.assertEqual(frappe.db.get_value(MR, move.name, "status"), "Stopped")
		doc = self.again(doc)
		self.assertEqual((doc.status, flt(doc.added_qty)), (ON_REQUEST, 2))
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])
		self.assertEqual(page["next"]["key"], "request_draft")
		self.assertEqual(requests.free_pieces(self.item, self.stores), 5)
		# Having them brought stays possible beside it, and is not what is next any more: not for sales
		# staff, and a buyer does not read that they need not be bought.
		task = self.page(doc, self.seller)["next"]
		self.assertIn("were to be brought from Requests Stores - ", task["why"])
		self.assertNotIn("need not be bought", task["why"])
		self.assertIsNone(task["action"])
		self.assertEqual(self.ways(task), ["Have them brought from Requests Stores"])
		self.assertEqual(self.banner(self.buyer, MR, doc.material_request)["task"].get("help") or [], [])
		# The draft that was begun says so, and ERPNext books it no more.
		task = self.banner(self.keeper, MOVE, begun.name)["task"]
		self.assertEqual(task["title"], "These goods are not to be brought any more")
		self.assertIsNone(task["action"])
		self.refused("stopped", as_user, self.keeper, begun.submit)
		self.refused("not being brought any more", as_user, self.keeper, bring.buy_instead, doc.name)

	def test_when_the_shelf_is_empty_that_is_the_main_press(self):
		self.put(self.stores, 2)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		# Somebody sold one at the till of that store.
		out = frappe.get_doc(
			{
				"doctype": MOVE,
				"stock_entry_type": "Material Issue",
				"purpose": "Material Issue",
				"company": erp.COMPANY,
				"items": [{"item_code": self.item, "qty": 1, "s_warehouse": self.stores}],
			}
		)
		out.insert(ignore_permissions=True)
		out.submit()
		task = self.task(doc, self.keeper)
		self.assertIn(f"{self.stores} holds only 1 of Claw Hammer now", task["why"])
		self.assertEqual(task["action"]["method"], bring.BUY_INSTEAD)
		task = self.banner(self.keeper, MR, move.name)["task"]
		self.assertEqual((task["action"]["kind"], task["action"]["request"]), ("press", doc.name))

	def test_closing_the_request_stops_the_move(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		as_user(self.seller, requests.close_without_goods, doc.name, "The customer changed their mind.")
		self.assertEqual(self.again(doc).status, CLOSED)
		self.assertEqual(frappe.db.get_value(MR, move.name, "status"), "Stopped")

	def test_a_move_that_somebody_stopped_is_asked_for_again(self):
		self.put(self.stores, 5)
		doc = self.ask(quantity=2)
		_page, move = self.bring(doc)
		move.reload()
		move.update_status("Stopped")
		task = self.page(doc, self.seller)["next"]
		self.assertEqual(task["title"], "These goods are not brought any more")
		# They still stand there: having them brought is the main press again, and buying is beside it.
		self.assertEqual(task["action"]["label"], "Have them brought from Requests Stores")
		self.assertEqual(self.ways(task), ["Ask for the goods again"])
		_page, again = self.bring(doc)
		self.assertNotEqual(again.name, move.name)
		self.assertEqual(again.docstatus, 1)


class TestNothingIsComing(BringCase):
	def test_one_press_asks_for_the_goods_afresh(self):
		doc = self.ask(quantity=2)
		bought = frappe.get_doc(MR, self.submit_request(doc))
		self.refused("on their way", as_user, self.buyer, bring.ask_again, doc.name)
		bought.update_status("Stopped")
		page = as_user(self.buyer, bring.ask_again, doc.name)
		doc = self.again(doc)
		self.assertNotEqual(doc.material_request, bought.name)
		self.assertEqual(self.rows(doc.material_request), [(self.item, self.shop, 2)])
		self.assertEqual(page["next"]["key"], "request_draft")

	def test_goods_that_are_in_stock_by_now_are_found(self):
		doc = self.ask(quantity=2)
		frappe.get_doc(MR, self.submit_request(doc)).update_status("Stopped")
		erp.stock(self.item, self.shop, 2)
		# The page does not ask for a press: the round marks the request.
		self.assertEqual(self.task(doc, self.seller)["key"], "marking")
		requests.look_at_all_waiting(commit=False)
		self.assertEqual(self.again(doc).status, ARRIVED)


class TestAMoveNobodyAskedForAtAShop(BringCase):
	def reorder(self, pieces=4):
		"""ERPNext's own reorder from a central store, as it writes and submits it."""
		move = frappe.get_doc(
			{
				"doctype": MR,
				"material_request_type": "Material Transfer",
				"company": erp.COMPANY,
				"transaction_date": nowdate(),
				"schedule_date": nowdate(),
				"items": [
					{
						"item_code": self.item,
						"qty": pieces,
						"uom": "Nos",
						"schedule_date": nowdate(),
						"from_warehouse": self.stores,
						"warehouse": self.shop,
					}
				],
			}
		)
		move.items[0].uom = frappe.db.get_value("Item", self.item, "stock_uom")
		move.insert(ignore_permissions=True)
		move.submit()
		return move

	def test_it_stands_on_the_storekeepers_first_page_and_is_led_the_same_way(self):
		self.put(self.stores, 5)
		move = self.reorder()
		groups = {group["key"]: group for group in as_user(self.keeper, simple.home)["buying"]}
		[row] = groups["bring"]["rows"]
		self.assertEqual(row["title"], "Bring the goods, then book the move")
		self.assertIn(f"4 {X} Claw Hammer from {self.stores} to {self.shop}", row["line"])
		task = self.banner(self.keeper, MR, move.name)["task"]
		self.assertEqual(task["action"]["method"], bring.MAKE_MOVE)
		entry = self.book(move)
		self.assertEqual(self.held(self.shop), 4)
		self.assertIsNone(self.banner(self.keeper, MOVE, entry.name)["task"]["action"])
		self.assertEqual(self.banner(self.keeper, MR, move.name)["task"]["title"], "All of it was brought")
		groups = {group["key"] for group in as_user(self.keeper, simple.home)["buying"]}
		self.assertNotIn("bring", groups)
		self.refused("Nothing is left to bring", as_user, self.keeper, bring.to_bring, move.name)

	def test_a_customer_it_covers_waits_for_it(self):
		self.put(self.stores, 5)
		move = self.reorder()
		doc = self.ask(quantity=2)
		self.assertEqual((flt(doc.added_qty), doc.covered_by), (0, f"Material Request {move.name}"))
		task = self.task(doc, self.keeper)
		self.assertEqual((task["key"], task["queue"]), ("to_move", "bring"))
		self.assertEqual(task["action"]["method"], bring.MAKE_MOVE)
		self.book(move)
		requests.look_at_arrivals(commit=False)
		self.assertEqual(self.again(doc).status, ARRIVED)


class TestGoodsWithNumbers(BringCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)

	def test_the_storekeeper_ticks_the_pieces_that_go(self):
		drill = make_item("BRING-DRILL", item_name="Practice Drill", has_serial_no=1).name
		self.put(self.stores, 3, drill, use_serial_batch_fields=1, serial_no="B-1\nB-2\nB-3")
		doc = self.ask(item=drill, quantity=1)
		_page, move = self.bring(doc)
		entry = as_user(self.keeper, bring.to_bring, move.name)
		self.assertEqual(entry.items[0].serial_no.split("\n"), ["B-1", "B-2", "B-3"])
		as_user(self.keeper, entry.insert)
		task = self.banner(self.keeper, MOVE, entry.name)["task"]
		self.assertEqual(
			(task["action"]["kind"], task["title"]), ("which", f"Say which pieces go to {self.shop}")
		)
		entry.items[0].serial_no = "B-2"
		as_user(self.keeper, entry.save)
		self.assertEqual(self.banner(self.keeper, MOVE, entry.name)["task"]["action"]["kind"], "submit")
		as_user(self.keeper, entry.submit)
		self.assertEqual(
			[frappe.db.get_value("Serial No", one, "warehouse") for one in ("B-1", "B-2")],
			[self.stores, self.shop],
		)

	def test_the_batch_that_goes_is_filled_in(self):
		cream = make_item("BRING-CREAM", item_name="Practice Cream", has_batch_no=1).name
		for batch in ("BRING-LOT-1", "BRING-LOT-2"):
			if not frappe.db.exists("Batch", batch):
				frappe.get_doc({"doctype": "Batch", "batch_id": batch, "item": cream}).insert(
					ignore_permissions=True
				)
			self.put(self.stores, 2, cream, use_serial_batch_fields=1, batch_no=batch)
		doc = self.ask(item=cream, quantity=3)
		_page, move = self.bring(doc)
		entry = self.book(move)
		self.assertEqual(sorted(flt(row.qty) for row in entry.items), [1, 2])
		self.assertEqual({row.batch_no for row in entry.items}, {"BRING-LOT-1", "BRING-LOT-2"})
		self.assertEqual(self.held(self.shop, cream), 3)
