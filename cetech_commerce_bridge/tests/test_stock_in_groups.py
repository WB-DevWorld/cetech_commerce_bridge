# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The stock round reads its records in groups. These tests hold it to the figures of the round that
asked for each product alone, which is kept here (``one_*``) as the measure.

No store is reached: the stand-in stores of the other tests answer.
"""

import math
from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import (
	make_family,
	make_group,
	make_instance,
	make_item,
	make_listing,
	make_mapping,
	make_model,
	make_offer,
	make_sku,
	make_surface,
)
from frappe.utils import flt

from cetech_commerce_bridge.medusa import stock as medusa_stock
from cetech_commerce_bridge.medusa.locations import location_map
from cetech_commerce_bridge.medusa.sellers import between_sellers, companies_of, shared_stock
from cetech_commerce_bridge.sending import CHANGE, SENT, WITHDRAWN_STATUSES
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.sending.store_ids import reference_of
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import FRONT, OTHER
from cetech_commerce_bridge.tests.test_medusa_sellers import SECOND_ABBR, SellersCase
from cetech_commerce_bridge.tests.test_orders import order
from cetech_commerce_bridge.tests.test_stock import NotYetBookedCase
from cetech_commerce_bridge.woocommerce import stock
from cetech_commerce_bridge.woocommerce.stock import LISTING, MAPPING, MODEL, OFFER, SKU, STOCK

CONNECTION = "Bridge Store Connection"


# One product at a time: the round as it was until 0.28.0
# -------------------------------------------------------


def one_shelf(item, warehouses):
	rows = frappe.get_all(
		"Bin",
		filters={"item_code": item, "warehouse": ("in", warehouses)},
		fields=["actual_qty", "reserved_qty"],
	)
	return sum(flt(row.actual_qty) - flt(row.reserved_qty) for row in rows)


def one_figure(item, warehouses, pack, not_booked, kept_back, added_back=0):
	free = one_shelf(item, warehouses) - flt(not_booked) - flt(kept_back) + flt(added_back)
	return max(0, math.floor(free / (flt(pack) or 1) + 1e-9))


def one_item_of(doctype, name):
	if doctype == LISTING:
		offer = frappe.db.get_value(LISTING, name, "sellable_offer")
		row = frappe.db.get_value(OFFER, offer, ["sku", "quantity"], as_dict=True) if offer else None
		if not row:
			return None, 1, None
		item, model = frappe.db.get_value(SKU, row.sku, ["erp_item", "product_model"]) or (None, None)
		return item, flt(row.quantity) or 1, model
	if doctype == SKU:
		item, model = frappe.db.get_value(SKU, name, ["erp_item", "product_model"]) or (None, None)
		return item, 1, model
	if doctype == MODEL:
		skus = frappe.get_all(SKU, filters={"product_model": name, "enabled": 1}, pluck="erp_item")
		return (skus[0] if len(skus) == 1 else None), 1, name
	return None, 1, None


def one_has_choices(store, model):
	skus = frappe.get_all(SKU, filters={"product_model": model}, pluck="name")
	offers = frappe.get_all(OFFER, filters={"sku": ("in", skus or [""])}, pluck="name")
	listings = frappe.get_all(LISTING, filters={"sellable_offer": ("in", offers or [""])}, pluck="name")
	return any(
		frappe.db.exists(
			MAPPING,
			{
				"external_instance": store,
				"internal_doctype": doctype,
				"internal_name": ("in", names or [""]),
				"external_entity_type": "variation",
			},
		)
		for doctype, names in ((SKU, skus), (LISTING, listings))
	)


def one_records(store):
	records = []
	for mapping in frappe.get_all(
		MAPPING,
		filters={"external_instance": store, "external_entity_type": ("in", ("product", "variation"))},
		fields=["internal_doctype", "internal_name", "external_id", "external_entity_type"],
	):
		item, pack, model = one_item_of(mapping.internal_doctype, mapping.internal_name)
		number, kind = mapping.external_id, mapping.external_entity_type
		if kind == "variation":
			parent = reference_of(store, MODEL, model, "product") if model else None
			if not parent:
				continue
			path = f"products/{parent}/variations/{number}"
		else:
			if mapping.internal_doctype == MODEL and (
				not item or one_has_choices(store, mapping.internal_name)
			):
				continue
			path = f"products/{number}"
		records.append(
			{"key": f"stock:{kind}:{number}", "path": path, "item": item, "pack": pack, "model": model}
		)
	return records


def one_last(store, key):
	"""(the last payload that was not withdrawn, the revision the next change gets)."""
	of_key = {"external_instance": store, "operation": STOCK, "business_key": key}
	payload = frappe.db.get_value(
		CHANGE,
		{**of_key, "status": ("not in", WITHDRAWN_STATUSES)},
		"payload",
		order_by="revision desc, creation desc",
	)
	revisions = frappe.get_all(CHANGE, filters=of_key, pluck="revision")
	return frappe.parse_json(payload or "{}"), max(revisions, default=0) + 1


def one_erpnext_item(sku):
	if not sku:
		return None
	if frappe.db.exists("Item", sku):
		return sku
	return frappe.db.get_value(SKU, {"sku_code": sku, "enabled": 1}, "erp_item") or None


def one_buffer(item, kept_back):
	model = frappe.db.get_value(SKU, {"erp_item": item}, "product_model")
	family = model and frappe.db.get_value(MODEL, model, "product_family")
	return kept_back.get(family, 2)


def listed_since(store, before):
	"""{business key: (figure, revision)} put on the send list since ``before``."""
	return {
		row.business_key: (
			frappe.parse_json(row.payload).get(
				"stock_quantity", frappe.parse_json(row.payload).get("stocked_quantity")
			),
			row.revision,
		)
		for row in frappe.get_all(
			CHANGE,
			filters={"external_instance": store, "operation": STOCK, "name": ("not in", before or [""])},
			fields=["business_key", "payload", "revision"],
		)
	}


def names_of(store):
	return frappe.get_all(CHANGE, filters={"external_instance": store, "operation": STOCK}, pluck="name")


def queries_of(work):
	"""How many queries ``work`` asks."""
	counted = []
	ask = frappe.local.db.execute_query

	def count(*args, **kwargs):
		counted.append(args)
		return ask(*args, **kwargs)

	with patch.object(frappe.local.db, "execute_query", side_effect=count):
		work()
	return len(counted)


class TestWooCommerceInGroups(NotYetBookedCase):
	def setUp(self):
		super().setUp()
		group = make_group("sig_group", "In groups")
		self.plain = make_family("sig_plain", "In Groups Plain", []).name
		self.held = make_family("sig_held", "In Groups Held", []).name
		self.surface = make_surface("sig_surface", "In groups", self.store, audiences=["retail"]).name
		self.group = group.name
		self.warehouses = [self.warehouse, self.other]
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.set("stock_warehouses", [{"warehouse": warehouse} for warehouse in self.warehouses])
		doc.set("stock_hold_back", [{"product_family": self.held, "units": 3}])
		doc.save(ignore_permissions=True)

	def model(self, code, family=None):
		return make_model(code, code, family or self.plain, no_manufacturer_model=1).name

	def item_with(self, code, here, there=0, reserved=0):
		item = make_item(code, item_name=code).name
		erp.stock(item, self.warehouse, here, reserved=reserved)
		erp.stock(item, self.other, there)
		return item

	def at_the_store(self, doctype, name, number, kind="product"):
		make_mapping(self.store, doctype, name, str(number), entity_type=kind)

	def every_kind_of_record(self):
		# A simple product in two warehouses, some of it reserved.
		model = self.model("sig_simple")
		make_sku(model, self.item_with("SIG-SIMPLE", 40, 5, reserved=7))
		self.at_the_store(MODEL, model, 7001)
		# One of a family with units kept back, and one with less than that.
		for number, units in ((7002, 10), (7003, 2)):
			model = self.model(f"sig_held_{number}", self.held)
			make_sku(model, self.item_with(f"SIG-HELD-{number}", units))
			self.at_the_store(MODEL, model, number)
		# A product with choices: known by its SKU, and by the listing of a pack.
		model = self.model("sig_choices", self.held)
		self.at_the_store(MODEL, model, 7010)
		red = make_sku(model, self.item_with("SIG-RED", 9), variant_label="Red").name
		self.at_the_store(SKU, red, 7011, "variation")
		blue = make_sku(model, self.item_with("SIG-BLUE", 60, 70), variant_label="Blue").name
		offer = make_offer("sig-blue-box", blue, "Box of 50", quantity=50)
		listing = make_listing(offer.name, self.surface, audiences=["retail"])
		self.at_the_store(LISTING, listing.name, 7012, "variation")
		# Only one choice, reached through a listing: it is still a product with choices.
		model = self.model("sig_lone")
		self.at_the_store(MODEL, model, 7020)
		lone = make_sku(model, self.item_with("SIG-LONE", 8)).name
		offer = make_offer("sig-lone-one", lone, "1 piece", quantity=1)
		listing = make_listing(offer.name, self.surface, audiences=["retail"])
		self.at_the_store(LISTING, listing.name, 7021, "variation")
		# A choice whose main product the store does not have, a product with no SKU, a pack of its own.
		model = self.model("sig_orphan")
		orphan = make_sku(model, self.item_with("SIG-ORPHAN", 4)).name
		self.at_the_store(SKU, orphan, 7031, "variation")
		self.at_the_store(MODEL, self.model("sig_empty"), 7040)
		model = self.model("sig_pack")
		pack = make_sku(model, self.item_with("SIG-PACK", 120)).name
		offer = make_offer("sig-pack-box", pack, "Box of 25", quantity=25)
		listing = make_listing(offer.name, self.surface, audiences=["retail"])
		self.at_the_store(LISTING, listing.name, 7050)
		# Two SKUs, one of them switched off: a simple product again.
		model = self.model("sig_off")
		make_sku(model, self.item_with("SIG-KEPT", 6), variant_label="Kept")
		off = make_sku(model, self.item_with("SIG-OFF", 6), variant_label="Off").name
		frappe.db.set_value(SKU, off, "enabled", 0)
		self.at_the_store(MODEL, model, 7060)
		# A SKU with no ERPNext Item, and an Item with no Bin at all.
		model = self.model("sig_nobin")
		make_sku(model, make_item("SIG-NOBIN").name)
		self.at_the_store(MODEL, model, 7070)
		model = self.model("sig_noitem")
		none = make_sku(model, make_item("SIG-NOITEM").name).name
		frappe.db.set_value(SKU, none, "erp_item", None)
		self.at_the_store(SKU, none, 7080)

	def expected(self):
		"""{key: (figure, revision)} of what the one-by-one round would put on the list."""
		records = one_records(self.store)
		held = stock.not_yet_booked(self.warehouses, {record["item"] for record in records})
		found = {}
		for record in records:
			if not record["item"]:
				continue
			family = frappe.db.get_value(MODEL, record["model"], "product_family")
			quantity = one_figure(
				record["item"],
				self.warehouses,
				record["pack"],
				held.get(record["item"], 0),
				3 if family == self.held else 0,
			)
			last, revision = one_last(self.store, record["key"])
			if last.get("stock_quantity") != quantity:
				found[record["key"]] = (quantity, revision)
		return found

	def round(self):
		before = names_of(self.store)
		stock.queue_stock(self.store, commit=False)
		return listed_since(self.store, before)

	def test_the_figures_are_those_of_one_product_at_a_time(self):
		self.every_kind_of_record()
		self.read(order(9301))
		self.till_sale("SIG-POS-1", 3)

		def in_order(records):
			return sorted(records, key=lambda record: record["key"])

		self.assertEqual(in_order(stock.store_records(self.store)), in_order(one_records(self.store)))
		expected = self.expected()
		self.assertEqual(self.round(), expected)
		# As a person would count them.
		figures = {key.rpartition(":")[2]: figure for key, (figure, _revision) in expected.items()}
		self.assertEqual(
			{
				number: figures[number]
				for number in ("7001", "7002", "7003", "7011", "7012", "7050", "7060", "7070", "901")
			},
			{
				"7001": 38,
				"7002": 7,
				"7003": 0,
				"7011": 6,
				"7012": 2,
				"7050": 4,
				"7060": 6,
				"7070": 0,
				"901": 5,
			},
		)
		self.assertEqual(self.round(), {})

	def test_what_was_listed_before_counts_the_same(self):
		"""Sent, waiting, replaced and cancelled figures, and two with one revision."""
		self.every_kind_of_record()
		self.round()
		key = "stock:product:{}".format
		of = {row.business_key: row.name for row in frappe.get_all(CHANGE, fields=["business_key", "name"])}
		frappe.db.set_value(CHANGE, of[key(7001)], "status", SENT)
		frappe.db.set_value(CHANGE, of[key(7002)], "status", "Cancelled")
		frappe.db.set_value(CHANGE, of[key(7050)], "status", "Not Confirmed")
		for number, figure in ((7003, 9), (7060, 6)):
			# The same revision again, later: the later one is the last figure.
			enqueue_change(
				external_instance=self.store,
				operation=STOCK,
				business_key=key(number),
				payload={"path": f"products/{number}", "stock_quantity": figure, "again": 1},
				revision=1,
			)
		erp.stock("SIG-SIMPLE", self.warehouse, 41, reserved=7)
		erp.stock("SIG-PACK", self.warehouse, 24)
		expected = self.expected()
		self.assertEqual(
			expected,
			{key(7001): (39, 2), key(7002): (7, 2), key(7003): (0, 2), key(7050): (0, 2)},
		)
		self.assertEqual(self.round(), expected)

	def test_an_item_written_with_other_capitals_is_the_same_item(self):
		model = self.model("sig_capitals")
		sku = make_sku(model, self.item_with("SIG-CAPITALS", 4)).name
		self.at_the_store(MODEL, model, 7090)
		frappe.db.set_value(MAPPING, {"internal_name": model}, "internal_name", model.lower())
		self.assertEqual(stock.item_of(SKU, sku.lower()), one_item_of(SKU, sku.lower()))
		self.assertEqual(stock.item_of(MODEL, model), ("SIG-CAPITALS", 1, model))

	def test_more_products_ask_no_more_queries(self):
		self.every_kind_of_record()
		self.round()
		few = queries_of(lambda: stock.queue_stock(self.store, commit=False))
		for number in range(7100, 7130):
			model = self.model(f"sig_more_{number}")
			make_sku(model, self.item_with(f"SIG-MORE-{number}", 5))
			self.at_the_store(MODEL, model, number)
		self.assertEqual(len(self.round()), 30)
		self.assertEqual(queries_of(lambda: stock.queue_stock(self.store, commit=False)), few)


class TestMedusaInGroups(SellersCase):
	def setUp(self):
		super().setUp()
		self.other = f"Medusa Other - {SECOND_ABBR}"
		self.held = make_family("sig_medusa_held", "In Groups Medusa Held", []).name
		self.none_held = make_family("sig_medusa_none", "In Groups Medusa None", []).name
		_model, [listing] = self.product("sig_jar", "Jar", rate=60)
		self.also_list(listing, self.second_surface)
		self.product("sig_lid", "Lid", rate=60)
		held = make_model("sig_m_held", "Held", self.held, no_manufacturer_model=1).name
		self.by_code = make_sku(held, make_item("SIG-M-HELD").name).sku_code
		none = make_model("sig_m_none", "None held", self.none_held, no_manufacturer_model=1).name
		make_sku(none, make_item("SIG-M-NONE").name)
		# The same Item on an older, switched-off SKU of another family: the newest is asked, as before.
		frappe.db.set_value(SKU, {"product_model": none}, {"enabled": 0, "active_item_key": None})
		again = make_model("sig_m_again", "Again", self.held, no_manufacturer_model=1).name
		make_sku(again, "SIG-M-NONE")
		make_item("SIG-M-LOOSE")
		for number, item in enumerate(("SIG_JAR", "SIG_LID", "SIG-M-HELD", "SIG-M-NONE", "SIG-M-LOOSE")):
			erp.stock(item, self.front, 20 + number, reserved=number)
			erp.stock(item, self.other, 10 + number)
		self.connection = self.sell(
			send_stock=1,
			stock_hold_back=[
				{"product_family": self.held, "units": 5},
				{"product_family": self.none_held, "units": 0},
			],
		)
		self.medusa.items = [
			{
				"id": f"iitem_{number}",
				"sku": sku,
				"location_levels": [
					{"location_id": FRONT, "stocked_quantity": 0, "reserved_quantity": number},
					{"location_id": OTHER, "stocked_quantity": 0, "reserved_quantity": 1},
				],
			}
			for number, sku in enumerate(
				("SIG_JAR", "SIG_LID", self.by_code, "SIG-M-NONE", "SIG-M-LOOSE", "", "NOWHERE-9")
			)
		]

	def expected(self):
		store = self.store.name
		locations = location_map(medusa_stock.MedusaClient(store))
		kept_back = stock.units_kept_back(store)
		items = [one_erpnext_item(row["sku"]) for row in self.medusa.items]
		sold_by = companies_of(store, items)
		found = {}
		for row, item in zip(self.medusa.items, items, strict=True):
			if not item:
				continue
			for level in row["location_levels"]:
				location = locations[level["location_id"]]
				reserved = level["reserved_quantity"]
				shared, shown_at = None, None
				if item in sold_by:
					shared, shown_at = shared_stock(sold_by[item], locations, {FRONT, OTHER})
				if shared and shown_at != location.id:
					quantity = reserved
				else:
					warehouses = shared or [location.warehouse]
					booked = stock.not_yet_booked(warehouses, {item}).get(item, 0)
					if shared:
						booked -= between_sellers(warehouses, {item}).get(item, 0)
					quantity = one_figure(item, warehouses, 1, booked, one_buffer(item, kept_back), reserved)
				key = f"stock:{row['id']}:{location.id}"
				last, revision = one_last(store, key)
				if last.get("stocked_quantity") != quantity or level["stocked_quantity"] != quantity:
					found[key] = (quantity, revision)
		return found

	def round(self, **only):
		before = names_of(self.store.name)
		medusa_stock.queue_stock(self.store.name, commit=False, **only)
		return listed_since(self.store.name, before)

	def test_the_figures_are_those_of_one_level_at_a_time(self):
		expected = self.expected()
		self.assertEqual(self.round(), expected)
		self.assertEqual(
			{key.removeprefix("stock:iitem_"): figure for key, (figure, _revision) in expected.items()},
			{
				# Both sold by two companies: both shelves at one location, less the 2 kept back.
				f"0:{FRONT}": 28,
				f"0:{OTHER}": 1,
				f"1:{FRONT}": 30,
				f"1:{OTHER}": 1,
				# 5 of its family kept back, 5 of the newest SKU's family, 2 of an Item the PIM does not know.
				f"2:{FRONT}": 17,
				f"2:{OTHER}": 8,
				f"3:{FRONT}": 18,
				f"3:{OTHER}": 9,
				f"4:{FRONT}": 22,
				f"4:{OTHER}": 13,
			},
		)

	def test_what_the_store_holds_and_what_is_on_its_way(self):
		first = self.round()
		for row in self.medusa.items:
			for level in row["location_levels"]:
				level["stocked_quantity"] = first.get(f"stock:{row['id']}:{level['location_id']}", (0,))[0]
		# On its way and held already: nothing. Sent, and changed at the store since: again.
		self.medusa.items[1]["location_levels"][0]["stocked_quantity"] = 99
		self.medusa.items[4]["location_levels"][0]["stocked_quantity"] = 99
		frappe.db.set_value(CHANGE, {"business_key": f"stock:iitem_4:{FRONT}"}, "status", SENT)
		self.assertEqual(self.round(), {f"stock:iitem_4:{FRONT}": (22, 2)})
		erp.stock("SIG_LID", self.front, 3)
		self.assertEqual(self.round(only_items={"SIG_LID"}), {f"stock:iitem_1:{FRONT}": (13, 2)})
