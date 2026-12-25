# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The price round reads its records in groups. These tests hold it to the prices of the round that
asked for each product alone, which is kept here (``one_*``) as the measure.

No store is reached: the stand-in store of the sender tests answers.
"""

import random
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_mapping
from frappe.utils import add_days, flt, getdate, nowdate

from cetech_commerce_bridge.sending import CHANGE, SENT, WITHDRAWN_STATUSES
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_prices import SALE_LIST, SaleCase
from cetech_commerce_bridge.tests.test_stock_in_groups import queries_of
from cetech_commerce_bridge.woocommerce.prices import (
	GONE,
	NO_SALE,
	PRICE,
	SALE,
	UNSENT,
	queue_prices,
	store_price,
	store_sale,
)
from cetech_commerce_bridge.woocommerce.stock import store_records

# One product at a time: the round as it was until 0.28.0
# -------------------------------------------------------

FOR_EVERYONE = """item_code = %(item)s and price_list = %(price_list)s
	and ifnull(customer, '') = '' and ifnull(supplier, '') = '' and ifnull(batch_no, '') = ''
	and (ifnull(uom, '') = '' or uom = %(uom)s)
	and (valid_upto is null or valid_upto >= %(today)s)"""


def one_row(item, price_list, when, order):
	return frappe.db.sql(
		f"""select price_list_rate, valid_from, valid_upto from `tabItem Price`
		where {FOR_EVERYONE} and {when} order by {order} limit 1""",
		{
			"item": item,
			"price_list": price_list,
			"uom": frappe.db.get_value("Item", item, "stock_uom") or "",
			"today": getdate(nowdate()),
		},
	)


def one_running(item, price_list):
	return one_row(
		item,
		price_list,
		"(valid_from is null or valid_from <= %(today)s)",
		"valid_from desc, modified desc",
	)


def one_price(item, price_list, pack=1):
	rows = one_running(item, price_list)
	amount = flt(rows[0][0]) * (flt(pack) or 1) if rows else 0
	return f"{amount:.2f}" if amount > 0 else None


def one_sale(item, sale_list, pack=1):
	rows = one_running(item, sale_list) or one_row(
		item, sale_list, "valid_from > %(today)s", "valid_from asc, modified desc"
	)
	amount = flt(rows[0][0]) * (flt(pack) or 1) if rows else 0
	if amount <= 0:
		return None
	_rate, start, end = rows[0]
	return {
		"sale_price": f"{amount:.2f}",
		"date_on_sale_from": f"{getdate(start).isoformat()}T00:00:00" if start else None,
		"date_on_sale_to": f"{getdate(end).isoformat()}T23:59:59" if end else None,
	}


def one_last(store, operation, key, status):
	payload = frappe.db.get_value(
		CHANGE,
		{"external_instance": store, "operation": operation, "business_key": key, "status": status},
		"payload",
		order_by="revision desc, creation desc",
	)
	return frappe.parse_json(payload) if payload else None


def one_revision(store, operation, key):
	revisions = frappe.get_all(
		CHANGE,
		filters={"external_instance": store, "operation": operation, "business_key": key},
		pluck="revision",
	)
	return max(revisions, default=0) + 1


def one_round(store, price_list, sale_list):
	"""{(operation, business key): (what the store is told, revision)} the one-by-one round would list."""
	found = {}
	for record in store_records(store):
		if not record["item"]:
			continue
		key = record["key"].replace("stock:", "price:", 1)
		price = one_price(record["item"], price_list, record["pack"])
		if price is None:
			continue
		last = one_last(store, PRICE, key, ("not in", WITHDRAWN_STATUSES))
		if not last or last.get("regular_price") != price:
			found[PRICE, key] = (price, one_revision(store, PRICE, key))
		key = record["key"].replace("stock:", "sale:", 1)
		sale = one_sale(record["item"], sale_list, record["pack"])
		if sale and float(sale["sale_price"]) >= float(price):
			sale = None
		# With no sale in the list, a sale still waiting is taken back first, so it is not the last one.
		withdrawn = WITHDRAWN_STATUSES if sale else (*WITHDRAWN_STATUSES, *UNSENT)
		last = one_last(store, SALE, key, ("not in", withdrawn))
		last = {field: last.get(field) for field in NO_SALE} if last else None
		if sale is None:
			went = one_last(store, SALE, key, ("in", GONE))
			if not last or not last["sale_price"] or not went or not went.get("sale_price"):
				continue
			sale = NO_SALE
		if last != sale:
			found[SALE, key] = (sale, one_revision(store, SALE, key))
	return found


class TestPricesInGroups(SaleCase):
	def in_list(self, item, rate, price_list=erp.PRICE_LIST, **values):
		"""An Item Price as it lies in the database, also one ERPNext would refuse today."""
		doc = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item,
				"price_list": price_list,
				"price_list_rate": rate,
				"currency": erp.currency(),
				"selling": 1,
				**values,
			}
		)
		doc.name = frappe.generate_hash(length=12)
		doc.db_insert()
		return doc.name

	def random_prices(self, rolls, item, price_list, rates):
		today, stock_uom = nowdate(), frappe.db.get_value("Item", item, "stock_uom")
		for _number in range(rolls.randint(0, 5)):
			start = rolls.choice((None, None, add_days(today, -20), add_days(today, -3), today))
			start = rolls.choice((start, start, add_days(today, 1), add_days(today, 9)))
			end = rolls.choice((None, None, add_days(today, -1), today, add_days(today, 30)))
			name = self.in_list(
				item,
				rolls.choice(rates),
				price_list,
				uom=rolls.choice((None, "", stock_uom, stock_uom, "Box")),
				customer=rolls.choice((None, None, None, "", "Somebody")),
				batch_no=rolls.choice((None, None, None, None, "Batch 1")),
				valid_from=start,
				valid_upto=end,
			)
			frappe.db.set_value(
				"Item Price",
				name,
				"modified",
				add_days(today, -rolls.random() * 50),
				update_modified=False,
			)

	def names(self):
		return frappe.get_all(CHANGE, filters={"external_instance": self.store.name}, pluck="name")

	def round(self):
		before = self.names()
		queue_prices(self.store.name, commit=False)
		listed = {}
		for row in frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "name": ("not in", before or [""])},
			fields=["operation", "business_key", "payload", "revision"],
		):
			payload = frappe.parse_json(row.payload)
			told = (
				payload["regular_price"]
				if row.operation == PRICE
				else {field: payload.get(field) for field in NO_SALE}
			)
			listed[row.operation, row.business_key] = (told, row.revision)
		return listed

	def expected(self):
		return one_round(self.store.name, erp.PRICE_LIST, SALE_LIST)

	def test_the_prices_and_sales_are_those_of_one_product_at_a_time(self):
		"""Many made-up price lists and histories, over several rounds."""
		rolls = random.Random(20261225)
		items = [self.simple(f"pig-{number}", 8000 + number)[1] for number in range(30)]
		seen = {PRICE: 0, SALE: 0, "ends": 0}
		for _round in range(8):
			for item in items:
				if rolls.random() < 0.5:
					frappe.db.delete("Item Price", {"item_code": item})
					self.random_prices(rolls, item, erp.PRICE_LIST, (0, 7.5, 9.999, 12, 20, 31.25))
					self.random_prices(rolls, item, SALE_LIST, (0, 2, 3.333, 4.5, 6, 12))
				for pack in (1, 50):
					self.assertEqual(
						store_price(item, erp.PRICE_LIST, pack), one_price(item, erp.PRICE_LIST, pack)
					)
					self.assertEqual(store_sale(item, SALE_LIST, pack), one_sale(item, SALE_LIST, pack))
			expected = self.expected()
			self.assertEqual(self.round(), expected)
			self.assertEqual(self.round(), {}, "A second round right after the first lists nothing.")
			for (operation, _key), (told, _revision) in expected.items():
				seen[operation] += 1
				seen["ends"] += told == NO_SALE
			for name in self.names():
				if rolls.random() < 0.6:
					frappe.db.set_value(
						CHANGE,
						name,
						"status",
						rolls.choice((SENT, SENT, SENT, "Not Confirmed", "Cancelled", "Replaced")),
					)
		# The made-up histories held enough of each kind to compare.
		self.assertGreater(min(seen.values()), 1, seen)

	def test_one_number_kept_for_two_languages_is_listed_once(self):
		model, item = self.simple("pig-two", 8101)
		make_mapping(
			self.store.name, "PIM Product Model", model, "8101", entity_type="product", locale="fr"
		)
		self.in_list(item, 12)
		self.in_list(item, 9, SALE_LIST)
		counts = queue_prices(self.store.name, commit=False)
		self.assertEqual((counts["products"], counts["listed"], counts["unchanged"]), (2, 1, 1))
		self.assertEqual(counts["sales_listed"], 1)

	def test_an_item_written_with_other_capitals_is_the_same_item(self):
		_model, item = self.simple("pig-capitals", 8102)
		self.in_list(item, 12)
		self.assertEqual(store_price(item.lower(), erp.PRICE_LIST), "12.00")
		self.assertEqual(one_price(item.lower(), erp.PRICE_LIST), "12.00")

	def test_a_price_list_longer_than_one_group(self):
		items = [self.simple(f"pig-long-{number}", 8200 + number)[1] for number in range(7)]
		for number, item in enumerate(items):
			self.in_list(item, 20 + number)
			self.in_list(item, 10 + number, SALE_LIST)
		expected = self.expected()
		self.assertEqual(len(expected), 14)
		with (
			patch("cetech_commerce_bridge.woocommerce.prices.AT_ONCE", 3),
			patch("cetech_commerce_bridge.woocommerce.stock.AT_ONCE", 3),
		):
			self.assertEqual(self.round(), expected)

	def test_more_products_ask_no_more_queries(self):
		for number in range(8300, 8330):
			_model, item = self.simple(f"pig-more-{number}", number)
			self.in_list(item, 20)
			self.in_list(item, 15, SALE_LIST)
			if number == 8301:
				self.round()
				few = queries_of(lambda: queue_prices(self.store.name, commit=False))
		self.assertEqual(len(self.round()), 56)
		self.assertEqual(queries_of(lambda: queue_prices(self.store.name, commit=False)), few)
