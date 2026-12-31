# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A new product arrives where no customer sees it, and goes on sale by itself only where that is ticked,
once the shop shows it complete, and never against a person's word."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_sku, make_user

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.sending import CANCELLED, CHANGE, SENT
from cetech_commerce_bridge.sending.outbox import cancel_change
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_sender import CONNECTION, MODEL, SenderCase
from cetech_commerce_bridge.woocommerce import arrivals
from cetech_commerce_bridge.woocommerce.sender import ARRIVAL_META, PRODUCT, PUBLISH, VARIATION

COMPLETE = {
	"type": "simple",
	"price": "12.00",
	"manage_stock": True,
	"stock_status": "instock",
	"images": [{"id": 1}],
	"categories": [{"id": 15, "slug": "pumps"}],
}


class TestArrivals(SenderCase):
	def setUp(self):
		super().setUp()
		self.connection = self.connect()
		self.tick()
		setups = patch.object(delivery_setup, "counting_setups", return_value=["Checked"])
		self.setups = setups.start()
		self.addCleanup(setups.stop)

	def tick(self, **values):
		frappe.db.set_value(CONNECTION, self.connection, values or {"publish_arrivals": 1})

	def arrive(self, name="New Hammer", **at_shop):
		"""A product the sender makes at the shop, with what the shop then shows."""
		model = self.model(name)
		change = self.product_change(model.name, document={"name": name, "sku": name, "images": []})
		process_change(change, commit=False)
		self.assertEqual(frappe.db.get_value(CHANGE, change, "status"), SENT)
		number = max(self.shop.products)
		self.shop.products[number].update(at_shop)
		return model.name, number

	def look(self):
		return arrivals.look(self.store.name, commit=False)

	def row(self, number):
		return frappe.db.get_value(
			arrivals.RECORD,
			{"external_instance": self.store.name, "external_id": str(number)},
			["name", "state", "missing"],
			as_dict=True,
		)

	def going(self):
		return frappe.get_all(
			CHANGE,
			filters={"external_instance": self.store.name, "operation": PUBLISH},
			fields=["name", "status", "nothing_told"],
			order_by="creation asc",
		)

	def send(self):
		process_change(self.going()[-1].name, commit=False)

	# How it arrives

	def test_a_new_product_is_a_hidden_draft_unless_the_shop_chose_pending_review(self):
		_model, draft = self.arrive()
		made = self.shop.products[draft]
		self.assertEqual((made["status"], made["catalog_visibility"]), ("draft", "hidden"))
		self.assertNotIn(ARRIVAL_META, str(made.get("meta_data")))
		self.tick(new_products_arrive_as="Pending Review")
		_model, pending = self.arrive("Pending Hammer")
		made = self.shop.products[pending]
		self.assertEqual((made["status"], made["catalog_visibility"]), ("pending", "visible"))
		self.assertIn({"key": ARRIVAL_META, "value": "1"}, made["meta_data"])

	def test_a_later_change_never_touches_the_status(self):
		self.tick(new_products_arrive_as="Pending Review")
		model, number = self.arrive()
		self.shop.products[number].update(status="publish")
		change = self.product_change(
			model,
			document={"name": "Newer", "sku": "N", "images": [], "status": "draft"},
			revision=1,
		)
		process_change(change, commit=False)
		sent = [body for method, _path, body in self.shop.writes if method == "PUT"][-1]
		self.assertNotIn("status", sent)
		self.assertNotIn(ARRIVAL_META, str(sent))

	# On sale by itself

	def test_off_nothing_is_kept_or_put_on_sale(self):
		self.tick(publish_arrivals=0)
		_model, number = self.arrive(**COMPLETE)
		self.assertIsNone(self.row(number))
		self.tick()
		self.look()
		self.assertFalse(self.going(), "what arrived while it was off stays a person's")

	def test_what_was_at_the_shop_before_is_never_touched(self):
		model = self.model("Old Hammer")
		number = self.shop.add(name="Old Hammer", **{**COMPLETE, "status": "draft"})
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		change = self.product_change(model.name)
		process_change(change, commit=False)
		self.assertIsNone(self.row(number))
		self.look()
		self.assertFalse(self.going())

	def test_a_complete_product_goes_on_sale_once_and_never_again(self):
		self.tick(new_products_arrive_as="Pending Review")
		_model, number = self.arrive(**COMPLETE)
		self.assertEqual(self.look().listed, 1)
		self.assertEqual(self.row(number).state, arrivals.GOING)
		self.assertEqual(frappe.db.get_value(arrivals.RECORD, self.row(number).name, "title"), "New Hammer")
		self.assertEqual(self.look().listed, 0)
		self.assertEqual(len(self.going()), 1)
		self.send()
		made = self.shop.products[number]
		self.assertEqual((made["status"], made["catalog_visibility"]), ("publish", "visible"))
		self.assertEqual(made["meta_data"], [{"key": ARRIVAL_META, "value": ""}])
		made["status"] = "draft"  # a person takes it back at the shop before the next look
		self.look()
		self.assertEqual(self.row(number).state, arrivals.ON_SALE)
		self.look()
		self.assertEqual(len(self.going()), 1)
		self.assertEqual(made["status"], "draft")

	def test_each_thing_that_is_missing_keeps_it_back_and_is_named(self):
		model, number = self.arrive(**COMPLETE)
		made = self.shop.products[number]
		for wrong, words in (
			({"price": ""}, "no price"),
			({"price": "0"}, "no price"),
			({"stock_status": "outofstock"}, "none in stock"),
			({"manage_stock": False}, "no stock figure"),
			({"images": []}, "no picture"),
			({"categories": [{"slug": "uncategorized"}]}, "no category"),
		):
			with self.subTest(wrong):
				made.update(COMPLETE)
				made.update(wrong)
				self.look()
				self.assertEqual(self.row(number).state, arrivals.WAITS)
				self.assertIn(words, self.row(number).missing)
		made.update(COMPLETE)
		self.setups.return_value = []
		self.look()
		self.assertIn("no delivery set-up", self.row(number).missing)
		self.assertIn("Customers do not see it", arrivals.words_for(self.store.name, model))
		self.assertFalse(self.going())
		self.assertIn(
			"1 is not complete", frappe.db.get_value(CONNECTION, self.connection, "last_arrivals_note")
		)

	def test_a_missing_price_names_the_price_list_the_shop_takes(self):
		"""The PIM's page writes one price list; the shop may take its prices from another."""
		erp.selling_setup()
		model, number = self.arrive("Priced Hammer", **{**COMPLETE, "price": ""})
		item = make_item("ARRIVAL-PRICED", item_name="Priced Hammer").name
		make_sku(model, item)

		def says():
			self.look()
			return arrivals.words_for(self.store.name, model)

		self.assertIn("type it at the shop", says())
		self.tick(publish_arrivals=1, send_prices=1, store_price_list=erp.PRICE_LIST)
		self.assertIn(f"{item} has none on the price list {erp.PRICE_LIST}", says())
		frappe.get_doc(
			{"doctype": "Item Price", "item_code": item, "price_list": erp.PRICE_LIST, "price_list_rate": 85}
		).insert(ignore_permissions=True)
		self.assertIn("goes there by itself within the hour", says())
		self.assertNotIn("has none on", says())
		self.shop.products[number]["price"] = "85.00"
		self.assertNotIn("price", str(says()))

	def test_the_sender_looks_once_more(self):
		_model, number = self.arrive(**COMPLETE)
		self.look()
		self.shop.products[number]["stock_status"] = "outofstock"
		self.send()
		self.assertEqual(self.shop.products[number]["status"], "draft")
		self.assertIn("none in stock", self.going()[0].nothing_told)
		self.shop.products[number]["stock_status"] = "instock"
		self.look()
		self.send()
		self.assertEqual(self.shop.products[number]["status"], "publish")

	def test_a_persons_word_at_the_shop_stands(self):
		for status, state in (
			("publish", arrivals.ON_SALE),
			("private", arrivals.LEFT),
			(None, arrivals.GONE),
		):
			with self.subTest(status):
				_model, number = self.arrive(f"Hammer {status}", **COMPLETE)
				if status:
					self.shop.products[number]["status"] = status
				else:
					del self.shop.products[number]
				self.look()
				self.assertEqual(self.row(number).state, state)
		self.assertFalse(self.going())

	def test_left_to_a_person_cancelled_and_unticked(self):
		_model, first = self.arrive("First", **COMPLETE)
		_model, second = self.arrive("Second", **COMPLETE)
		self.look()
		frappe.set_user(make_user("arrivals_editor@example.com", "PIM Editor").name)
		try:
			with self.assertRaises(frappe.PermissionError):
				arrivals.leave_to_a_person([self.row(first).name])
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(arrivals.leave_to_a_person([self.row(first).name]), 1)
		self.assertEqual(self.row(first).state, arrivals.LEFT)
		(one,) = [row for row in self.going() if row.status != CANCELLED]
		cancel_change(one.name)
		self.look()
		self.assertEqual(self.row(second).state, arrivals.LEFT)
		_model, done = self.arrive("Done", **COMPLETE)
		self.look()
		self.send()
		_model, third = self.arrive("Third", **COMPLETE)
		arrivals.look(self.store.name, commit=False)
		frappe.db.set_value(arrivals.RECORD, self.row(done).name, "state", arrivals.GOING)
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.publish_arrivals = 0
		connection.save(ignore_permissions=True)
		self.assertEqual({row.status for row in self.going()}, {CANCELLED, SENT})
		self.assertEqual(self.row(done).state, arrivals.ON_SALE)
		self.assertEqual(self.row(third).state, arrivals.LEFT)

	def test_choices_go_first_and_the_main_product_once_one_is_on_sale(self):
		model, main = self.arrive("Paint", **{**COMPLETE, "type": "variable", "price": ""})
		sku = make_sku(model, make_item("ARRIVAL-PAINT", item_name="Paint").name, variant_label="20 L")
		change = self.product_change(
			sku.name,
			document={"name": "Paint 20 L", "sku": "P20", "status": "draft"},
			operation=VARIATION,
			business_key=f"variation:PIM SKU:{sku.name}",
			subject_doctype="PIM SKU",
			entity_type="variation",
			extra={"waits_for": {"doctype": MODEL, "name": model, "entity_type": "product"}},
		)
		process_change(change, commit=False)
		choice = max(self.shop.products)
		self.assertEqual(self.shop.parents[choice], main)
		self.look()
		self.assertIn("None of its choices", self.row(main).missing)
		self.assertIn("no price", self.row(choice).missing)
		self.assertIn("no price", arrivals.words_for(self.store.name, model), "what its choices wait for")
		self.shop.products[choice].update(price="12.00", manage_stock=True, stock_status="instock")
		self.assertEqual(self.look().listed, 1)
		self.send()
		self.assertEqual(self.shop.products[choice]["status"], "publish")
		self.assertEqual(self.shop.products[main]["status"], "draft")
		self.assertEqual(self.look().listed, 1)
		self.send()
		self.assertEqual(self.shop.products[main]["status"], "publish")

	def test_the_other_kind_of_change_keeps_no_arrival(self):
		change = frappe._dict(name="x", external_instance=self.store.name, operation="stock.level.save")
		self.assertIsNone(arrivals.note_arrival(change, "5"))
		self.assertEqual(PRODUCT, "catalogue.product.save")
