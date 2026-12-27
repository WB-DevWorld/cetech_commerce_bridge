# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Goods with a serial number or a batch at the till (till_numbers.py), and which come back (till_returns.py)."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase

from cetech_commerce_bridge import hooks, till_numbers
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.till_numbers import (
	TillSaleBundle,
	booking_begins,
	booking_ends,
	numbers_already_sold,
	numbers_to_sell,
	short_batches_left_open,
	why_not,
)
from cetech_commerce_bridge.till_returns import _pieces

HERE = "cetech_commerce_bridge.till_numbers"
SERIAL_NO = "erpnext.stock.doctype.serial_no.serial_no"


def _may(*allowed):
	"""A login with these rights and no others: ``"Sales Invoice create"``."""
	return patch.object(
		frappe, "has_permission", lambda doctype, ptype="read", *args, **more: f"{doctype} {ptype}" in allowed
	)


class TestTheHooks(PIMTestCase):
	def test_the_till_asks_here(self):
		asked = hooks.override_whitelisted_methods
		self.assertEqual(asked[f"{SERIAL_NO}.get_pos_reserved_serial_nos"], f"{HERE}.numbers_already_sold")
		self.assertEqual(asked[f"{SERIAL_NO}.auto_fetch_serial_number"], f"{HERE}.numbers_to_sell")

	def test_both_kinds_of_till_sale_are_booked_here(self):
		for doctype in ("Sales Invoice", "POS Invoice"):
			said = frappe.get_hooks("doc_events")[doctype]
			self.assertIn(f"{HERE}.booking_begins", said["before_submit"])
			self.assertIn(f"{HERE}.booking_ends", said["on_submit"])
			self.assertIn(f"{HERE}.short_batches_left_open", said["before_validate"])

	def test_what_a_pos_invoice_did_before_it_still_does(self):
		said = frappe.get_hooks("doc_events")["POS Invoice"]
		for event in ("on_submit", "on_cancel"):
			self.assertIn("cetech_commerce_bridge.woocommerce.stock.on_selling_document", said[event])


class TestNumbersForACashier(PIMTestCase):
	def test_a_cashier_who_may_not_read_pos_invoices_is_told_the_numbers_only(self):
		with (
			_may("Sales Invoice create"),
			patch.object(till_numbers, "get_reserved_serial_nos_for_pos", return_value=["N-1"]) as asked,
		):
			self.assertEqual(numbers_already_sold('{"item_code": "DRILL", "warehouse": "Shelf"}'), ["N-1"])
			self.assertEqual(asked.call_args.args[0].item_code, "DRILL")

	def test_everybody_else_gets_erpnexts_own_answer_or_refusal(self):
		for rights in (("POS Invoice read", "Sales Invoice create"), ()):
			with (
				_may(*rights),
				patch.object(till_numbers, "get_pos_reserved_serial_nos", return_value=["own"]) as own,
			):
				self.assertEqual(numbers_already_sold({"item_code": "DRILL"}), ["own"])
				own.assert_called_once_with({"item_code": "DRILL"})

	def test_the_button_for_numbers_leaves_out_what_a_till_sold(self):
		def fetch(qty, item_code, warehouse, for_doctype=None, exclude_sr_nos=None):
			return [qty, for_doctype, exclude_sr_nos]

		asked = {"qty": 2, "item_code": "DRILL", "warehouse": "Shelf", "for_doctype": "POS Invoice"}
		with (
			patch.object(till_numbers, "auto_fetch_serial_number", fetch),
			patch.object(till_numbers, "get_reserved_serial_nos_for_pos", return_value=["N-1"]),
		):
			with _may("Sales Invoice create"):
				self.assertEqual(
					numbers_to_sell(**asked, exclude_sr_nos='["N-9"]'), [2, None, ["N-9", "N-1"]]
				)
			with _may("POS Invoice read"):
				self.assertEqual(numbers_to_sell(**asked), [2, "POS Invoice", None])

	def test_why_a_scanned_number_cannot_be_sold_here(self):
		pieces = {
			"N-1": {"name": "N-1", "warehouse": "Shelf", "status": "Active"},
			"N-2": {"name": "N-2", "warehouse": "Damaged", "status": "Active"},
			"N-3": {"name": "N-3", "warehouse": None, "status": "Delivered"},
			"N-4": {"name": "N-4", "warehouse": None, "status": "Inactive"},
		}

		def value(_doctype, number, *_args, **_more):
			return frappe._dict(pieces[number]) if number in pieces else None

		with _may("Sales Invoice create"), patch.object(frappe.db, "get_value", value):
			self.assertIsNone(why_not("N-1", "Shelf"))
			self.assertIsNone(why_not("N-0", "Shelf"), "a number nobody knows is ERPNext's to answer")
			self.assertIn("stands in Damaged", why_not("N-2", "Shelf"))
			self.assertIn("was sold already", why_not("N-3", "Shelf"))
			self.assertIn("not in stock", why_not("N-4", "Shelf"))
		with _may(), self.assertRaises(frappe.PermissionError):
			why_not("N-1", "Shelf")


class TestTheListOfNumbersBelongsToItsSale(PIMTestCase):
	def setUp(self):
		super().setUp()
		self.addCleanup(booking_ends, None)
		frappe.set_user("Guest")

	def _bundle(self, of="S-1", kind="Sales Invoice"):
		return frappe.get_doc({"doctype": "Serial and Batch Bundle", "voucher_type": kind, "voucher_no": of})

	def _refused(self, bundle):
		for right in ("create", "write", "submit"):
			with self.assertRaises(frappe.PermissionError):
				bundle.check_permission(right)
		frappe.clear_messages()

	def _sale(self, **values):
		return frappe._dict(
			{"doctype": "Sales Invoice", "name": "S-1", "is_pos": 1, "update_stock": 1, **values}
		)

	def test_erpnexts_own_record_has_it(self):
		self.assertIsInstance(self._bundle(), TillSaleBundle)

	def test_only_while_its_own_sale_is_booked(self):
		self._refused(self._bundle())
		booking_begins(self._sale())
		for right in ("create", "write", "submit"):
			self._bundle().check_permission(right)
		self._refused(self._bundle(of="S-2"))
		self._refused(self._bundle(kind="POS Invoice"))
		self._refused(self._bundle(of=None))
		booking_ends(self._sale())
		self._refused(self._bundle())

	def test_a_desk_invoice_and_one_without_stock_open_nothing(self):
		for values in ({"is_pos": 0}, {"update_stock": 0}):
			booking_begins(self._sale(**values))
			self._refused(self._bundle())


class TestABatchThatDoesNotHoldEnough(PIMTestCase):
	def _after(self, *rows, held=2, picks=1, **values):
		sale = frappe._dict(
			{
				"is_pos": 1,
				"update_stock": 1,
				"items": [
					frappe._dict({"item_code": "CREAM", "warehouse": "Shelf", "conversion_factor": 1, **row})
					for row in rows
				],
				**values,
			}
		)
		with (
			patch.object(frappe.db, "get_single_value", return_value=picks),
			patch.object(till_numbers, "get_batch_qty_for_stock", return_value=held),
		):
			short_batches_left_open(sale)
		return [row.batch_no for row in sale["items"]]

	def test_more_than_it_holds_is_left_to_erpnext(self):
		self.assertEqual(self._after({"qty": 2, "batch_no": "A"}), ["A"])
		self.assertEqual(self._after({"qty": 3, "batch_no": "A"}), [None])
		self.assertEqual(
			self._after({"qty": 1, "batch_no": "A", "conversion_factor": 6}), [None], "a pack of six"
		)

	def test_two_lines_of_one_batch_count_together(self):
		self.assertEqual(
			self._after(
				{"qty": 2, "batch_no": "A"}, {"qty": 1, "batch_no": "A"}, {"qty": 2, "batch_no": "B"}
			),
			[None, None, "B"],
		)

	def test_a_return_a_desk_invoice_and_a_site_that_does_not_pick_stay_as_they_are(self):
		short = {"qty": 3, "batch_no": "A"}
		self.assertEqual(self._after(short, is_return=1), ["A"])
		self.assertEqual(self._after(short, is_pos=0), ["A"])
		self.assertEqual(self._after(short, picks=0), ["A"])
		self.assertEqual(self._after({**short, "serial_no": "N-1"}), ["A"], "its numbers say which batch")


class TestWhichPiecesCameWithASale(PIMTestCase):
	def setUp(self):
		super().setUp()
		erp.test_company()

	def _told(self, came_back=(), **line):
		row = frappe._dict({"doctype": "Sales Invoice Item", "name": "_BTN-L", **line})
		with patch(
			"cetech_commerce_bridge.till_returns.get_returned_serial_nos", return_value=list(came_back)
		):
			return _pieces(row, frappe._dict(doctype="Sales Invoice", name="_BTN"))

	def test_the_numbers_the_customer_still_has(self):
		self.assertEqual(
			self._told(serial_no="N-1\nN-2\nN-3", came_back=["N-2"]),
			{"numbers": ["N-1", "N-3"], "batches": []},
		)

	def test_goods_without_numbers_have_their_batch_or_nothing(self):
		self.assertEqual(self._told(batch_no="A"), {"numbers": [], "batches": ["A"]})
		self.assertEqual(self._told(), {"numbers": [], "batches": []})

	def test_what_erpnext_picked_by_itself_is_read_from_its_list(self):
		for idx, (number, batch) in enumerate((("N-1", "A"), ("N-2", "A"), ("N-3", "B")), 1):
			frappe.get_doc(
				{
					"doctype": "Serial and Batch Entry",
					"name": f"_BTN-{idx}",
					"parent": "_BTN-B",
					"parenttype": "Serial and Batch Bundle",
					"parentfield": "entries",
					"idx": idx,
					"serial_no": number,
					"batch_no": batch,
				}
			).db_insert()
		self.assertEqual(
			self._told(serial_and_batch_bundle="_BTN-B", came_back=["N-1"]),
			{"numbers": ["N-2", "N-3"], "batches": ["A", "B"]},
		)
