# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Wholesale through B2BKing: groups, group prices to the store, customers' groups, rules listed.

No store is reached: stand-ins answer as B2BKing 5.6.80 and WooCommerce 11.3.1 answered on the
staging and training shops (28 Nov 2026), with made-up groups, products and customers.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_sku, make_user

from cetech_commerce_bridge.sending import CANCELLED, CHANGE, REPLACED, WAITING
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests import test_orders as orders_base
from cetech_commerce_bridge.tests import test_sender as base
from cetech_commerce_bridge.woocommerce import b2bking, price_lines
from cetech_commerce_bridge.woocommerce.b2bking import (
	queue_group_prices,
	read_groups,
	rule_words,
	send_group_prices_now,
)
from cetech_commerce_bridge.woocommerce.client import Answer, ReadOnlyClient, StoreRefused
from cetech_commerce_bridge.woocommerce.orders import STORE_CUSTOMER, make_sales_order
from cetech_commerce_bridge.woocommerce.sender import GROUP_PRICE

CONNECTION = "Bridge Store Connection"
MODEL = "PIM Product Model"
WHOLESALE_LIST = "_Bridge Test Wholesale"
WHOLESALE_GROUP = "_Bridge Wholesale"
FIELD = "b2bking_regular_product_price_group_49242"
TIERS = "b2bking_product_pricetiers_group_49242"


def wholesale_setup():
	"""A second selling price list and a Customer Group for the wholesale group."""
	if not frappe.db.exists("Price List", WHOLESALE_LIST):
		frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": WHOLESALE_LIST,
				"selling": 1,
				"currency": erp.currency(),
			}
		).insert(ignore_permissions=True)
	if not frappe.db.exists("Customer Group", WHOLESALE_GROUP):
		frappe.get_doc(
			{
				"doctype": "Customer Group",
				"customer_group_name": WHOLESALE_GROUP,
				"is_group": 0,
				"parent_customer_group": "All Customer Groups",
			}
		).insert(ignore_permissions=True)


class Shop:
	"""Answers as B2BKing does: its status route with the store's key, its public lists without one."""

	def __init__(self, groups=None, names=True, rules=None, rules_refused=None):
		self.groups = groups if groups is not None else {49179: "B2B Users", 49242: "Wholesaler"}
		self.names = names
		self.rules = rules or []
		self.rules_refused = rules_refused

	def get(self, path, params=None):
		if path == "b2bking/status":
			return Answer(data={"active": True, "group_ids": list(self.groups)}, total=None, pages=None)
		raise StoreRefused(404, "HTTP 404: rest_no_route")

	def get_public(self, path, params=None):
		if path == "b2bking_group":
			if not self.names:
				raise StoreRefused(401, "HTTP 401: rest_forbidden")
			rows = [{"id": number, "title": {"rendered": name}} for number, name in self.groups.items()]
			return Answer(data=rows, total=len(rows), pages=1)
		if path == "b2bking_rule":
			if self.rules_refused:
				raise StoreRefused(self.rules_refused, f"HTTP {self.rules_refused}: rest_forbidden")
			return Answer(data=self.rules, total=len(self.rules), pages=1)
		raise StoreRefused(404, "HTTP 404: rest_no_route")


class MetaStore(base.StandInStore):
	"""The sender tests' stand-in store, which keeps extra fields as WooCommerce does: one value a key."""

	def request(self, method, url, json=None, **kwargs):
		if method == "PUT" and json and "meta_data" in json:
			path = url.split("/wp-json/wc/v3/", 1)[1]
			self.writes.append((method, path, json))
			number = int(path.rsplit("/", 1)[-1])
			if number not in self.products:
				return base.Answer(404, {"code": "woocommerce_rest_product_invalid_id"})
			kept = {row["key"]: row for row in self.products[number].get("meta_data", [])}
			for row in json["meta_data"]:
				kept[row["key"]] = {"id": len(kept) + 1, **row}
			self.products[number]["meta_data"] = list(kept.values())
			return base.Answer(200, self.products[number])
		return super().request(method, url, json=json, **kwargs)


class WholesaleCase(base.SenderCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		erp.test_company()
		erp.selling_setup()
		wholesale_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		self.shop = MetaStore()
		for target, stand_in in ((base.GET, self.shop.get), (base.WRITE, self.shop.request)):
			patcher = patch(target, side_effect=stand_in)
			patcher.start()
			self.addCleanup(patcher.stop)
		self.connection = self.connect()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.store_price_list = erp.PRICE_LIST
		doc.save(ignore_permissions=True)
		read_groups(self.store.name, client=Shop(), commit=False)

	def pair(self, number=49242, customer_group=WHOLESALE_GROUP, price_list=WHOLESALE_LIST, send=1):
		doc = frappe.get_doc(CONNECTION, self.connection)
		for row in doc.b2bking_groups:
			if row.group_number == number:
				row.customer_group = customer_group
				row.price_list = price_list
		doc.send_group_prices = send
		doc.save(ignore_permissions=True)

	def simple(self, code, number):
		model = self.model(f"Wholesale {code}")
		item = make_item(code.upper(), item_name=code).name
		make_sku(model.name, item)
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		return item

	def price(self, item, rate, price_list=WHOLESALE_LIST):
		return frappe.get_doc(
			{"doctype": "Item Price", "item_code": item, "price_list": price_list, "price_list_rate": rate}
		).insert(ignore_permissions=True)

	def group_changes(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": GROUP_PRICE},
			fields=["name", "status", "business_key", "payload"],
			order_by="creation asc",
		)


class TestTheGroups(WholesaleCase):
	def test_the_groups_are_read_with_their_numbers_and_names(self):
		rows = frappe.get_doc(CONNECTION, self.connection).b2bking_groups
		self.assertEqual(
			[(row.group_number, row.group_name, row.at_store) for row in rows],
			[(49179, "B2B Users", 1), (49242, "Wholesaler", 1)],
		)
		self.assertTrue(frappe.db.get_value(CONNECTION, self.connection, "last_groups_on"))

	def test_a_group_the_store_no_longer_has_stays_paired_and_is_marked(self):
		self.pair()
		counts = read_groups(self.store.name, client=Shop(groups={49179: "B2B Users"}), commit=False)
		self.assertEqual((counts["groups"], counts["gone"]), (1, 1))
		rows = {row.group_number: row for row in frappe.get_doc(CONNECTION, self.connection).b2bking_groups}
		self.assertEqual(rows[49242].at_store, 0)
		self.assertEqual(rows[49242].customer_group, WHOLESALE_GROUP)

	def test_an_answer_that_is_not_b2bkings_marks_no_group_gone(self):
		"""Only a complete answer in B2BKing's own shape counts (check of 30 Nov 2026, 3.11)."""
		self.pair()

		class Odd(Shop):
			def __init__(self, data):
				super().__init__()
				self.data = data

			def get(self, path, params=None):
				return Answer(data=self.data, total=None, pages=None)

		for data in (
			{"groups": [{"id": 49179, "name": "B2B Users"}]},
			[49179, 49242],
			{"active": True, "group_ids": "49179,49242"},
			{"active": True, "group_ids": [49179, "x"]},
			{"active": False, "group_ids": []},
			None,
		):
			with self.assertRaises(frappe.ValidationError, msg=repr(data)) as caught:
				read_groups(self.store.name, client=Odd(data), commit=False)
			self.assertIn("could not be read", str(caught.exception))
			self.assertIn("Nothing in the table was changed", str(caught.exception))
			rows = {
				row.group_number: row for row in frappe.get_doc(CONNECTION, self.connection).b2bking_groups
			}
			self.assertEqual({number: row.at_store for number, row in rows.items()}, {49179: 1, 49242: 1})
			self.assertEqual(rows[49242].customer_group, WHOLESALE_GROUP)
		# A complete answer that the store has no group any more is read as such.
		counts = read_groups(self.store.name, client=Shop(groups={}), commit=False)
		self.assertEqual((counts["groups"], counts["gone"]), (0, 2))

	def test_without_the_names_the_numbers_are_still_read(self):
		counts = read_groups(
			self.store.name,
			client=Shop(groups={49179: "x", 49242: "y", 49247: "z"}, names=False),
			commit=False,
		)
		self.assertFalse(counts["names_read"])
		rows = {row.group_number: row for row in frappe.get_doc(CONNECTION, self.connection).b2bking_groups}
		self.assertEqual(rows[49242].group_name, "Wholesaler")
		self.assertIn(49247, rows)

	def test_the_table_is_checked_when_the_connection_is_saved(self):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.append("b2bking_groups", {"group_number": 49242})
		with self.assertRaises(frappe.ValidationError) as caught:
			doc.save(ignore_permissions=True)
		# The row added by hand has only the number; the group is named from the row that has it (the
		# check of 0.13.1 on screen, W.7).
		self.assertEqual(
			str(caught.exception),
			"B2BKing group Wholesaler (49242) is in the table twice. Remove one of the two rows.",
		)
		for row in (
			{"customer_group": "All Customer Groups"},
			{"price_list": "Standard Buying"} if frappe.db.exists("Price List", "Standard Buying") else None,
			{"price_list": erp.PRICE_LIST},
		):
			if row is None:
				continue
			doc = frappe.get_doc(CONNECTION, self.connection)
			doc.b2bking_groups[1].update(row)
			with self.assertRaises(frappe.ValidationError, msg=str(row)) as caught:
				doc.save(ignore_permissions=True)
			if "customer_group" in row or "Buying" in row.get("price_list", ""):
				# The group by name with its number (the re-run of 4 Dec 2026, W.8 and W.9).
				self.assertIn("for B2BKing group Wholesaler (49242).", str(caught.exception))
			else:
				# And the same list as the store's normal prices (the check of 0.13.1 on screen, W.11).
				self.assertIn(
					"B2BKing group Wholesaler (49242) has the same price list as the store's normal prices.",
					str(caught.exception),
				)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_group_prices = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save(ignore_permissions=True)

	def test_a_group_list_in_another_currency_than_the_stores_own_is_refused(self):
		"""The store's own currency counts, chosen list for its normal prices or not (check of 30 Nov 2026, 3.8)."""
		from cetech_commerce_bridge.tests.test_markets import price_list, second_currency

		frappe.db.set_value("Currency", second_currency(), "enabled", 1)
		away = price_list("_Bridge Test Wholesale Away", second_currency())
		home = erp.currency()
		for known in (
			{"store_main_currency": home, "store_currency": second_currency()},
			{"store_main_currency": None, "store_currency": home},
		):
			frappe.db.set_value(CONNECTION, self.connection, {"store_price_list": None, **known})
			doc = frappe.get_doc(CONNECTION, self.connection)
			doc.b2bking_groups[1].price_list = away
			with self.assertRaises(frappe.ValidationError, msg=str(known)) as caught:
				doc.save(ignore_permissions=True)
			self.assertIn(f"Wholesaler (49242), {away}, is in {second_currency()}", str(caught.exception))
			self.assertIn(f"the store sells in {home}. Choose a list in {home}", str(caught.exception))
		# Not known yet (never tested, no list for its normal prices): nothing to check it against.
		frappe.db.set_value(
			CONNECTION, self.connection, {"store_main_currency": None, "store_currency": None}
		)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.b2bking_groups[1].price_list = away
		doc.save(ignore_permissions=True)
		# A connection test that reads the store's currency afterwards is never refused for it.
		doc.reload()
		doc.store_main_currency = home
		doc.flags.from_connection_test = True
		doc.save(ignore_permissions=True)

	def test_reading_the_groups_and_sending_prices_now_are_for_managers(self):
		editor = make_user("wholesale.editor@example.com", "PIM Editor")
		frappe.set_user(editor.name)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			b2bking.read_groups_now(self.store.name)
		with self.assertRaises(frappe.PermissionError):
			send_group_prices_now(self.store.name)


class TestGroupPricesOnTheList(WholesaleCase):
	def test_a_group_price_goes_on_the_list_once_and_again_only_when_it_changes(self):
		self.pair()
		item = self.simple("whl-a", 1901)
		price = self.price(item, 9.5)
		counts = queue_group_prices(self.store.name, commit=False)
		self.assertEqual((counts["groups"], counts["listed"]), (1, 1))
		change = self.group_changes()[0]
		payload = json.loads(change.payload)
		self.assertEqual(
			(payload["path"], payload["field"], payload["price"], payload["group"]),
			("products/1901", FIELD, "9.50", 49242),
		)
		self.assertEqual(change.business_key, "group-price:49242:product:1901")
		self.assertEqual(queue_group_prices(self.store.name, commit=False)["unchanged"], 1)
		price.price_list_rate = 9
		price.save(ignore_permissions=True)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.group_changes()], [REPLACED, WAITING])

	def test_no_price_or_nought_gives_nothing(self):
		self.pair()
		self.simple("whl-b", 1902)
		item = self.simple("whl-c", 1903)
		self.price(item, 0)
		counts = queue_group_prices(self.store.name, commit=False)
		self.assertEqual((counts["no_price"], counts["listed"]), (2, 0))
		self.assertEqual(self.group_changes(), [])

	def test_a_market_problem_takes_back_every_waiting_group_price(self):
		"""As the normal price does (0.12.1): a store whose market no longer agrees with it gets no group
		price worked out, and the ones still waiting are taken back, so none goes once sending is on."""
		from unittest.mock import patch

		self.pair()
		one = self.simple("whl-m1", 1921)
		self.price(one, 12)
		two = self.simple("whl-m2", 1922)
		self.price(two, 8)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.group_changes()], [WAITING, WAITING])
		problem = "This store's main currency is GHS, but its market Test is in USD."
		with patch("cetech_commerce_bridge.woocommerce.b2bking.market_problem", return_value=problem):
			counts = queue_group_prices(self.store.name, commit=False)
		self.assertEqual((counts["listed"], counts["taken_back"]), (0, 2))
		for row in self.group_changes():
			status, note = frappe.db.get_value(CHANGE, row.name, ["status", "decision_note"])
			self.assertEqual(status, CANCELLED)
			self.assertIn("Taken back", note)
			self.assertIn(problem, note)
		self.assertIn(
			"Waiting group prices taken back: 2.",
			frappe.db.get_value(CONNECTION, self.connection, "last_group_prices_note"),
		)

	def test_a_waiting_group_price_whose_price_is_gone_is_taken_back(self):
		"""Removed from the list, or set to nought, while its change waits: the change is cancelled with
		a note, and never goes once sending is switched on (check of 30 Nov 2026, safety)."""
		self.pair()
		removed = self.simple("whl-r", 1912)
		removed_price = self.price(removed, 12)
		nought = self.simple("whl-n", 1913)
		nought_price = self.price(nought, 350)
		kept = self.simple("whl-k", 1914)
		self.price(kept, 7)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual([row.status for row in self.group_changes()], [WAITING, WAITING, WAITING])
		removed_price.delete()
		nought_price.price_list_rate = 0
		nought_price.save(ignore_permissions=True)
		counts = queue_group_prices(self.store.name, commit=False)
		self.assertEqual((counts["listed"], counts["unchanged"], counts["taken_back"]), (0, 1, 2))
		changes = {
			json.loads(row.payload)["item"]: frappe.db.get_value(
				CHANGE, row.name, ["status", "decision_note"], as_dict=True
			)
			for row in self.group_changes()
		}
		self.assertEqual(changes[kept].status, WAITING)
		for item in (removed, nought):
			self.assertEqual(changes[item].status, CANCELLED, item)
			self.assertIn(
				f"Taken back: {item} has no price above nought in {WHOLESALE_LIST} for B2BKing group Wholesaler (49242)",
				changes[item].decision_note,
			)
		self.assertIn(
			"Waiting group prices taken back, as ERPNext no longer gives them: 2.",
			frappe.db.get_value(CONNECTION, self.connection, "last_group_prices_note"),
		)
		# The price back in the list goes on the list again.
		self.price(removed, 12)
		self.assertEqual(queue_group_prices(self.store.name, commit=False)["listed"], 1)

	def test_a_group_left_without_a_price_list_takes_its_waiting_prices_back(self):
		self.pair()
		item = self.simple("whl-u", 1915)
		self.price(item, 5)
		queue_group_prices(self.store.name, commit=False)
		# The other group keeps a list, so that Send Group Prices may stay ticked.
		from cetech_commerce_bridge.tests.test_markets import price_list

		self.pair(
			number=49179,
			customer_group=None,
			price_list=price_list("_Bridge Test Wholesale Two", erp.currency()),
		)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.b2bking_groups[1].price_list = None
		doc.save(ignore_permissions=True)
		self.assertEqual(queue_group_prices(self.store.name, commit=False)["taken_back"], 1)
		change = self.group_changes()[0]
		self.assertEqual(change.status, CANCELLED)
		self.assertIn("no group price to send", frappe.db.get_value(CHANGE, change.name, "decision_note"))

	def test_unticking_send_group_prices_takes_the_waiting_ones_back(self):
		self.pair()
		item = self.simple("whl-v", 1916)
		self.price(item, 5)
		queue_group_prices(self.store.name, commit=False)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.send_group_prices = 0
		doc.save(ignore_permissions=True)
		change = self.group_changes()[0]
		self.assertEqual(change.status, CANCELLED)
		self.assertIn(
			"Send Group Prices to This Store was unticked",
			frappe.db.get_value(CHANGE, change.name, "decision_note"),
		)
		# The store app took it back: no person is named (the re-run of 4 Dec 2026, W.19).
		self.assertIsNone(frappe.db.get_value(CHANGE, change.name, "decided_by"))

	def test_a_group_the_store_no_longer_has_gets_nothing(self):
		self.pair()
		item = self.simple("whl-d", 1904)
		self.price(item, 4)
		read_groups(self.store.name, client=Shop(groups={49179: "B2B Users"}), commit=False)
		counts = queue_group_prices(self.store.name, commit=False)
		self.assertEqual((counts["groups"], counts["left_out"], counts["listed"]), (0, 1, 0))
		self.assertIn(
			"No group price was worked out",
			frappe.db.get_value(CONNECTION, self.connection, "last_group_prices_note"),
		)

	def test_a_list_in_another_currency_than_the_stores_gives_nothing(self):
		self.pair()
		item = self.simple("whl-e", 1905)
		self.price(item, 4)
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", "XOF")
		self.assertEqual(queue_group_prices(self.store.name, commit=False)["listed"], 0)

	def test_it_is_off_until_ticked(self):
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "send_group_prices"), 0)
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "read_customer_groups"), 0)
		with self.assertRaises(frappe.ValidationError):
			send_group_prices_now(self.store.name)


class TestVatOnGroupPrices(WholesaleCase):
	"""Frank, 18 Dec 2026: wholesale lists are written before VAT; the store shows prices with tax."""

	def vat_template(self, rates=(15, 2.5, 2.5), disabled=0):
		doc = frappe.get_doc(
			{
				"doctype": "Sales Taxes and Charges Template",
				"title": "Bridge Group VAT",
				"company": erp.COMPANY,
				# As the VAT switch leaves it (CETECH-ERPNext erpnext/tax/company_tax.py --vat off): a
				# switched-off template is disabled and no longer the default (ERPNext refuses both).
				"is_default": 0 if disabled else 1,
				"disabled": disabled,
				"taxes": [
					{
						"charge_type": "On Net Total",
						"account_head": erp.account(f"Bridge Group Tax {i}", "Tax"),
						"description": f"Tax {i} (test)",
						"rate": rate,
					}
					for i, rate in enumerate(rates)
				],
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(CONNECTION, self.connection, "order_company", erp.COMPANY)
		return doc

	def sent(self):
		return [json.loads(c.payload)["price"] for c in self.group_changes()]

	def test_off_by_default_the_price_goes_as_the_list_holds_it(self):
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "add_vat_to_group_prices"), 0)
		self.vat_template()
		self.pair()
		self.price(self.simple("whl-vat-a", 1931), 100)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual(self.sent(), ["100.00"])

	def test_ticked_the_companys_vat_nhil_and_getfund_are_added(self):
		self.vat_template()
		self.pair()
		frappe.db.set_value(CONNECTION, self.connection, "add_vat_to_group_prices", 1)
		self.price(self.simple("whl-vat-b", 1932), 194)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual(self.sent(), ["232.80"])

	def test_ticked_with_the_companys_vat_switched_off_nothing_is_added(self):
		self.vat_template(disabled=1)
		self.pair()
		frappe.db.set_value(CONNECTION, self.connection, "add_vat_to_group_prices", 1)
		self.price(self.simple("whl-vat-c", 1933), 100)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual(self.sent(), ["100.00"])

	def test_with_vat_rounds_to_the_pesewa_and_keeps_none(self):
		from cetech_commerce_bridge.woocommerce.b2bking import with_vat

		self.assertEqual(with_vat("9.99", 20), "11.99")
		self.assertEqual(with_vat("9.99", 0), "9.99")
		self.assertIsNone(with_vat(None, 20))


class TestSendingGroupPrices(WholesaleCase):
	def test_the_store_is_told_the_group_price_in_b2bkings_field_and_nothing_else(self):
		self.pair()
		item = self.simple("whl-f", 1906)
		self.shop.add(
			id=1906,
			name="Wholesale F",
			sku="WHL-F",
			regular_price="12.00",
			meta_data=[{"id": 1, "key": "b2bking_regular_product_price_group_49179", "value": "11"}],
		)
		self.price(item, 10.25)
		queue_group_prices(self.store.name, commit=False)
		name = self.group_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(
			self.shop.writes, [("PUT", "products/1906", {"meta_data": [{"key": FIELD, "value": "10.25"}]})]
		)
		product = self.shop.products[1906]
		self.assertEqual(product["regular_price"], "12.00")
		self.assertEqual(
			{row["key"]: row["value"] for row in product["meta_data"]},
			{"b2bking_regular_product_price_group_49179": "11", FIELD: "10.25"},
		)
		self.assertIn("10.25 for B2BKing group 49242", self.attempt(name).error_message)

	def test_a_bad_group_price_is_refused_before_anything_goes(self):
		self.shop.add(id=1907, name="Wholesale G", sku="WHL-G")
		bad = (
			("products/1907", FIELD, ""),
			("products/1907", FIELD, "0.00"),
			("products/1907", FIELD, "1.234"),
			("products/1907", "regular_price", "5.00"),
			("products/1907", "b2bking_sale_product_price_group_49242", "5.00"),
			("products/1907", "b2bking_regular_product_price_group_0", "5.00"),
			("products/1907", "b2bking_product_pricetiers_group_49242", "10:5;"),
			("orders/5", FIELD, "5.00"),
		)
		for index, (path, field, price) in enumerate(bad):
			name = enqueue_change(
				external_instance=self.store.name,
				operation=GROUP_PRICE,
				business_key=f"group-price:bad:{index}",
				payload={"path": path, "field": field, "price": price},
				title="Bad group price",
			)["name"]
			self.assertEqual(process_change(name, commit=False), "refused", (path, field, price))
			self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "bad_group_price")
		self.assertEqual(self.shop.writes, [])

	def test_group_prices_wait_like_a_product_when_sending_is_not_allowed(self):
		self.pair()
		item = self.simple("whl-h", 1908)
		self.price(item, 3)
		frappe.db.set_value(CONNECTION, self.connection, "sending_allowed", 0)
		queue_group_prices(self.store.name, commit=False)
		self.assertEqual(process_change(self.group_changes()[0].name, commit=False), "held")
		self.assertEqual(self.shop.writes, [])

	def test_a_product_gone_from_the_store_stops_for_a_person(self):
		self.pair()
		item = self.simple("whl-i", 1909)
		self.price(item, 3)
		queue_group_prices(self.store.name, commit=False)
		name = self.group_changes()[0].name
		self.assertEqual(process_change(name, commit=False), "refused")
		self.assertEqual(frappe.db.get_value(CHANGE, name, "last_error_code"), "not_at_store")


class TestTheRules(WholesaleCase):
	RULES = (
		{
			"id": 49250,
			"status": "publish",
			"title": {"rendered": "Wholesale 10&#8211;19"},
			"meta": {
				"b2bking_rule_what": ["discount_percentage"],
				"b2bking_rule_who": ["group_49242"],
				"b2bking_rule_applies": ["cart_total"],
				"b2bking_rule_howmuch": ["5"],
				"b2bking_rule_conditions": ["cart_total_quantity;greater;9|cart_total_quantity;smaller;20"],
			},
		},
		{
			"id": 54386,
			"status": "publish",
			"title": {"rendered": "Two products"},
			"meta": {
				"b2bking_rule_what": "discount_amount",
				"b2bking_rule_who": "all_registered",
				"b2bking_rule_applies": "multiple_options",
				"b2bking_rule_applies_multiple_options": "product_53532,product_54135",
				"b2bking_rule_howmuch": "3",
				"b2bking_rule_conditions": "",
			},
		},
	)

	def test_the_published_rules_are_listed_in_words_and_never_compared(self):
		lines, note = b2bking.rule_lines(self.store.name, client=Shop(rules=list(self.RULES)))
		self.assertEqual(note, "2 published B2BKing rules listed.")
		self.assertEqual([line["agreement"] for line in lines], ["Not Compared", "Not Compared"])
		self.assertEqual(lines[0]["title"], "Rule 49250: Wholesale 10" + chr(0x2013) + "19")
		self.assertEqual(
			lines[0]["detail"],
			"5% off, for group Wholesaler (49242), on the whole cart, when the cart holds more than 9 and the cart holds less than 20.",
		)
		self.assertEqual(lines[0]["b2bking_group"], 49242)
		self.assertEqual(
			lines[1]["detail"],
			"3 off each, for every customer with an account, on product 53532, product 54135.",
		)

	def test_a_rule_for_one_customer_does_not_name_them(self):
		words = rule_words(
			{"b2bking_rule_what": "fixed_price", "b2bking_rule_howmuch": "9", "b2bking_rule_who": "user_25"},
			{},
		)
		self.assertEqual(words, "a fixed price of 9, for one customer.")

	def test_rules_the_store_will_not_show_leave_a_note_and_no_lines(self):
		lines, note = b2bking.rule_lines(self.store.name, client=Shop(rules_refused=401))
		self.assertEqual(lines, [])
		self.assertIn("stopped showing its list of rules", note)


class TestWhatTheStoreHolds(WholesaleCase):
	def setUp(self):
		super().setUp()
		# The store's currency, as Test the connection reads it: figures are compared only in it.
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", erp.currency())

	def hold(self, number, **record):
		doc = frappe.get_doc(
			{
				"doctype": "Bridge Store Product",
				"title": f"Store product {number}",
				"external_instance": self.store.name,
				"store_id": str(number),
				"kind": "Simple",
				"match_status": "Matched",
				"regular_price": record.pop("regular_price", "12.00"),
				"store_record": json.dumps({"id": number, "type": "simple", **record}),
			}
		)
		doc.flags.from_import = True
		doc.insert(ignore_permissions=True)

	def test_group_prices_and_tiers_at_the_store_are_set_beside_erpnexts(self):
		self.pair()
		agrees, differs, only_erp = (
			self.simple("whl-j", 1910),
			self.simple("whl-k", 1911),
			self.simple("whl-l", 1912),
		)
		self.price(agrees, 10)
		self.price(differs, 10)
		self.price(only_erp, 7)
		self.hold(1910, meta_data=[{"key": FIELD, "value": "10"}])
		self.hold(
			1911,
			meta_data=[
				{"key": FIELD, "value": "11.5"},
				{"key": "b2bking_sale_product_price_group_49242", "value": "9"},
				{"key": "b2bking_product_pricetiers_group_49242", "value": "10:9;20:8;"},
			],
		)
		self.hold(1912, meta_data=[])
		frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": "Wholesale from 10",
				"apply_on": "Item Code",
				"items": [{"item_code": differs}],
				"selling": 1,
				"applicable_for": "Customer Group",
				"customer_group": WHOLESALE_GROUP,
				"min_qty": 10,
				"max_qty": 19,
				"price_or_product_discount": "Price",
				"rate_or_discount": "Rate",
				"rate": 9,
				"company": erp.COMPANY,
				"currency": erp.currency(),
			}
		).insert(ignore_permissions=True)
		lines, note = b2bking.holding_list_lines(self.store.name)
		found = {(line["source"], line["erpnext_item"], line.get("from_quantity")): line for line in lines}
		# What the store's products hold is counted apart from what only ERPNext has (the WoodMart
		# reading of 5 Dec 2026, F2: a line only in ERPNext was counted as found at the store).
		self.assertEqual(len(lines), 6)
		self.assertEqual(
			note,
			"Wholesale prices found in the store products already brought in: 5. "
			"Wholesale prices only in ERPNext: 1.",
		)
		self.assertEqual(found[("B2BKing Group Price", agrees, None)]["agreement"], "Agrees")
		differ = found[("B2BKing Group Price", differs, None)]
		home = erp.currency()
		self.assertEqual(
			(differ["agreement"], differ["store_value"], differ["erpnext_value"]),
			("Differs", f"11.50 {home}", f"10.00 {home}"),
		)
		# The store's figure is shown as ERPNext's beside it (the re-run of 4 Dec 2026, W.25: "300").
		self.assertIn(f"The store shows 11.50 {home};", differ["detail"])
		self.assertEqual(found[("B2BKing Group Price", only_erp, None)]["agreement"], "Only in ERPNext")
		self.assertEqual(found[("B2BKing Group Sale Price", differs, None)]["agreement"], "Not Compared")
		self.assertEqual(found[("B2BKing Tiered Price", differs, 10.0)]["agreement"], "Agrees")
		self.assertEqual(found[("B2BKing Tiered Price", differs, 20.0)]["agreement"], "Only at the Store")

	def test_reading_the_price_rules_replaces_the_last_list_and_writes_nothing_to_erpnext(self):
		self.pair()
		item = self.simple("whl-m", 1913)
		self.price(item, 10)
		self.hold(1913, meta_data=[{"key": FIELD, "value": "12"}])
		prices_before = frappe.db.count("Item Price")
		rules_before = frappe.db.count("Pricing Rule")
		with (
			patch.object(b2bking, "ReadOnlyClient", return_value=Shop(rules=list(TestTheRules.RULES))),
			patch("cetech_commerce_bridge.woocommerce.woodmart.ReadOnlyClient", return_value=Shop()),
			patch.object(frappe.db, "commit"),
		):
			price_lines.read_price_rules(self.store.name)
			counts = price_lines.read_price_rules(self.store.name)
		self.assertEqual(
			counts["lines"], frappe.db.count(price_lines.LINE, {"external_instance": self.store.name})
		)
		self.assertEqual(counts["Differs"], 1)
		self.assertEqual(
			(frappe.db.count("Item Price"), frappe.db.count("Pricing Rule")), (prices_before, rules_before)
		)
		note = frappe.db.get_value(CONNECTION, self.connection, "last_price_lines_note")
		self.assertIn("2 published B2BKing rules listed.", note)
		self.assertIn("needs a small addition to the shop", note)
		self.assertEqual([write for write in self.shop.writes], [])

	def test_a_sales_manager_reads_the_lines_from_the_menu_but_not_the_connection(self):
		"""Check of 30 Nov 2026, 3.12: the docs gave the button to a Sales Manager, who may not open a
		Store Connection (it holds the key). They read the lines in the menu, under Watching."""
		self.pair()
		self.simple("whl-s", 1917)
		self.hold(1917, meta_data=[{"key": FIELD, "value": "12"}])
		with (
			patch.object(b2bking, "ReadOnlyClient", return_value=Shop()),
			patch("cetech_commerce_bridge.woocommerce.woodmart.ReadOnlyClient", return_value=Shop()),
			patch.object(frappe.db, "commit"),
		):
			price_lines.read_price_rules(self.store.name)
		manager = make_user("wholesale.sales.manager@example.com", "Sales Manager")
		frappe.set_user(manager.name)
		self.addCleanup(frappe.set_user, "Administrator")
		self.assertFalse(frappe.has_permission(CONNECTION, "read"))
		self.assertTrue(frappe.has_permission(price_lines.LINE, "read"))
		self.assertFalse(frappe.has_permission(price_lines.LINE, "write"))
		self.assertTrue(frappe.get_list(price_lines.LINE, filters={"external_instance": self.store.name}))
		frappe.set_user("Administrator")
		# Where the docs send them: the shipped menu, Store Price Lines under Watching.
		menu = frappe.get_app_path("cetech_commerce_bridge", "commerce_bridge", "sidebar", "commerce_bridge")
		with open(f"{menu}/commerce_bridge.json", encoding="utf-8") as shipped:
			items = json.load(shipped)["items"]
		section, where = None, {}
		for row in items:
			if row.get("type") == "Section Break":
				section = row.get("label")
			elif row.get("link_to"):
				where[row["link_to"]] = (section, row.get("label"))
		self.assertEqual(where[price_lines.LINE], ("Watching", "Store Price Lines"))

	def test_tiers_are_read_as_b2bking_writes_them(self):
		self.assertEqual(
			[
				(tier["from"], tier["to"], tier["value"])
				for tier in b2bking.parse_tiers("20:60;10:70;bad;5:0;")
			],
			[(10.0, 19.0, 70.0), (20.0, 0, 60.0)],
		)

	def group_rule(self, item, minimum, maximum, kind="Rate", value=9, title=None):
		field = {"Rate": "rate", "Discount Percentage": "discount_percentage"}[kind]
		return frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": title or f"{item} wholesale from {minimum}",
				"apply_on": "Item Code",
				"items": [{"item_code": item}],
				"selling": 1,
				"applicable_for": "Customer Group",
				"customer_group": WHOLESALE_GROUP,
				"min_qty": minimum,
				"max_qty": maximum,
				"price_or_product_discount": "Price",
				"rate_or_discount": kind,
				field: value,
				"company": erp.COMPANY,
				"currency": erp.currency(),
			}
		).insert(ignore_permissions=True)

	def test_a_tier_that_differs_says_what_differs(self):
		"""The review of 0.13.1: a tier whose price was the same and whose quantities ended elsewhere
		was said to have "different prices of one"."""
		self.pair()
		ends, dearer, both, unknown = (
			self.simple("whl-t1", 1920),
			self.simple("whl-t2", 1921),
			self.simple("whl-t3", 1922),
			self.simple("whl-t4", 1923),
		)
		for item in (ends, dearer, both):
			self.price(item, 10)
		tiers = "b2bking_product_pricetiers_group_49242"
		# The store: 9.00 from 10 to 49 (B2BKing's next tier starts at 50); ERPNext: 9.00 from 10 to 20.
		self.hold(1920, meta_data=[{"key": tiers, "value": "10:9;50:8;"}])
		self.group_rule(ends, 10, 20)
		self.hold(1921, meta_data=[{"key": tiers, "value": "10:9;"}])
		self.group_rule(dearer, 10, 0, value=9.5)
		self.hold(1922, meta_data=[{"key": tiers, "value": "10:9;50:8;"}])
		self.group_rule(both, 10, 20, value=9.5)
		# 5% off in ERPNext, and no price in the group's price list to take it off.
		self.hold(1923, meta_data=[{"key": tiers, "value": "10:9;"}])
		self.group_rule(unknown, 10, 0, kind="Discount Percentage", value=5)
		lines, _note = b2bking.holding_list_lines(self.store.name)
		found = {
			line["erpnext_item"]: line
			for line in lines
			if line["source"] == "B2BKing Tiered Price" and line["from_quantity"] == 10
		}
		self.assertEqual({found[item]["agreement"] for item in (ends, dearer, both)}, {"Differs"})
		# The review of 5 Dec 2026, point 3: the price of one could not be worked out, so the two
		# may well agree. Not Compared, not Differs, and the line says who puts it right.
		self.assertEqual(found[unknown]["agreement"], "Not Compared")
		said = {item: found[item]["detail"] for item in (ends, dearer, both, unknown)}
		self.assertTrue(
			said[ends].startswith(
				"The store and ERPNext give the same price of one, but over different quantities: "
				"the store from 10 to 49, ERPNext from 10 to 20."
			),
			said[ends],
		)
		self.assertNotIn("different prices", said[ends])
		self.assertTrue(
			said[dearer].startswith(
				"The store and ERPNext give different prices of one at these quantities."
			),
			said[dearer],
		)
		self.assertNotIn("different quantities", said[dearer])
		self.assertTrue(
			said[both].startswith(
				"The store and ERPNext give different prices of one, and over different quantities: "
				"the store from 10 to 49, ERPNext from 10 to 20."
			),
			said[both],
		)
		self.assertTrue(
			said[unknown].startswith(
				"The price of one could not be compared at these quantities: ERPNext gives 5% off, "
				f"which is taken off the item's price. ERPNext has no price for the item in {WHOLESALE_LIST}. "
				"Someone with ERPNext's Sales Master Manager role adds it there (Selling, Item Price), then "
				"a PIM Manager or System Manager reads the store's price rules again."
			),
			said[unknown],
		)
		# How the store's figures were read still follows what was found.
		for detail in said.values():
			self.assertIn("The store's figures are read as prices of one.", detail)
		# The same, by the comparison itself.
		self.assertEqual(
			price_lines.differences(
				{"from": 10, "to": 49, "kind": "Price", "value": 9, "implied_to": True},
				{"from": 10, "to": 0, "kind": "Price", "value": 9},
			),
			(False, False),
		)

	def test_where_the_price_of_one_and_the_quantities_both_cannot_agree_the_step_comes_last(self):
		"""The wording check of 0.13.3, F14: what was found first, then who puts it right, as
		WoodMart's lines say it. The step stood before the last finding."""
		tier = {"from": 10, "to": 49, "kind": price_lines.PRICE, "value": 9}
		twin = {"from": 10, "to": 20, "kind": price_lines.PERCENT_OFF, "value": 5}
		found = (
			"The price of one could not be compared: ERPNext gives 5% off, which is taken off the item's "
			"price. The quantities differ too: the store from 10 to 49, ERPNext from 10 to 20."
		)
		step = "Someone adds the item's price."
		self.assertEqual(b2bking._tier_differences(tier, twin, 10, None, step), f"{found} {step}")
		self.assertEqual(b2bking._tier_differences(tier, twin, 10, None), found)

	def test_a_long_pricing_rule_title_does_not_stop_the_reading(self):
		"""The review of 0.13.1: In ERPNext carries the rule's title, and one longer than about 98
		characters was too long for its box, so Read the price rules failed for the whole store."""
		self.pair()
		item = self.simple("whl-long", 1930)
		self.price(item, 10)
		self.hold(1930, meta_data=[{"key": "b2bking_product_pricetiers_group_49242", "value": "10:9;"}])
		title = "Wholesale from ten for the big building contractors of Greater Accra " * 2
		rule = self.group_rule(item, 10, 0, title=title[:140]).name
		with (
			patch.object(b2bking, "ReadOnlyClient", return_value=Shop()),
			patch("cetech_commerce_bridge.woocommerce.woodmart.ReadOnlyClient", return_value=Shop()),
			patch.object(frappe.db, "commit"),
		):
			counts = price_lines.read_price_rules(self.store.name)
		self.assertEqual(counts["Agrees"], 1)
		value = frappe.db.get_value(
			price_lines.LINE,
			{"external_instance": self.store.name, "erpnext_item": item, "from_quantity": 10},
			"erpnext_value",
		)
		self.assertLessEqual(len(value), 140)
		# The title is shortened; the rule's code, to find it by, stays whole.
		self.assertTrue(
			value.startswith(f'price 9.00 {erp.currency()} (Pricing Rule "Wholesale from ten for the'), value
		)
		self.assertTrue(value.endswith(f'…", {rule})'), value)

	def test_money_names_its_currency_and_a_missing_price_says_who_adds_it(self):
		"""The WoodMart reading of 5 Dec 2026, F1 on B2BKing's lines: no currency was named."""
		self.pair()
		home = erp.currency()
		same, only_erp, only_store = (
			self.simple("whl-c1", 1940),
			self.simple("whl-c2", 1941),
			self.simple("whl-c3", 1942),
		)
		self.price(same, 10)
		self.price(only_erp, 7)
		self.hold(1940, meta_data=[{"key": FIELD, "value": "10"}, {"key": TIERS, "value": "10:9;"}])
		self.group_rule(same, 10, 0)
		self.hold(1941, meta_data=[])
		self.hold(1942, meta_data=[{"key": FIELD, "value": "12"}])
		lines, _note = b2bking.holding_list_lines(self.store.name)
		found = {(line["source"], line["erpnext_item"]): line for line in lines}
		price = found[("B2BKing Group Price", same)]
		self.assertEqual(
			(price["agreement"], price["store_value"], price["erpnext_value"]),
			("Agrees", f"10.00 {home}", f"10.00 {home}"),
		)
		tier = found[("B2BKing Tiered Price", same)]
		self.assertEqual(tier["agreement"], "Agrees")
		self.assertEqual(tier["store_value"], f"price 9.00 {home}")
		self.assertTrue(tier["erpnext_value"].startswith(f"price 9.00 {home} (Pricing Rule"))
		self.assertEqual(
			found[("B2BKing Group Price", only_erp)]["detail"],
			f"ERPNext has a price for this group; the store has none. Sending group prices would give the store 7.00 {home}.",
		)
		self.assertEqual(
			found[("B2BKing Group Price", only_store)]["detail"],
			f"The store has a price for this group; ERPNext has no price for the item in {WHOLESALE_LIST}. "
			"Someone with ERPNext's Sales Master Manager role adds it there (Selling, Item Price), then a "
			"PIM Manager or System Manager reads the store's price rules again.",
		)

	def test_figures_in_another_currency_than_the_stores_are_not_compared(self):
		"""The WoodMart reading of 5 Dec 2026, F1: the same rule for B2BKing's group prices and tiers."""
		from cetech_commerce_bridge.tests.test_markets import second_currency

		self.pair()
		home, away = erp.currency(), second_currency()
		frappe.db.set_value("Currency", away, "enabled", 1)
		item = self.simple("whl-c4", 1943)
		self.price(item, 10)
		self.hold(1943, meta_data=[{"key": FIELD, "value": "10"}, {"key": TIERS, "value": "10:9;"}])
		rule = self.group_rule(item, 10, 0).name
		# The store's prices turn out to be in another currency (a later Test the connection read it).
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", away)
		lines, note = b2bking.holding_list_lines(self.store.name)
		found = {line["source"]: line for line in lines}
		price = found["B2BKing Group Price"]
		self.assertEqual(price["agreement"], "Not Compared")
		self.assertEqual((price["store_value"], price["erpnext_value"]), (f"10.00 {away}", f"10.00 {home}"))
		wrong = (
			"If it is the store's own currency that is wrong, whoever looks after the shop puts it right "
			"there; then a PIM Manager or System Manager presses Test the connection on the Store "
			"Connection."
		)
		self.assertTrue(
			price["detail"].startswith(
				f"Not compared: the store's prices are in {away}, ERPNext's in {home} (price list "
				f"{WHOLESALE_LIST}). The store app converts nothing between currencies. A System Manager "
				f"chooses a price list in {away} for B2BKing group "
			),
			price["detail"],
		)
		self.assertTrue(price["detail"].endswith(" on the Store Connection. " + wrong), price["detail"])
		# The review of 5 Dec 2026, point 11: never "compare them by hand".
		self.assertNotIn("by hand", price["detail"])
		# Point 4: the group's Pricing Rule in the other currency is for another market. It is not
		# set beside the store's tier; it is named, as it starts where the store's tier does.
		tier = found["B2BKing Tiered Price"]
		self.assertEqual(tier["agreement"], "Only at the Store")
		self.assertEqual((tier["store_value"], tier["erpnext_value"]), (f"price 9.00 {away}", ""))
		self.assertTrue(
			tier["detail"].startswith(
				f"The store has this quantity price; ERPNext has none for it in {away}. ERPNext's quantity "
				f'price from 10 (Pricing Rule "{item} wholesale from 10", {rule}) is in {home}, not in the '
				f"store's {away}, so it is taken to be for another market and is not set beside the store's "
				"quantity price. " + wrong
			),
			tier["detail"],
		)
		self.assertEqual(note, "Wholesale prices found in the store products already brought in: 2.")
		# Until the store's currency is known, nothing is compared, and the line says what to do.
		frappe.db.set_value(CONNECTION, self.connection, "store_currency", None)
		lines, _note = b2bking.holding_list_lines(self.store.name)
		self.assertEqual({line["agreement"] for line in lines}, {"Not Compared"})
		for line in lines:
			self.assertTrue(
				line["detail"].startswith(
					"Not compared: the store app does not know yet which currency the store's prices are "
					"in. A PIM Manager or System Manager presses Test the connection"
				),
				line["detail"],
			)
		self.assertEqual({line["store_value"] for line in lines}, {"10.00", "price 9.00"})

	def test_while_the_store_disagrees_with_its_market_nothing_is_compared(self):
		"""The review of 5 Dec 2026, point 2: the comparison stops where the rest of the store app does."""
		self.pair()
		item = self.simple("whl-c5", 1944)
		self.price(item, 10)
		self.hold(1944, meta_data=[{"key": FIELD, "value": "10"}, {"key": TIERS, "value": "10:9;"}])
		self.group_rule(item, 10, 0)
		problem = "This store's main currency is GHS, but its market Test is in USD."
		with patch("cetech_commerce_bridge.woocommerce.price_lines.market_problem", return_value=problem):
			lines, _note = b2bking.holding_list_lines(self.store.name)
		found = {line["source"]: line for line in lines}
		self.assertEqual(
			(found["B2BKing Group Price"]["agreement"], found["B2BKing Group Price"]["detail"]),
			("Not Compared", f"Not compared. {problem}"),
		)
		tier = found["B2BKing Tiered Price"]
		self.assertEqual(tier["agreement"], "Not Compared")
		self.assertTrue(tier["detail"].startswith(f"Not compared. {problem}"), tier["detail"])
		# Agreeing again, they are compared.
		lines, _note = b2bking.holding_list_lines(self.store.name)
		self.assertEqual({line["agreement"] for line in lines}, {"Agrees"})

	def test_b2bkings_tiers_are_set_beside_the_rules_in_the_stores_currency_only(self):
		"""The review of 5 Dec 2026, points 1 and 4: B2BKing's tiers, as WoodMart's lines."""
		self.pair()
		home = erp.currency()
		frappe.db.set_value("Currency", "NGN", "enabled", 1)
		item = self.simple("whl-c6", 1945)
		self.price(item, 10)
		self.hold(1945, meta_data=[{"key": TIERS, "value": "10:9;"}])
		naira = frappe.get_doc(
			{
				"doctype": "Pricing Rule",
				"title": "Wholesale Nigeria from 10",
				"apply_on": "Item Code",
				"items": [{"item_code": item}],
				"selling": 1,
				"applicable_for": "Customer Group",
				"customer_group": WHOLESALE_GROUP,
				"min_qty": 10,
				"price_or_product_discount": "Price",
				"rate_or_discount": "Rate",
				"rate": 1200,
				"company": erp.COMPANY,
				"currency": "NGN",
			}
		).insert(ignore_permissions=True)
		cedi = self.group_rule(item, 10, 0).name
		lines, _note = b2bking.holding_list_lines(self.store.name)
		tier = next(line for line in lines if line["source"] == "B2BKing Tiered Price")
		self.assertEqual(tier["agreement"], "Agrees")
		self.assertIn(cedi, tier["erpnext_value"])
		self.assertNotIn(naira.name, tier["erpnext_value"] + tier["detail"])
		self.assertEqual(tier["store_value"], f"price 9.00 {home}")

	def test_every_box_of_a_line_is_kept_within_its_length(self):
		self.pair()
		item = self.simple("whl-box", 1931)
		long = "x" * 300
		line = {
			"source": "B2BKing Tiered Price",
			"agreement": "Differs",
			"title": long,
			"erpnext_item": item,
			"store_reference": long,
			"store_value": long,
			"erpnext_value": long,
			"detail": "y" * 20000,
		}
		self.assertEqual(price_lines.replace_lines(self.store.name, [line])["lines"], 1)
		saved = frappe.get_all(
			price_lines.LINE,
			filters={"external_instance": self.store.name},
			fields=["title", "store_reference", "store_value", "erpnext_value", "detail"],
		)[0]
		# A text with no space at all is cut inside its one word, and says so with "…"; one with
		# spaces is cut after a whole word (the review of 5 Dec 2026, point 6).
		for field in ("title", "store_reference", "store_value", "erpnext_value"):
			self.assertEqual(saved[field], "x" * 139 + "…", field)
		self.assertEqual(saved.detail, "y" * (price_lines.SMALL_TEXT_LENGTH - 1) + "…")
		text = "price 1048.00 GHS from 10 to 19; " * 600
		price_lines.replace_lines(self.store.name, [dict(line, detail=text)])
		detail = frappe.db.get_value(price_lines.LINE, {"external_instance": self.store.name}, "detail")
		self.assertLessEqual(len(detail), price_lines.SMALL_TEXT_LENGTH)
		self.assertTrue(detail.endswith("…"), detail[-40:])
		kept = detail[:-1]
		self.assertTrue(text.startswith(kept))
		self.assertIn(text[len(kept)], " ;", detail[-40:])


class TestPublicLists(WholesaleCase):
	def test_a_public_list_is_read_without_the_key_and_nothing_else_is(self):
		calls = []

		def answer(url, **kwargs):
			calls.append((url, kwargs.get("auth")))
			return base.Answer(200, [])

		with patch(base.GET, side_effect=answer):
			ReadOnlyClient(self.connection).get_public("b2bking_group", {"per_page": 100})
			with self.assertRaises(ValueError):
				ReadOnlyClient(self.connection).get_public("users")
		self.assertEqual(calls, [("https://shop.example.com/wp-json/wp/v2/b2bking_group", None)])


class TestCustomersGroups(orders_base.OrdersCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		wholesale_setup()
		frappe.db.commit()

	def setUp(self):
		super().setUp()
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.append(
			"b2bking_groups",
			{
				"group_number": 49242,
				"group_name": "Wholesaler",
				"at_store": 1,
				"customer_group": WHOLESALE_GROUP,
			},
		)
		doc.read_customer_groups = 1
		doc.save(ignore_permissions=True)

	def wholesale_order(self, number, group="49242", b2b="yes", **extra):
		return orders_base.order(
			number,
			customer_id=extra.pop("customer_id", 77),
			meta_data=[
				{"id": 1, "key": "b2bking_is_b2b_order", "value": b2b},
				{"id": 2, "key": "b2bking_b2b_group", "value": group},
			],
			**extra,
		)

	def made(self, record):
		self.read(record)
		make_sales_order(f"{self.store}-o-{record['id']}")
		return self.state(record["id"]).customer

	def test_a_new_customer_is_put_in_the_group_paired_with_their_b2bking_group(self):
		customer = self.made(self.wholesale_order(7101, email="trade@example.com"))
		self.assertEqual(frappe.db.get_value("Customer", customer, "customer_group"), WHOLESALE_GROUP)
		kept = frappe.db.get_value(
			STORE_CUSTOMER,
			{"external_instance": self.store, "store_customer_id": "77"},
			["b2bking_group", "group_note"],
			as_dict=True,
		)
		self.assertEqual(kept.b2bking_group, 49242)
		self.assertIn("Wholesaler (49242)", kept.group_note)
		# Its page shows the group by name with its number (the re-run of 4 Dec 2026 read 49242).
		doc = frappe.get_doc(STORE_CUSTOMER, {"external_instance": self.store, "store_customer_id": "77"})
		doc.run_method("onload")
		self.assertEqual(doc.get_onload().b2bking_group_label, "Wholesaler (49242)")

	def test_with_the_tick_off_the_group_is_left_alone(self):
		frappe.db.set_value(CONNECTION, self.connection, "read_customer_groups", 0)
		customer = self.made(self.wholesale_order(7102, email="trade2@example.com", customer_id=78))
		self.assertNotEqual(frappe.db.get_value("Customer", customer, "customer_group"), WHOLESALE_GROUP)

	def test_a_retail_order_or_an_unpaired_group_changes_nothing(self):
		retail = self.made(self.wholesale_order(7103, b2b="no", email="shopper@example.com", customer_id=79))
		self.assertNotEqual(frappe.db.get_value("Customer", retail, "customer_group"), WHOLESALE_GROUP)
		other = self.made(self.wholesale_order(7104, group="49247", email="vip@example.com", customer_id=80))
		self.assertNotEqual(frappe.db.get_value("Customer", other, "customer_group"), WHOLESALE_GROUP)
		note = frappe.db.get_value(
			STORE_CUSTOMER, {"external_instance": self.store, "store_customer_id": "80"}, "group_note"
		)
		self.assertIn("has no ERPNext Customer Group", note)

	def test_a_group_a_person_chose_in_erpnext_is_left_as_it_is(self):
		if not frappe.db.exists("Customer Group", "_Bridge Chosen"):
			frappe.get_doc(
				{
					"doctype": "Customer Group",
					"customer_group_name": "_Bridge Chosen",
					"is_group": 0,
					"parent_customer_group": "All Customer Groups",
				}
			).insert(ignore_permissions=True)
		first = self.made(self.wholesale_order(7105, email="kept@example.com", customer_id=81))
		frappe.db.set_value("Customer", first, "customer_group", "_Bridge Chosen")
		again = self.made(self.wholesale_order(7106, email="kept@example.com", customer_id=81))
		self.assertEqual(again, first)
		self.assertEqual(frappe.db.get_value("Customer", first, "customer_group"), "_Bridge Chosen")
		note = frappe.db.get_value(
			STORE_CUSTOMER, {"external_instance": self.store, "store_customer_id": "81"}, "group_note"
		)
		self.assertIn("a person put the Customer in _Bridge Chosen", note)
		# Each group named once, with no brackets inside brackets (the re-run of 4 Dec 2026, W.21).
		self.assertNotIn(") (", note)
		self.assertIn("which the Store Connection pairs with", note)
