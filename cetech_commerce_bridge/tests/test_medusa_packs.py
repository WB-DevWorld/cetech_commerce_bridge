# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Packs of several units, and packed sizes, at a Medusa store (medusa/packs.py, package_sizes.py)."""

import json

import frappe
from cetech_pim.publication.snapshots import prepare_publication_snapshot
from cetech_pim.tests.factories import make_listing, make_offer, make_offer_logistics

from cetech_commerce_bridge.medusa import orders as medusa_orders
from cetech_commerce_bridge.medusa.client import AnswerLost, StoreRefused, StoreUnreachable
from cetech_commerce_bridge.medusa.fulfilment import lines_sent
from cetech_commerce_bridge.medusa.packs import PACK_CHOICE, pack_prices, sold_item, units_in
from cetech_commerce_bridge.medusa.product_sender import PACKAGE
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.medusa.sender import _fulfil
from cetech_commerce_bridge.medusa.stock import STOCK, erpnext_item, queue_stock
from cetech_commerce_bridge.sending import (
	CHANGE,
	NEEDS_ATTENTION,
	OUTCOME_NOT_CONFIRMED,
	OUTCOME_REFUSED,
	OUTCOME_SENT,
	SENT,
)
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import FRONT, ORDER, OTHER, SECOND_ABBR, OrderCase
from cetech_commerce_bridge.tests.test_medusa_products import ProductCase
from cetech_commerce_bridge.tests.test_medusa_quantity_prices import (
	APP,
	MATLAO,
	NEXTJS,
	WEB,
	pricing_rule,
	sales_channel,
)


class PackCase(ProductCase):
	def with_pack(self, code, units=10, rate=5, label=None, sizes=False):
		"""An approved product sold by the piece, and in a pack of ``units``."""
		model, [single] = self.product(code, "Bolt", rate=rate)
		sku = frappe.db.get_value("PIM SKU", {"product_model": model.name}, "name")
		pack = make_offer(f"{code}-pack", sku, label or f"Box of {units}", quantity=units)
		if sizes:
			make_offer_logistics(
				pack.name,
				gross_weight=1.2,
				weight_uom="Kg",
				package_length=30,
				package_width=20,
				package_height=10,
				dimension_uom="Centimeter",
			)
		listing = make_listing(pack.name, self.first_surface.name, locale="en-GH", audiences=["retail"])
		self.approve(listing)
		prepare_publication_snapshot(listing.name)
		return model, single, frappe.get_doc("PIM Sellable Offer", pack.name)

	def sent(self, connection, **which):
		counts = queue_products(connection, commit=False, **which)
		self.send_all()
		return counts


class TestPacksToMedusa(PackCase):
	def test_off_a_pack_is_left_out_and_counted_and_no_size_goes(self):
		self.with_pack("pk_off", sizes=True)
		counts = self.sent(self.connect_products())
		self.assertEqual((counts.listed, counts.packs), (1, 1))
		payload = self.changes()[0].payload
		for word in ('"pack"', '"package"', PACK_CHOICE):
			self.assertNotIn(word, payload)
		[made] = self.medusa.catalogue
		self.assertEqual(len(made["variants"]), 1)

	def test_on_a_pack_is_a_choice_counted_from_its_unit_s_stock(self):
		_model, _single, pack = self.with_pack("pk_on", units=10, rate=5)
		counts = self.sent(self.connect_products(send_packs=1))
		self.assertEqual(counts.packs, 0)
		self.assertEqual(self.changes()[0].status, SENT, self.said())
		[made] = self.medusa.catalogue
		unit, box = made["variants"]
		self.assertEqual(box["sku"], pack.store_sku)
		self.assertEqual(box["prices"][0]["amount"], 50.0)
		self.assertEqual((unit["title"], box["title"]), ("1 piece", "Box of 10"))
		self.assertEqual(unit["options"], {PACK_CHOICE: "1 piece"})
		self.assertEqual(box["options"], {PACK_CHOICE: "Box of 10"})
		self.assertEqual(
			box["inventory_items"],
			[
				{
					"inventory_item_id": unit["inventory_items"][0]["inventory_item_id"],
					"required_quantity": 10,
				}
			],
		)
		# No stock of its own: one inventory item for both.
		self.assertEqual([row["sku"] for row in self.medusa.items if row["sku"] == pack.store_sku], [])
		self.assertEqual(box["metadata"]["cetech_units_in_pack"], 10)

	def quantity_shops(self, *ticked):
		return [
			{
				"medusa_sales_channel": channel,
				"sales_channel": sales_channel(name),
				"quantity_prices": int(channel in ticked),
			}
			for channel, name in ((MATLAO, APP), (NEXTJS, WEB))
		]

	def test_a_pack_costs_what_as_many_single_units_cost(self):
		"""Frank, 24 Dec 2026: quantity price included."""
		self.with_pack("pk_steps", units=10, rate=5)
		pricing_rule("PK_STEPS", 10, 49, "Rate", 4, for_price_list=erp.PRICE_LIST)
		pricing_rule("PK_STEPS", 50, 0, "Rate", 3, for_price_list=erp.PRICE_LIST)
		connection = self.connect_products(send_packs=1, medusa_channels=self.quantity_shops(MATLAO, NEXTJS))
		counts = self.sent(connection)
		self.assertEqual((counts.quantity_prices, counts.quantity_rules_left_out), (1, 0))
		unit, box = frappe.parse_json(self.changes()[0].payload)["variants"]
		self.assertEqual([price["amount"] for price in unit["prices"]], [5.0, 4.0, 3.0])
		money = erp.currency().lower()
		self.assertEqual(
			box["prices"],
			[
				{"currency_code": money, "amount": 40.0},
				{"currency_code": money, "amount": 30.0, "min_quantity": 5, "max_quantity": None},
			],
		)

	def test_a_shop_without_quantity_prices_asks_the_single_price_for_each_unit(self):
		self.with_pack("pk_plain", units=10, rate=5)
		pricing_rule("PK_PLAIN", 10, 0, "Rate", 4, for_price_list=erp.PRICE_LIST)
		self.sent(self.connect_products(send_packs=1, medusa_channels=self.quantity_shops(MATLAO)))
		unit, box = frappe.parse_json(self.changes()[0].payload)["variants"]
		self.assertEqual([price["amount"] for price in unit["prices"]], [5.0])
		self.assertEqual([price["amount"] for price in box["prices"]], [50.0])

	def test_whatever_the_steps_a_pack_is_never_dearer_or_cheaper_than_its_units(self):
		def step(amount, start, end):
			return {"currency_code": "ghs", "amount": amount, "min_quantity": start, "max_quantity": end}

		def charged(lines, base, quantity):
			"""Medusa's rule: the lowest price whose quantities hold the line's."""
			return min(
				[base]
				+ [
					line["amount"]
					for line in lines
					if line["min_quantity"] <= quantity
					and (line["max_quantity"] is None or quantity <= line["max_quantity"])
				]
			)

		for steps in (
			[],
			[step(4.0, 10, None)],
			[step(4.5, 5, 24), step(4.0, 25, 49), step(3.33, 50, None)],
			# It ends, so more of them cost the full price again.
			[step(4.0, 10, 20)],
			# Dearer again for more.
			[step(3.0, 10, 29), step(4.0, 30, None)],
			# Between two packs: no number of packs falls in it.
			[step(4.0, 13, 19)],
			[step(4.0, 2, 3), step(3.5, 31, 47)],
		):
			for units in (2, 7, 12, 50):
				base, of_packs = pack_prices(5.0, steps, units)
				for number in range(1, 40):
					self.assertAlmostEqual(
						charged(of_packs, base, number),
						charged(steps, 5.0, number * units) * units,
						2,
						(steps, units, number),
					)

	def test_sent_again_the_pack_is_changed_and_not_made_twice(self):
		self.with_pack("pk_again")
		connection = self.connect_products(send_packs=1)
		self.sent(connection)
		self.sent(connection, again=True)
		self.assertTrue(all(change.status == SENT for change in self.changes()), self.said())
		self.assertEqual(len(self.medusa.catalogue[0]["variants"]), 2)

	def test_a_kit_that_someone_changed_stops_for_a_person(self):
		self.with_pack("pk_kit")
		connection = self.connect_products(send_packs=1)
		self.sent(connection)
		self.medusa.catalogue[0]["variants"][1]["inventory_items"][0]["required_quantity"] = 1
		self.sent(connection, again=True)
		self.assertEqual(self.changes()[-1].status, NEEDS_ATTENTION)
		self.assertIn("inventory kit", self.said()[0].error_message + self.said()[-1].error_message)

	def test_a_product_the_store_has_without_the_choice_goes_on_without_its_packs(self):
		self.with_pack("pk_later")
		connection = self.connect_products()
		self.sent(connection)
		frappe.db.set_value("Bridge Store Connection", connection, "send_packs", 1)
		self.sent(connection)
		self.assertTrue(all(change.status == SENT for change in self.changes()), self.said())
		[made] = self.medusa.catalogue
		self.assertEqual(len(made["variants"]), 1)
		self.assertEqual(made["variants"][0]["options"], {"Default option": "Default option value"})
		# The shop's administrator adds the choice; sent again, the pack comes.
		made["options"] = [{"id": "opt_PACK", "title": PACK_CHOICE, "values": [{"value": "1 piece"}]}]
		self.sent(connection, again=True)
		self.assertEqual(len(made["variants"]), 2, self.said())

	def test_a_pack_whose_unit_has_no_price_does_not_go_alone(self):
		self.with_pack("pk_free", rate=None)
		counts = self.sent(self.connect_products(send_packs=1))
		self.assertEqual(counts.listed, 0)

	def test_packed_sizes_go_in_grams_and_millimetres(self):
		self.with_pack("pk_size", sizes=True)
		self.sent(self.connect_products(send_packs=1, send_package_sizes=1))
		unit, box = self.medusa.catalogue[0]["variants"]
		self.assertNotIn("weight", unit)
		self.assertEqual((box["weight"], box["length"], box["width"], box["height"]), (1200, 300, 200, 100))
		self.assertEqual(
			box["metadata"][PACKAGE],
			{"weight_g": 1200, "length_mm": 300, "width_mm": 200, "height_mm": 100},
		)

	def test_only_a_whole_number_of_units_is_a_pack(self):
		self.assertEqual([units_in(n) for n in (1, 0.5, 2.5, 11, "12")], [None, None, None, 11, 12])


class TestOneCompanySells(ProductCase):
	def test_a_product_has_no_stock_to_sell_at_the_company_that_sold_it_before(self):
		self.product("os_glove", "Glove")
		connection = self.connect_products(send_stock=1)
		queue_products(connection, commit=False)
		self.send_all()
		sku = self.medusa.catalogue[0]["variants"][0]["sku"]
		item = next(row for row in self.medusa.items if row["sku"] == sku)
		# Left there from when the second company sold it, with 3 promised to an order.
		item["location_levels"].append({"location_id": OTHER, "stocked_quantity": 90, "reserved_quantity": 3})
		erp.stock(erpnext_item(sku), self.front, 20, reserved=0)
		erp.stock(erpnext_item(sku), f"Medusa Other - {SECOND_ABBR}", 50, reserved=0)
		for only in (None, {erpnext_item(sku)}):
			queue_stock(self.store.name, commit=False, only_items=only)
			figures = {
				row["location_id"]: row["stocked_quantity"]
				for row in map(
					json.loads,
					frappe.get_all(
						CHANGE,
						filters={"external_instance": self.store.name, "operation": STOCK},
						pluck="payload",
					),
				)
				if row["sku"] == sku
			}
			self.assertEqual(figures, {FRONT: 18, OTHER: 3})


class StandInWriter:
	"""One order at a Medusa 2.24: it lowers the stock before it lets go of the order's hold."""

	def __init__(self, stocked, quantity, units=1, other_holds=0):
		self.level = {
			"location_id": "sloc_A",
			"stocked_quantity": stocked,
			"reserved_quantity": quantity * units + other_holds,
		}
		self.units, self.quantity, self.done, self.told, self.always_refuses = units, quantity, 0, [], False
		self.set_to = []
		# What the second try at the fulfilment, or reading the order after it, meets instead of an answer.
		self.second_try = self.reading = None
		self.tries = 0

	def order(self, order_id):
		if self.tries > 1 and self.reading:
			raise self.reading
		line = {"id": "ordli_A", "quantity": self.quantity, "detail": {"fulfilled_quantity": self.done}}
		return {"id": order_id, "items": [line], "fulfillments": self.told}

	def reservations(self, _lines):
		return [
			{
				"line_item_id": "ordli_A",
				"inventory_item_id": "iitem_A",
				"location_id": "sloc_A",
				"quantity": (self.quantity - self.done) * self.units,
			}
		]

	def inventory_item(self, _item):
		return {"location_levels": [self.level]}

	def set_stocked_quantity(self, _item, _location, quantity):
		self.level["stocked_quantity"] = quantity
		self.set_to.append(quantity)

	def create_fulfilment(self, order_id, _location, lines, note):
		sent = lines["ordli_A"] * self.units
		self.tries += 1
		if self.tries > 1 and self.second_try:
			self.second_try(self, sent, note)
		free = self.level["stocked_quantity"] - self.level["reserved_quantity"]
		if self.always_refuses or (lines["ordli_A"] < self.quantity - self.done and free < sent):
			raise StoreRefused(400, "HTTP 400: not_allowed")
		self.level["stocked_quantity"] -= sent
		self.level["reserved_quantity"] -= sent
		self.done += lines["ordli_A"]
		self.told.append({"id": f"ful_{self.done}", "metadata": {"erpnext_delivery_note": note}})
		return self.order(order_id)


class TestAPartDeliveryWithAllTheStockPromised(ProductCase):
	def deliver(self, writer, quantity, note="DN-1"):
		return _fulfil(
			writer,
			{
				"order_id": "order_A",
				"delivery_note": note,
				"location_id": "sloc_A",
				"lines": {"ordli_A": quantity},
			},
		)

	def test_it_is_told_and_the_level_ends_at_what_is_left(self):
		writer = StandInWriter(stocked=3, quantity=3)
		self.assertEqual(self.deliver(writer, 1).outcome, OUTCOME_SENT)
		self.assertEqual((writer.level["stocked_quantity"], writer.level["reserved_quantity"]), (2, 2))
		self.assertEqual(self.deliver(writer, 2, "DN-2").outcome, OUTCOME_SENT)
		self.assertEqual((writer.level["stocked_quantity"], writer.level["reserved_quantity"]), (0, 0))

	def test_packs_are_counted_in_units(self):
		writer = StandInWriter(stocked=33, quantity=3, units=10)
		self.assertEqual(self.deliver(writer, 1).outcome, OUTCOME_SENT)
		self.assertEqual((writer.level["stocked_quantity"], writer.level["reserved_quantity"]), (23, 20))

	def test_with_stock_to_spare_no_level_is_touched(self):
		writer = StandInWriter(stocked=9, quantity=3)
		self.assertEqual(self.deliver(writer, 1).outcome, OUTCOME_SENT)
		self.assertEqual(writer.set_to, [])

	def test_a_refusal_for_another_reason_stops_for_a_person_and_the_level_is_as_it_was(self):
		for stocked, touched in ((3, [4, 3]), (9, [])):
			writer = StandInWriter(stocked=stocked, quantity=3)
			writer.always_refuses = True
			self.assertEqual(self.deliver(writer, 1).outcome, OUTCOME_REFUSED)
			self.assertEqual((writer.level["stocked_quantity"], writer.set_to), (stocked, touched))

	def test_the_raised_level_never_stays_whatever_goes_wrong_after_it(self):
		def lost(writer, _sent, _note):
			raise AnswerLost("ReadTimeout")

		def done_and_lost(writer, sent, note):
			writer.level["stocked_quantity"] -= sent
			writer.told.append({"id": "ful_X", "metadata": {"erpnext_delivery_note": note}})
			raise AnswerLost("ReadTimeout")

		def gone(writer, _sent, _note):
			raise StoreUnreachable("ConnectTimeout")

		def broke(writer, _sent, _note):
			raise RuntimeError

		for trouble, reading, outcome, left in (
			(lost, None, OUTCOME_NOT_CONFIRMED, 3),
			(done_and_lost, None, OUTCOME_SENT, 2),
			(gone, None, OUTCOME_REFUSED, 3),
			# The order cannot be read either: the lower figure, so that nothing is oversold.
			(done_and_lost, StoreRefused(500, "HTTP 500"), OUTCOME_NOT_CONFIRMED, 2),
			(broke, None, None, 3),
		):
			writer = StandInWriter(stocked=3, quantity=3)
			writer.second_try, writer.reading = trouble, reading
			if outcome is None:
				with self.assertRaises(RuntimeError):
					self.deliver(writer, 1)
			else:
				self.assertEqual(self.deliver(writer, 1).outcome, outcome)
			self.assertEqual(writer.set_to[0], 4)
			self.assertEqual(writer.level["stocked_quantity"], left)


class TestOrdersOfPacks(OrderCase):
	def setUp(self):
		super().setUp()
		from cetech_pim.tests.factories import make_attribute, make_family, make_group, make_model, make_sku

		group = make_group("medpack_group", "Medusa packs")
		size = make_attribute("medpack_size", "Size", group.name, "Text")
		family = make_family("medpack_family", "Packs", [{"attribute": size.name}])
		model = make_model("medpack_model", "Drill", family.name, no_manufacturer_model=1)
		sku = make_sku(model.name, self.drill)
		self.pack = make_offer("medpack-box", sku.name, "Box of 4", quantity=4).store_sku

	def test_a_pack_is_its_units_on_the_sales_order_at_the_store_s_total(self):
		self.assertEqual(sold_item(self.pack), (self.drill, 4))
		self.assertEqual(sold_item(self.drill), (self.drill, 1))
		self.assertEqual(sold_item("NOWHERE-0001"), (None, 1))
		record = self.order(paint=False)
		record["items"][0]["variant_sku"] = self.pack
		medusa_orders.read_orders(self.store.name, commit=False)
		[part] = self.parts()
		held = medusa_orders.open_orders([self.front], {self.drill})
		self.assertEqual(held, {self.drill: 8})
		self.assertEqual(medusa_orders.make_sales_order(part.name), medusa_orders.MADE)
		draft = frappe.get_doc("Sales Order", frappe.db.get_value(ORDER, part.name, "sales_order"))
		[line] = draft.items
		self.assertEqual((line.item_code, line.qty, line.rate), (self.drill, 8, 93.75))
		self.assertEqual(draft.grand_total, 930)

	def test_what_was_delivered_is_told_in_whole_packs_and_the_rest_in_units(self):
		record = {
			"items": [
				{"id": "ordli_ONE", "variant_sku": self.drill, "quantity": 3},
				{"id": "ordli_BOX", "variant_sku": self.pack, "quantity": 2},
			]
		}
		self.assertEqual(lines_sent(record, {self.drill: 11}), ({"ordli_BOX": 2, "ordli_ONE": 3}, {}))
		self.assertEqual(lines_sent(record, {self.drill: 5}), ({"ordli_BOX": 1, "ordli_ONE": 1}, {}))
		self.assertEqual(lines_sent(record, {self.drill: 2}), ({"ordli_ONE": 2}, {}))
		only = json.loads(json.dumps({"items": record["items"][1:]}))
		self.assertEqual(lines_sent(only, {self.drill: 6}), ({"ordli_BOX": 1}, {self.drill: 2}))
