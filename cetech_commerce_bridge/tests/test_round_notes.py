# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Two rounds, or many stops, that write on one Store Connection at the same moment (round_notes.py).

The clash is a real one: a second connection to the database writes the same record while the round is
part way through. So these tests commit, and what they make is deleted at the end. No shop is reached.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.base import PIMTestCase
from cetech_pim.tests.factories import make_instance, make_system

from cetech_commerce_bridge import round_notes
from cetech_commerce_bridge.medusa import comparison as medusa_comparison
from cetech_commerce_bridge.medusa import (
	delivery_settings,
	exchange_rate,
	products,
	sale_prices,
	tax_lines,
	trade_prices,
)
from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa import stock as medusa_stock
from cetech_commerce_bridge.medusa import stops as medusa_stops
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.woocommerce import b2bking, orders, prices, stock, stops

CONNECTION = round_notes.CONNECTION
SYSTEM, STORE = "clashing_shop", "clashing_store"
BUSY = frappe.QueryDeadlockError(1020, "Record has changed since last read in table")


class TestTwoRoundsAtOnce(PIMTestCase):
	def setUp(self):
		super().setUp()
		self.remove()
		make_instance(STORE, "Clashing Store", make_system(SYSTEM, "Clashing Shop").name)
		connection = frappe.new_doc(CONNECTION)
		connection.update({"external_instance": STORE, "store_kind": "woocommerce"})
		connection.db_insert()
		self.connection = connection.name
		frappe.db.commit()
		self.other = frappe.database.get_db(
			socket=frappe.conf.db_socket,
			host=frappe.conf.db_host,
			port=frappe.conf.db_port,
			user=frappe.conf.db_user or frappe.conf.db_name,
			password=frappe.conf.db_password,
			cur_db_name=frappe.conf.db_name,
		)
		self.other.connect()

	def tearDown(self):
		self.other.close()
		frappe.db.rollback()
		self.remove()
		super().tearDown()

	def remove(self):
		frappe.db.delete(CHANGE, {"external_instance": STORE})
		frappe.db.delete(CONNECTION, {"external_instance": STORE})
		frappe.db.delete("PIM External Instance", {"name": STORE})
		frappe.db.delete("PIM External System", {"name": SYSTEM})
		frappe.db.commit()

	def work(self, key):
		"""What a round does before its words: it reads the connection and lists a change."""
		frappe.db.get_value(CONNECTION, self.connection, "last_stock_note")
		change = frappe.new_doc(CHANGE)
		change.update(
			{
				"title": key,
				"external_instance": STORE,
				"operation": "stock.save",
				"business_key": key,
				"status": "Waiting",
				"idempotency_key": key,
			}
		)
		change.db_insert()

	def another_round_writes(self, words):
		self.other.sql(
			f"update `tab{CONNECTION}` set last_compared_note = %s where name = %s", (words, self.connection)
		)
		self.other.commit()

	def kept(self, key):
		self.other.rollback()
		return bool(
			self.other.sql(
				f"select name from `tab{CHANGE}` where external_instance = %s and business_key = %s",
				(STORE, key),
			)
		)

	def test_the_clash_is_real_and_used_to_undo_the_work(self):
		self.work("undone")
		self.another_round_writes("the first")
		with self.assertRaises(frappe.QueryDeadlockError):
			frappe.db.set_value(
				CONNECTION, self.connection, "last_stock_note", "the second", update_modified=False
			)
		frappe.db.rollback()
		self.assertFalse(self.kept("undone"))

	def test_every_round_keeps_its_work_and_its_words(self):
		counts = frappe._dict(shown=1, listed=1, too_many=0, partly=0)
		rounds = {
			"products": lambda: products._note(self.connection, "words", True),
			"medusa stock": lambda: medusa_stock._note(self.connection, "words", True),
			"medusa orders": lambda: medusa_orders._note(self.connection, "words", True),
			"medusa comparison": lambda: medusa_comparison._note(self.connection, "words", True),
			"rate": lambda: exchange_rate._note(self.connection, "words", True),
			"tax lines": lambda: tax_lines._note(self.connection, "words", True),
			"sale prices": lambda: sale_prices._note(self.connection, "words", True),
			"trade prices": lambda: trade_prices._note(self.connection, "words", True),
			"delivery days": lambda: delivery_settings._note(self.connection, "words", True),
			"stock": lambda: stock._note(self.connection, "words", True),
			"prices": lambda: prices._note(self.connection, "words", True),
			"group prices": lambda: b2bking._note(self.connection, "words", True),
			"orders": lambda: orders._note(self.connection, "words", None, True),
			"stops": lambda: stops._note(self.connection, counts, True, True),
		}
		for name, note in rounds.items():
			with self.subTest(name):
				self.work(name)
				self.another_round_writes(f"while {name} is at work")
				note()
				self.assertTrue(self.kept(name))
		written = frappe.db.get_value(
			CONNECTION, self.connection, ["last_stock_note", "last_products_note", "last_orders_note"]
		)
		self.assertEqual(written, ("words", "words", "words"))

	def test_words_that_clash_are_written_again_and_in_the_end_left_out(self):
		real, tries = frappe.db.set_value, []

		def busy(times):
			def write(*args, **kwargs):
				tries.append(args)
				if len(tries) <= times:
					raise BUSY
				return real(*args, **kwargs)

			return write

		self.work("tried again")
		with patch.object(frappe.db, "set_value", side_effect=busy(2)):
			self.assertTrue(round_notes.write(self.connection, {"last_stock_note": "third time"}))
		self.assertEqual(len(tries), 3)
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "last_stock_note"), "third time")
		tries.clear()
		self.work("left out")
		with patch.object(frappe.db, "set_value", side_effect=busy(9)):
			self.assertFalse(round_notes.write(self.connection, {"last_stock_note": "never"}))
		self.assertTrue(self.kept("tried again") and self.kept("left out"))
		# In a caller's own transaction nothing is kept or undone behind its back.
		tries.clear()
		self.work("not kept")
		with patch.object(frappe.db, "set_value", side_effect=busy(9)):
			with self.assertRaises(frappe.QueryDeadlockError):
				round_notes.write(self.connection, {"last_stock_note": "never"}, commit=False)
		self.assertEqual(len(tries), 1)
		self.assertFalse(self.kept("not kept"))

	def test_two_stops_at_one_shop_at_once_are_both_on_the_send_list(self):
		"""As at staging: while one stop is worked out, another writes its words on the connection."""

		def shown(_store, stopped):
			self.another_round_writes("another product was stopped")
			return list(stopped)

		def listed(_store, number, *_rest):
			self.work(f"stop:{number}")
			return 1

		frappe.db.set_value(CONNECTION, self.connection, "take_off_stopped", 1)
		frappe.db.commit()
		with (
			patch.object(stops, "stopped_products", return_value=({"7": ("Hammer", "stopped")}, 0)),
			patch.object(stops, "shown_at", side_effect=shown),
			patch.object(stops, "_list", side_effect=listed),
		):
			self.assertEqual(stops.follow(self.connection, "Hammer").listed, 1)
		self.assertTrue(self.kept("stop:7"))
		self.assertIn(
			"1 stopped product", frappe.db.get_value(CONNECTION, self.connection, "last_stops_note")
		)

	def test_a_stop_that_clashes_is_done_afresh(self):
		"""The sender holds the change that the stop replaces: the stop goes on the list a moment later."""
		frappe.db.set_value(CONNECTION, self.connection, "send_products", 1)
		frappe.db.commit()
		answers = [BUSY, 1]

		def stop(*_args):
			answer = answers.pop(0)
			self.work("half done" if answer is BUSY else "done")
			if answer is BUSY:
				raise answer
			return answer

		with (
			patch.object(products, "channel_gates", return_value={}),
			patch.object(medusa_stops, "stopped_at", return_value=True),
			patch.object(products, "_stop_without_working_out", side_effect=stop),
		):
			self.assertEqual(medusa_stops.follow(self.connection, "Hammer"), 1)
		self.assertFalse(self.kept("half done"))
		self.assertTrue(self.kept("done"))
		self.assertEqual(answers, [])
		# A clash that does not pass is told, so that the job is written down as failed.
		with patch.object(medusa_stops, "_follow", side_effect=BUSY) as tried:
			with self.assertRaises(frappe.QueryDeadlockError):
				medusa_stops.follow(self.connection, "Hammer")
		self.assertEqual(tried.call_count, round_notes.TRIES)
