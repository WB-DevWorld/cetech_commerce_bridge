# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The day's exchange rate, from ERPNext's Currency Exchange to a Medusa region in another currency
(Frank, 24 Dec 2026: selling in dollars). No store is reached: the stand-in of ``test_medusa``
answers, with its regions kept and changed as Medusa does."""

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

	def request(self, method, url, params=None, json=None, auth=None, **kwargs):
		path = url.split("/admin/", 1)[1]
		if not path.startswith("regions") or self.trouble:
			return super().request(method, url, params=params, json=json, auth=auth, **kwargs)
		self.calls.append((method, path, dict(params or {}), json, auth))
		if path == "regions":
			return self._page("regions", list(self.regions.values()), params)
		region = self.regions[path.split("/")[1]]
		if method == "POST":
			region.update(json)
		return Answer(200, {"region": region})


class TestExchangeRate(MedusaCase):
	def setUp(self):
		super().setUp()
		self.currency = second_currency()
		frappe.db.delete("Currency Exchange", {"from_currency": self.currency, "to_currency": erp.currency()})
		locations = self.medusa.locations
		self.medusa = StandInWithRegions(
			{
				"reg_GH": {"id": "reg_GH", "currency_code": erp.currency().lower(), "metadata": None},
				"reg_ABROAD": {
					"id": "reg_ABROAD",
					"currency_code": self.currency.lower(),
					"metadata": {"kept": "yes"},
				},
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

	def test_the_rate_reaches_the_region_in_the_other_currency_and_the_rest_stays(self):
		self.rate(11.25)
		counts = self.queue()
		self.assertEqual((counts.regions, counts.listed), (1, 1))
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
		self.assertEqual(self.medusa.regions["reg_ABROAD"]["metadata"], {"kept": "yes", "cetech_rate": told})
		self.assertIsNone(self.medusa.regions["reg_GH"]["metadata"])
		self.assertEqual(
			[call[3] for call in self.medusa.writes()], [{"metadata": {"kept": "yes", "cetech_rate": told}}]
		)
		self.assertEqual(self.queue().unchanged, 1)

	def test_an_old_rate_keeps_its_day_and_the_connection_says_so(self):
		yesterday = add_days(nowdate(), -1)
		self.rate(11, yesterday)
		self.rate(99, nowdate(), selling=0)
		self.assertEqual(exchange_rate.newest_rate(self.currency, erp.currency(), 3)["date"], yesterday)
		self.queue()
		self.assertIn("is not entered yet", self.note())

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

	def test_the_writer_refuses_a_wrong_rate_or_region(self):
		writer = MedusaWriter(self.store.name)
		good = {
			"from": self.currency.lower(),
			"to": erp.currency().lower(),
			"rate": "11",
			"date": nowdate(),
			"valid_until": add_days(nowdate(), 3),
			"source": "ERPNext",
		}
		for region, rate in (
			("reg_ABROAD", {**good, "rate": "0"}),
			("reg_ABROAD", {**good, "rate": 11}),
			("reg_ABROAD", {**good, "name": "x"}),
			("reg_GH", good),
			("reg_ABROAD/countries", good),
		):
			with self.assertRaises(ValueError):
				writer.set_region_rate(region, rate)
		self.assertEqual(self.medusa.writes(), [])
