# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Each shop's own words at a Medusa store, and only the words for a shop's country (PIM D80;
`shop_words.py`).

The words are written by a PIM Editor and approved by a PIM Manager, the PIM's own way. No store is
reached: the stand-in Medusa answers.
"""

import json
from unittest.mock import patch

import frappe
from cetech_pim import api
from cetech_pim.services import local_text
from cetech_pim.tests.factories import ensure_language, make_instance, make_surface, make_system, make_user
from cetech_pim.tests.test_local_text import make_place

from cetech_commerce_bridge import shop_words
from cetech_commerce_bridge.medusa.products import queue_products, send_products_now
from cetech_commerce_bridge.medusa.quantity_prices import WHOLESALE_FROM
from cetech_commerce_bridge.sending import SENT
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_company_skus import give_code
from cetech_commerce_bridge.tests.test_medusa import CONNECTION, SECOND
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_medusa_sellers import DOLLARS, SellersCase, line
from cetech_commerce_bridge.tests.test_quantity_prices import pricing_rule
from cetech_commerce_bridge.tests.test_sales_channel import APP, WEB, sales_channel

EN = "en-GH"
FR = "fr"
LOCAL_TEXTS = "cetech_local_texts"
BY_CHANNEL = "cetech_words_by_channel"
# What a row has held since the words for places first went (PIM D37).
EIGHT = ("place", "place_name", "kind", "inside", "country", "only_here", "locale", "text")
ACCRA = "Collected at our Accra branch the same day."
WEB_TITLE = "Claw Hammer for the Workshop"
APP_SHORT = "The roofer's hammer, brought to your door by Matlao."
WEB_PHRASES = ["claw hammer workshop", "hammer for carpenters"]
APP_PHRASES = ["roofing hammer delivery", "hammer matlao"]


def as_before(model, surface):
	"""The rows of ``cetech_local_texts`` as the store app made them before this work, word for word."""
	return [{field: row[field] for field in EIGHT} for row in api.approved_local_texts(model, surface)]


class ShopWordsCase(ProductCase):
	def setUp(self):
		super().setUp()
		ensure_language(EN)
		ensure_language(FR, "Français", enabled=1)
		for country, code in (("Ghana", "gh"), ("Togo", "tg")):
			if not frappe.db.exists("Country", country):
				frappe.get_doc({"doctype": "Country", "country_name": country, "code": code}).insert()
		self.ghana = make_place("SW Ghana", "Country", country="Ghana").name
		self.accra = make_place("SW Accra", parent=self.ghana).name
		self.togo = make_place("SW Togo", "Country", country="Togo", languages=(EN, FR)).name
		self.lome = make_place("SW Lomé", parent=self.togo, languages=(EN, FR)).name
		self.app_surface = make_surface(
			"shopwords_app", "Matlao app", self.store.name, audiences=["retail"], surface_kind="Marketplace"
		)
		# The web shop's channel names the surface its products are listed on; Matlao's names the app's.
		self.shop_lines = [
			{
				"medusa_sales_channel": MATLAO,
				"sales_channel": sales_channel(APP),
				"sales_surface": self.app_surface.name,
			},
			{
				"medusa_sales_channel": NEXTJS,
				"sales_channel": sales_channel(WEB),
				"sales_surface": self.first_surface.name,
			},
		]

	def words(self, model, place=None, shop=None, locale=EN, **boxes):
		"""Words for a place or a shop, written by an Editor and approved by a Manager."""
		try:
			frappe.set_user(self.editor.name)
			local_text.save(model.name, locale, boxes, place, shop)
			local_text.send(model.name, locale, place, shop)
			frappe.set_user(self.manager.name)
			local_text.approve(model.name, locale, place, shop)
		finally:
			frappe.set_user("Administrator")

	def hammer(self, code="sw_hammer"):
		"""A product with words for Accra and Lomé, for the web shop alone and for the Matlao app alone."""
		model, _listings = self.product(code, "Claw Hammer", rate=10)
		self.words(model, self.accra, short_description=ACCRA)
		self.words(model, self.lome, locale=FR, title="Marteau de charpentier")
		self.words(model, shop=self.first_surface.name, title=WEB_TITLE, search_words="\n".join(WEB_PHRASES))
		self.words(
			model,
			shop=self.app_surface.name,
			short_description=APP_SHORT,
			search_words="\n".join(APP_PHRASES),
		)
		self.words(model, self.accra, shop=self.app_surface.name, title="Claw Hammer, Accra by Matlao")
		return model

	def connect_shops(self, **values):
		return self.connect_products(medusa_channels=self.shop_lines, **values)

	def tick(self, connection, **values):
		"""As a System Manager does on the form: the save checks what the boxes need."""
		doc = frappe.get_doc(CONNECTION, connection)
		doc.update(values)
		doc.save(ignore_permissions=True)

	def payload(self):
		return self.changes()[-1].payload

	def metadata(self):
		return json.loads(self.payload())["product"]["metadata"]

	def market(self, connection, country="Ghana"):
		"""A market in the store's own currency, chosen on the connection."""
		money = erp.currency()
		market = frappe.get_doc(
			{
				"doctype": "Bridge Market",
				"market_name": f"Shop words {country}",
				"country": country,
				"currency": money,
				"order_company": erp.COMPANY,
				"order_warehouse": self.front,
				"store_price_list": erp.PRICE_LIST,
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(CONNECTION, connection, {"store_main_currency": money, "market": market.name})
		return market.name


class TestEachShopsOwnWords(ShopWordsCase):
	def test_with_every_box_off_a_product_with_words_goes_exactly_as_before(self):
		model = self.hammer()
		connection = self.connect_shops()
		self.assertEqual(
			frappe.db.get_value(
				CONNECTION,
				connection,
				[
					shop_words.SWITCH,
					shop_words.COUNTRY_SWITCH,
					"send_company_skus",
					"say_wholesale_from",
				],
			),
			(0, 0, 0, 0),
		)
		with patch("cetech_pim.api.approved_local_texts", wraps=api.approved_local_texts) as asked:
			self.assertEqual(queue_products(connection, commit=False).listed, 1)
		# The PIM is asked once, for the one surface, and about no country: as before.
		self.assertEqual(
			[tuple(call) for call in asked.call_args_list], [((model.name, self.first_surface.name), {})]
		)
		sent = self.metadata()
		rows = sent[LOCAL_TEXTS]
		self.assertEqual(rows, as_before(model.name, self.first_surface.name))
		self.assertEqual(
			[(row["place_name"], row["only_here"], row["locale"], row["text"]) for row in rows],
			[
				(None, True, EN, {"title": WEB_TITLE}),
				("SW Accra", False, EN, {"short_description": ACCRA}),
				("SW Lomé", False, FR, {"title": "Marteau de charpentier"}),
			],
		)
		self.assertTrue(all(set(row) == set(EIGHT) for row in rows))
		# Nothing of the new work is in what goes, anywhere.
		text = self.payload()
		for word in (BY_CHANNEL, '"channels"', "search_words", WHOLESALE_FROM, "cetech_sellers", APP_SHORT):
			self.assertNotIn(word, text)
		self.assertNotIn(
			"words for one shop alone", frappe.db.get_value(CONNECTION, connection, "last_products_note")
		)
		# And it is not sent a second time.
		self.assertEqual(queue_products(connection, commit=False).unchanged, 1)

	def test_ticked_each_shop_gets_its_own_words_and_each_row_says_whose_it_is(self):
		model = self.hammer("sw_own")
		connection = self.connect_shops()
		queue_products(connection, commit=False)
		self.send_all()
		self.tick(connection, **{shop_words.SWITCH: 1})
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.listed, counts.words_without_shop), (1, 0))
		sent = self.metadata()
		self.assertEqual(
			sent[BY_CHANNEL],
			{
				MATLAO: {EN: {"short_description": APP_SHORT, "search_words": APP_PHRASES}},
				NEXTJS: {EN: {"title": WEB_TITLE, "search_words": WEB_PHRASES}},
			},
		)
		rows = sent[LOCAL_TEXTS]
		self.assertEqual(
			[
				(row["place_name"], row["locale"], row.get("channels"), row.get("search_words"), row["text"])
				for row in rows
			],
			[
				(None, EN, [NEXTJS], WEB_PHRASES, {"title": WEB_TITLE}),
				(None, EN, [MATLAO], APP_PHRASES, {"short_description": APP_SHORT}),
				("SW Accra", EN, [MATLAO], None, {"title": "Claw Hammer, Accra by Matlao"}),
				("SW Accra", EN, None, None, {"short_description": ACCRA}),
				("SW Lomé", FR, None, None, {"title": "Marteau de charpentier"}),
			],
		)
		# A row for every shop is as it always was; a row for one shop has `channels` and nothing else new.
		for row in rows:
			self.assertEqual(row["only_here"], "channels" in row)
			self.assertEqual(set(row) - {"channels", "search_words"}, set(EIGHT))
		self.assertEqual(rows[0]["kind"], "everywhere")
		self.assertEqual(rows[3], as_before(model.name, self.first_surface.name)[1])
		# It goes once, and the store takes it.
		self.assertEqual(queue_products(connection, commit=False).unchanged, 1)
		self.send_all()
		self.assertEqual(self.changes()[-1].status, SENT, self.said())
		self.assertEqual(self.medusa.catalogue[0]["metadata"][BY_CHANNEL], sent[BY_CHANNEL])

	def test_unticked_again_the_rows_are_as_before_and_the_shops_words_are_taken_back(self):
		model = self.hammer("sw_back")
		connection = self.connect_shops()
		queue_products(connection, commit=False)
		before = json.loads(self.payload())
		self.tick(connection, **{shop_words.SWITCH: 1})
		queue_products(connection, commit=False)
		self.tick(connection, **{shop_words.SWITCH: 0})
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		after = json.loads(self.payload())
		self.assertEqual(after["product"]["metadata"].pop(BY_CHANNEL), {})
		self.assertEqual(after, before)
		self.assertEqual(
			after["product"]["metadata"][LOCAL_TEXTS], as_before(model.name, self.first_surface.name)
		)
		self.assertEqual(queue_products(connection, commit=False).unchanged, 1)

	def test_words_whose_surface_no_line_names_go_with_no_shop_and_the_note_says_so(self):
		self.hammer("sw_noline")
		# Only Matlao's line names a surface: nothing says which shop the first surface's words are for.
		lines = [self.shop_lines[0], {**self.shop_lines[1], "sales_surface": None}]
		connection = self.connect_products(medusa_channels=lines, **{shop_words.SWITCH: 1})
		self.assertEqual(queue_products(connection, commit=False).words_without_shop, 1)
		sent = self.metadata()
		self.assertEqual(list(sent[BY_CHANNEL]), [MATLAO])
		own = [row for row in sent[LOCAL_TEXTS] if row["only_here"]]
		self.assertEqual([row["channels"] for row in own], [[], [MATLAO], [MATLAO]])
		note = frappe.db.get_value(CONNECTION, connection, "last_products_note")
		self.assertIn("1 product has words for one shop alone whose sales surface no line", note)

	def test_a_product_without_words_of_any_shop_is_not_sent_again_when_the_box_is_ticked(self):
		model, _listings = self.product("sw_plain", "Plain Hammer", rate=10)
		self.words(model, self.accra, short_description=ACCRA)
		connection = self.connect_shops()
		queue_products(connection, commit=False)
		self.tick(connection, **{shop_words.SWITCH: 1})
		counts = queue_products(connection, commit=False)
		self.assertEqual((counts.listed, counts.unchanged), (0, 1))
		self.assertNotIn(BY_CHANNEL, self.metadata())


class TestTheShopsCountry(ShopWordsCase):
	def test_only_the_words_for_the_markets_country_go_and_the_shops_own_always_do(self):
		model = self.hammer("sw_country")
		connection = self.connect_shops()
		queue_products(connection, commit=False)
		self.assertIn("SW Lomé", [row["place_name"] for row in self.metadata()[LOCAL_TEXTS]])
		self.market(connection)
		self.tick(connection, **{shop_words.COUNTRY_SWITCH: 1})
		with patch("cetech_pim.api.approved_local_texts", wraps=api.approved_local_texts) as asked:
			self.assertEqual(queue_products(connection, commit=False).listed, 1)
		self.assertEqual(
			[tuple(call) for call in asked.call_args_list],
			[((model.name, self.first_surface.name), {"country": "Ghana"})],
		)
		rows = self.metadata()[LOCAL_TEXTS]
		self.assertEqual([row["place_name"] for row in rows], [None, "SW Accra"])
		self.assertEqual({row["country"] for row in rows}, {None, "GH"})
		# With each shop's own words as well: every surface is asked about the same country.
		self.tick(connection, **{shop_words.SWITCH: 1})
		queue_products(connection, commit=False)
		sent = self.metadata()
		self.assertEqual(sorted(sent[BY_CHANNEL]), [MATLAO, NEXTJS])
		self.assertEqual(
			[row["place_name"] for row in sent[LOCAL_TEXTS]], [None, None, "SW Accra", "SW Accra"]
		)

	def test_a_market_that_lost_its_country_sends_no_words_for_any_place(self):
		self.hammer("sw_lost")
		connection = self.connect_shops()
		market = self.market(connection)
		self.tick(connection, **{shop_words.COUNTRY_SWITCH: 1})
		frappe.db.set_value("Bridge Market", market, "country", None)
		self.assertEqual(shop_words.setting_of(connection).country, False)
		queue_products(connection, commit=False)
		self.assertEqual([row["place_name"] for row in self.metadata()[LOCAL_TEXTS]], [None])

	def test_the_box_is_refused_without_a_market(self):
		connection = self.connect_shops()
		with self.assertRaises(frappe.ValidationError) as refused:
			self.tick(connection, **{shop_words.COUNTRY_SWITCH: 1})
		self.assertIn("needs a Market that names its country", str(refused.exception))
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, shop_words.COUNTRY_SWITCH), 0)
		self.assertIsNone(shop_words.setting_of(connection).country)


class TestWhoMayTickAndSend(ShopWordsCase):
	def test_the_boxes_of_a_medusa_store_are_refused_on_another_kind_of_store(self):
		system = make_system("shopwords_woo", "Shop Words Woo")
		store = make_instance("shopwords_woo_store", "Shop Words Woo Store", system.name)
		frappe.db.set_value("PIM External Instance", store.name, "base_url", "https://shop.example.test/")
		for field, label in shop_words.MEDUSA_ONLY:
			doc = frappe.get_doc({"doctype": CONNECTION, "external_instance": store.name, field: 1})
			with self.assertRaises(frappe.ValidationError) as refused:
				doc.insert(ignore_permissions=True)
			self.assertIn(f"{label} is for a Medusa store only. Untick it.", str(refused.exception))
			self.assertEqual(frappe.get_meta(CONNECTION).get_field(field).label, label)

	def test_a_system_manager_ticks_the_boxes_and_a_pim_manager_cannot(self):
		connection = self.connect_shops()
		admin = make_user("shopwords.admin@example.test", "System Manager")
		boxes = {shop_words.SWITCH: 1, "send_company_skus": 1, "say_wholesale_from": 1}
		try:
			for user in (self.manager.name, self.editor.name):
				frappe.set_user(user)
				doc = frappe.get_doc(CONNECTION, connection)
				doc.update(boxes)
				with self.assertRaises(frappe.PermissionError):
					doc.save()
			self.assertFalse(shop_words.setting_of(connection).each_shop)
			frappe.set_user(admin.name)
			doc = frappe.get_doc(CONNECTION, connection)
			doc.update(boxes)
			doc.save()
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(frappe.db.get_value(CONNECTION, connection, list(boxes)), (1, 1, 1))

	def test_a_pim_manager_sends_a_product_with_the_box_on_and_an_editor_may_not(self):
		model = self.hammer("sw_roles")
		connection = self.connect_shops(**{shop_words.SWITCH: 1})
		# The button keeps its note at once; a test keeps nothing.
		with patch.object(frappe.db, "commit"):
			try:
				for user in (self.editor.name, self.reviewer.name):
					frappe.set_user(user)
					with self.assertRaises(frappe.PermissionError):
						send_products_now(connection, product=model.name)
				frappe.set_user(self.manager.name)
				self.assertEqual(send_products_now(connection, product=model.name).listed, 1)
			finally:
				frappe.set_user("Administrator")
		self.assertEqual(sorted(self.metadata()[BY_CHANNEL]), [MATLAO, NEXTJS])


class TestEveryBoxTicked(ShopWordsCase, SellersCase):
	"""One product as a Medusa store gets it with all four boxes on: the shape the shops' teams were told."""

	def test_one_product_with_every_box_ticked(self):
		model, _listings = self.product("sw_all", "Claw Hammer", rate=25)
		self.dollars("SW_ALL", 3)
		for first, last, price in ((10, 20, 22), (21, 30, 20)):
			pricing_rule("SW_ALL", first, last, "Rate", price, for_price_list=erp.PRICE_LIST)
		self.words(model, self.accra, short_description=ACCRA)
		self.words(model, self.lome, locale=FR, title="Marteau de charpentier")
		web, app = self.first_surface.name, self.app_surface.name
		self.words(model, shop=web, title=WEB_TITLE, search_words="\n".join(WEB_PHRASES))
		self.words(model, shop=app, short_description=APP_SHORT, search_words="\n".join(APP_PHRASES))
		ours = give_code("SW_ALL", erp.COMPANY, self.manager.name)
		theirs = give_code("SW_ALL", SECOND, self.manager.name)
		connection = self.connect_products(
			[{"sales_surface": web, "company": erp.COMPANY}],
			several_sellers=1,
			medusa_sellers=[
				line(MATLAO, erp.COMPANY, web, erp.PRICE_LIST),
				line(MATLAO, SECOND, web, DOLLARS),
				line(NEXTJS, erp.COMPANY, web, erp.PRICE_LIST),
				line(NEXTJS, SECOND, web, DOLLARS),
			],
			medusa_channels=[{**row, "quantity_prices": 1} for row in self.shop_lines],
			send_shop_words=1,
			send_company_skus=1,
			say_wholesale_from=1,
		)
		self.market(connection)
		self.tick(connection, only_country_words=1)
		self.assertEqual(queue_products(connection, commit=False).listed, 1)
		sellers = {
			self.here: {"company": "first", "company_name": erp.COMPANY, "sku": ours},
			"usd": {"company": "second", "company_name": SECOND, "sku": theirs},
		}
		accra = frappe.db.get_value("PIM Place", self.accra, ["name", "parent_place"], as_dict=True)
		self.assertEqual(
			self.metadata(),
			{
				"company": "first",
				"company_name": erp.COMPANY,
				"owner": "first",
				"owner_name": erp.COMPANY,
				"cetech_product": "sw_all",
				"cetech_family": "sw_all_family",
				"cetech_brand": None,
				"cetech_sellers": {MATLAO: sellers, NEXTJS: sellers},
				"cetech_local_texts": [
					{
						"place": None,
						"place_name": None,
						"kind": "everywhere",
						"inside": None,
						"country": None,
						"only_here": True,
						"locale": EN,
						"text": {"title": WEB_TITLE},
						"channels": [NEXTJS],
						"search_words": WEB_PHRASES,
					},
					{
						"place": None,
						"place_name": None,
						"kind": "everywhere",
						"inside": None,
						"country": None,
						"only_here": True,
						"locale": EN,
						"text": {"short_description": APP_SHORT},
						"channels": [MATLAO],
						"search_words": APP_PHRASES,
					},
					{
						"place": accra.name,
						"place_name": "SW Accra",
						"kind": "city",
						"inside": accra.parent_place,
						"country": "GH",
						"only_here": False,
						"locale": EN,
						"text": {"short_description": ACCRA},
					},
				],
				"cetech_words_by_channel": {
					MATLAO: {EN: {"short_description": APP_SHORT, "search_words": APP_PHRASES}},
					NEXTJS: {EN: {"title": WEB_TITLE, "search_words": WEB_PHRASES}},
				},
			},
		)
		[variant] = json.loads(self.payload())["variants"]
		self.assertEqual(variant["cetech_sellers"], {MATLAO: sellers, NEXTJS: sellers})
		self.assertEqual(variant[WHOLESALE_FROM], 31)
		self.assertEqual(
			variant["prices"],
			[
				{"currency_code": self.here, "amount": 25.0},
				{"currency_code": "usd", "amount": 3.0},
				{"currency_code": self.here, "amount": 22.0, "min_quantity": 10, "max_quantity": 20},
				{"currency_code": self.here, "amount": 20.0, "min_quantity": 21, "max_quantity": None},
			],
		)
		self.send_all()
		self.assertEqual(self.changes()[-1].status, SENT, self.said())
		[there] = self.medusa.catalogue[0]["variants"]
		self.assertEqual(there["sku"], variant["sku"])
		self.assertNotIn(there["sku"], (ours, theirs))
		self.assertEqual(
			{key: there["metadata"][key] for key in ("cetech_sellers", WHOLESALE_FROM)},
			{"cetech_sellers": {MATLAO: sellers, NEXTJS: sellers}, WHOLESALE_FROM: 31},
		)
		self.assertEqual(queue_products(connection, commit=False).unchanged, 1)
