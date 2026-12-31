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
	WILL_RETRY,
)
from cetech_commerce_bridge.sending.outbox import enqueue_change
from cetech_commerce_bridge.tests.many import copies
from cetech_commerce_bridge.tests.test_delivery_setup import GHANA, TOGO, DeliveryCase
from cetech_commerce_bridge.tests.test_sender import CONNECTION, MODEL
from cetech_commerce_bridge.woocommerce import arrivals

DELIVERY_KEYS = {"state", "title", "lines", "holds", "who", "fix", "shop", "wish", "change_wish"}
SIX = {"shop", "title", "key", "label", "tone", "note"}
MORE = {"surfaces", "sellers", "stage", "stages", "last", "who", "retry", "newer", "go"}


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

	def test_a_wish_is_for_the_shop_it_was_asked_from_and_an_editor_reads_who_gives_one(self):
		# A Medusa store that is two shops: the new wish names the channel of the shop on the page.
		two = [{"value": "sc_1", "label": "One (sc_1)"}, {"value": "sc_2", "label": "Two (sc_2)"}]
		for offered, ending in (
			(two, "&medusa_sales_channel=sc_2"),
			(two[1:], "external_instance=sender_store"),
		):
			with (
				patch.object(product_shops, "_channels_of", return_value=["sc_2"]),
				patch.object(delivery_setup, "channels_for_a_wish", return_value=offered),
			):
				answer = self.as_user(self.manager, delivery, self.product, self.surface)
			self.assertTrue(answer["change_wish"]["route"].endswith(ending), answer["change_wish"]["route"])
		told = "A PIM Manager can give it one."
		self.assertFalse(any(told in line for line in answer["lines"]))
		editor = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertTrue(any(line.endswith(told) for line in editor["lines"]))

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


class TestDeliveryForOneCountry(ShopsCase):
	"""Asked with the country of the market being prepared, the answer is for that destination: the
	shop's set-ups for that country and no other, and what the shop's hold really does."""

	BOX = "Hold New Products Until Delivery Is Set Up"

	def ask(self, country, user=None, product=None):
		return self.as_user(user or self.editor, delivery, product or self.product, self.surface, country)

	def really_held(self, product=None):
		"""What the send list itself does with a new listing of the product: the reason, or nothing."""
		return self.held(self.product_change(product or self.product)) or None

	def test_without_a_country_the_answer_is_as_it_always_was(self):
		self.hold()
		self.set_up(check=False)
		plain = self.as_user(self.editor, delivery, self.product, self.surface)
		self.assertEqual(set(plain), DELIVERY_KEYS)
		for nothing in (None, "", "   ", "No Such Country", 7):
			self.assertEqual(self.ask(nothing), plain)

	def test_a_checked_set_up_for_the_country_is_ready_and_the_answer_names_the_country(self):
		self.set_up(country=TOGO, choices=(("Standard Delivery", DELIVERY), ("Collect at the Shop", PICK_UP)))
		answer = self.ask(TOGO)
		self.assertEqual(set(answer), DELIVERY_KEYS | {"country"})
		self.assertEqual((answer["state"], answer["holds"], answer["who"]), ("ready", False, None))
		self.assertEqual(answer["country"], TOGO)
		self.assertEqual(answer["title"], "Delivery to Togo is set up for Sender Store")
		self.assertTrue(
			answer["lines"][0].startswith("Togo, the whole country. Delivery: Standard Delivery.")
		)
		self.assertFalse(any("Nothing waits" in line or "held" in line for line in answer["lines"]))

	def test_the_two_letter_code_names_the_country_too(self):
		self.set_up(country=TOGO)
		self.assertEqual(self.ask("tg")["country"], TOGO)
		self.assertEqual(self.ask("TG")["state"], "ready")

	def test_another_countrys_set_up_is_never_shown_as_this_ones(self):
		self.set_up(country=GHANA, choices=(("Accra Same Day", DELIVERY),))
		answer = self.ask(TOGO)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", False))
		self.assertEqual(answer["title"], "No delivery set-up for Togo at Sender Store yet")
		text = " ".join(answer["lines"])
		self.assertNotIn("Accra Same Day", text)
		self.assertNotIn("Ghana, the whole country", text)
		self.assertIn(
			"Nobody has written down what Sender Store offers for delivery in Togo.", answer["lines"]
		)
		self.assertIn("Its checked set-ups are for Ghana. They say nothing about Togo.", answer["lines"])
		# The same shop asked about Ghana shows Ghana's, and only Ghana's.
		ghana = self.ask(GHANA)
		self.assertEqual(ghana["state"], "ready")
		self.assertIn("Accra Same Day", ghana["lines"][0])

	def test_with_the_box_unticked_nothing_is_held_and_the_answer_says_which_box(self):
		self.set_up(country=GHANA)
		answer = self.ask(TOGO)
		self.assertFalse(answer["holds"])
		self.assertIn(
			f"Nothing waits for it: {self.BOX} is not ticked for this shop, so a new product goes there without a checked set-up for Togo.",
			answer["lines"],
		)
		# And that is what the send list does.
		self.assertIsNone(self.really_held())

	def test_a_shop_with_no_set_up_at_all_and_the_box_unticked_does_not_use_them(self):
		answer = self.ask(TOGO)
		self.assertEqual((answer["state"], answer["holds"]), ("off", False))
		self.assertEqual(answer["title"], "Delivery set-ups are not in use at Sender Store")
		self.assertEqual(answer["country"], TOGO)

	def test_with_the_box_ticked_and_nothing_checked_a_new_listing_is_held(self):
		self.hold()
		answer = self.ask(TOGO)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", True))
		self.assertTrue(
			any(
				line.startswith(
					"New products are held at this shop until one of its delivery set-ups is checked, for whichever country:"
				)
				for line in answer["lines"]
			)
		)
		self.assertEqual(self.really_held(), HELD_NO_DELIVERY_SETUP)
		# Once it waits, the answer says that it waits.
		self.assertEqual(self.ask(TOGO)["state"], "held")

	def test_with_the_box_ticked_another_countrys_set_up_lets_a_new_listing_through_and_the_answer_says_so(
		self,
	):
		# The shop has no market, so any checked set-up of the shop is enough for the hold. Nothing
		# is written for Togo: the answer does not pretend that the listing waits for it.
		self.hold()
		self.set_up(country=GHANA)
		answer = self.ask(TOGO)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", False))
		line = next(line for line in answer["lines"] if line.startswith("Nothing waits for it"))
		self.assertIn(f"though {self.BOX} is ticked for this shop", line)
		self.assertIn("any checked set-up of the shop is enough for the box", line)
		self.assertTrue(line.endswith("A new product goes there without a checked set-up for Togo."))
		self.assertIsNone(self.really_held())

	def test_the_hold_looks_at_the_country_of_the_shops_market_and_the_answer_says_so(self):
		self.hold()
		self.set_up(country=TOGO)
		with patch.object(delivery_setup, "countries_of", return_value=[GHANA]):
			togo = self.ask(TOGO)
			ghana = self.ask(GHANA)
			held = self.really_held()
		# Togo is set up, and a new listing waits all the same: the hold asks for Ghana's.
		self.assertEqual((togo["state"], togo["holds"]), ("ready", True))
		self.assertTrue(
			any(
				line.startswith(
					"New products are held at this shop until a delivery set-up for Ghana is checked:"
				)
				for line in togo["lines"]
			)
		)
		self.assertIn(
			"The hold looks at Ghana, the country of this shop's market. A set-up for Togo does not end it.",
			togo["lines"],
		)
		self.assertEqual((ghana["state"], ghana["holds"]), ("missing", True))
		self.assertFalse(any("does not end it" in line for line in ghana["lines"]))
		self.assertIn("Its checked set-ups are for Togo. They say nothing about Ghana.", ghana["lines"])
		self.assertEqual(held, HELD_NO_DELIVERY_SETUP)

	def test_a_market_whose_country_is_set_up_lets_through_what_another_country_lacks(self):
		self.hold()
		self.set_up(country=GHANA)
		with patch.object(delivery_setup, "countries_of", return_value=[GHANA]):
			answer = self.ask(TOGO)
			held = self.really_held()
		self.assertEqual((answer["state"], answer["holds"]), ("missing", False))
		line = next(line for line in answer["lines"] if line.startswith("Nothing waits for it"))
		self.assertIn(
			"the box looks at Ghana, the country of this shop's market, and a set-up for it is checked", line
		)
		self.assertIsNone(held)

	def test_a_set_up_for_the_country_that_nobody_checked_says_what_to_press(self):
		self.hold()
		name = self.set_up(country=TOGO, check=False)
		answer = self.ask(TOGO, self.manager)
		self.assertEqual((answer["state"], answer["holds"]), ("not_checked", True))
		self.assertEqual(answer["title"], "The delivery set-up for Togo at Sender Store is not checked yet")
		self.assertTrue(any("Nobody has checked it yet" in line for line in answer["lines"]))
		self.assertEqual(answer["fix"]["route"], f"/desk/bridge-delivery-set-up/{name}")

	def test_a_product_the_customer_collects_needs_a_pick_up_choice_in_that_country(self):
		self.hold()
		self.set_up(country=TOGO)
		self.wish(self.product, PICK_UP_ONLY)
		answer = self.ask(TOGO, self.manager)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", True))
		self.assertEqual(answer["title"], "No pick-up choice for Togo at Sender Store yet")
		self.assertTrue(
			any(
				"no checked set-up the hold looks at has a pick-up choice" in line for line in answer["lines"]
			)
		)
		self.assertEqual(answer["fix"]["label"], "Add a pick-up choice for Sender Store")

	def test_a_product_the_shop_has_is_never_held_and_the_answer_says_why(self):
		self.hold()
		make_mapping(self.store.name, MODEL, self.product, "7002", entity_type="product")
		answer = self.ask(TOGO)
		self.assertEqual((answer["state"], answer["holds"]), ("missing", False))
		self.assertIn(
			"Nothing waits for it: the shop already has this product, and a product the shop has is never held.",
			answer["lines"],
		)

	def test_the_new_set_up_is_started_for_the_country_asked_about(self):
		self.hold()
		answer = self.ask(TOGO, self.manager)
		self.assertTrue(answer["fix"]["route"].endswith("external_instance=sender_store&country=Togo"))
		self.assertIsNone(self.ask(TOGO)["fix"])

	def test_someone_who_may_not_read_the_product_learns_nothing_with_a_country_either(self):
		self.set_up(country=TOGO)
		nobody = self.ask(TOGO, self.seller)
		self.assertEqual((nobody["state"], nobody["lines"], nobody["shop"]), ("unknown", [], None))
		self.assertNotIn("country", nobody)

	def test_it_reads_only_with_a_country(self):
		self.hold()
		self.set_up(country=TOGO, check=False)
		before = {
			doctype: frappe.get_all(doctype, fields=["name", "modified"], order_by="name")
			for doctype in (SETUP, CHANGE, CONNECTION, "Bridge Product Delivery")
		}
		self.ask(TOGO, self.manager)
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

	def test_the_six_words_stay_and_the_others_stand_beside_them(self):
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
		# Whoever may say whether it arrived has the way to where that is said.
		self.assertEqual(line["go"]["address"], f"/desk/bridge-outgoing-change/{change}")
		self.assertIsNone(self.line(user=self.editor)["go"])

	def test_it_says_why_the_shop_did_not_take_it_and_whether_sending_again_helps(self):
		old = self.product_change(self.product)
		self.set(old, status=SENT, sent_on=add_to_date(now_datetime(), days=-1))
		change = self.product_change(self.product, extra={"again": 1})
		self.set(change, status=NEEDS_ATTENTION, last_error_code="unreachable", last_error="Gone (X).")
		line = self.line()
		self.assertIn("The shop did not answer", line["note"])
		self.assertIn("go on seeing what the shop had before", line["note"])
		self.assertTrue(line["retry"]["helps"])
		# A key that was refused is not the product's fault, nor a PIM Manager's to repair.
		self.set(change, last_error_code="http_401", last_error="No key.")
		line = self.line()
		self.assertIn("did not accept our key", line["note"])
		self.assertEqual((line["who"], line["retry"]["helps"]), ("A System Manager", False))
		# Whatever else the shop said is given in its own words.
		self.set(
			change, last_error_code="http_400", last_error="The store did not take the product (handle)."
		)
		line = self.line()
		self.assertIn("The store did not take the product (handle).", line["note"])
		self.assertEqual((line["who"], line["retry"]["helps"]), ("A PIM Manager", False))

	def test_a_change_that_is_tried_again_by_itself_says_when(self):
		change = self.product_change(self.product)
		self.set(change, status=WILL_RETRY, next_attempt_after=add_to_date(now_datetime(), minutes=5))
		line = self.line()
		self.assertEqual((line["stage"], line["who"]), ("queued", None))
		self.assertIn("It is tried again by itself, from ", line["note"])

	def test_what_a_shop_did_not_take_is_listed_for_whoever_may_send_it_again(self):
		change = self.product_change(self.product)
		self.set(change, status=NEEDS_ATTENTION, last_error_code="unreachable")

		def mine(user):
			rows = self.as_user(user, product_shops.stopped)
			return [row for row in rows if row["product"] == self.product]

		shop = self.line()["title"]
		self.assertEqual(mine(self.manager), [{"product": self.product, "shops": [shop], "unsure": []}])
		self.set(change, status=NOT_CONFIRMED)
		self.assertEqual(mine(self.manager), [{"product": self.product, "shops": [], "unsure": [shop]}])
		self.assertEqual(mine(self.editor), [])
		# A newer version stands above it: the old one is over.
		self.set(self.product_change(self.product, extra={"again": 1}), status=SENT, sent_on=now_datetime())
		self.assertEqual(mine(self.manager), [])

	def test_a_choice_the_shop_refused_stays_refused_however_often_the_product_is_saved(self):
		"""The page read the newest two hundred changes: a red one refused in spring looked taken once the
		product itself had been saved two hundred times."""
		red = self.product_change(self.product, business_key="product:red", extra={"red": 1})
		self.set(red, status=NEEDS_ATTENTION, creation="2001-01-01")
		saved = self.product_change(self.product)
		self.set(saved, status=SENT, sent_on=now_datetime())
		copies(CHANGE, saved, 201, unique=("idempotency_key",), creation="2001-01-02")
		self.assertEqual(self.line()["stage"], "failed")
		found = product_shops.changes(self.store.name, {MODEL: [self.product]})
		self.assertEqual([change.name for change in found], [saved, red])
		listed = self.as_user(self.manager, product_shops.stopped)
		self.assertIn(self.product, [row["product"] for row in listed])
		self.assertEqual(self.as_user(self.manager, try_again, self.product, self.store.name)["again"], 1)

	def test_what_is_over_does_not_hide_what_a_shop_did_not_take(self):
		"""An update that nobody is sure about keeps that word for good, also once a newer one arrived."""
		saw = self.model("Guided Saw").name
		over = self.product_change(saw)
		self.set(over, status=NOT_CONFIRMED, creation="2001-01-01")
		copies(CHANGE, over, 201, unique=("idempotency_key",))
		self.set(self.product_change(saw, extra={"again": 1}), status=SENT)
		self.set(self.product_change(self.product), status=NEEDS_ATTENTION)
		listed = [row["product"] for row in self.as_user(self.manager, product_shops.stopped)]
		self.assertIn(self.product, listed)
		self.assertNotIn(saw, listed)

	def test_the_list_names_a_shop_as_the_products_page_does_and_not_by_its_store(self):
		"""One store may hold two shops: My Work says the shop the product is listed for."""
		row = {"surfaces": [self.surface], "title": "Guided Store"}
		self.assertEqual(product_shops._names_here(self.product, row), ["Guided Store"])
		read = frappe.get_all

		def listed(doctype, *args, **kwargs):
			return [self.surface] if doctype == "PIM Listing" else read(doctype, *args, **kwargs)

		with patch.object(product_shops.frappe, "get_all", side_effect=listed):
			names = product_shops._names_here(self.product, row)
		self.assertEqual(names, ["Guided Shop"])

	def test_the_line_says_which_company_sells_in_each_shop(self):
		self.assertEqual(self.line()["sellers"], {})
		company = frappe.get_all("Company", pluck="name", limit=1)[0]
		frappe.db.set_value(CONNECTION, self.store.name, "order_company", company)
		self.assertEqual(self.line()["sellers"], {self.surface: [company]})

	def test_at_a_medusa_store_each_surface_has_its_company_and_the_sellers_beside_it(self):
		own = [frappe._dict(surface="shop", company="First"), frappe._dict(surface="other", company="Second")]
		beside = [
			frappe._dict(surface="shop", company="Second"),
			frappe._dict(surface="shop", company="First"),
		]
		with (
			patch.object(product_shops, "kind_of", return_value="medusa"),
			patch.object(product_shops.frappe, "get_all", return_value=own),
			patch.object(product_shops.sellers, "seller_lines", return_value=beside),
		):
			with patch.object(product_shops.sellers, "is_on", return_value=False):
				self.assertEqual(product_shops.sellers_of("x"), {"shop": ["First"], "other": ["Second"]})
			with patch.object(product_shops.sellers, "is_on", return_value=True):
				self.assertEqual(
					product_shops.sellers_of("x"), {"shop": ["First", "Second"], "other": ["Second"]}
				)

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

	def test_a_product_that_went_on_sale_by_itself_is_visible_without_a_reading(self):
		self.listed()
		sent = add_to_date(now_datetime(), hours=-3)
		self.set(self.product_change(self.product), status=SENT, sent_on=sent)
		arrival = frappe.get_doc(
			{
				"doctype": arrivals.RECORD,
				"title": "Guided Hammer",
				"external_instance": self.store.name,
				"product_model": self.product,
				"store_entity_type": "product",
				"external_id": "7001",
				"state": arrivals.WAITS,
				"looked_on": add_to_date(sent, minutes=5),
			}
		)
		arrival.flags.from_store_app = True
		arrival.insert(ignore_permissions=True)
		line = self.line()
		self.assertEqual(line["stage"], "seen")
		self.assertIn("Not on sale there yet", [step["note"] for step in line["stages"]])
		went = add_to_date(sent, hours=1)
		change = enqueue_change(
			external_instance=self.store.name,
			operation=arrivals.PUBLISH,
			business_key="publish:product:7001",
			payload={"path": "products/7001", "product": self.product},
			subject_doctype=MODEL,
			subject_name=self.product,
		)
		self.set(change["name"], status=SENT, sent_on=went)
		frappe.db.set_value(arrivals.RECORD, arrival.name, "state", arrivals.ON_SALE)
		line = self.line()
		self.assertEqual(line["stage"], "visible")
		self.assertEqual(set(self.states(line).values()), {"done"})
		self.assertTrue(line["stages"][-1]["note"].startswith("Put on sale on "), line["stages"])
		self.assertEqual(line["last"]["result"], "It went on sale there")
		# A price that goes later changes nothing of it, and is then the last thing the shop took.
		later = add_to_date(went, hours=1)
		self.set(self.product_change(self.product, {"name": "Second"}), status=SENT, sent_on=later)
		line = self.line()
		self.assertEqual((line["stage"], line["last"]["on"]), ("visible", str(later)))
		# Whoever hides it at the shop afterwards is known from the next reading, which counts before it.
		make_mapping(self.store.name, MODEL, self.product, "7001", entity_type="product")
		row = frappe.get_doc(
			{
				"doctype": "Bridge Store Product",
				"title": "Guided Hammer",
				"external_instance": self.store.name,
				"store_id": "7001",
				"kind": "Simple",
				"store_status": "draft",
				"last_seen_on": add_to_date(later, minutes=5),
			}
		)
		row.flags.from_import = True
		row.insert(ignore_permissions=True)
		self.assertEqual(self.line()["stage"], "seen")
		# Something was sent after that reading: nobody knows, so the older day on sale is not said again.
		last = self.product_change(self.product, {"name": "Third"})
		self.set(last, status=SENT, sent_on=add_to_date(later, minutes=9))
		self.assertEqual(self.line()["stage"], "accepted")

	def test_after_a_stop_what_was_found_before_it_is_over_until_a_person_publishes_it_again(self):
		self.listed()
		sent = add_to_date(now_datetime(), hours=-6)
		self.set(self.product_change(self.product), status=SENT, sent_on=sent)
		make_mapping(self.store.name, MODEL, self.product, "7001", entity_type="product")
		arrival = frappe.get_doc(
			{
				"doctype": arrivals.RECORD,
				"title": "Guided Hammer",
				"external_instance": self.store.name,
				"product_model": self.product,
				"store_entity_type": "product",
				"external_id": "7001",
				"state": arrivals.ON_SALE,
				"looked_on": add_to_date(sent, minutes=5),
			}
		)
		arrival.flags.from_store_app = True
		arrival.insert(ignore_permissions=True)
		self.assertEqual(self.line()["stage"], "visible")
		off = add_to_date(sent, hours=1)
		stop = enqueue_change(
			external_instance=self.store.name,
			operation="catalogue.product.stop",
			business_key="stop:product:7001",
			payload={"path": "products/7001", "product": self.product},
			subject_doctype=MODEL,
			subject_name=self.product,
		)["name"]
		# The PIM allowed it again before the stop went: the shop was told nothing, so nothing is over.
		self.set(stop, status=SENT, sent_on=off, nothing_told="Nothing was changed at the store.")
		line = self.line()
		self.assertEqual(line["stage"], "visible")
		self.assertNotIn("taken off sale", line["note"] or "")
		# It went, and the product is sold again since then, with a newer version the shop took.
		frappe.db.set_value(CHANGE, stop, "nothing_told", None)
		later = add_to_date(off, hours=1)
		self.set(self.product_change(self.product, {"name": "Second"}), status=SENT, sent_on=later)
		line = self.line()
		self.assertEqual((line["stage"], self.states(line)["visible"]), ("seen", "open"))
		self.assertTrue(line["stages"][-1]["note"].startswith("Taken off sale on "), line["stages"])
		self.assertIn("publish it at the shop", line["note"])
		# A reading found it published by a person: that also counts after a version that went later still.
		row = frappe.get_doc(
			{
				"doctype": "Bridge Store Product",
				"title": "Guided Hammer",
				"external_instance": self.store.name,
				"store_id": "7001",
				"kind": "Simple",
				"store_status": "publish",
				"last_seen_on": add_to_date(later, minutes=5),
			}
		)
		row.flags.from_import = True
		row.insert(ignore_permissions=True)
		line = self.line()
		self.assertEqual(line["stage"], "visible")
		self.assertNotIn("publish it at the shop", line["note"] or "")
		last = self.product_change(self.product, {"name": "Third"})
		self.set(last, status=SENT, sent_on=add_to_date(later, minutes=9))
		self.assertNotIn("publish it at the shop", self.line()["note"] or "")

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
