# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Serial numbers, batches and expiry dates on the way of the goods (guided/numbers.py).

A drill with a serial number and a cream with a batch and an expiry date are received, checked, put on the
shelf, sent back to the supplier, sent out with an order and brought back by the customer. The records and
the stock are ERPNext's own, and the numbers are read afterwards from what ERPNext booked. All made up.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return
from frappe.utils import add_days, flt, getdate, nowdate

from cetech_commerce_bridge.guided import checking, damaged, numbers
from cetech_commerce_bridge.guided import orders as guided_orders
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import as_user
from cetech_commerce_bridge.tests.test_guided_damaged import DamagedCase

PR = "Purchase Receipt"
MOVE = "Stock Entry"
NOTE = "Delivery Note"
BUNDLE = "Serial and Batch Bundle"
LATER = add_days(nowdate(), 200)
SOONER = add_days(nowdate(), 90)


class NumbersCase(DamagedCase):
	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)
		self.drill = make_item("NUM-DRILL", item_name="Practice Drill", has_serial_no=1).name
		self.cream = make_item(
			"NUM-CREAM", item_name="Practice Cream", has_batch_no=1, has_expiry_date=1
		).name

	def coming(self, item, quantity, good=None, bad=0, into=None):
		"""A draft Purchase Receipt for this Item, counted and saved by the storekeeper."""
		self.item = item
		receipt = frappe.get_doc(PR, self.receipt(self.plain_order(quantity)))
		good = quantity if good is None else good
		[row] = receipt.items
		row.update({"qty": good, "rejected_qty": bad, "received_qty": good + bad})
		row.update({"warehouse": into or self.area, "rejected_warehouse": self.broken if bad else None})
		as_user(self.keeper, receipt.save)
		return receipt

	def write(self, doc, user=None, doctype=PR, **given):
		row = {"row": doc.items[0].name, **given}
		return as_user(user or self.keeper, numbers.write, doc.name, [row], doctype)

	def submitted(self, receipt):
		receipt.reload()
		as_user(self.keeper, receipt.submit)
		return receipt.name

	def drills(self, *good, bad=(), into=None):
		"""A submitted Purchase Receipt of drills with these serial numbers."""
		receipt = self.coming(self.drill, len(good) + len(bad), len(good), len(bad), into)
		self.write(receipt, serials="\n".join(good), bad_serials="\n".join(bad))
		return self.submitted(receipt)

	def refused(self, words, call, *args, **kwargs):
		with self.assertRaises(frappe.ValidationError) as caught:
			call(*args, **kwargs)
		self.assertIn(words, frappe.utils.strip_html(str(caught.exception)))

	def where(self, *serials):
		return [frappe.db.get_value("Serial No", serial, "warehouse") for serial in serials]

	def booked(self, doctype, name):
		"""``{warehouse: {number: pieces}}`` as ERPNext's own bundles hold them."""
		found = {}
		for entry in frappe.db.sql(
			"""select b.warehouse, e.batch_no, e.serial_no, e.qty
			from `tabSerial and Batch Bundle` b
			join `tabSerial and Batch Entry` e on e.parent = b.name
			where b.voucher_type = %s and b.voucher_no = %s and b.docstatus = 1 and b.is_cancelled = 0""",
			(doctype, name),
			as_dict=True,
		):
			at = found.setdefault(entry.warehouse, {})
			number = entry.serial_no or entry.batch_no
			at[number] = at.get(number, 0) + flt(entry.qty)
		return found


class TestWrittenWhereTheGoodsAreCounted(NumbersCase):
	def test_the_numbers_come_before_the_goods_go_into_stock(self):
		receipt = self.coming(self.drill, 2)
		task = self.banner(self.keeper, PR, receipt.name)["task"]
		self.assertEqual(task["title"], "Write down the serial number of each piece")
		self.assertEqual(
			(task["action"]["kind"], task["action"]["label"]), ("numbers", "Write the serial numbers")
		)
		[line] = as_user(self.keeper, numbers.window, receipt.name)
		self.assertEqual(
			(line.good, line.bad, line.serial, line.batch, line.done), (2, 0, True, False, False)
		)

		self.assertEqual(self.write(receipt, serials="N-1\n N-2 ")["left"], 0)
		task = self.banner(self.keeper, PR, receipt.name)["task"]
		self.assertEqual(task["action"]["label"], "Put the goods into stock")
		self.assertEqual([way["kind"] for way in task["also"]], ["numbers"])
		self.submitted(receipt)
		self.assertEqual(self.where("N-1", "N-2"), [self.area, self.area])

	def test_goods_without_a_number_are_not_asked_about(self):
		receipt = frappe.get_doc(PR, self.receipt(self.plain_order()))
		self.assertEqual(numbers.of_receipt(receipt), [])
		self.assertEqual(self.banner(self.keeper, PR, receipt.name)["task"]["action"]["kind"], "submit")
		# Nor an Item that numbers its pieces by itself.
		own = make_item(
			"NUM-OWN", item_name="Own Series", has_serial_no=1, serial_no_series="OWN-.#####"
		).name
		self.assertIsNone(numbers.asked_for(own))

	def test_somebody_who_may_not_write_them_is_refused_and_reads_who_does(self):
		receipt = self.coming(self.drill, 1)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.seller, numbers.window, receipt.name)
		with patch.object(guided, "_may", lambda doctype, *_rest: doctype != BUNDLE):
			task = self.banner(self.keeper, PR, receipt.name)["task"]
		self.assertEqual((task["mine"], task["action"]), (False, None))
		self.assertIn("Somebody whose login may make a Serial and Batch Bundle", task["who"])

	def test_serial_numbers_that_cannot_be_right_are_refused_and_nothing_is_written(self):
		self.drills("N-1")
		receipt = self.coming(self.drill, 2)
		self.refused(
			"2 good pieces were counted, and serial numbers for 1", self.write, receipt, serials="N-2"
		)
		self.refused("N-2 is written twice", self.write, receipt, serials="N-2\nN-2")
		self.refused("N-1 is in stock already", self.write, receipt, serials="N-1\nN-2")
		other = make_item("NUM-SAW", item_name="Practice Saw", has_serial_no=1).name
		frappe.get_doc(
			{"doctype": "Serial No", "serial_no": "N-9", "item_code": other, "company": erp.COMPANY}
		).insert(ignore_permissions=True)
		self.refused("N-9 is the number of a piece of", self.write, receipt, serials="N-9\nN-2")
		self.assertFalse(numbers.of_receipt(frappe.get_doc(PR, receipt.name))[0].serials)

	def test_a_batch_keeps_the_expiry_date_that_stands_on_the_pack(self):
		receipt = self.coming(self.cream, 10, good=9, bad=1)
		self.assertEqual(
			self.banner(self.keeper, PR, receipt.name)["task"]["title"],
			"Write down the batch and its expiry date",
		)
		lot = {"batch": "L-1", "good": 9, "bad": 1}
		self.refused("write the expiry date", self.write, receipt, batches=[lot])
		self.refused(
			"write the batch number", self.write, receipt, batches=[{**lot, "batch": "", "expiry": LATER}]
		)
		self.refused(
			"Expired goods are not taken in as good ones",
			self.write,
			receipt,
			batches=[{**lot, "expiry": add_days(nowdate(), -1)}],
		)
		self.write(receipt, batches=[{**lot, "expiry": LATER}])
		self.assertEqual(getdate(frappe.db.get_value("Batch", "L-1", "expiry_date")), getdate(LATER))
		self.submitted(receipt)
		self.assertEqual(self.booked(PR, receipt.name), {self.area: {"L-1": 9}, self.broken: {"L-1": 1}})

	def test_several_batches_share_the_pieces_and_a_pack_without_a_number_gets_one(self):
		receipt = self.coming(self.cream, 10, good=9, bad=1)
		first = {"batch": "L-1", "expiry": LATER, "good": 6, "bad": 0}
		second = {"unnumbered": 1, "expiry": SOONER, "good": 2, "bad": 1}
		self.refused(
			"9 good pieces were counted, and 8 are written", self.write, receipt, batches=[first, second]
		)
		self.refused(
			"the same batch is written twice",
			self.write,
			receipt,
			batches=[first, {**first, "good": 3, "bad": 1}],
		)
		self.write(receipt, batches=[first, {**second, "good": 3}])
		own = f"{receipt.name}-1-2"
		self.submitted(receipt)
		self.assertEqual(
			self.booked(PR, receipt.name), {self.area: {"L-1": 6, own: 3}, self.broken: {own: 1}}
		)

	def test_a_number_that_another_product_has_and_a_date_that_is_on_record(self):
		salve = make_item("NUM-SALVE", item_name="Practice Salve", has_batch_no=1, has_expiry_date=1).name
		frappe.get_doc({"doctype": "Batch", "batch_id": "L-1", "item": salve, "expiry_date": LATER}).insert(
			ignore_permissions=True
		)
		receipt = self.coming(self.cream, 4)
		said = self.write(receipt, batches=[{"batch": "L-1", "expiry": LATER, "good": 4}])["said"]
		self.assertIn(f"this one is kept as L-1 {self.cream}", said)
		# Its own batch, written on this receipt: the date can still be corrected.
		self.write(receipt, batches=[{"batch": f"L-1 {self.cream}", "expiry": SOONER, "good": 4}])
		self.assertEqual(
			getdate(frappe.db.get_value("Batch", f"L-1 {self.cream}", "expiry_date")), getdate(SOONER)
		)
		self.submitted(receipt)
		# On another receipt it cannot: goods may have been sold by the date on record.
		later = self.coming(self.cream, 2)
		self.refused(
			"is on record with the expiry date",
			self.write,
			later,
			batches=[{"batch": f"L-1 {self.cream}", "expiry": LATER, "good": 2}],
		)

	def test_a_count_that_is_corrected_asks_for_the_batches_again(self):
		receipt = self.coming(self.cream, 5)
		self.write(
			receipt,
			batches=[
				{"batch": "L-1", "expiry": LATER, "good": 3},
				{"batch": "L-2", "expiry": SOONER, "good": 2},
			],
		)
		receipt.reload()
		held = receipt.items[0].serial_and_batch_bundle
		self.assertTrue(held)
		receipt.items[0].update({"qty": 4, "received_qty": 4})
		# ERPNext refuses this save where the list still holds five.
		as_user(self.keeper, receipt.save)
		self.assertFalse(receipt.items[0].serial_and_batch_bundle)
		self.assertFalse(frappe.db.exists(BUNDLE, held))
		[line] = as_user(self.keeper, numbers.window, receipt.name)
		self.assertFalse(line.done)
		self.assertEqual({one["batch"] for one in line.known}, {"L-1", "L-2"})
		self.assertEqual(self.banner(self.keeper, PR, receipt.name)["task"]["action"]["kind"], "numbers")

	def test_a_submitted_receipt_keeps_its_numbers(self):
		name = self.drills("N-1")
		self.refused("was submitted already", numbers.window, name)
		self.refused("was submitted already", numbers.write, name, [])


class TestToTheShelfAndBack(NumbersCase):
	def test_the_move_names_each_batch_and_the_pieces_that_stand_there(self):
		receipt = self.coming(self.cream, 5)
		self.write(
			receipt,
			batches=[
				{"batch": "L-1", "expiry": LATER, "good": 3},
				{"batch": "L-2", "expiry": SOONER, "good": 2},
			],
		)
		move = self.move(self.submitted(receipt))
		self.assertEqual([(row.batch_no, flt(row.qty)) for row in move.items], [("L-1", 3), ("L-2", 2)])
		self.assertEqual(self.booked(MOVE, move.name)[self.shop], {"L-1": 3, "L-2": 2})

	def test_fewer_pieces_than_numbers_are_ticked_and_the_rest_stays_a_task(self):
		receipt = self.drills("N-1", "N-2", "N-3")
		move = self.move(receipt, submit=False, qty=2, transfer_qty=2)
		task = self.banner(self.keeper, MOVE, move.name)["task"]
		self.assertEqual(
			(task["title"], task["action"]["kind"]), ("Say which pieces go to the shelf", "which")
		)
		move.items[0].serial_no = "N-1\nN-3"
		as_user(self.keeper, move.save)
		self.assertEqual(self.banner(self.keeper, MOVE, move.name)["task"]["action"]["kind"], "submit")
		as_user(self.keeper, move.submit)
		self.assertEqual(self.where("N-1", "N-2", "N-3"), [self.shop, self.area, self.shop])
		# What was left behind is offered again, by its own number.
		again = as_user(self.keeper, checking.to_the_shelf, receipt)
		self.assertEqual([(row.serial_no, flt(row.qty)) for row in again.items], [("N-2", 1)])

	def test_goods_that_no_receipt_accounts_for_are_named_too(self):
		self.drills("N-1", "N-2", "N-3", into=self.shop)
		there = frappe.get_doc(
			{
				"doctype": MOVE,
				"stock_entry_type": "Material Transfer",
				"company": erp.COMPANY,
				"items": [
					{
						"item_code": self.drill,
						"qty": 2,
						"s_warehouse": self.shop,
						"t_warehouse": self.area,
						"use_serial_batch_fields": 1,
						"serial_no": "N-1\nN-3",
					}
				],
			}
		)
		as_user(self.keeper, there.insert)
		as_user(self.keeper, there.submit)
		move = as_user(self.keeper, checking.rest_to_the_shelf, self.area)
		mine = [row for row in move.items if row.item_code == self.drill]
		self.assertEqual([set(row.serial_no.split("\n")) for row in mine], [{"N-1", "N-3"}])

	def test_the_piece_that_was_turned_down_goes_back_and_not_a_good_one(self):
		"""ERPNext's own return of what was turned down names the serial numbers of the good pieces."""
		receipt = self.drills("N-1", "N-2", bad=["N-3"])
		back = self.back(receipt)
		self.assertEqual([(row.serial_no, flt(row.qty)) for row in back.items], [("N-3", -1)])
		self.assertEqual(self.where("N-1", "N-2", "N-3"), [self.area, self.area, None])

	def test_a_piece_found_bad_when_it_was_checked_goes_back_by_its_number(self):
		receipt = self.drills("N-1", "N-2")
		move = as_user(self.keeper, checking.to_the_shelf, receipt)
		[row] = move.items
		row.update({"qty": 1, "transfer_qty": 1, "serial_no": "N-1"})
		apart = frappe.copy_doc(row)
		apart.update({"t_warehouse": self.broken, "serial_no": "N-2"})
		move.append("items", apart)
		as_user(self.keeper, move.insert)
		as_user(self.keeper, move.submit)
		back = as_user(self.buyer, damaged.send_back, receipt)
		self.assertEqual([(row.serial_no, flt(row.qty)) for row in back.items], [("N-2", -1)])


class TestOutWithAnOrder(NumbersCase):
	def note(self, item, quantity, submit=False):
		erp.selling_setup()
		customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "Practice Buyer", "customer_type": "Individual"}
		).insert(ignore_permissions=True)
		note = frappe.get_doc(
			{
				"doctype": NOTE,
				"company": erp.COMPANY,
				"customer": customer.name,
				"currency": erp.currency(),
				"conversion_rate": 1,
				"selling_price_list": erp.PRICE_LIST,
				"price_list_currency": erp.currency(),
				"plc_conversion_rate": 1,
				"items": [{"item_code": item, "qty": quantity, "rate": 50, "warehouse": self.shop}],
			}
		)
		return as_user(self.keeper, note.insert)

	def card(self, note):
		"""The card of an order's page after the part on its goods (guided/orders.py)."""
		button = {"label": "The goods left", "action": "submit_here"}
		card = {"why": "Press it when the goods leave.", "tip": None, "buttons": [button]}
		as_user(self.keeper, guided_orders._which_pieces, card, button, note)
		return card

	def test_the_parcel_is_booked_with_the_pieces_that_are_in_it(self):
		self.drills("N-1", "N-2", "N-3", into=self.shop)
		self.drills("N-4")
		note = self.note(self.drill, 1)
		card = self.card(note)
		self.assertEqual([one["action"] for one in card["buttons"]], ["numbers_here"])
		self.assertIn("Write the serial number of each piece of Practice Drill", card["why"])

		self.refused("not on record as a number of", self.write, note, doctype=NOTE, serials="N-8")
		self.refused("N-4 stands in", self.write, note, doctype=NOTE, serials="N-4")
		self.refused("1 pieces are on the Delivery Note", self.write, note, doctype=NOTE, serials="N-1\nN-2")
		# The youngest: ERPNext by itself would have booked N-1 out.
		self.assertEqual(self.write(note, doctype=NOTE, serials="N-3")["left"], 0)
		note.reload()
		self.assertEqual(
			[one["action"] for one in self.card(note)["buttons"]], ["submit_here", "numbers_here"]
		)
		as_user(self.keeper, note.submit)
		self.assertEqual(self.where("N-1", "N-2", "N-3"), [self.shop, self.shop, None])
		again = self.note(self.drill, 1)
		self.refused("N-3 is not in stock any more", self.write, again, doctype=NOTE, serials="N-3")

	def test_the_batches_to_pack_are_named_and_are_the_ones_booked(self):
		frappe.db.set_single_value("Stock Settings", "pick_serial_and_batch_based_on", "Expiry")
		receipt = self.coming(self.cream, 5, into=self.shop)
		self.write(
			receipt,
			batches=[
				{"batch": "L-1", "expiry": LATER, "good": 3},
				{"batch": "L-2", "expiry": SOONER, "good": 2},
			],
		)
		self.submitted(receipt)
		note = self.note(self.cream, 3)
		card = self.card(note)
		self.assertIn("Pack these: Practice Cream: 2 of batch L-2 (expires", card["tip"])
		self.assertIn("1 of batch L-1 (expires", card["tip"])
		self.assertEqual([one["action"] for one in card["buttons"]], ["submit_here"])
		as_user(self.keeper, note.submit)
		self.assertEqual(self.booked(NOTE, note.name), {self.shop: {"L-2": -2, "L-1": -1}})

	def test_a_customer_brings_one_back_and_it_is_ticked_by_its_number(self):
		self.drills("N-1", "N-2", into=self.shop)
		note = self.note(self.drill, 2)
		self.write(note, doctype=NOTE, serials="N-1\nN-2")
		note.reload()
		as_user(self.keeper, note.submit)
		back = as_user(self.keeper, make_sales_return, note.name)
		back.items[0].qty = -1
		as_user(self.keeper, back.insert)
		here = (NOTE, back.name)
		card = as_user(self.keeper, guided_orders._on_its_return, {}, here)
		self.assertEqual(
			(card["title"], card["buttons"][0]["action"]), ("Say which pieces came back", "which_here")
		)
		back.items[0].serial_no = "N-2"
		as_user(self.keeper, back.save)
		card = as_user(self.keeper, guided_orders._on_its_return, {}, here)
		self.assertEqual(card["title"], "Book the goods back into stock")
		as_user(self.keeper, back.submit)
		self.assertEqual(self.where("N-1", "N-2"), [None, self.shop])
