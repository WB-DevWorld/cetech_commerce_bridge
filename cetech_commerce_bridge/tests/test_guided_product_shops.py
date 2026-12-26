# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The two answers the store app gives the PIM's page of a product (`guided/product_shops.py`):
delivery at one shop, and how far the product has come at each shop, with Try again for the one shop
that did not take it. No shop is reached: the stand-in shop of the sender tests answers.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_instance, make_mapping, make_surface, make_user
from frappe.utils import add_to_date, now_datetime

from cetech_commerce_bridge import delivery_setup, simple
from cetech_commerce_bridge.delivery_setup import (
	ASK_FIRST,
	DELIVERY,
	PICK_UP,
	PICK_UP_ONLY,
	SETUP,
	confirm,
)
from cetech_commerce_bridge.guided import product_shops
from cetech_commerce_bridge.guided.product_shops import delivery, try_again
from cetech_commerce_bridge.sending import (
	CHANGE,
	HELD_NO_DELIVERY_SETUP,
	HELD_STORE_NOT_LIVE,
	NEEDS_ATTENTION,
	NOT_CONFIRMED,
	SENT,
	WAITING,
)
from cetech_commerce_bridge.tests.test_delivery_setup import GHANA, DeliveryCase
from cetech_commerce_bridge.tests.test_sender import CONNECTION, MODEL

DELIVERY_KEYS = {"state", "title", "lines", "holds", "who", "fix", "shop", "wish", "change_wish"}
SIX = {"shop", "title", "key", "label", "tone", "note"}
MORE = {"surfaces", "stage", "stages", "last", "who", "retry"}


class ShopsCase(DeliveryCase):
	def setUp(self):
		super().setUp()
		self.surface = make_surface("guided_shop", "Guided Shop", self.store.name).name
		self.product = self.model("Guided Hammer").name

	def line(self, product=None, user=None):
		rows = self.as_user(user or self.manager, simple.product_in_shops, product or self.product)
		return next(row for row in rows if row["shop"] == self.store.name)

	def states(self, line):
		return {step["key"]: step["state"] for step in line["stages"]}

	def set(self, change, **values):
		frappe.db.set_value(CHANGE, change, values)


class TestDeliveryAtOneShop(ShopsCase):
	def test_the_hook_names_the_function_and_the_answer_has_its_nine_words(self):
		self.assertEqual(
			frappe.get_hooks("pim_product_delivery"),
			["cetech_commerce_bridge.guided.product_shops.delivery"],
		)
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual(set(answer), DELIVERY_KEYS)
		self.assertEqual(answer["shop"], "Sender Store")

	def test_a_shop_with_nothing_written_and_no_hold_is_off_and_holds_nothing(self):
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual(answer["state"], "off")
		self.assertFalse(answer["holds"])
		self.assertEqual(answer["who"], "A PIM Manager")
		self.assertIn("Nobody has written down what Sender Store offers for delivery.", answer["lines"])
		self.assertTrue(any("Nothing waits for it" in line for line in answer["lines"]))

	def test_with_the_hold_ticked_a_missing_set_up_holds_a_new_listing(self):
		self.hold()
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", True))
		self.assertEqual(answer["title"], "No delivery set-up for Sender Store yet")
		self.assertTrue(any("New products are held at this shop" in line for line in answer["lines"]))
		# The product the shop has is never held, whatever the set-up says.
		make_mapping(self.store.name, MODEL, self.product, "7001", entity_type="product")
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", False))

	def test_a_set_up_nobody_checked_is_not_checked_and_says_what_to_press(self):
		self.hold()
		name = self.set_up(check=False, choices=(("Standard Delivery", DELIVERY),))
		answer = self.as_user(self.manager, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"]), ("not_checked", True))
		self.assertTrue(any("Nobody has checked it yet" in line for line in answer["lines"]))
		self.assertEqual(
			answer["fix"],
			{
				"label": "Check the delivery set-up for Sender Store",
				"route": f"/desk/bridge-delivery-set-up/{name}",
			},
		)

	def test_a_checked_set_up_is_ready_and_said_in_words(self):
		name = self.set_up(choices=(("Standard Delivery", DELIVERY), ("Collect at the Shop", PICK_UP)))
		doc = frappe.get_doc(SETUP, name)
		doc.choices[0].promise = "Next working day"
		doc.save()
		self.as_user(self.manager, confirm, name)
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"], answer["who"]), ("ready", False, None))
		self.assertEqual(answer["title"], "Delivery is set up for Sender Store")
		words = answer["lines"][0]
		self.assertIn("Ghana, the whole country.", words)
		self.assertIn("Delivery: Standard Delivery (Next working day).", words)
		self.assertIn("Pick-up: Collect at the Shop.", words)
		self.assertIn("Checked on", words)
		self.assertIn("it follows the shop's set-up", answer["lines"][1])
		self.assertIsNone(answer["wish"])

	def test_a_set_up_with_many_choices_names_the_first_three_and_counts_the_rest(self):
		titles = [f"Delivery {number}" for number in range(1, 6)]
		name = self.set_up(
			choices=(*((title, DELIVERY) for title in titles), ("Collect at the Shop", PICK_UP))
		)
		self.as_user(self.manager, confirm, name)
		words = self.as_user(self.editor, delivery, self.product, self.surface)["lines"][0]
		self.assertIn("Delivery: Delivery 1, Delivery 2, Delivery 3 and 2 more.", words)
		self.assertNotIn("Delivery 4", words)
		# Three or fewer are all named, as before.
		self.assertIn("Pick-up: Collect at the Shop.", words)

	def test_the_products_own_wish_is_said_and_a_collected_product_needs_a_pick_up_choice(self):
		self.hold()
		self.set_up()
		self.wish(self.product, PICK_UP_ONLY)
		answer = self.as_user(self.manager, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", True))
		self.assertEqual(answer["title"], "No pick-up choice at Sender Store yet")
		self.assertEqual(answer["wish"], "Pick-up only")
		self.assertTrue(any("own delivery wish here: Pick-up only." in line for line in answer["lines"]))
		self.assertEqual(answer["fix"]["label"], "Add a pick-up choice for Sender Store")
		self.assertEqual(answer["change_wish"]["label"], "Change this product's delivery wish")
		self.assertTrue(answer["change_wish"]["route"].startswith("/desk/bridge-product-delivery/"))

	def test_a_listing_that_waits_on_the_send_list_for_delivery_is_held(self):
		self.hold()
		change = self.product_change(self.product)
		self.assertEqual(self.held(change), HELD_NO_DELIVERY_SETUP)
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"]), ("held", True))
		self.assertTrue(any("waits on the send list" in line for line in answer["lines"]))
		# Once a set-up is checked the listing is released, and the answer follows.
		self.set_up()
		answer = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual((answer["state"], answer["holds"]), ("ready", False))

	def test_only_a_manager_is_given_the_task_and_an_editor_is_told_who(self):
		self.hold()
		editor = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertIsNone(editor["fix"])
		self.assertIsNone(editor["change_wish"])
		self.assertEqual(editor["who"], "A PIM Manager")
		manager = self.as_user(self.manager, delivery, self.product, self.surface)
		self.assertEqual(manager["fix"]["label"], "Add a delivery set-up for Sender Store")
		self.assertEqual(
			manager["fix"]["route"], "/desk/bridge-delivery-set-up/new?external_instance=sender_store"
		)
		self.assertEqual(
			manager["change_wish"]["route"],
			f"/desk/bridge-product-delivery/new?product={self.product}&external_instance=sender_store",
		)

	def test_the_country_the_shop_sells_in_goes_into_the_new_set_up(self):
		self.hold()
		# The country is the one of the shop's market (`delivery_setup.countries_of`).
		with patch.object(delivery_setup, "countries_of", return_value=[GHANA]):
			answer = self.as_user(self.manager, delivery, self.product, self.surface)
		self.assertTrue(answer["fix"]["route"].endswith("external_instance=sender_store&country=Ghana"))
		self.assertIn("in Ghana", answer["lines"][0])

	def test_someone_who_may_not_read_the_product_and_a_surface_without_a_shop_learn_nothing(self):
		self.set_up()
		self.wish(self.product, ASK_FIRST)
		nobody = self.as_user(self.seller, delivery, self.product, self.surface)
		self.assertEqual((nobody["state"], nobody["lines"], nobody["shop"]), ("unknown", [], None))
		other = make_instance("guided_other", "Other Place", self.system, base_url="https://o.example.test/")
		till = make_surface("guided_till", "Guided Till", other.name).name
		answer = self.as_user(self.editor, delivery, self.product, till)
		self.assertEqual(answer["state"], "unknown")
		self.assertEqual(len(answer["lines"]), 1)
		self.assertEqual(
			self.as_user(self.editor, delivery, self.product, "no_such_surface")["state"], "unknown"
		)
		self.assertEqual(
			self.as_user(self.editor, delivery, "no-such-product", self.surface)["state"], "unknown"
		)

	def test_nothing_of_the_connection_is_in_the_answer(self):
		self.set_up()
		text = frappe.as_json(self.as_user(self.manager, delivery, self.product, self.surface))
		for secret in ("consumer", "ck_", "cs_", "key_access", "sending_allowed"):
			self.assertNotIn(secret, text)

	def test_it_reads_only(self):
		self.hold()
		self.set_up(check=False)
		before = {
			doctype: frappe.get_all(doctype, fields=["name", "modified"], order_by="name")
			for doctype in (SETUP, CHANGE, CONNECTION, "Bridge Product Delivery")
		}
		self.as_user(self.manager, delivery, self.product, self.surface)
		after = {
			doctype: frappe.get_all(doctype, fields=["name", "modified"], order_by="name")
			for doctype in before
		}
		self.assertEqual(before, after)


class TestHowFarAProductHasCome(ShopsCase):
	def listed(self):
		"""The PIM lists the product for this shop (a listing on one of its sales surfaces)."""
		patcher = patch.object(simple, "_listed_at", return_value=True)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_the_six_words_stay_and_six_more_stand_beside_them(self):
		line = self.line()
		self.assertEqual(set(line), SIX | MORE)
		self.assertEqual(line["surfaces"], [self.surface])
		self.assertEqual(
			[step["key"] for step in line["stages"]], ["prepared", "queued", "accepted", "seen", "visible"]
		)
		self.assertEqual([step["number"] for step in line["stages"]], [1, 2, 3, 4, 5])
		self.assertEqual(line["stage"], "not_for_shop")
		self.assertIsNone(line["last"])
		self.assertIsNone(line["retry"])

	def test_prepared_then_queued_then_accepted_with_the_day_the_shop_took_it(self):
		self.listed()
		line = self.line()
		self.assertEqual((line["key"], line["stage"]), ("not_sent", "prepared"))
		self.assertEqual(self.states(line)["prepared"], "done")
		change = self.product_change(self.product)
		line = self.line()
		self.assertEqual((line["key"], line["stage"]), ("waiting", "queued"))
		self.assertEqual(self.states(line)["queued"], "waiting")
		self.assertIsNone(line["who"])
		when = add_to_date(now_datetime(), hours=-2)
		self.set(change, status=SENT, sent_on=when)
		line = self.line()
		self.assertEqual((line["key"], line["stage"]), ("sent", "accepted"))
		self.assertEqual(
			self.states(line),
			{"prepared": "done", "queued": "done", "accepted": "done", "seen": "todo", "visible": "todo"},
		)
		self.assertEqual(line["last"]["result"], "The shop took it")
		self.assertEqual(line["last"]["on"], str(when))
		self.assertIn("The shop has not been read since", [step["note"] for step in line["stages"]])

	def test_held_names_the_reason_and_who_ends_it(self):
		change = self.product_change(self.product)
		self.set(change, held_for=HELD_STORE_NOT_LIVE)
		line = self.line()
		self.assertEqual(line["stage"], "held")
		step = next(step for step in line["stages"] if step["key"] == "queued")
		self.assertEqual((step["state"], step["note"]), ("blocked", "Not switched on yet: updates wait"))
		self.assertEqual(line["who"], "A System Manager")
		self.set(change, held_for=HELD_NO_DELIVERY_SETUP)
		self.assertEqual(self.line()["who"], "A PIM Manager")

	def test_failed_offers_try_again_to_a_manager_only_and_unsure_never(self):
		change = self.product_change(self.product)
		self.set(change, status=NEEDS_ATTENTION)
		line = self.line()
		self.assertEqual((line["key"], line["stage"], line["who"]), ("stopped", "failed", "A PIM Manager"))
		self.assertEqual(self.states(line)["queued"], "blocked")
		self.assertEqual(line["retry"]["method"], "cetech_commerce_bridge.guided.product_shops.try_again")
		self.assertEqual(line["retry"]["args"], {"product": self.product, "shop": self.store.name})
		self.assertIn("Nothing goes to any other shop.", line["retry"]["confirm"])
		self.assertIsNone(self.line(user=self.editor)["retry"])
		self.assertEqual(self.line(user=self.editor)["who"], "A PIM Manager")
		self.set(change, status=NOT_CONFIRMED)
		line = self.line()
		self.assertEqual((line["stage"], line["retry"]), ("unsure", None))
		self.assertEqual(self.states(line)["queued"], "open")

	def test_a_newer_version_that_failed_keeps_the_last_thing_the_shop_took(self):
		old = self.product_change(self.product)
		when = add_to_date(now_datetime(), days=-1)
		self.set(old, status=SENT, sent_on=when)
		new = self.product_change(self.product, extra={"again": 1})
		self.set(new, status=NEEDS_ATTENTION)
		line = self.line()
		self.assertEqual(line["stage"], "failed")
		self.assertEqual(line["last"]["on"], str(when))
		accepted = next(step for step in line["stages"] if step["key"] == "accepted")
		self.assertEqual(accepted["state"], "todo")
		self.assertIn("It has the version of", accepted["note"])

	def test_a_product_taken_off_the_shops_list_is_off_sale_and_claims_no_step(self):
		change = self.product_change(self.product)
		self.set(change, status=SENT, sent_on=now_datetime())
		line = self.line()
		self.assertEqual((line["key"], line["stage"]), ("off", "off_sale"))
		self.assertEqual(set(self.states(line).values()), {"todo"})
		self.assertEqual({step["note"] for step in line["stages"]}, {None})

	def test_seen_and_visible_come_only_from_a_later_reading_of_the_shop(self):
		self.listed()
		change = self.product_change(self.product)
		sent = add_to_date(now_datetime(), days=-2)
		self.set(change, status=SENT, sent_on=sent)
		make_mapping(self.store.name, MODEL, self.product, "7001", entity_type="product")
		row = frappe.get_doc(
			{
				"doctype": "Bridge Store Product",
				"title": "Guided Hammer",
				"external_instance": self.store.name,
				"store_id": "7001",
				"kind": "Simple",
				"store_status": "draft",
				"last_seen_on": add_to_date(sent, days=-1),
			}
		)
		row.flags.from_import = True
		row.insert(ignore_permissions=True)
		# Read before it was sent: that says nothing about what the shop holds now.
		self.assertEqual(self.line()["stage"], "accepted")
		seen = add_to_date(sent, days=1)
		frappe.db.set_value("Bridge Store Product", row.name, "last_seen_on", seen)
		line = self.line()
		self.assertEqual(line["stage"], "seen")
		self.assertEqual(self.states(line)["visible"], "open")
		self.assertEqual(line["last"]["result"], "A reading of the shop found it, not published")
		self.assertEqual(line["last"]["on"], str(seen))
		frappe.db.set_value("Bridge Store Product", row.name, "store_status", "publish")
		line = self.line()
		self.assertEqual(line["stage"], "visible")
		self.assertEqual(set(self.states(line).values()), {"done"})
		frappe.db.set_value("Bridge Store Product", row.name, "gone_from_store", 1)
		line = self.line()
		self.assertEqual(line["stage"], "accepted")
		self.assertEqual(self.states(line)["seen"], "blocked")
		self.assertEqual(line["last"]["result"], "A reading of the shop did not find it there")

	def test_at_a_medusa_store_the_daily_comparison_says_what_customers_see(self):
		self.listed()
		change = self.product_change(self.product)
		sent = add_to_date(now_datetime(), days=-2)
		self.set(change, status=SENT, sent_on=sent)
		patcher = patch.object(product_shops, "kind_of", return_value="medusa")
		patcher.start()
		self.addCleanup(patcher.stop)
		# Compared before it was sent: nothing is known of it.
		frappe.db.set_value(CONNECTION, self.connection, "last_compared_on", add_to_date(sent, days=-1))
		self.assertEqual(self.line()["stage"], "accepted")
		compared = add_to_date(sent, days=1)
		frappe.db.set_value(CONNECTION, self.connection, "last_compared_on", compared)
		line = self.line()
		self.assertEqual(line["stage"], "visible")
		self.assertEqual(line["last"]["result"], "A reading of the shop found it published")
		difference = frappe.get_doc(
			{
				"doctype": "Bridge Difference",
				"title": "Not Published at the Store: Guided Hammer",
				"kind": "Not Published at the Store",
				"state": "Open",
				"external_instance": self.store.name,
				"pim_doctype": MODEL,
				"pim_record": self.product,
				"difference_key": "guided-test-difference",
			}
		)
		difference.flags.from_comparison = True
		difference.insert(ignore_permissions=True)
		line = self.line()
		self.assertEqual(line["stage"], "seen")
		visible = next(step for step in line["stages"] if step["key"] == "visible")
		self.assertEqual(
			(visible["state"], visible["note"]), ("open", "A draft at the shop: no customer sees it")
		)
		frappe.db.set_value("Bridge Difference", difference.name, "kind", "Gone from the Store")
		line = self.line()
		self.assertEqual(line["stage"], "accepted")
		self.assertEqual(self.states(line)["seen"], "blocked")
		# A difference a person marked resolved, or that is no longer true, says nothing.
		frappe.db.set_value("Bridge Difference", difference.name, "state", "No Longer True")
		self.assertEqual(self.line()["stage"], "visible")


class TestTryAgain(ShopsCase):
	def test_only_what_this_shop_did_not_take_of_this_product_goes_again(self):
		failed = self.product_change(self.product)
		self.set(failed, status=NEEDS_ATTENTION, attempts=5)
		other_product = self.model("Guided Saw").name
		other = self.product_change(other_product)
		self.set(other, status=NEEDS_ATTENTION)
		answer = self.as_user(self.manager, try_again, self.product, self.store.name)
		self.assertEqual(answer["again"], 1)
		self.assertIn("1 update goes to Sender Store again", answer["message"])
		self.assertEqual(frappe.db.get_value(CHANGE, failed, "status"), WAITING)
		self.assertEqual(frappe.db.get_value(CHANGE, failed, "decided_by"), self.manager.name)
		self.assertEqual(frappe.db.get_value(CHANGE, other, "status"), NEEDS_ATTENTION)
		self.assertEqual(self.shop.writes, [], "pressing sends nothing: the send list does, in its round")
		self.assertEqual(self.line()["stage"], "queued")

	def test_a_change_nobody_is_sure_about_is_never_sent_again_from_here(self):
		unsure = self.product_change(self.product)
		self.set(unsure, status=NOT_CONFIRMED)
		with self.assertRaises(frappe.ValidationError) as refused:
			self.as_user(self.manager, try_again, self.product, self.store.name)
		self.assertIn("there is nothing to send again", str(refused.exception))
		self.assertEqual(frappe.db.get_value(CHANGE, unsure, "status"), NOT_CONFIRMED)

	def test_an_editor_and_someone_who_may_not_read_the_product_are_refused(self):
		failed = self.product_change(self.product)
		self.set(failed, status=NEEDS_ATTENTION)
		for user in (self.editor, self.reviewer, self.seller):
			with self.assertRaises(frappe.PermissionError):
				self.as_user(user, try_again, self.product, self.store.name)
		self.assertEqual(frappe.db.get_value(CHANGE, failed, "status"), NEEDS_ATTENTION)

	def test_a_system_manager_may_press_too(self):
		system = make_user("guided.system@example.test", "System Manager")
		failed = self.product_change(self.product)
		self.set(failed, status=NEEDS_ATTENTION)
		self.assertEqual(self.as_user(system, try_again, self.product, self.store.name)["again"], 1)

	def test_the_function_is_the_one_the_line_names(self):
		self.assertIs(frappe.get_attr(product_shops.TRY_AGAIN), try_again)
