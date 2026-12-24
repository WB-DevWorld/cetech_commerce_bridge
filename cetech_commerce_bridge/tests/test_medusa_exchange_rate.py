# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The day's exchange rate, from ERPNext's Currency Exchange to Medusa's own address for it
(Frank, 24 Dec 2026: selling in dollars). No store is reached: the stand-in of ``test_medusa``
answers, and keeps the rate as CETECH_Medusa does."""

from unittest.mock import patch

import frappe
from frappe.utils import add_days, nowdate

from cetech_commerce_bridge.medusa import exchange_rate
from cetech_commerce_bridge.medusa.client import MedusaWriter
from cetech_commerce_bridge.sending import CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_markets import second_currency
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, REQUEST, Answer, MedusaCase, StandInMedusa


class StandInWithRegions(StandInMedusa):
	def __init__(self, regions):
		super().__init__()
		self.regions = regions
		self.rate = None

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if path not in ("regions", "bridge/exchange-rate") or self.trouble:
			return super().request(method, url, params=params, json=json, auth=auth, **kwargs)
		self.calls.append((method, path, dict(params or {}), json, auth))
		if path == "regions":
			return self._page("regions", list(self.regions.values()), params)
		if self.rate and json["date"] < self.rate["date"]:
			return Answer(
				409, {"type": "conflict", "message": "Medusa already holds the rate of a later day."}
			)
		changed, self.rate = json != self.rate, json
		return Answer(200, {"exchange_rate": json, "changed": changed})


class TestExchangeRate(MedusaCase):
	def setUp(self):
		super().setUp()
		self.currency = second_currency()
		frappe.db.delete("Currency Exchange", {"from_currency": self.currency, "to_currency": erp.currency()})
		locations = self.medusa.locations
		self.medusa = StandInWithRegions(
			{
				"reg_GH": {"id": "reg_GH", "currency_code": erp.currency().lower()},
				"reg_ABROAD": {"id": "reg_ABROAD", "currency_code": self.currency.lower()},
				"reg_ABROAD2": {"id": "reg_ABROAD2", "currency_code": self.currency.lower()},
			}
		)
		self.medusa.locations = locations
		patcher = patch(REQUEST, side_effect=self.medusa.request)
		patcher.start()
		self.addCleanup(patcher.stop)
		self.connect(order_price_list=erp.PRICE_LIST, send_exchange_rate=1)

	def rate(self, value, day=None, selling=1):
		frappe.get_doc(
			{
				"doctype": "Currency Exchange",
				"date": day or nowdate(),
				"from_currency": self.currency,
				"to_currency": erp.currency(),
				"exchange_rate": value,
				"for_selling": selling,
				"for_buying": 1,
			}
		).insert(ignore_permissions=True)

	def changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": exchange_rate.RATE},
			fields=["name", "status"],
			order_by="revision asc",
		)

	def note(self):
		return frappe.db.get_value(CONNECTION, self.store.name, "last_rate_note")

	def queue(self):
		return exchange_rate.queue_rates(self.store.name, commit=False)

	def test_the_rate_goes_once_to_medusa_s_own_address(self):
		self.rate(11.25)
		counts = self.queue()
		self.assertEqual((counts.currencies, counts.listed), (1, 1))
		[change] = self.changes()
		self.assertEqual(process_change(change.name, commit=False), "sent")
		told = {
			"from": self.currency.lower(),
			"to": erp.currency().lower(),
			"rate": "11.25",
			"date": nowdate(),
			"valid_until": add_days(nowdate(), 3),
			"source": "ERPNext",
		}
		self.assertEqual(self.medusa.rate, told)
		self.assertEqual(
			[(call[0], call[1], call[3]) for call in self.medusa.writes()],
			[("POST", "bridge/exchange-rate", told)],
		)
		self.assertEqual(self.queue().unchanged, 1)

	def test_an_old_rate_keeps_its_day_and_the_connection_says_so(self):
		yesterday = add_days(nowdate(), -1)
		self.rate(11, yesterday)
		self.rate(99, nowdate(), selling=0)
		self.assertEqual(exchange_rate.newest_rate(self.currency, erp.currency(), 3)["date"], yesterday)
		self.queue()
		self.assertIn("is not entered yet", self.note())

	def test_a_later_day_at_the_store_stops_for_a_person(self):
		self.rate(11)
		self.medusa.rate = {"date": add_days(nowdate(), 1)}
		self.queue()
		[change] = self.changes()
		process_change(change.name, commit=False)
		self.assertEqual(self.changes()[0].status, "Needs Attention")

	def test_without_a_rate_nothing_is_sent(self):
		counts = self.queue()
		self.assertEqual((counts.without_a_rate, counts.listed, self.changes()), (1, 0, []))
		self.assertIn("Currency Exchange", self.note())

	def test_with_the_box_off_no_store_is_read(self):
		frappe.db.set_value(CONNECTION, self.store.name, "send_exchange_rate", 0)
		self.rate(11)
		self.medusa.calls.clear()
		exchange_rate.queue_due_stores()
		self.assertEqual((self.medusa.calls, self.changes()), ([], []))

	def test_the_writer_refuses_a_wrong_rate(self):
		writer = MedusaWriter(self.store.name)
		good = {
			"from": self.currency.lower(),
			"to": erp.currency().lower(),
			"rate": "11",
			"date": nowdate(),
			"valid_until": add_days(nowdate(), 3),
			"source": "ERPNext",
		}
		without_its_last_day = {key: value for key, value in good.items() if key != "valid_until"}
		for rate in (
			{**good, "rate": "0"},
			{**good, "rate": 11},
			{**good, "name": "x"},
			without_its_last_day,
		):
			with self.assertRaises(ValueError):
				writer.set_rate(rate)
		self.assertEqual(self.medusa.writes(), [])
