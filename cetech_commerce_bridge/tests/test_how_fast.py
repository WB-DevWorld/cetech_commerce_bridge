# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""How long changes take from the send list to the shop (EA-004)."""

import frappe
from frappe.utils import add_to_date, now_datetime

from cetech_commerce_bridge.commerce_bridge.report.how_fast_changes_reach_the_shops.how_fast_changes_reach_the_shops import (
	execute,
	in_words,
)
from cetech_commerce_bridge.tests.test_send_list import CHANGE, SendListCase


class TestHowFast(SendListCase):
	def sent(self, key, seconds, ago_days=1, operation="catalogue.product.save"):
		name = self.list_change(key, {"title": key}, operation=operation)
		sent_on = add_to_date(now_datetime(), days=-ago_days)
		values = {"status": "Sent", "sent_on": sent_on, "creation": add_to_date(sent_on, seconds=-seconds)}
		frappe.db.set_value(CHANGE, name, values, update_modified=False)

	def lines(self, **filters):
		_columns, rows, _message = execute({"store": self.store.name, **filters})
		return {row["kind"]: row for row in rows}

	def test_the_times_of_what_was_sent_and_what_still_waits(self):
		for number in range(1, 10):
			self.sent(f"product:{number}", number * 60)
		self.sent("product:slow", 7200)
		self.sent("product:old", 5, ago_days=30)
		self.sent("stock:1", 30, operation="stock.level.save")
		waiting = self.list_change("product:waiting", {"title": "waits"})
		created = add_to_date(now_datetime(), days=-3)
		frappe.db.set_value(CHANGE, waiting, "creation", created, update_modified=False)
		lines = self.lines()
		products = lines["Products"]
		self.assertEqual((products["sent"], products["waiting"]), (10, 1))
		self.assertEqual(
			(products["usual"], products["nine_in_ten"], products["longest"], products["oldest"]),
			("5 minutes", "9 minutes", "2 hours", "3 days"),
		)
		self.assertEqual((lines["Stock"]["usual"], lines["Stock"]["waiting"]), ("30 seconds", 0))
		self.assertEqual(self.lines(days=60)["Products"]["sent"], 11)

	def test_a_replaced_change_is_not_counted_and_only_waiting_ones_show_no_time(self):
		self.list_change("product:one", {"title": "first"}, revision=1, replaces_older=True)
		self.list_change("product:one", {"title": "second"}, revision=2, replaces_older=True)
		line = self.lines()["Products"]
		self.assertEqual((line["sent"], line["waiting"], line["usual"]), (0, 1, ""))

	def test_lengths_of_time_in_words(self):
		for seconds, words in (
			(0, "0 seconds"),
			(1, "1 second"),
			(60, "1 minute"),
			(3600, "1 hour"),
			(12600, "3.5 hours"),
			(172800, "2 days"),
			(None, ""),
		):
			self.assertEqual(in_words(seconds), words)
