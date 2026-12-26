# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Delivery set-ups, a product's delivery wish at a shop, and the hold on new products.

No shop is reached: the stand-in shops of the sender tests answer. A set-up counts only when it is
enabled, holds a choice and a person has checked it; the hold changes nothing while its box is
unticked, never holds a product the shop has, and never a stock figure, a price or a stop.
"""

import json

import frappe
import requests
from cetech_pim.tests.factories import make_instance, make_mapping, make_user

from cetech_commerce_bridge import delivery_setup, simple
from cetech_commerce_bridge.delivery_setup import (
	AS_THE_SHOP,
	ASK_FIRST,
	BY_ENGINE,
	BY_HAND,
	BY_MEDUSA,
	CHOICE,
	DELIVERY,
	NOT_DELIVERED,
	PICK_UP,
	PICK_UP_ONLY,
	SETUP,
	WISH,
	WISH_FIELD,
	confirm,
	counts,
)
from cetech_commerce_bridge.medusa.delivery_choices import read_choices
from cetech_commerce_bridge.medusa.products import queue_products
from cetech_commerce_bridge.sending import (
	CHANGE,
	HELD_EARLIER_CHANGE,
	HELD_NO_DELIVERY_SETUP,
	HELD_NO_PICK_UP,
	HELD_WAITS_FOR,
	SENT,
	WAITING,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change, held_reason
from cetech_commerce_bridge.sending.worker import process_change, process_due
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_medusa import FRONT, OTHER
from cetech_commerce_bridge.tests.test_medusa_products import MATLAO, NEXTJS, ProductCase
from cetech_commerce_bridge.tests.test_sales_channel import sales_channel
from cetech_commerce_bridge.tests.test_sender import CONNECTION, MODEL, SenderCase
from cetech_commerce_bridge.woocommerce.sender import CATEGORY, PRICE, PRODUCT, STOCK, STOP, VARIATION

MARKET = "Bridge Market"
GHANA, TOGO = "Ghana", "Togo"


class Helpers:
	"""What both kinds of shop need in these tests: people, set-ups, wishes and the box."""

	def people(self):
		self.manager = make_user("delivery.manager@example.test", "PIM Manager")
		self.editor = make_user("delivery.editor@example.test", "PIM Editor")
		self.reviewer = make_user("delivery.reviewer@example.test", "PIM Reviewer")
		self.seller = make_user("delivery.seller@example.test", "Sales User")

	def as_user(self, user, action, *args, **kwargs):
		frappe.set_user(user.name)
		try:
			return action(*args, **kwargs)
		finally:
			frappe.set_user("Administrator")

	def set_up(
		self, country=GHANA, place=None, choices=(("Standard Delivery", DELIVERY),), check=True, **values
	):
		"""A set-up of the test's shop, made by a PIM Manager and, unless told otherwise, checked by one."""

		def make():
			doc = frappe.get_doc(
				{
					"doctype": SETUP,
					"external_instance": values.pop("store", None) or self.store.name,
					"country": country,
					"place": place,
					"choices": [{"title": title, "kind": kind} for title, kind in choices],
					**values,
				}
			).insert()
			if check:
				confirm(doc.name)
			return doc.name

		return self.as_user(self.manager, make)

	def hold(self, on=1):
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.hold_until_delivery = on
		doc.save(ignore_permissions=True)

	def wish(self, product, wish, store=None, channel=None):
		return self.as_user(
			self.manager,
			lambda: (
				frappe.get_doc(
					{
						"doctype": WISH,
						"product": product,
						"external_instance": store or self.store.name,
						"medusa_sales_channel": channel,
						"wish": wish,
					}
				)
				.insert()
				.name
			),
		)

	def held(self, name):
		return frappe.db.get_value(CHANGE, name, "held_for")


class DeliveryCase(Helpers, SenderCase):
	def setUp(self):
		super().setUp()
		self.connection = self.connect()
		self.people()


class TestWhatCounts(DeliveryCase):
	def test_a_set_up_counts_only_when_enabled_checked_and_holding_a_choice(self):
		name = self.set_up(check=False)
		self.assertFalse(counts(name))
		self.assertIn("Nobody has checked it yet", delivery_setup.why_not(frappe.get_doc(SETUP, name)))
		answer = self.as_user(self.manager, confirm, name)
		self.assertTrue(answer["counts"])
		self.assertTrue(counts(name))
		doc = frappe.get_doc(SETUP, name)
		self.assertEqual(doc.confirmed_by, self.manager.name)
		self.assertTrue(doc.confirmed_on)
		self.assertEqual(delivery_setup.counting_setups(self.store.name), [name])
		# Set aside: it counts for nothing, and counts again when it is enabled, with the same check.
		doc.enabled = 0
		doc.save()
		self.assertFalse(counts(name))
		self.assertEqual(delivery_setup.counting_setups(self.store.name), [])
		self.assertIn("not enabled", delivery_setup.why_not(doc))
		doc.enabled = 1
		doc.save()
		self.assertTrue(counts(name))

	def test_a_set_up_with_no_choice_cannot_be_checked_and_does_not_count(self):
		name = self.set_up(choices=(), check=False)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.as_user(self.manager, confirm, name)
		self.assertIn("Add at least one delivery or pick-up choice", str(refused.exception))
		self.assertFalse(counts(name))
		# Its choices taken away after the check: the check goes with them.
		full = self.set_up(country=TOGO)
		doc = frappe.get_doc(SETUP, full)
		doc.choices = []
		doc.save()
		self.assertFalse(counts(full))
		self.assertIsNone(doc.confirmed_by)

	def test_a_change_to_what_is_offered_takes_the_check_back_and_a_note_does_not(self):
		name = self.set_up()
		doc = frappe.get_doc(SETUP, name)
		doc.choices[0].note = "Ask the rider"
		doc.save()
		self.assertTrue(counts(name), "a note for staff is not what the customer is offered")
		doc.choices[0].promise = "Next working day"
		doc.save()
		self.assertFalse(counts(name))
		self.assertIsNone(frappe.db.get_value(SETUP, name, "confirmed_on"))
		self.as_user(self.manager, confirm, name)
		self.assertTrue(counts(name))
		doc.reload()
		doc.append("choices", {"title": "Collect at the Shop", "kind": PICK_UP})
		doc.save()
		self.assertFalse(counts(name))
		self.as_user(self.manager, confirm, name)
		doc.reload()
		doc.place = "Greater Accra"
		doc.save()
		self.assertFalse(counts(name))

	def test_only_the_button_writes_who_checked_it(self):
		doc = frappe.get_doc(
			{
				"doctype": SETUP,
				"external_instance": self.store.name,
				"country": GHANA,
				"choices": [{"title": "Standard Delivery", "kind": DELIVERY}],
				"confirmed_by": self.manager.name,
				"confirmed_on": "2026-12-01 10:00:00",
			}
		).insert()
		self.assertIsNone(doc.confirmed_by)
		self.assertIsNone(doc.confirmed_on)
		self.assertFalse(counts(doc.name))
		doc.confirmed_by, doc.confirmed_on = self.editor.name, "2026-12-02 10:00:00"
		doc.save()
		self.assertFalse(counts(doc.name))

	def test_one_set_up_for_a_shop_a_country_and_a_place(self):
		self.set_up()
		with self.assertRaises(frappe.ValidationError) as refused:
			self.set_up()
		self.assertIn("There is already a delivery set-up for Sender Store: Ghana", str(refused.exception))
		self.set_up(place="Greater  Accra ")
		with self.assertRaises(frappe.ValidationError):
			self.set_up(place="greater accra")
		# Another country, and another shop, each have their own.
		self.set_up(country=TOGO)
		other = make_instance(
			"sender_other", "Other Store", self.system, base_url="https://other.example.test/"
		)
		self.set_up(store=other.name)
		titles = frappe.get_all(SETUP, pluck="title", order_by="title")
		self.assertEqual(
			titles,
			[
				"Other Store: Ghana",
				"Sender Store: Ghana",
				"Sender Store: Ghana, Greater Accra",
				"Sender Store: Togo",
			],
		)

	def test_who_keeps_the_rules_fits_the_kind_of_store(self):
		name = self.set_up(check=False)
		self.assertEqual(frappe.db.get_value(SETUP, name, "managed_by"), BY_HAND)
		doc = frappe.get_doc(SETUP, name)
		doc.managed_by = BY_ENGINE
		doc.save()
		doc.managed_by = BY_MEDUSA
		with self.assertRaises(frappe.ValidationError) as refused:
			doc.save()
		self.assertIn("is not a Medusa store", str(refused.exception))

	def test_the_same_choice_is_not_listed_twice(self):
		with self.assertRaises(frappe.ValidationError) as refused:
			self.set_up(choices=(("Standard Delivery", DELIVERY), ("standard  delivery", DELIVERY)))
		self.assertIn("is in the list twice", str(refused.exception))

	def test_no_amount_of_money_is_kept_anywhere(self):
		"""The delivery system prices a delivery (CETECH-ERPNext ADR-0012). These records hold words."""
		for doctype in (SETUP, CHOICE, WISH):
			for field in frappe.get_meta(doctype).fields:
				self.assertNotIn(field.fieldtype, ("Currency", "Float", "Int", "Percent"), field.fieldname)
				for word in ("price", "amount", "charge", "rate", "fee", "cost"):
					self.assertNotIn(word, field.fieldname, field.fieldname)

	def test_one_wish_for_a_product_at_a_shop_and_the_usual_one_when_none_is_written(self):
		model = self.model().name
		self.assertEqual(delivery_setup.wish_of(model, self.store.name), AS_THE_SHOP)
		self.assertIsNone(delivery_setup.wish_code(model, self.store.name))
		self.wish(model, PICK_UP_ONLY)
		self.assertEqual(delivery_setup.wish_of(model, self.store.name), PICK_UP_ONLY)
		self.assertEqual(delivery_setup.wish_code(model, self.store.name), "pick_up_only")
		with self.assertRaises(frappe.ValidationError) as refused:
			self.wish(model, ASK_FIRST)
		self.assertIn("already has a delivery wish for Sender Store", str(refused.exception))
		other = make_instance(
			"sender_other", "Other Store", self.system, base_url="https://other.example.test/"
		)
		self.wish(model, ASK_FIRST, store=other.name)
		self.assertEqual(delivery_setup.wish_code(model, other.name), "ask_first")

	def test_a_deleted_product_takes_its_wishes_with_it(self):
		model = self.model()
		self.wish(model.name, NOT_DELIVERED)
		frappe.delete_doc(MODEL, model.name)
		self.assertFalse(frappe.db.exists(WISH, {"product": model.name}))


class TestTheHold(DeliveryCase):
	def stock_change(self, operation=STOCK, key="stock:CT-900001", payload=None):
		return enqueue_change(
			external_instance=self.store.name,
			operation=operation,
			business_key=key,
			payload=payload or {"product_id": 7001, "stock_quantity": 4},
		)["name"]

	def test_with_the_box_unticked_nothing_changes(self):
		model = self.model()
		self.wish(model.name, NOT_DELIVERED)
		name = self.product_change(model.name)
		self.assertIsNone(held_reason(name))
		self.assertFalse(self.held(name))
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "hold_until_delivery"), 0)

	def test_a_new_product_waits_with_the_reason_and_goes_by_itself_once_a_set_up_is_checked(self):
		self.hold()
		name = self.product_change(self.model().name)
		self.assertEqual(self.held(name), HELD_NO_DELIVERY_SETUP)
		self.assertEqual(held_reason(name), HELD_NO_DELIVERY_SETUP)
		self.assertEqual(process_change(name, commit=False), "held")
		self.assertEqual(process_due(commit=False).get("held"), 1)
		self.assertEqual(self.shop.writes, [])
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), WAITING)
		self.assertEqual(delivery_setup.waiting(self.store.name), 1)
		# A set-up nobody has checked does not let it go.
		setup = self.set_up(check=False)
		self.assertEqual(process_due(commit=False).get("held"), 1)
		self.assertEqual(self.shop.writes, [])
		self.as_user(self.manager, confirm, setup)
		# Its place in line is given back at once, and the next round sends it.
		self.assertFalse(self.held(name))
		self.assertEqual(process_due(commit=False).get("sent"), 1)
		self.assertEqual(frappe.db.get_value(CHANGE, name, "status"), SENT)
		self.assertEqual([write[:2] for write in self.shop.writes], [("POST", "products")])
		self.assertEqual(delivery_setup.waiting(self.store.name), 0)

	def test_a_set_up_that_does_not_count_holds(self):
		self.hold()
		name = self.product_change(self.model().name)
		setup = self.set_up()
		self.assertIsNone(held_reason(name))
		frappe.db.set_value(SETUP, setup, "enabled", 0)
		self.assertEqual(held_reason(name), HELD_NO_DELIVERY_SETUP)
		frappe.db.set_value(SETUP, setup, "enabled", 1)
		self.assertIsNone(held_reason(name))
		doc = frappe.get_doc(SETUP, setup)
		doc.choices[0].title = "Express Delivery"
		doc.save()
		self.assertEqual(held_reason(name), HELD_NO_DELIVERY_SETUP)

	def test_a_product_the_shop_has_is_never_held(self):
		self.hold()
		model = self.model()
		number = self.shop.add(name="At the shop", sku="CT-900001")
		make_mapping(self.store.name, MODEL, model.name, str(number), entity_type="product")
		name = self.product_change(model.name)
		self.assertIsNone(held_reason(name))
		self.assertFalse(self.held(name))
		self.assertEqual(process_change(name, commit=False), "sent")
		self.assertEqual([write[:2] for write in self.shop.writes], [("PUT", f"products/{number}")])

	def test_a_product_sent_before_keeps_flowing_when_its_set_up_is_taken_away(self):
		self.hold()
		setup = self.set_up()
		model = self.model()
		first = self.product_change(model.name)
		self.assertEqual(process_change(first, commit=False), "sent")
		frappe.delete_doc(SETUP, setup)
		later = self.product_change(
			model.name, document={"name": "Sender Hammer, new words", "sku": "CT-900001"}
		)
		self.assertNotEqual(later, first)
		self.assertIsNone(held_reason(later))
		self.assertEqual(process_change(later, commit=False), "sent")
		# Even when the PIM lost the shop's number: a change that reached the shop says it may be there.
		frappe.db.delete("PIM External Entity Mapping", {"external_instance": self.store.name})
		again = self.product_change(
			model.name, document={"name": "Sender Hammer, newer words", "sku": "CT-900001"}
		)
		self.assertIsNone(held_reason(again))
		# While another product, new to the shop, waits.
		self.assertEqual(
			held_reason(self.product_change(self.model("Sender Saw").name)), HELD_NO_DELIVERY_SETUP
		)

	def test_stock_prices_stops_choices_and_categories_are_not_held(self):
		self.hold()
		model = self.model()
		for operation, key, payload in (
			(STOCK, "stock:CT-900001", {"product_id": 7001, "stock_quantity": 4}),
			(STOCK, "stock:CT-900002", {"product_id": 7002, "stock_quantity": 0}),
			(PRICE, "price:CT-900001", {"product_id": 7001, "regular_price": "12.50"}),
			(STOP, "stop:7001", {"product_id": 7001}),
		):
			name = self.stock_change(operation, key, payload)
			self.assertIsNone(held_reason(name), operation)
			self.assertFalse(self.held(name), operation)
		category = enqueue_change(
			external_instance=self.store.name,
			operation=CATEGORY,
			business_key="category:tools",
			payload={"document": {"name": "Tools"}},
		)["name"]
		self.assertIsNone(held_reason(category))
		# A choice of a product waits for its main product, as it always did, and for nothing else.
		choice = enqueue_change(
			external_instance=self.store.name,
			operation=VARIATION,
			business_key="variation:one",
			payload={
				"document": {"sku": "CT-900001-RED"},
				"waits_for": {"doctype": MODEL, "name": model.name, "entity_type": "product"},
			},
		)["name"]
		self.assertEqual(held_reason(choice), HELD_WAITS_FOR)

	def test_an_earlier_reason_is_said_first(self):
		self.hold()
		model = self.model()
		first = self.product_change(model.name)
		frappe.db.set_value(CHANGE, first, "status", "Not Confirmed")
		second = enqueue_change(
			external_instance=self.store.name,
			operation=PRODUCT,
			business_key=f"product:{MODEL}:{model.name}",
			payload={"document": {"name": "Other words"}},
			replaces_older=False,
			subject_doctype=MODEL,
			subject_name=model.name,
			store_entity_type="product",
		)["name"]
		self.assertEqual(held_reason(second), HELD_EARLIER_CHANGE)

	def test_unticking_the_box_lets_what_waited_go(self):
		self.hold()
		name = self.product_change(self.model().name)
		self.assertEqual(self.held(name), HELD_NO_DELIVERY_SETUP)
		self.hold(0)
		self.assertFalse(self.held(name))
		self.assertEqual(process_due(commit=False).get("sent"), 1)

	def test_not_delivered_from_this_shop_needs_a_pick_up_choice(self):
		self.hold()
		setup = self.set_up()
		model, other = self.model(), self.model("Sender Saw")
		self.wish(model.name, NOT_DELIVERED)
		name = self.product_change(model.name)
		usual = self.product_change(
			other.name, document={"name": "Sender Saw", "sku": "CT-900002", "type": "simple"}
		)
		self.assertEqual(self.held(name), HELD_NO_PICK_UP)
		self.assertIsNone(held_reason(usual))
		self.assertEqual(process_due(commit=False), {"recovered": 0, "sent": 1, "held": 1})
		self.assertEqual(len(self.shop.writes), 1)
		doc = frappe.get_doc(SETUP, setup)
		doc.append("choices", {"title": "Collect at the Shop", "kind": PICK_UP})
		doc.save()
		# The set-up has to be checked again: until then the shop has none that counts.
		self.assertEqual(held_reason(name), HELD_NO_DELIVERY_SETUP)
		self.as_user(self.manager, confirm, setup)
		self.assertIsNone(held_reason(name))
		self.assertEqual(process_due(commit=False).get("sent"), 1)

	def test_pick_up_only_needs_one_too_and_ask_first_does_not(self):
		self.hold()
		self.set_up()
		collected, asked = self.model(), self.model("Sender Saw")
		wish = self.wish(collected.name, PICK_UP_ONLY)
		self.wish(asked.name, ASK_FIRST)
		name = self.product_change(collected.name)
		self.assertEqual(held_reason(name), HELD_NO_PICK_UP)
		self.assertIsNone(
			held_reason(self.product_change(asked.name, document={"name": "Saw", "sku": "CT-900002"}))
		)
		# The wish changed back: it goes as any other product.
		doc = frappe.get_doc(WISH, wish)
		doc.wish = AS_THE_SHOP
		doc.save()
		self.assertFalse(self.held(name))
		self.assertIsNone(held_reason(name))

	def test_a_wish_on_a_simple_product_kept_against_its_listing_is_found(self):
		change = frappe._dict(subject_doctype="PIM Listing", subject_name=None)
		self.assertIsNone(delivery_setup.product_of(change))
		model = self.model()
		self.assertEqual(
			delivery_setup.product_of(frappe._dict(subject_doctype=MODEL, subject_name=model.name)),
			model.name,
		)

	def test_send_to_the_store_and_the_pages_say_why_it_waits(self):
		self.hold()
		name = self.product_change(self.model().name)
		words = delivery_setup.why_it_waits([name])
		self.assertIn("has no checked delivery set-up", words)
		self.assertIn("Store Connection", words)
		self.assertIsNone(delivery_setup.why_it_waits([]))
		self.assertIn("delivery set-up", simple.held_words(HELD_NO_DELIVERY_SETUP))
		self.assertIn("pick-up choice", simple.held_words(HELD_NO_PICK_UP))
		said = frappe.get_doc(CONNECTION, self.connection)
		said.run_method("onload")
		delivery = said.get_onload().delivery
		self.assertEqual((delivery["hold"], delivery["set_up"], delivery["waiting"]), (True, False, 1))
		self.assertEqual(delivery["rows"], [])
		setup = self.set_up(choices=(("Standard Delivery", DELIVERY), ("Collect at the Shop", PICK_UP)))
		said.run_method("onload")
		[row] = said.get_onload().delivery["rows"]
		self.assertEqual(
			(row["name"], row["country"], row["choices"], row["pick_up"], row["counts"]),
			(setup, GHANA, 2, True, True),
		)

	def test_my_work_has_one_line_for_a_shop_whose_products_wait(self):
		self.assertEqual(delivery_setup.home_groups(), [])
		self.hold()
		self.product_change(self.model().name)
		self.product_change(self.model("Sender Saw").name, document={"name": "Saw", "sku": "CT-900002"})
		home = self.as_user(self.manager, simple.home)
		[line] = [group for group in home["groups"] if group["key"].startswith("delivery-")]
		self.assertEqual(line["title"], "Products waiting for a delivery set-up at Sender Store")
		self.assertEqual(line["count"], 2)
		self.assertEqual(line["list"], CHANGE)
		self.assertEqual(line["filters"]["external_instance"], self.store.name)
		self.assertEqual(line["filters"]["held_for"], ["in", (HELD_NO_DELIVERY_SETUP, HELD_NO_PICK_UP)])
		# Sales staff, who do not see the send list, are not shown the line.
		seller = self.as_user(self.seller, simple.home)
		self.assertFalse([group for group in seller["groups"] if group["key"].startswith("delivery-")])
		self.set_up()
		self.assertEqual(delivery_setup.home_groups(), [])


class TestTheCountryOfTheMarket(DeliveryCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# A company and its chart of accounts take seconds to make: made once, and kept.
		erp.test_company()
		erp.selling_setup()
		frappe.db.commit()

	def market(self, name, country):
		market = frappe.get_doc(
			{
				"doctype": MARKET,
				"market_name": name,
				"country": country,
				"currency": erp.currency(),
				"order_company": erp.COMPANY,
				"order_warehouse": erp.warehouse("Delivery Set-up Orders"),
				"store_price_list": erp.PRICE_LIST,
			}
		).insert(ignore_permissions=True)
		doc = frappe.get_doc(CONNECTION, self.connection)
		doc.market = market.name
		doc.save(ignore_permissions=True)
		return market.name

	def test_a_shop_with_no_market_takes_any_set_up_that_counts(self):
		self.hold()
		name = self.product_change(self.model().name)
		self.assertEqual(delivery_setup.countries_of(self.store.name), [])
		self.set_up(country=TOGO, place="Lomé")
		self.assertIsNone(held_reason(name))

	def test_a_shop_in_a_market_needs_a_set_up_for_that_country(self):
		self.hold()
		self.set_up(country=TOGO)
		name = self.product_change(self.model().name)
		self.assertIsNone(held_reason(name))
		self.market("Ghana (delivery test)", GHANA)
		self.assertEqual(delivery_setup.countries_of(self.store.name), [GHANA])
		self.assertEqual(held_reason(name), HELD_NO_DELIVERY_SETUP)
		# One for a region or town of the country will do.
		self.set_up(country=GHANA, place="Greater Accra")
		self.assertIsNone(held_reason(name))
		self.assertEqual(process_due(commit=False).get("sent"), 1)

	def test_a_pick_up_choice_in_another_country_does_not_count(self):
		self.hold()
		self.market("Ghana (delivery test)", GHANA)
		self.set_up(country=GHANA)
		self.set_up(country=TOGO, choices=(("Collect in Lomé", PICK_UP),))
		model = self.model()
		self.wish(model.name, NOT_DELIVERED)
		self.assertEqual(held_reason(self.product_change(model.name)), HELD_NO_PICK_UP)


class TestRights(DeliveryCase):
	def test_a_manager_makes_and_checks_a_set_up_and_editors_reviewers_and_sales_staff_do_not(self):
		name = self.set_up(check=False)
		for person in (self.editor, self.reviewer, self.seller):
			with self.assertRaises(frappe.PermissionError):
				self.as_user(person, confirm, name)
			with self.assertRaises(frappe.PermissionError):
				self.as_user(person, read_choices, name)
			with self.assertRaises(frappe.PermissionError):
				self.as_user(
					person,
					lambda: frappe.get_doc(
						{"doctype": SETUP, "external_instance": self.store.name, "country": TOGO}
					).insert(),
				)
			self.assertFalse(self.as_user(person, frappe.has_permission, SETUP, "read"), person.name)
		self.assertFalse(counts(name))
		self.assertTrue(self.as_user(self.manager, confirm, name)["counts"])
		self.assertEqual(frappe.db.get_value(SETUP, name, "confirmed_by"), self.manager.name)

	def test_the_buttons_are_presses_and_not_addresses_to_open(self):
		for method in (confirm, read_choices):
			self.assertIn(method, frappe.whitelisted)
			self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[method], ["POST"])

	def test_editors_and_reviewers_read_a_wish_and_only_a_manager_writes_one(self):
		model, other = self.model(), self.model("Other")
		wish = self.wish(model.name, PICK_UP_ONLY)
		for person in (self.editor, self.reviewer):
			self.assertTrue(self.as_user(person, frappe.has_permission, WISH, "read"), person.name)
			with self.assertRaises(frappe.PermissionError):
				self.as_user(
					person,
					lambda: frappe.get_doc(
						{
							"doctype": WISH,
							"product": other.name,
							"external_instance": self.store.name,
							"wish": NOT_DELIVERED,
						}
					).insert(),
				)

			def change():
				doc = frappe.get_doc(WISH, wish)
				doc.wish = ASK_FIRST
				doc.save()

			with self.assertRaises(frappe.PermissionError):
				self.as_user(person, change)
		self.assertFalse(self.as_user(self.seller, frappe.has_permission, WISH, "read"))
		self.assertEqual(frappe.db.get_value(WISH, wish, "wish"), PICK_UP_ONLY)

	def test_only_a_system_manager_ticks_the_box(self):
		def tick():
			doc = frappe.get_doc(CONNECTION, self.connection)
			doc.hold_until_delivery = 1
			doc.save()

		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.manager, tick)
		self.assertEqual(frappe.db.get_value(CONNECTION, self.connection, "hold_until_delivery"), 0)
		self.assertEqual(frappe.get_meta(CONNECTION).get_field("hold_until_delivery").default, "0")


def sets(*zones, kind="shipping"):
	"""A Medusa stock location's fulfilment sets, as its admin gives them: one set of this kind."""
	return [
		{
			"id": f"fuset_{kind}",
			"name": f"{kind} set",
			"type": kind,
			"service_zones": [
				{
					"id": f"serzo_{number}",
					"name": name,
					"geo_zones": [{"type": "country", "country_code": code} for code in countries],
					"shipping_options": [{"id": number, "name": title} for number, title in options],
				}
				for number, (name, countries, options) in enumerate(zones)
			],
		}
	]


class TestReadingFromMedusa(Helpers, ProductCase):
	def setUp(self):
		super().setUp()
		self.people()
		self.connection = self.connect()
		front, other = (
			next(row for row in self.medusa.locations if row["id"] == one) for one in (FRONT, OTHER)
		)
		front["fulfillment_sets"] = [
			*sets(
				(
					"Accra",
					["gh"],
					[("so_STANDARD1", "Standard Delivery"), ("so_SAMEDAY2", "Same-day  Delivery")],
				),
				("Lomé", ["tg"], [("so_TOGO3", "Delivery in Lomé")]),
			),
			*sets(("Shop counter", ["gh"], [("so_COLLECT4", "Collect at the Shop")]), kind="pickup"),
		]
		other["fulfillment_sets"] = []
		for location in self.medusa.locations:
			location.setdefault("fulfillment_sets", [])

	def read(self, name):
		return self.as_user(self.manager, read_choices, name)

	def rows(self, name):
		return [
			(row.title, row.kind, row.promise, row.shop_reference)
			for row in frappe.get_doc(SETUP, name).choices
		]

	def test_the_choices_for_the_country_are_filled_in_and_the_promise_is_left_to_a_person(self):
		name = self.set_up(choices=(), check=False)
		self.assertEqual(frappe.db.get_value(SETUP, name, "managed_by"), BY_MEDUSA)
		answer = self.read(name)
		self.assertTrue(answer["changed"])
		self.assertEqual(
			self.rows(name),
			[
				("Standard Delivery", DELIVERY, None, "so_STANDARD1"),
				("Same-day Delivery", DELIVERY, None, "so_SAMEDAY2"),
				("Collect at the Shop", PICK_UP, None, "so_COLLECT4"),
			],
		)
		self.assertEqual(frappe.get_doc(SETUP, name).choices[0].note, "Front store, Accra")
		for words in (
			"The shop offers 3 choices for Ghana.",
			"3 were added.",
			"1 choice for other countries was left out.",
			"Type each promise in words, then press I have checked this set-up. No price was read.",
		):
			self.assertIn(words, answer["message"])
		self.assertFalse(counts(name), "reading is not checking")
		# It only read, at the address the key may already read, and asked for no price.
		self.assertEqual(self.medusa.writes(), [])
		[call] = [call for call in self.medusa.calls if "fulfillment_sets" in str(call[2].get("fields"))]
		self.assertEqual((call[0], call[1]), ("GET", "stock-locations"))
		self.assertNotIn("price", call[2]["fields"])

	def test_reading_again_keeps_what_a_person_typed_and_names_what_the_shop_no_longer_offers(self):
		name = self.set_up(choices=(("Bus to Kumasi", DELIVERY),), check=False)
		self.read(name)
		doc = frappe.get_doc(SETUP, name)
		doc.choices[1].promise = "Next working day"
		doc.save()
		self.as_user(self.manager, confirm, name)
		again = self.read(name)
		self.assertFalse(again["changed"])
		self.assertIn("3 were here already.", again["message"])
		self.assertTrue(counts(name), "a reading that finds nothing new leaves the check standing")
		self.assertEqual(self.rows(name)[0], ("Bus to Kumasi", DELIVERY, None, None))
		self.assertEqual(
			self.rows(name)[1], ("Standard Delivery", DELIVERY, "Next working day", "so_STANDARD1")
		)
		# The shop renames one, drops one and adds one.
		zones = self.medusa.locations[0]["fulfillment_sets"][0]["service_zones"]
		zones[0]["shipping_options"] = [
			{"id": "so_STANDARD1", "name": "Standard Delivery (1 to 2 days)"},
			{"id": "so_BUS5", "name": "By Bus"},
		]
		third = self.read(name)
		self.assertTrue(third["changed"])
		for words in (
			"1 was added.",
			"1 has another name or kind now.",
			"No longer offered there by the shop: Same-day Delivery.",
		):
			self.assertIn(words, third["message"])
		titles = [row[0] for row in self.rows(name)]
		self.assertEqual(
			titles,
			[
				"Bus to Kumasi",
				"Standard Delivery (1 to 2 days)",
				"Same-day Delivery",
				"Collect at the Shop",
				"By Bus",
			],
		)
		self.assertEqual(self.rows(name)[1][2], "Next working day")
		self.assertFalse(counts(name), "what is offered changed, so a person checks it again")

	def test_a_refusal_an_unknown_shape_and_a_shop_that_does_not_answer_change_nothing(self):
		name = self.set_up(choices=(("Typed by Hand", DELIVERY),))
		before = frappe.get_doc(SETUP, name).as_dict()

		def unchanged():
			now = frappe.get_doc(SETUP, name).as_dict()
			self.assertEqual(
				(now.modified, now.confirmed_on, now.last_read_on, len(now.choices)),
				(before.modified, before.confirmed_on, None, 1),
			)
			self.assertTrue(counts(name))

		self.medusa.trouble = 403
		answer = self.read(name)
		self.assertFalse(answer["changed"])
		self.assertIn("The shop refused the reading (403). Nothing was changed.", answer["message"])
		self.assertNotIn("sk_", answer["message"])
		unchanged()
		self.medusa.trouble = requests.ConnectionError("down")
		answer = self.read(name)
		self.assertIn("The shop could not be reached", answer["message"])
		self.assertIn("Nothing was changed", answer["message"])
		unchanged()
		self.medusa.trouble = None
		for broken in (
			None,
			"none",
			[{"id": "fuset_1", "type": "shipping", "service_zones": "many"}],
			[
				{
					"id": "fuset_1",
					"type": "shipping",
					"service_zones": [{"geo_zones": [], "shipping_options": [{"id": 5}]}],
				}
			],
			[
				{
					"id": "fuset_1",
					"type": "shipping",
					"service_zones": [{"geo_zones": [{"country_code": "gh"}]}],
				}
			],
		):
			self.medusa.locations[0]["fulfillment_sets"] = broken
			answer = self.read(name)
			self.assertFalse(answer["changed"], broken)
			self.assertIn("not in a way the store app can read delivery choices from", answer["message"])
			unchanged()

	def test_without_a_key_nothing_is_asked_of_the_shop(self):
		name = self.set_up(choices=(), check=False)
		frappe.db.delete("__Auth", {"doctype": CONNECTION, "name": self.connection})
		calls = len(self.medusa.calls)
		answer = self.read(name)
		self.assertIn("No key has been entered", answer["message"])
		self.assertEqual(len(self.medusa.calls), calls)
		self.assertEqual(self.rows(name), [])

	def test_a_shop_with_nothing_for_the_country_says_so(self):
		name = self.set_up(country="Benin", choices=(), check=False)
		answer = self.read(name)
		self.assertFalse(answer["changed"])
		self.assertIn("The shop offers no delivery or pick-up choice for Benin.", answer["message"])
		self.assertIn("4 choices for other countries were left out.", answer["message"])
		self.assertEqual(self.rows(name), [])


class TestAWooCommerceShopIsTypedByHand(DeliveryCase):
	def test_there_is_nothing_to_read_from_the_delivery_engine_yet(self):
		name = self.set_up(check=False, managed_by=BY_ENGINE)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.as_user(self.manager, read_choices, name)
		self.assertIn("type its choices by hand", str(refused.exception))
		self.assertIn("The Delivery Engine has no address to read them from yet", str(refused.exception))
		self.assertEqual(self.shop.reads, [])
		self.assertEqual(self.shop.writes, [])


class TestTheHourlyRoundAtMedusa(Helpers, ProductCase):
	def setUp(self):
		super().setUp()
		self.people()

	def channel_lines(self):
		"""The store's two shops, as the lines of Sales Channel for Each Medusa Sales Channel."""
		return [
			{"medusa_sales_channel": MATLAO, "sales_channel": sales_channel("Delivery wish app")},
			{"medusa_sales_channel": NEXTJS, "sales_channel": sales_channel("Delivery wish web")},
		]

	def test_a_new_product_waits_for_the_set_up_and_one_the_shop_has_keeps_flowing(self):
		self.product("md_hammer", "Claw Hammer")
		self.connection = self.connect_products(hold_until_delivery=1)
		queue_products(self.connection, commit=False)
		[change] = self.changes()
		self.assertEqual(change.held_for, HELD_NO_DELIVERY_SETUP)
		self.send_all()
		self.assertEqual(self.medusa.catalogue, [])
		self.assertEqual(self.medusa.product_writes(), [])
		# The next round lists nothing twice, and the product still waits.
		self.assertEqual(queue_products(self.connection, commit=False).listed, 0)
		setup = self.set_up()
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(made["title"], "Claw Hammer")
		self.assertEqual(self.changes()[0].status, SENT, self.said())
		self.assertNotIn(WISH_FIELD, made["metadata"])
		# The set-up is set aside afterwards: the product the shop has gets its new price all the same,
		# while a product new to the shop waits.
		frappe.db.set_value(SETUP, setup, "enabled", 0)
		frappe.db.set_value("Item Price", {"item_code": "MD_HAMMER"}, "price_list_rate", 31)
		self.product("md_saw", "Hand Saw")
		self.assertEqual(queue_products(self.connection, commit=False).listed, 2)
		self.send_all()
		self.assertEqual([row["title"] for row in self.medusa.catalogue], ["Claw Hammer"])
		self.assertEqual(self.medusa.catalogue[0]["variants"][0]["prices"][0]["amount"], 31.0)
		by_key = {row.business_key: row for row in self.changes() if row.status != "Replaced"}
		self.assertEqual(by_key["product:md_saw"].held_for, HELD_NO_DELIVERY_SETUP)
		self.assertEqual(by_key["product:md_saw"].status, WAITING)

	def test_the_shop_is_told_a_wish_whenever_one_is_written_whatever_the_box_says(self):
		model, _listings = self.product("md_tank", "Water Tank")
		self.product("md_file", "Flat File")
		self.wish(model.name, ASK_FIRST)
		# The box that holds new products is unticked, and the shop has no delivery set-up at all.
		self.connection = self.connect_products()
		queue_products(self.connection, commit=False)
		self.send_all()
		by_title = {row["title"]: row["metadata"] for row in self.medusa.catalogue}
		self.assertEqual(by_title["Water Tank"][WISH_FIELD], "ask_first")
		self.assertNotIn(WISH_FIELD, by_title["Flat File"])
		# Ticking the box tells nothing more, and sends nothing again.
		self.hold()
		self.assertEqual(queue_products(self.connection, commit=False).listed, 0)
		# Back to the shop's usual way: the word is taken back.
		frappe.delete_doc(WISH, frappe.db.get_value(WISH, {"product": model.name}, "name"))
		queue_products(self.connection, commit=False)
		self.send_all()
		tank = next(row for row in self.medusa.catalogue if row["title"] == "Water Tank")
		self.assertIsNone(tank["metadata"][WISH_FIELD])

	def test_a_product_that_never_had_a_wish_is_sent_exactly_as_before(self):
		"""Byte for byte: what goes for a product without a wish is the same text with the box ticked or
		not, with wishes written for other products and for this product at another store, and it holds
		no word of a wish."""
		model, _listings = self.product("md_plain", "Plain Chisel")
		other, _listings = self.product("md_other", "Other Chisel")
		self.connection = self.connect_products(medusa_channels=self.channel_lines())
		queue_products(self.connection, commit=False)
		before = {row.business_key: row.payload for row in self.changes()}
		self.assertNotIn("delivery_wish", before["product:md_plain"])
		elsewhere = make_instance(
			"medusa_elsewhere", "Medusa Elsewhere", self.system, base_url="http://localhost:9000"
		)
		self.wish(other.name, PICK_UP_ONLY)
		self.wish(other.name, ASK_FIRST, channel=NEXTJS)
		self.wish(model.name, NOT_DELIVERED, store=elsewhere.name)
		for box in (1, 0):
			self.hold(box)
			self.set_up(country=GHANA if box else TOGO)
			queue_products(self.connection, commit=False)
			[plain] = [row for row in self.changes() if row.business_key == "product:md_plain"]
			self.assertEqual(plain.payload, before["product:md_plain"], box)
		self.send_all()
		made = next(row for row in self.medusa.catalogue if row["title"] == "Plain Chisel")
		self.assertNotIn(WISH_FIELD, made["metadata"])
		self.assertEqual(
			json.dumps(made["metadata"], sort_keys=True),
			json.dumps(frappe.parse_json(before["product:md_plain"])["product"]["metadata"], sort_keys=True),
		)

	def test_a_wish_for_one_sales_channel_is_told_as_a_word_for_each_channel(self):
		model, _listings = self.product("md_drum", "Oil Drum")
		self.connection = self.connect_products(medusa_channels=self.channel_lines())
		told = lambda: delivery_setup.wish_told(model.name, self.store.name)  # noqa: E731
		self.assertIsNone(told())
		whole = self.wish(model.name, ASK_FIRST)
		# One wish, for the whole store: one word, as before.
		self.assertEqual(told(), "ask_first")
		matlao = self.wish(model.name, PICK_UP_ONLY, channel=MATLAO)
		# The whole store's wish fills the other channels of the connection.
		self.assertEqual(told(), {MATLAO: "pick_up_only", NEXTJS: "ask_first"})
		queue_products(self.connection, commit=False)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(made["metadata"][WISH_FIELD], {MATLAO: "pick_up_only", NEXTJS: "ask_first"})
		# Without one for the whole store, a channel with no wish is not in it.
		frappe.delete_doc(WISH, whole)
		self.assertEqual(told(), {MATLAO: "pick_up_only"})
		# A channel whose own wish is the usual one is left out, also beside a wish for the whole store.
		frappe.db.set_value(WISH, matlao, "wish", AS_THE_SHOP)
		self.assertIsNone(told())
		self.wish(model.name, NOT_DELIVERED)
		self.assertEqual(told(), {NEXTJS: "not_delivered"})
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(made["metadata"][WISH_FIELD], {NEXTJS: "not_delivered"})

	def test_a_sales_channel_is_one_of_the_connection_s_lines_and_has_one_wish(self):
		model, _listings = self.product("md_pipe", "Steel Pipe")
		self.connection = self.connect_products(medusa_channels=self.channel_lines())
		with self.assertRaises(frappe.ValidationError) as refused:
			self.wish(model.name, PICK_UP_ONLY, channel="sc_SOMEWHERE")
		said = str(refused.exception)
		self.assertIn("sc_SOMEWHERE is not one of the sales channels of Medusa Test Store", said)
		self.assertIn(f"{MATLAO}, {NEXTJS}", said)
		self.assertIn("leave the box empty for every shop of the store", said)
		self.wish(model.name, PICK_UP_ONLY, channel=f" {MATLAO} ")
		with self.assertRaises(frappe.ValidationError) as refused:
			self.wish(model.name, ASK_FIRST, channel=MATLAO)
		self.assertIn(f"already has a delivery wish for the sales channel {MATLAO}", str(refused.exception))
		# One for the whole store and one for the other channel stand beside it.
		self.wish(model.name, ASK_FIRST)
		self.wish(model.name, ASK_FIRST, channel=NEXTJS)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.wish(model.name, NOT_DELIVERED)
		self.assertIn("already has a delivery wish for Medusa Test Store.", str(refused.exception))
		# The page offers the shops by the name their orders get; somebody who may not read wishes, none.
		offered = self.as_user(self.editor, delivery_setup.channels_for_a_wish, self.store.name)
		self.assertEqual([row["value"] for row in offered], [MATLAO, NEXTJS])
		self.assertEqual(offered[0]["label"], f"{self.channel_lines()[0]['sales_channel']} ({MATLAO})")
		with self.assertRaises(frappe.PermissionError):
			self.as_user(self.seller, delivery_setup.channels_for_a_wish, self.store.name)

	def test_a_store_without_channel_lines_takes_a_wish_for_the_whole_store_only(self):
		model, _listings = self.product("md_rod", "Steel Rod")
		self.connection = self.connect_products()
		with self.assertRaises(frappe.ValidationError) as refused:
			self.wish(model.name, PICK_UP_ONLY, channel=MATLAO)
		self.assertIn("lists no sales channel", str(refused.exception))
		self.assertEqual(delivery_setup.channels_for_a_wish(self.store.name), [])
		self.wish(model.name, PICK_UP_ONLY)

	def test_collected_in_one_shop_of_the_store_needs_a_pick_up_choice_too(self):
		model, _listings = self.product("md_safe", "Steel Safe")
		self.connection = self.connect_products(medusa_channels=self.channel_lines(), hold_until_delivery=1)
		self.set_up()
		self.wish(model.name, ASK_FIRST)
		self.wish(model.name, NOT_DELIVERED, channel=NEXTJS)
		queue_products(self.connection, commit=False)
		[change] = [row for row in self.changes() if row.status != "Replaced"]
		self.assertEqual(held_reason(change.name), HELD_NO_PICK_UP)
		self.set_up(country=TOGO, choices=(("Collect at the shop", PICK_UP),))
		self.assertIsNone(held_reason(change.name))

	def test_a_change_that_waits_carries_a_wish_written_after_it_was_worked_out(self):
		"""The first walk: worked out, then the wish was written, then released from the hold: it reached
		Medusa without the word, which came an hourly round later."""
		model, _listings = self.product("md_lantern", "Solar Lantern")
		self.connection = self.connect_products(hold_until_delivery=1)
		queue_products(self.connection, commit=False)
		[waiting] = self.changes()
		self.assertEqual(waiting.held_for, HELD_NO_DELIVERY_SETUP)
		self.wish(model.name, PICK_UP_ONLY)
		newest = [row for row in self.changes() if row.status != "Replaced"]
		self.assertEqual(len(newest), 1)
		self.assertEqual(
			frappe.parse_json(newest[0].payload)["product"]["metadata"][WISH_FIELD], "pick_up_only"
		)
		self.set_up(choices=(("Standard Delivery", DELIVERY),))
		self.send_all()
		self.assertEqual(self.medusa.catalogue, [])
		self.assertEqual(self.held(newest[0].name), HELD_NO_PICK_UP)
		self.set_up(country=TOGO, choices=(("Collect at the shop", PICK_UP),))
		self.send_all()
		# Made with the word, in the one change that went: no round in between.
		[made] = self.medusa.catalogue
		self.assertEqual(made["metadata"][WISH_FIELD], "pick_up_only")
		self.assertEqual(queue_products(self.connection, commit=False).listed, 0)

	def test_a_wish_for_a_product_the_shop_has_goes_at_once_and_only_when_it_says_something(self):
		model, _listings = self.product("md_ladder", "Long Ladder")
		unknown, _listings = self.product("md_never", "Never Worked Out", surface=self.second_surface)
		self.connection = self.connect_products()
		queue_products(self.connection, commit=False)
		self.send_all()
		listed = len(self.changes())
		# The usual wish says nothing, and a product that was never worked out for this store waits
		# for the hourly round.
		usual = self.wish(model.name, AS_THE_SHOP)
		self.wish(unknown.name, PICK_UP_ONLY)
		self.assertEqual(len(self.changes()), listed)
		doc = frappe.get_doc(WISH, usual)
		doc.wish = NOT_DELIVERED
		self.as_user(self.manager, doc.save)
		self.assertEqual(len(self.changes()), listed + 1)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertEqual(made["metadata"][WISH_FIELD], "not_delivered")
		self.assertEqual(queue_products(self.connection, commit=False).listed, 0)
		self.as_user(self.manager, frappe.delete_doc, WISH, usual)
		self.send_all()
		[made] = self.medusa.catalogue
		self.assertIsNone(made["metadata"][WISH_FIELD])
		self.assertEqual(queue_products(self.connection, commit=False).listed, 0)

	def test_a_store_that_is_not_sent_products_is_told_nothing_by_a_wish(self):
		model, _listings = self.product("md_cart", "Hand Cart")
		self.connection = self.connect_products()
		queue_products(self.connection, commit=False)
		listed = len(self.changes())
		frappe.db.set_value(CONNECTION, self.connection, "send_products", 0)
		self.wish(model.name, PICK_UP_ONLY)
		self.assertEqual(len(self.changes()), listed)
