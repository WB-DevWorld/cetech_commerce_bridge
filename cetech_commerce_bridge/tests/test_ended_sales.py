# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An ended sale is cleared at the shop, but only the sale the store app sent (plan of 5 Dec 2026, 6.2).

WooCommerce 10.5 and later puts the normal price back when a scheduled sale ends, and keeps the
sale price and its dates on the product (`wc_apply_sale_state_for_product`, read in WooCommerce
11.3.1 on the staging shop, 6 Dec 2026). So when ERPNext's sale list no longer holds a sale the
store app sent, the store app clears it: an empty sale price and empty dates. Only where a sale
list is chosen on the connection; never a sale someone set at the shop; never sent twice.

No store is reached: the stand-in store of the sender tests answers, and keeps an ended sale's
price and dates as WooCommerce 10.5 and later does.
"""

import json
from unittest.mock import patch

import frappe
from frappe.utils import add_days, formatdate, nowdate

from cetech_commerce_bridge.sending import CANCELLED, CHANGE
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests.test_prices import CONNECTION, SALE_LIST, SaleCase
from cetech_commerce_bridge.woocommerce.prices import SALE, queue_prices

PRICES = "cetech_commerce_bridge.woocommerce.prices"
CLEARED = {"sale_price": "", "date_on_sale_from": "", "date_on_sale_to": ""}


class EndedSaleCase(SaleCase):
	def sale_that_ran(self, code, number, rate=12):
		"""A product whose sale ran from 10 days ago to 2 days ago. The store app sent it while it ran
		(5 days ago), and the store still holds its sale price and dates, as WooCommerce 10.5 does."""
		_model, item = self.simple(code, number)
		self.shop.add(id=number, name=code, sku=code.upper(), regular_price="20.00", sale_price="")
		self.price(item, 20, valid_from=add_days(nowdate(), -30))
		start, end = add_days(nowdate(), -10), add_days(nowdate(), -2)
		self.price(item, rate, price_list=SALE_LIST, valid_from=start, valid_upto=end)
		with patch(f"{PRICES}.nowdate", return_value=add_days(nowdate(), -5)):
			counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["sales_listed"], 1)
		self.assertEqual(process_change(self.sale_changes()[-1].name, commit=False), "sent")
		sent = {
			"sale_price": f"{rate:.2f}",
			"date_on_sale_from": f"{start}T00:00:00",
			"date_on_sale_to": f"{end}T23:59:59",
		}
		self.assertEqual({key: self.shop.products[number][key] for key in sent}, sent)
		return item, sent

	def sale_at_store(self, number):
		return {key: self.shop.products[number].get(key) for key in CLEARED}

	def message(self, name):
		return self.attempt(name).error_message or ""


class TestAnEndedSaleIsCleared(EndedSaleCase):
	def test_the_sale_the_store_app_sent_is_cleared_when_it_has_ended(self):
		_item, sent = self.sale_that_ran("end-a", 2001)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["sales_ended"], 1)
		end = self.sale_changes()[-1]
		payload = json.loads(end.payload)
		self.assertEqual(
			(payload["sale_price"], payload["date_on_sale_from"], payload["date_on_sale_to"]),
			("", None, None),
		)
		# The end says which sale it ends: the one that went.
		self.assertEqual(payload["ends"], sent)
		writes = len(self.shop.writes)
		self.assertEqual(process_change(end.name, commit=False), "sent")
		# Read first, then empty strings, never null: WooCommerce leaves a date given as null in place.
		self.assertEqual(self.shop.reads[-1][0], "products/2001")
		self.assertEqual(self.shop.writes[writes:], [("PUT", "products/2001", CLEARED)])
		self.assertEqual(self.sale_at_store(2001), CLEARED)
		self.assertEqual(self.shop.products[2001]["regular_price"], "20.00")
		self.assertEqual(
			self.message(end.name),
			"The sale ended at the store: the product has no sale price and no sale dates now.",
		)

	def test_once_cleared_nothing_more_is_sent(self):
		self.sale_that_ran("end-b", 2002)
		queue_prices(self.store.name, commit=False)
		process_change(self.sale_changes()[-1].name, commit=False)
		changes = len(self.sale_changes())
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["sales_ended"], counts["sales_listed"]), (0, 0))
		self.assertEqual(len(self.sale_changes()), changes)

	def test_an_end_waiting_to_go_is_listed_once(self):
		self.sale_that_ran("end-c", 2003)
		self.assertEqual(queue_prices(self.store.name, commit=False)["sales_ended"], 1)
		self.assertEqual(queue_prices(self.store.name, commit=False)["sales_ended"], 0)
		self.assertEqual(len(self.sale_changes()), 2)

	def test_a_new_sale_after_the_ended_one_is_sent_as_a_sale_not_as_an_end(self):
		item, _sent = self.sale_that_ran("end-d", 2004)
		later = add_days(nowdate(), 7)
		self.price(item, 11, price_list=SALE_LIST, valid_from=later)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["sales_listed"], counts["sales_ended"]), (1, 0))
		payload = json.loads(self.sale_changes()[-1].payload)
		self.assertEqual(
			(payload["sale_price"], payload["date_on_sale_from"]), ("11.00", f"{later}T00:00:00")
		)


class TestOnlyTheSaleTheStoreAppSent(EndedSaleCase):
	def test_a_sale_someone_set_at_the_store_since_is_left_as_it_is(self):
		_item, sent = self.sale_that_ran("end-e", 2005)
		# A person at the shop gave the product a sale of their own after the store app's ended.
		person = {
			"sale_price": "10.00",
			"date_on_sale_from": f"{nowdate()}T00:00:00",
			"date_on_sale_to": f"{add_days(nowdate(), 14)}T23:59:59",
		}
		self.shop.products[2005].update(person)
		queue_prices(self.store.name, commit=False)
		end = self.sale_changes()[-1]
		writes = len(self.shop.writes)
		self.assertEqual(process_change(end.name, commit=False), "sent")
		self.assertEqual(self.shop.writes[writes:], [])
		self.assertEqual(self.sale_at_store(2005), person)
		message = self.message(end.name)
		self.assertTrue(
			message.startswith("Nothing was changed: the store shows the sale price 10.00, from "), message
		)
		self.assertIn(
			f"but this change ends the sale price 12.00, from {formatdate(sent['date_on_sale_from'][:10])} "
			f"to {formatdate(sent['date_on_sale_to'][:10])}. A sale set at the store is left as it is.",
			message,
		)

	def test_the_same_price_on_other_days_is_not_the_store_apps_sale(self):
		self.sale_that_ran("end-f", 2006)
		self.shop.products[2006]["date_on_sale_to"] = f"{add_days(nowdate(), 3)}T23:59:59"
		queue_prices(self.store.name, commit=False)
		writes = len(self.shop.writes)
		process_change(self.sale_changes()[-1].name, commit=False)
		self.assertEqual(self.shop.writes[writes:], [])
		self.assertEqual(self.shop.products[2006]["sale_price"], "12.00")

	def test_a_started_sale_whose_start_the_store_emptied_is_still_the_store_apps(self):
		"""Review of 0.14.0, finding 1: WooCommerce before 10.5 empties a sale's start day once the sale
		starts. The store app's own sale, shown without its start, is still ended."""
		self.sale_that_ran("end-k", 2011)
		self.shop.products[2011]["date_on_sale_from"] = None
		queue_prices(self.store.name, commit=False)
		end = self.sale_changes()[-1]
		writes = len(self.shop.writes)
		self.assertEqual(process_change(end.name, commit=False), "sent")
		self.assertEqual(self.shop.writes[writes:], [("PUT", "products/2011", CLEARED)])
		self.assertEqual(self.sale_at_store(2011), CLEARED)

	def test_no_start_shown_before_the_sales_start_day_is_not_the_store_apps_sale(self):
		"""A sale that has not started yet keeps its start at every WooCommerce; shown without one, it
		was changed at the store, and is left as it is."""
		from cetech_commerce_bridge.woocommerce.sender import _same_sale

		later = add_days(nowdate(), 3)
		sent = {"sale_price": "12.00", "date_on_sale_from": f"{later}T00:00:00", "date_on_sale_to": ""}
		shown = {"sale_price": "12.00", "date_on_sale_from": None, "date_on_sale_to": None}
		self.assertFalse(_same_sale(shown, sent))
		self.assertTrue(_same_sale({**shown, "date_on_sale_from": f"{later}T00:00:00"}, sent))

	def test_a_sale_the_store_already_cleared_is_not_written_again(self):
		"""Before 10.5, WooCommerce cleared an ended sale itself; a person may have cleared it too."""
		self.sale_that_ran("end-g", 2007)
		self.shop.products[2007].update(sale_price="", date_on_sale_from=None, date_on_sale_to=None)
		queue_prices(self.store.name, commit=False)
		end = self.sale_changes()[-1]
		writes = len(self.shop.writes)
		self.assertEqual(process_change(end.name, commit=False), "sent")
		self.assertEqual(self.shop.writes[writes:], [])
		self.assertEqual(
			self.message(end.name),
			"The store shows no sale price and no sale dates for this product, so nothing was changed.",
		)

	def test_a_sale_that_never_went_is_never_ended(self):
		_model, item = self.simple("end-h", 2008)
		self.shop.add(
			id=2008,
			name="end-h",
			sku="END-H",
			regular_price="20.00",
			sale_price="9.00",
			date_on_sale_from="2026-11-01T00:00:00",
			date_on_sale_to="2026-11-30T23:59:59",
		)
		self.price(item, 20, valid_from=add_days(nowdate(), -30))
		self.price(
			item,
			9,
			price_list=SALE_LIST,
			valid_from=add_days(nowdate(), -10),
			valid_upto=add_days(nowdate(), -2),
		)
		with patch(f"{PRICES}.nowdate", return_value=add_days(nowdate(), -5)):
			queue_prices(self.store.name, commit=False)
		# It was taken back by a person before it went; the shop's own sale is someone else's.
		frappe.db.set_value(CHANGE, self.sale_changes()[-1].name, "status", CANCELLED)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["sales_ended"], 0)
		self.assertEqual([row.status for row in self.sale_changes()], [CANCELLED])
		self.assertEqual(self.shop.products[2008]["sale_price"], "9.00")

	def test_an_end_without_the_sale_it_ends_changes_nothing(self):
		"""An end listed before the store app said which sale it ends (none exists on any site)."""
		self.sale_that_ran("end-i", 2009)
		from cetech_commerce_bridge.sending.outbox import enqueue_change

		name = enqueue_change(
			external_instance=self.store.name,
			operation=SALE,
			business_key="sale:product:2009:old",
			payload={
				"path": "products/2009",
				"sale_price": "",
				"date_on_sale_from": None,
				"date_on_sale_to": None,
			},
			title="Sale ended",
		)["name"]
		writes = len(self.shop.writes)
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(self.shop.writes[writes:], [])
		self.assertIn("this change does not say which sale the store app sent", self.message(name))


class TestOnlyWhereASaleListIsChosen(EndedSaleCase):
	def test_without_a_sale_list_the_store_keeps_its_sale(self):
		self.sale_that_ran("end-j", 2010)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.sale_price_list = None
		doc.save(ignore_permissions=True)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual(counts["sales_ended"], 0)
		self.assertEqual(len(self.sale_changes()), 1)
		self.assertEqual(self.shop.products[2010]["sale_price"], "12.00")


class TestTheReadBack(EndedSaleCase):
	def test_dates_the_store_still_shows_after_the_end_are_reported(self):
		self.sale_that_ran("end-l", 2012)
		queue_prices(self.store.name, commit=False)
		end = self.sale_changes()[-1]
		keep_dates = self.shop.request

		def dates_kept(method, url, json=None, **kwargs):
			kept = {key: value for key, value in (json or {}).items() if not key.startswith("date_on_sale")}
			return keep_dates(method, url, json=kept, **kwargs)

		with patch("cetech_commerce_bridge.woocommerce.client.requests.request", side_effect=dates_kept):
			self.assertEqual(process_change(end.name, commit=False), "sent")
		message = self.message(end.name)
		self.assertTrue(
			message.startswith("The end of the sale was sent, but the store still shows sale dates from "),
			message,
		)
		self.assertTrue(message.endswith(", with no sale price. Look at the product at the store."), message)
