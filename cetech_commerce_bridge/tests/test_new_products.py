# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A customer asks for a product that is new to us (new_products.py; customer_requests.py, rule 13):
from their words to the product, to its stock item, and on to buying."""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import (
	make_attribute,
	make_family,
	make_group,
	make_item,
	make_model,
	make_option,
	make_sku,
	make_user,
)
from frappe.utils import add_days, format_date, nowdate

from cetech_commerce_bridge import customer_requests as requests
from cetech_commerce_bridge import hooks, new_products
from cetech_commerce_bridge.customer_requests import ON_REQUEST, REQUEST, WAITS_FOR_PRODUCT
from cetech_commerce_bridge.guided import requests as guided
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_customer_requests import SECOND, SECOND_ABBR, RequestsCase, as_user

WORDS = "A kettle that whistles"
PIM_ROLES = ("PIM Editor",)


class NewProductCase(RequestsCase):
	def setUp(self):
		super().setUp()
		self.editor = make_user("ask.product.editor@example.test", *PIM_ROLES)
		# Requests that other work left on the site are put aside; each test is rolled back.
		frappe.db.sql(
			f"update `tab{REQUEST}` set status = %s where status = %s", (requests.CLOSED, WAITS_FOR_PRODUCT)
		)
		group = make_group("ask_new_group", "New details")
		self.colour = make_attribute("ask_new_colour", "New colour", group.name, "Select")
		self.colours = {
			name: make_option(self.colour.name, name.lower().replace(" ", "_"), name).name
			for name in ("Red", "Blue", "One size")
		}
		self.family = make_family(
			"ask_new_family",
			"New kettles",
			[{"attribute": self.colour.name, "variant_dimension": 1}],
		)

	def new(self, words=WORDS, **values):
		return self.ask(item=None, asked_for=words, **values)

	def product(self, code="ask_new_kettle", name="Whistling Kettle"):
		return make_model(code, name, self.family.name)

	def version(self, product, item, colour=None):
		values = [{"attribute": self.colour.name, "value_option": self.colours[colour]}] if colour else []
		return make_sku(product.name, make_item(item, item_name=item.title()).name, variant_values=values)

	def added(self, product, doc):
		as_user(self.editor, new_products.added, product.name, doc.name)

	def task(self, doc, user):
		return as_user(user, guided.next_task, self.again(doc))


class TestWhatWaits(NewProductCase):
	def test_the_same_words_are_one_line_and_no_customer_is_named(self):
		soon = add_days(nowdate(), 3)
		first = self.new(quantity=2, needed_by=add_days(nowdate(), 9))
		self.new(
			"  a KETTLE that\n whistles ",
			quantity=3,
			customer_name="Kofi Boateng",
			phone="0244",
			needed_by=soon,
		)
		other = self.new("A blue rope", quantity=1)
		self.ask(quantity=1)
		rows = as_user(self.editor, new_products.waiting)
		self.assertEqual([row["key"] for row in rows], [first.name, other.name])
		self.assertEqual(rows[0]["words"], WORDS)
		self.assertIn("2 customers want 5 in all", rows[0]["line"])
		self.assertIn(self.shop, rows[0]["line"])
		self.assertEqual(rows[0]["mark"], "Needed by " + format_date(soon, "d MMM yyyy"))
		self.assertIn("1 customer wants 1", rows[1]["line"])
		self.assertEqual(rows[1]["mark"], "")
		for word in ("Ama", "Mensah", "Kofi", "0200000000", "0244"):
			self.assertNotIn(word, str(rows))

	def test_the_request_is_linked_only_for_who_may_open_it(self):
		doc = self.new()
		self.assertEqual(as_user(self.editor, new_products.waiting)[0]["go"], "")
		self.editor.add_roles("Sales User")
		self.assertEqual(
			as_user(self.editor, new_products.waiting)[0]["go"], "/desk/store-home/request/" + doc.name
		)

	def test_somebody_kept_to_one_company_sees_that_company_s_only(self):
		mine = self.new()
		self.new("A blue rope", company=SECOND, warehouse=f"Medusa Other - {SECOND_ABBR}")
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": self.editor.name,
				"allow": "Company",
				"for_value": erp.COMPANY,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		self.assertEqual([row["key"] for row in as_user(self.editor, new_products.waiting)], [mine.name])

	def test_a_line_an_online_shop_added_up_counts_its_customers(self):
		doc = frappe.get_doc(
			{
				"doctype": REQUEST,
				"asked_for": WORDS,
				"quantity": 7,
				"company": erp.COMPANY,
				"warehouse": self.shop,
				"customers": 5,
				"request_id": "line-new",
			}
		)
		doc.flags.from_the_door = True
		doc.insert(ignore_permissions=True)
		self.new(quantity=1)
		self.assertIn("6 customers want 8 in all", new_products.waiting()[0]["line"])


class TestAdded(NewProductCase):
	def test_every_request_in_the_same_words_names_the_product(self):
		first, second = self.new(), self.new(WORDS.upper(), customer_name="Kofi Boateng")
		other = self.new("A blue rope")
		product = self.product()
		self.added(product, first)
		self.assertEqual(
			[self.again(doc).new_product for doc in (first, second, other)],
			[product.name, product.name, None],
		)
		self.assertIn("Whistling Kettle", self.words(second))
		self.assertEqual([row["key"] for row in new_products.waiting()], [other.name])
		# Once more, for the same product: nothing happens twice.
		self.added(product, second)
		self.assertEqual(self.words(second).count("Whistling Kettle"), 1)

	def test_what_was_added_a_moment_ago_is_not_added_twice(self):
		doc = self.new()
		self.added(self.product(), doc)
		another = self.product("ask_new_kettle_two", "Another Kettle")
		with self.assertRaises(frappe.ValidationError) as refused:
			self.added(another, doc)
		self.assertIn("Somebody has added this product already: Whistling Kettle", str(refused.exception))
		self.assertEqual(
			self.again(doc).new_product,
			frappe.db.get_value("PIM Product Model", {"product_name": "Whistling Kettle"}),
		)

	def test_a_request_that_waits_no_more_is_refused_in_words(self):
		product = self.product()
		doc = self.new()
		as_user(self.seller, requests.close_without_goods, doc.name, "Bought it elsewhere")
		for key, said in (
			(doc.name, "Closed without goods"),
			("ASK-NONE", "is not here any more"),
			("", "is not here"),
		):
			with self.assertRaises(frappe.ValidationError) as refused:
				as_user(self.editor, new_products.added, product.name, key)
			self.assertIn(said, str(refused.exception))

	def test_a_later_request_in_the_same_words_joins_while_they_still_wait(self):
		product = self.product()
		self.added(product, self.new())
		later = self.new(" a kettle  that whistles", customer_name="Esi Owusu")
		self.assertEqual(later.new_product, product.name)
		self.assertIn("Another customer asked in the same words", self.words(later))
		# Once the first ones are with buying, words alone are no proof any more.
		self.version(product, "ASK-KETTLE")
		new_products.go_on(product.name, commit=False)
		self.assertIsNone(self.new(customer_name="Yaw Darko").new_product)

	def test_what_the_rules_set_cannot_be_typed(self):
		product = self.product()
		doc = self.new(new_product=product.name)
		self.assertIsNone(doc.new_product)
		doc.new_product = product.name
		as_user(self.seller, doc.save)
		self.assertIsNone(self.again(doc).new_product)

	def test_other_words_and_another_product_let_it_wait_again(self):
		doc = self.new()
		product = self.product()
		self.added(product, doc)
		doc = self.again(doc)
		doc.asked_for = WORDS + " "
		as_user(self.seller, doc.save)
		self.assertEqual(self.again(doc).new_product, product.name, "a space changes nothing")
		doc = self.again(doc)
		doc.asked_for = "A blue rope"
		as_user(self.seller, doc.save)
		self.assertIsNone(self.again(doc).new_product)

		second = self.new("A red bucket")
		self.added(product, second)
		self.assertIn(
			"new_products.another_product", str([row for row in self.task(second, self.seller)["also"]])
		)
		as_user(self.seller, new_products.another_product, second.name)
		self.assertIsNone(self.again(second).new_product)
		self.assertIn("is not what the customer asked for", self.words(second))
		with self.assertRaises(frappe.PermissionError):
			as_user(self.editor, new_products.another_product, second.name)

	def test_a_product_that_is_deleted_lets_its_requests_wait_again(self):
		doc = self.new()
		product = self.product()
		self.added(product, doc)
		frappe.delete_doc("PIM Product Model", product.name, ignore_permissions=True)
		self.assertIsNone(self.again(doc).new_product)
		self.assertEqual([row["key"] for row in new_products.waiting()], [doc.name])


class TestItGoesOnByItself(NewProductCase):
	def test_the_stock_item_goes_on_every_request_and_they_share_one_draft(self):
		first, second = self.new(quantity=2), self.new(quantity=3, customer_name="Kofi Boateng")
		product = self.product()
		self.added(product, first)
		self.assertEqual(new_products.go_on(product.name, commit=False), [], "it has no stock item yet")
		with patch("frappe.enqueue") as soon:
			self.version(product, "ASK-KETTLE")
		self.assertIn(
			"cetech_commerce_bridge.new_products.go_on",
			[call.args[0] for call in soon.call_args_list if call.args],
		)
		self.assertEqual(new_products.look_at_all(commit=False), [first.name, second.name])
		first, second = self.again(first), self.again(second)
		self.assertEqual((first.item, first.status), ("ASK-KETTLE", ON_REQUEST))
		self.assertEqual(first.material_request, second.material_request)
		self.assertEqual(self.rows(first.material_request), [("ASK-KETTLE", self.shop, 5)])
		self.assertIn("has its stock item now: ASK-KETTLE", self.words(first))
		self.assertEqual(new_products.look_at_all(commit=False), [], "nothing is asked for twice")

	def test_a_product_the_pim_has_already_goes_on_too(self):
		doc = self.new()
		product = self.product()
		self.version(product, "ASK-KETTLE")
		erp.stock("ASK-KETTLE", self.shop, 5)
		self.added(product, doc)
		new_products.go_on(product.name, commit=False)
		self.assertEqual(self.again(doc).status, requests.IN_STOCK)

	def test_with_versions_a_person_chooses(self):
		doc = self.new()
		product = self.product()
		self.added(product, doc)
		self.version(product, "ASK-KETTLE-RED", "Red")
		# One colour so far is no proof that the customer wants that colour.
		self.assertEqual(new_products.go_on(product.name, commit=False), [])
		self.version(product, "ASK-KETTLE-BLUE", "Blue")
		task = self.task(doc, self.seller)
		self.assertEqual((task["key"], task["state"], task["mine"]), ("choose_version", "blocked", True))
		self.assertEqual(task["queue"], "again", "the product is there: nothing waits for it to be added")
		self.assertEqual(
			[row["item"] for row in task["action"]["versions"]], ["ASK-KETTLE-RED", "ASK-KETTLE-BLUE"]
		)
		self.assertIn("ASK-KETTLE-RED", task["action"]["versions"][0]["label"])
		as_user(self.seller, guided.choose_item, doc.name, "ASK-KETTLE-BLUE")
		self.assertEqual((self.again(doc).item, self.again(doc).status), ("ASK-KETTLE-BLUE", ON_REQUEST))

	def test_with_one_version_a_person_says_that_it_is_the_one(self):
		first, second = self.new(), self.new(customer_name="Kofi Boateng")
		product = self.product()
		self.added(product, first)
		self.version(product, "ASK-KETTLE-RED", "Red")
		self.assertEqual(new_products.go_on(product.name, commit=False), [], "they may want another colour")
		task = self.task(first, self.seller)
		self.assertEqual((task["key"], task["mine"]), ("choose_version", True))
		self.assertEqual(task["title"], "Is Red what the customer wants?")
		self.assertNotIn("versions", task["action"], "one press, and nothing to choose from a list")
		as_user(self.seller, guided.take_item, first.name)
		self.assertEqual((self.again(first).item, self.again(first).status), ("ASK-KETTLE-RED", ON_REQUEST))
		# Another version came while the page stood open: that press is refused, and the page has both now.
		self.version(product, "ASK-KETTLE-BLUE", "Blue")
		with self.assertRaises(frappe.ValidationError):
			as_user(self.seller, guided.take_item, second.name)
		self.assertEqual(len(self.task(second, self.seller)["action"]["versions"]), 2)

	def test_a_version_called_one_size_leaves_nothing_to_say(self):
		"""Seen on staging: the request waited for a person to say that "One size" is the one they want."""
		product = self.product()
		doc = self.new()
		self.added(product, doc)
		self.version(product, "ASK-KETTLE-ONE", "One size")
		self.assertEqual(new_products.go_on(product.name, commit=False), [doc.name])
		self.assertEqual(frappe.db.get_value(REQUEST, doc.name, "item"), "ASK-KETTLE-ONE")

	def test_what_erpnext_refuses_is_said_once_and_the_others_go_on(self):
		refused = self.new(
			uom="Box" if frappe.db.exists("UOM", "Box") else frappe.get_all("UOM", limit=1)[0].name
		)
		fine = self.new(customer_name="Kofi Boateng")
		product = self.product()
		self.added(product, fine)
		self.version(product, "ASK-KETTLE")
		if self.again(refused).uom == frappe.db.get_value("Item", "ASK-KETTLE", "stock_uom"):
			self.skipTest("this site counts everything in one unit")
		self.assertEqual(new_products.go_on(product.name, commit=False), [fine.name])
		new_products.go_on(product.name, commit=False)
		self.assertEqual(self.again(refused).status, WAITS_FOR_PRODUCT)
		self.assertEqual(self.words(refused).count("could not take the Item"), 1)
		# The person who presses reads ERPNext's or our own words.
		with self.assertRaises(frappe.ValidationError) as why:
			as_user(self.seller, guided.take_item, refused.name)
		self.assertIn("is not counted in", str(why.exception))

	def test_an_item_that_is_switched_off_or_a_version_that_is_not_used_does_not_go_on(self):
		doc = self.new()
		product = self.product()
		self.added(product, doc)
		sku = self.version(product, "ASK-KETTLE")
		frappe.db.set_value("Item", "ASK-KETTLE", "disabled", 1)
		self.assertEqual(new_products.how_it_stands(product.name)["state"], "needs_item")
		frappe.db.set_value("Item", "ASK-KETTLE", "disabled", 0)
		frappe.db.set_value("PIM SKU", sku.name, "enabled", 0)
		self.assertEqual(new_products.how_it_stands(product.name)["state"], "needs_item")

	def test_saving_a_version_is_never_stopped(self):
		product = self.product()
		with patch.object(new_products, "_go_on_soon", side_effect=RuntimeError("queue is down")):
			self.added_without_queue = self.new()
			frappe.db.set_value(REQUEST, self.added_without_queue.name, "new_product", product.name)
			self.assertTrue(self.version(product, "ASK-KETTLE").name)


class TestWhatThePimIsTold(NewProductCase):
	def test_the_page_of_the_product_says_what_happens_next(self):
		product = self.product()
		self.assertIsNone(new_products.of_product(product.name))
		doc = self.new()
		self.added(product, doc)
		told = as_user(self.editor, new_products.of_product, product.name)
		self.assertEqual((told["state"], told["line"], told["go"]), ("needs_item", "1 customer wants 2", ""))
		self.assertIn("Step 2", told["why"])
		self.version(product, "ASK-KETTLE")
		told = as_user(self.editor, new_products.of_product, product.name)
		self.assertEqual(told["state"], "goes_on")
		self.assertIn("ASK-KETTLE", told["why"])
		new_products.go_on(product.name, commit=False)
		told = as_user(self.seller, new_products.of_product, product.name)
		self.assertEqual((told["state"], told["go"]), ("goes_on", "/desk/store-home/request/" + doc.name))
		self.assertIn("It is with buying now", told["why"])
		self.assertEqual(as_user(self.editor, new_products.goods_here, [product.name]), [])
		# One came of the two that the customer wants: nobody is rung, and the photos can be taken.
		erp.stock("ASK-KETTLE", self.shop, 1)
		told = as_user(self.editor, new_products.of_product, product.name)
		self.assertEqual(told["state"], "goods_here")
		self.assertEqual(told["why"], f"There are goods at {self.shop} now.")
		self.assertEqual(
			as_user(self.editor, new_products.goods_here, [product.name, "PIM-NONE"]), [product.name]
		)
		erp.stock("ASK-KETTLE", self.shop, 5)
		requests.mark_arrived("ASK-KETTLE", self.shop)
		told = as_user(self.editor, new_products.of_product, product.name)
		self.assertEqual((told["state"], told["why"]), ("goods_here", f"The goods are at {self.shop}."))
		self.assertEqual(as_user(self.editor, new_products.goods_here, [product.name]), [product.name])
		as_user(self.seller, requests.close_without_goods, doc.name, "Bought it elsewhere")
		self.assertIsNone(new_products.of_product(product.name))

	def test_the_versions_are_chosen_on_the_request_by_who_may_open_it(self):
		product = self.product()
		doc = self.new()
		self.added(product, doc)
		self.version(product, "ASK-KETTLE-RED", "Red")
		told = as_user(self.seller, new_products.of_product, product.name)
		self.assertEqual((told["state"], told["label"]), ("choose", "Say it on the request"))
		self.assertIn("It has one version, Red.", told["why"])
		self.version(product, "ASK-KETTLE-BLUE", "Blue")
		told = as_user(self.seller, new_products.of_product, product.name)
		self.assertEqual((told["state"], told["label"]), ("choose", "Choose the version on the request"))
		told = as_user(self.editor, new_products.of_product, product.name)
		self.assertEqual((told["go"], told["label"]), ("", ""))

	def test_goods_that_came_before_anybody_said_which_version_are_told_of(self):
		"""Seen on staging: the goods stood in the shop, and My Work went on naming Step 2 because one
		request had not said yet which version its customer wants."""
		product = self.product()
		doc = self.new()
		self.added(product, doc)
		self.version(product, "ASK-KETTLE-RED", "Red")
		self.version(product, "ASK-KETTLE-BLUE", "Blue")
		self.assertEqual(as_user(self.editor, new_products.goods_here, [product.name]), [])
		erp.stock("ASK-KETTLE-BLUE", self.shop, 1)
		told = as_user(self.seller, new_products.of_product, product.name)
		self.assertEqual((told["state"], told["label"]), ("goods_here", "Choose the version on the request"))
		self.assertTrue(told["why"].startswith(f"There are goods at {self.shop} now. It has versions"))
		self.assertEqual(as_user(self.editor, new_products.goods_here, [product.name]), [product.name])
		# No version can be bought any more: its stock item comes first, whatever still stands there.
		frappe.db.set_value("PIM SKU", {"product_model": product.name}, "enabled", 0)
		self.assertEqual(as_user(self.editor, new_products.goods_here, [product.name]), [])
		self.assertEqual(new_products.of_product(product.name)["state"], "needs_item")

	def test_the_hooks_and_the_round_are_wired(self):
		self.assertEqual(hooks.pim_products_asked_for, ["cetech_commerce_bridge.new_products.waiting"])
		self.assertEqual(hooks.pim_product_asked_for, ["cetech_commerce_bridge.new_products.of_product"])
		self.assertEqual(hooks.pim_product_added_for, ["cetech_commerce_bridge.new_products.added"])
		self.assertIn(
			"cetech_commerce_bridge.new_products.look_at_all", hooks.scheduler_events["cron"]["* * * * *"]
		)


class TestThePageOfTheRequest(NewProductCase):
	def test_whoever_adds_products_is_led_to_the_page_that_adds_it(self):
		first, second = self.new(), self.new(customer_name="Kofi Boateng")
		self.seller.add_roles("PIM Editor")
		task = self.task(second, self.seller)
		self.assertEqual((task["title"], task["mine"], task["queue"]), ("Add this product", True, "product"))
		self.assertEqual(task["action"]["href"], "/desk/pim-home/add/asked/" + first.name)
		self.assertEqual([row["kind"] for row in task["also"]], ["item"])

	def test_everybody_else_reads_who_has_it_and_may_still_choose_an_item(self):
		doc = self.new()
		task = self.task(doc, self.seller)
		self.assertEqual((task["state"], task["mine"], task["action"]), ("waiting", False, None))
		self.assertIn("Somebody who adds products", task["who"])
		self.assertEqual([row["label"] for row in task["also"]], ["We sell it already: choose its Item"])
		# A storekeeper who did not write it down has no way out to press.
		self.assertEqual(self.task(doc, self.keeper)["also"], [])

	def test_while_the_product_is_added_each_reads_their_own_part(self):
		doc = self.new()
		product = self.product()
		self.added(product, doc)
		task = self.task(doc, self.seller)
		# Whoever spoke with the customer reads which product it is, and has a press where it is wrong.
		self.assertEqual((task["title"], task["mine"]), ("Whistling Kettle is being added", False))
		self.assertIsNone(task["action"])
		self.assertEqual([row["label"] for row in task["also"]], ["It is another product"])
		self.seller.add_roles("PIM Editor")
		task = self.task(doc, self.seller)
		self.assertEqual(task["title"], "Give Whistling Kettle its stock item")
		self.assertEqual(task["action"]["href"], f"/desk/pim-home/product/{product.name}/step-2")
		page = as_user(self.seller, guided.request, doc.name)
		[checked] = [step for step in page["steps"] if step["key"] == "checked"]
		self.assertEqual(checked["note"], "Blocked: the product has no stock item yet")

	def test_the_stock_item_can_be_taken_without_waiting_for_the_round(self):
		doc = self.new()
		product = self.product()
		self.added(product, doc)
		with self.assertRaises(frappe.ValidationError):
			as_user(self.seller, guided.take_item, doc.name)
		self.version(product, "ASK-KETTLE")
		task = self.task(doc, self.seller)
		self.assertEqual((task["key"], task["state"], task["mine"]), ("take_item", "here", True))
		self.assertFalse(self.task(doc, self.keeper)["mine"])
		page = as_user(self.seller, guided.take_item, doc.name)
		self.assertEqual(self.again(doc).item, "ASK-KETTLE")
		self.assertEqual(page["next"]["key"], "request_draft")
		# Pressed once more a moment later: nothing goes on twice.
		as_user(self.seller, guided.take_item, doc.name)
		self.assertEqual(self.rows(self.again(doc).material_request), [("ASK-KETTLE", self.shop, 2)])
