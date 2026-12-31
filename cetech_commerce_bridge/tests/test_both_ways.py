# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order that goes both ways: a part is collected and the rest is delivered (both_ways.py).

Asked as sales staff, a storekeeper and accounts, from the draft Sales Order to both parts gone, either part
first. No shop is reached: the stand-ins of the order and Delivery Engine tests answer. Sales Orders and
Delivery Notes are ERPNext's own.
"""

import json

import frappe
from cetech_pim.tests.factories import make_item, make_mapping, make_model, make_sku
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note
from erpnext.selling.doctype.sales_order.sales_order import make_sales_invoice as make_invoice_of_the_order
from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

from cetech_commerce_bridge import both_ways, collection, simple
from cetech_commerce_bridge.dispatch import SETTINGS, board
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.sending.worker import process_change
from cetech_commerce_bridge.tests import erp
from cetech_commerce_bridge.tests.test_collection import as_user, engine_says
from cetech_commerce_bridge.tests.test_delivery import line_record
from cetech_commerce_bridge.tests.test_guided_orders import GuidedCase
from cetech_commerce_bridge.tests.test_orders import CONNECTION, order
from cetech_commerce_bridge.woocommerce import delivery
from cetech_commerce_bridge.woocommerce.orders import MADE, make_sales_order

COLLECTED_NOTE = "Make the Delivery Note for what they collect"
PLACE = "Ring Road Shop (Ring Road Central, Accra)"
COLLECTED = f"The customer collects 1 of Hand Pump at {PLACE}."
WAYS = [
	{"id": 1, "method_id": "delivery_engine_selected_offer", "method_title": "Next day", "total": "0.00"},
	{"id": 2, "method_id": "delivery_engine_selected_offer", "method_title": "Pickup", "total": "0.00"},
]


def line(name, product, choice, quantity=1, **extra):
	"""A line of the shop's order that costs 10.00 a piece, with the Delivery Engine's record of how it goes."""
	said = line_record(choice, product_id=product) if choice else {}
	return {
		"name": name,
		"product_id": product,
		"variation_id": 0,
		"quantity": quantity,
		"total": f"{quantity * 10}.00",
		"sku": f"SHOP-{product}",
		"meta_data": [{"id": 21, "key": delivery.LINE_SNAPSHOT, "value": json.dumps(said)}],
		**extra,
	}


ROPE = line("Progress Rope", 950, "delivery", 4)
PUMP = line("Hand Pump", 951, "store_pickup")


class BothWaysCase(GuidedCase):
	def setUp(self):
		super().setUp()
		family = frappe.db.get_value("PIM Product Model", {"product_name": "Progress Rope"}, "product_family")
		self.pump = make_item("BOTH-PUMP", item_name="Hand Pump", is_stock_item=0).name
		model = make_model("both_pump", "Hand Pump", family, no_manufacturer_model=1).name
		make_sku(model, self.pump)
		make_mapping(self.store, "PIM Product Model", model, "951", entity_type="product")

	def both(self, number, lines=(ROPE, PUMP), submit=True, **extra):
		"""An order of which the rope is delivered and the pump collected. Returns its Sales Order."""
		extra.setdefault("meta_data", engine_says("delivery", "store_pickup"))
		extra.setdefault("shipping", {"first_name": "Ama", "address_1": "1 Made-up Street", "city": "Accra"})
		total = sum(float(one["total"]) for one in lines) + float(extra.get("shipping_total", 0))
		self.read(order(number, total=f"{total:.2f}", lines=list(lines), shipping_lines=WAYS, **extra))
		self.assertEqual(make_sales_order(self.name(number)), MADE)
		sales_order = frappe.get_doc("Sales Order", self.kept(number).sales_order)
		if submit:
			sales_order.submit()
		return sales_order

	def pack(self, sales_order, press, user=None):
		def make():
			note = press(sales_order.name)
			if note.is_new():
				note.insert()
			return note

		return as_user(user or self.keeper, make)

	def goods(self, note):
		return [(row.item_code, row.qty) for row in note.items]

	def buttons(self, card):
		return [(button["action"], button["label"]) for button in card["buttons"]]

	def shelf(self, sales_order, rope, pump):
		"""Both are goods that ERPNext keeps count of, and this is what the books have."""
		for row in sales_order.items:
			frappe.db.set_value("Item", row.item_code, "is_stock_item", 1)
			held = rope if row.item_code == self.rope else pump
			erp.stock(row.item_code, row.warehouse, held, row.qty)


class TestWhichProductGoesWhichWay(BothWaysCase):
	def test_the_draft_sales_order_names_it_on_each_line_and_in_a_comment(self):
		draft = self.both(9101, submit=False)
		self.assertEqual(
			[(row.item_code, row.additional_notes) for row in draft.items],
			[
				(self.rope, "It is delivered to the customer."),
				(self.pump, f"The customer collects it at {PLACE}."),
			],
		)
		said = " ".join(
			frappe.get_all(
				"Comment",
				filters={"reference_doctype": "Sales Order", "reference_name": draft.name},
				pluck="content",
			)
		)
		self.assertIn("This order goes both ways.", said)
		self.assertIn(COLLECTED, said)
		self.assertIn("To be delivered: 4 of Progress Rope.", said)
		# Whoever checks the draft reads it before anything is promised.
		card = self.path(9101)["next"]
		self.assertIn("This order goes both ways.", card["tip"])
		self.assertIn(COLLECTED, card["tip"])
		on_form = self.on_form(self.sales, "Sales Order", draft.name)
		self.assertEqual(
			on_form["next"]["why"], "It is a draft made from the shop's order. Check it, then submit it."
		)
		self.assertEqual(on_form["where_to"]["way"], "Standard Delivery")
		# Said once: over the form where the card is about something else.
		self.assertIsNone(on_form["where_to"]["collected"])
		draft.submit()
		frappe.db.set_value(
			"Bridge Store Order", self.name(9101), {"payment_problem": 1, "problem": "The amounts differ."}
		)
		on_form = self.on_form(self.lead, "Sales Order", draft.name)
		self.assertEqual(on_form["next"]["title"], "Check the payment")
		self.assertEqual(on_form["where_to"]["collected"], COLLECTED)

	def test_an_order_that_goes_one_way_is_none_of_these(self):
		draft = self.kept_order(9102, meta_data=engine_says("store_pickup"))
		self.assertIsNone(both_ways.of_order(self.kept(9102)))
		self.assertFalse(draft.items[0].additional_notes)
		self.assertIsNone(
			both_ways.of_order(frappe._dict(self.kept(9102).as_dict(), store_record="not a store_pickup"))
		)
		self.assertIsNone(both_ways.of_order(None))

	def test_rows_that_a_person_moved_or_replaced_are_still_known(self):
		draft = self.both(9103, submit=False)
		draft.items.reverse()
		for index, row in enumerate(draft.items, start=1):
			row.idx = index
		draft.save()
		both = both_ways.of_order(self.kept(9103))
		self.assertEqual(
			{row.item_code: row.way for row in both.rows}, {self.pump: "collect", self.rope: "deliver"}
		)
		# Another Item in the pump's place: it goes by its place in the order, as the shop's line stood.
		draft.items.reverse()
		for index, row in enumerate(draft.items, start=1):
			row.idx = index
		other = make_item("BOTH-OTHER", item_name="Other Pump", is_stock_item=0).name
		draft.items[1].update({"item_code": other, "item_name": "Other Pump"})
		draft.save()
		both = both_ways.of_order(self.kept(9103))
		self.assertTrue(both.told)
		self.assertEqual(
			{row.item_code: row.way for row in both.rows}, {self.rope: "deliver", other: "collect"}
		)

	def test_one_product_bought_both_ways_goes_by_the_order_of_its_rows(self):
		collected = line("Progress Rope", 950, "store_pickup", 2)
		self.both(9104, (collected, ROPE))
		both = both_ways.of_order(self.kept(9104))
		self.assertEqual([(row.qty, row.way) for row in both.rows], [(2, "collect"), (4, "deliver")])

	def test_nothing_is_guessed_where_a_line_cannot_be_matched(self):
		draft = self.both(9105, submit=False)
		other = make_item("BOTH-ADDED", item_name="Added By Hand", is_stock_item=0).name
		draft.append(
			"items",
			{**draft.items[0].as_dict(no_default_fields=True), "item_code": other, "item_name": other},
		)
		draft.save()
		draft.submit()
		self.assertFalse(both_ways.of_order(self.kept(9105)).told)
		found = self.path(9105)
		self.assertIn("are not kept apart here", found["next"]["tip"])
		self.assertIn(COLLECTED, found["next"]["tip"])
		self.assertEqual(found["kind_words"], "A part is delivered, and the customer collects the rest")
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(9105)
		self.assertIn("are not kept apart here", str(refused.exception))
		# ERPNext's Delivery Note then holds everything, as before, and a person sees to it.
		self.assertEqual(len(self.pack(draft, both_ways.pack_delivered).items), 3)

	def test_a_part_that_a_person_took_off_the_order_has_no_steps(self):
		draft = self.both(9106, submit=False)
		draft.items = draft.items[1:]
		draft.items[0].idx = 1
		draft.save()
		draft.submit()
		found = self.path(9106)
		self.assertEqual(
			[step["key"] for step in found["steps"]],
			["order", "sales_order", "ready", "handed_over", "invoiced"],
		)
		self.assertEqual(self.first(found)["label"], "Ready to Collect")
		self.pack(draft, both_ways.pack_collected).submit()
		self.assertEqual(self.path(9106)["next"]["title"], "Handed over")


class TestTheDeliveredPartFirst(BothWaysCase):
	def test_a_storekeeper_is_led_through_both_parts(self):
		sales_order = self.both(9201)
		found = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual(found["kind_words"], "A part is delivered, and the customer collects the rest")
		card = found["next"]
		self.assertEqual(card["title"], "Pack the part that is delivered")
		self.assertIn("To be delivered: 4 of Progress Rope.", card["why"])
		# The goods that stay out of the parcel are named once, on the card beside it.
		self.assertIn("Leave out what the customer collects.", card["tip"])
		self.assertNotIn(COLLECTED, card["tip"])
		self.assertEqual(self.buttons(card), [("make_note", "Make its Delivery Note")])
		self.assertEqual(card["buttons"][0]["part"], "cetech_commerce_bridge.both_ways.pack_delivered")
		[second] = found["also"]
		self.assertEqual(second["title"], "Get the part that the customer collects ready")
		self.assertIn(COLLECTED, second["why"])
		self.assertEqual(
			self.buttons(second),
			[("ready_to_collect", "Ready to Collect"), ("make_note", COLLECTED_NOTE)],
		)
		self.assertEqual(second["buttons"][1]["part"], "cetech_commerce_bridge.both_ways.pack_collected")
		self.assertIn("packed and set aside: 1 of Hand Pump?", second["buttons"][0]["confirm"])
		self.assertEqual(
			[(step["key"], step["label"], step["state"]) for step in found["steps"]],
			[
				("order", "Order from the shop", "done"),
				("sales_order", "Sales Order checked", "done"),
				("packed", "Packed, to deliver", "todo"),
				("sent", "Sent out", "todo"),
				("ready", "Set aside, to collect", "todo"),
				("handed_over", "Handed over", "todo"),
				("invoiced", "Invoiced", "todo"),
			],
		)

		self.assertEqual(self.steps(found)["packed"]["note"], "To do: you do this next")
		self.assertEqual(self.steps(self.path(9201))["packed"]["state"], "here")

		# Its Delivery Note holds the rope alone, and says what is not in the parcel.
		note = self.pack(sales_order, both_ways.pack_delivered)
		self.assertEqual(self.goods(note), [(self.rope, 4)])
		self.assertIn(f"{COLLECTED} They are not in this parcel.", note.instructions)
		self.assertIn("Store order 9201.", note.instructions)
		# Pressed again, the draft that was begun is opened.
		self.assertEqual(self.pack(sales_order, both_ways.pack_delivered).name, note.name)
		on_note = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertEqual(on_note["next"]["title"], "Send out the part that is delivered")
		self.assertEqual(self.buttons(on_note["next"]), [("submit_here", "Send it out")])
		self.assertIn(COLLECTED, on_note["next"]["tip"])
		self.assertEqual(on_note["also"], [])
		self.assertIsNone(on_note["where_to"]["collected"])
		self.assertIn("Accra", on_note["where_to"]["place"])
		self.assertNotIn("Ring Road", on_note["where_to"]["place"])
		note.submit()
		# On the Delivery Note that has left, the other part is next, and the address stays the parcel's.
		gone = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertEqual(gone["next"]["title"], "Get the part that the customer collects ready")
		self.assertEqual(gone["also"], [])
		self.assertIn("Accra", gone["where_to"]["place"])
		self.assertNotIn("Ring Road", gone["where_to"]["place"])

		# The parcel has left. What is left is to set the pump aside, and nobody is told to pack the rest.
		found = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual(found["next"]["title"], "Get the part that the customer collects ready")
		self.assertEqual(self.buttons(found["next"])[0], ("ready_to_collect", "Ready to Collect"))
		self.assertIsNone(found["next"]["tip"])
		self.assertEqual(found["also"], [])
		states = {step["key"]: step["state"] for step in found["steps"]}
		self.assertEqual(
			(states["packed"], states["sent"], states["ready"], states["handed_over"]),
			("done", "done", "todo", "todo"),
		)
		as_user(self.keeper, collection.ready_to_collect, sales_order=sales_order.name)
		found = self.path(9201)
		self.assertEqual(found["next"]["title"], "Waiting to be collected")
		self.assertIn(f"{COLLECTED} Ready to collect since", found["next"]["why"])
		self.assertEqual(found["queue"]["key"], "collect")
		self.assertEqual([row.name for row in collection.waiting()], [self.name(9201)])

		handed = self.pack(sales_order, both_ways.pack_collected)
		self.assertEqual(self.goods(handed), [(self.pump, 1)])
		self.assertIn("goods that the customer collects", handed.instructions)
		on_note = self.on_form(self.keeper, "Delivery Note", handed.name)
		self.assertEqual(self.buttons(on_note["next"])[0], ("submit_here", "Hand it over"))
		self.assertEqual(
			(on_note["where_to"]["way"], on_note["where_to"]["place"]),
			("The customer collects these goods", PLACE),
		)
		self.assertTrue(self.steps(on_note)["handed_over"]["shown"])
		handed.submit()
		found = self.path(9201)
		self.assertEqual(found["next"]["title"], "Sent out and handed over")
		self.assertEqual(frappe.db.get_value("Sales Order", sales_order.name, "per_delivered"), 100)
		self.assertEqual(collection.waiting(), [])
		self.assertTrue(
			any(
				"sent out what is delivered" in said or "What is delivered was sent out" in said
				for said in found["did"]
			)
		)
		self.assertTrue(any("what the customer collects" in said.lower() for said in found["did"][-1:]))

	def test_what_is_done_is_not_made_again(self):
		sales_order = self.both(9202)
		self.pack(sales_order, both_ways.pack_delivered).submit()
		with self.assertRaises(frappe.ValidationError) as refused:
			self.pack(sales_order, both_ways.pack_delivered)
		self.assertIn("Nothing is left to do here", str(refused.exception))

	def test_a_sales_managers_own_press_makes_them_one_after_the_other(self):
		frappe.db.set_value(CONNECTION, self.connection, "keep_delivery_details", 1)
		sales_order = self.both(9203)
		first = frappe.get_doc("Delivery Note", delivery.make_delivery_note(self.name(9203))["name"])
		self.assertEqual(self.goods(first), [(self.rope, 4)])
		self.assertFalse(delivery.make_delivery_note(self.name(9203))["made"])
		first.submit()
		second = frappe.get_doc("Delivery Note", delivery.make_delivery_note(self.name(9203))["name"])
		self.assertEqual(self.goods(second), [(self.pump, 1)])
		self.assertEqual(second.items[0].against_sales_order, sales_order.name)


class TestTheCustomerComesFirst(BothWaysCase):
	def test_the_collected_part_is_handed_over_before_the_parcel_leaves(self):
		sales_order = self.both(9301)
		self.press(9301)
		found = self.path(9301)
		self.assertEqual(found["next"]["title"], "Pack the part that is delivered")
		[second] = found["also"]
		self.assertEqual(second["title"], "Waiting to be collected")
		self.assertEqual(
			self.buttons(second),
			[("make_note", COLLECTED_NOTE), ("not_ready_after_all", "Not Ready After All")],
		)
		handed = self.pack(sales_order, both_ways.pack_collected)
		# Somebody has begun it, so it leads.
		self.assertEqual(self.buttons(self.path(9301, self.keeper)["next"])[0], ("open", "Hand it over"))
		handed.submit()
		found = self.path(9301)
		self.assertEqual(found["next"]["title"], "Pack the part that is delivered")
		self.assertIsNone(found["next"]["tip"])
		self.assertEqual(found["also"], [])
		self.assertEqual(collection.waiting(), [])
		self.assertEqual(found["queue"]["key"], "deliver")
		with self.assertRaises(frappe.ValidationError) as refused:
			as_user(self.sales, collection.not_ready_after_all, self.name(9301))
		self.assertIn("already has what they collect", str(refused.exception))
		self.pack(sales_order, both_ways.pack_delivered).submit()
		self.assertEqual(self.path(9301)["next"]["title"], "Sent out and handed over")

	def test_handed_over_without_a_press_cannot_be_made_ready_afterwards(self):
		sales_order = self.both(9302)
		self.pack(sales_order, both_ways.pack_collected).submit()
		with self.assertRaises(frappe.ValidationError) as refused:
			self.press(9302)
		self.assertIn("already has what they collect", str(refused.exception))
		self.assertEqual(
			self.steps(self.path(9302))["ready"]["note"], "Done: handed over without Ready to Collect"
		)


class TestTheDeliveryNoteOnScreen(BothWaysCase):
	def test_a_new_one_says_which_part_is_on_it(self):
		sales_order = self.both(9401)
		rope, pump = (row.name for row in sales_order.items)
		ask = lambda *rows: self.on_form(  # noqa: E731
			self.keeper, "Delivery Note", None, sales_order=sales_order.name, rows=json.dumps(rows)
		)
		delivered, collected, whole = ask(rope), ask(pump), ask(rope, pump)
		self.assertIn("It holds what is delivered: 4 of Progress Rope.", delivered["next"]["why"])
		self.assertIn(COLLECTED, delivered["next"]["tip"])
		self.assertIn("It holds what the customer collects: 1 of Hand Pump.", collected["next"]["why"])
		self.assertEqual(collected["where_to"]["place"], PLACE)
		self.assertIn("goods of both parts", whole["next"]["tip"])
		self.assertIn(COLLECTED, whole["next"]["tip"])
		for found in (delivered, collected, whole):
			self.assertEqual(self.buttons(found["next"]), [("save_here", "Save the draft Delivery Note")])
		# One thing is done here: the other part is on the Sales Order.
		self.assertEqual(delivered["also"], [])

	def test_one_that_holds_everything_says_what_to_take_out(self):
		sales_order = self.both(9402)
		note = self.pack(sales_order, make_delivery_note)
		self.assertEqual(len(note.items), 2)
		found = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertIn(f"Delivery Note {note.name} holds goods of both parts.", found["next"]["tip"])
		self.assertIn(COLLECTED, found["next"]["tip"])
		note.submit()
		self.assertEqual(self.path(9402)["next"]["title"], "Sent out and handed over")


class TestTheShelf(BothWaysCase):
	def test_what_is_collected_is_missing_and_the_parcel_goes_all_the_same(self):
		sales_order = self.both(9501)
		self.shelf(sales_order, rope=4, pump=0)
		found = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual(found["next"]["title"], "Pack the part that is delivered")
		self.assertEqual(self.buttons(found["next"]), [("make_note", "Make its Delivery Note")])
		[second] = found["also"]
		self.assertEqual(second["title"], "The goods are not on the shelf")
		self.assertIn("Hand Pump", second["why"])
		self.assertNotIn("Progress Rope", second["why"])

	def test_what_is_delivered_is_missing_and_the_collected_part_leads(self):
		sales_order = self.both(9502)
		self.shelf(sales_order, rope=0, pump=1)
		found = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual(found["next"]["title"], "Get the part that the customer collects ready")
		[second] = found["also"]
		self.assertEqual(second["title"], "The goods are not on the shelf")
		self.assertIn("Progress Rope", second["why"])

	def test_of_the_delivered_part_what_is_there_goes_first(self):
		sales_order = self.both(9503)
		self.shelf(sales_order, rope=3, pump=1)
		card = self.on_form(self.keeper, "Sales Order", sales_order.name)["next"]
		self.assertEqual(card["title"], "Get the part that the customer collects ready")
		self.shelf(sales_order, rope=3, pump=0)
		card = self.on_form(self.keeper, "Sales Order", sales_order.name)["next"]
		send = next(button for button in card["buttons"] if button["action"] == "make_note")
		self.assertEqual(send["label"], "Send what is there")
		self.assertIn("3 of Progress Rope", send["does"])
		self.assertEqual(send["part"], "cetech_commerce_bridge.both_ways.pack_delivered")
		note = as_user(self.keeper, both_ways.pack_delivered, sales_order.name)
		self.assertEqual(self.goods(note), [(self.rope, 3)])


class TestTheLists(BothWaysCase):
	def rows(self, key, user=None):
		groups = as_user(user or self.keeper, simple.home)["groups"]
		return next((group["rows"] for group in groups if group["key"] == key), [])

	def test_the_storekeepers_first_page_names_both_parts(self):
		sales_order = self.both(9601)
		[row] = self.rows("pack")
		self.assertEqual(row["title"], "Order 9601: pack it in two parts")
		self.assertIn("to deliver: 4 of Progress Rope (Standard Delivery)", row["line"])
		self.assertIn("the customer collects 1 of Hand Pump", row["line"])
		note = self.pack(sales_order, both_ways.pack_delivered)
		# The parcel waits to be sent, and the pump is still to set aside: both are on the page.
		[row] = self.rows("pack")
		self.assertEqual(row["title"], "Order 9601: set aside what the customer collects")
		[hand] = self.rows("hand")
		self.assertEqual((hand["title"], hand["name"]), ("Order 9601: send it out", note.name))
		note.submit()
		self.assertEqual(self.rows("hand"), [])
		self.press(9601)
		[row] = self.rows("pack")
		self.assertEqual(row["title"], "Order 9601: make the Delivery Note for the hand-over")
		handed = self.pack(sales_order, both_ways.pack_collected)
		self.assertEqual(self.rows("pack"), [])
		[hand] = self.rows("hand")
		self.assertEqual((hand["title"], hand["name"]), ("Order 9601: hand it over", handed.name))
		self.assertIn("ready to collect", hand["line"])

	def test_goods_that_are_not_there_are_named_and_the_other_part_is_offered(self):
		sales_order = self.both(9602)
		self.shelf(sales_order, rope=4, pump=0)
		[row] = self.rows("pack")
		self.assertEqual(row["title"], "Order 9602: pack the part that is delivered")
		self.assertIn("not on the shelf: Hand Pump", row["line"])
		self.shelf(sales_order, rope=0, pump=0)
		[row] = self.rows("pack")
		self.assertEqual(row["title"], "Order 9602: its goods are not on the shelf")

	def test_the_orders_page_says_it_beside_each_product_and_gives_both_places(self):
		self.both(9603)
		page = as_user(self.lead, simple.order, self.name(9603))
		self.assertEqual(
			[row["way"] for row in page["lines"]], ["It is delivered", "The customer collects it"]
		)
		self.assertEqual(page["delivery"]["collected"], COLLECTED)
		self.assertNotIn("Ring Road", page["delivery"]["where"])


class TestOurOwnRiders(BothWaysCase):
	def test_they_get_the_parcel_and_never_what_is_collected(self):
		sales_order = self.both(9701)
		as_user(self.keeper, collection.ready_to_collect, sales_order=sales_order.name)
		parcel, taken = (
			self.pack(sales_order, press) for press in (both_ways.pack_delivered, both_ways.pack_collected)
		)
		for note in (parcel, taken):
			note.submit()
		settings = frappe.get_single(SETTINGS).update({"company": sales_order.company, "packed_from": None})
		on_the_board = {row["delivery_note"] for row in board.packed(settings)}
		self.assertIn(parcel.name, on_the_board)
		self.assertNotIn(taken.name, on_the_board)


class TestTheDeliveryEngineIsTold(BothWaysCase):
	def test_each_delivery_note_moves_its_own_part_only(self):
		frappe.db.set_value(CONNECTION, self.connection, "tell_engine_progress", 1)
		self.engine.add(9701, 91)
		self.engine.add(9701, 92, choice="store_pickup")
		sales_order = self.both(9701)
		self.press(9701)
		self.pack(sales_order, both_ways.pack_collected).submit()
		for change in self.engine_changes():
			process_change(change.name, commit=False)
		self.assertEqual(
			(self.engine.shipments[92]["status"], self.engine.shipments[91]["status"]),
			("collected", "awaiting_fulfilment"),
		)
		self.pack(sales_order, both_ways.pack_delivered).submit()
		targets = [json.loads(change.payload)["target"] for change in self.engine_changes()]
		self.assertEqual(targets, ["ready_for_collection", "collected", "processing"])
		self.send_all()
		self.assertEqual(
			(self.engine.shipments[92]["status"], self.engine.shipments[91]["status"]),
			("collected", "processing"),
		)


class TestTheDeliveryFee(BothWaysCase):
	"""40.00 of rope is delivered for a fee of 25.00, and 10.00 of pump is collected."""

	def setUp(self):
		super().setUp()
		account = erp.account("Bridge Delivery", "Chargeable")
		frappe.db.set_value(CONNECTION, self.connection, "delivery_account", account)

	def test_it_stays_with_what_is_delivered_whichever_part_is_first(self):
		for number, presses, totals in (
			(9801, (both_ways.pack_delivered, both_ways.pack_collected), (65, 10)),
			(9802, (both_ways.pack_collected, both_ways.pack_delivered), (10, 65)),
		):
			sales_order = self.both(number, shipping_total="25.00")
			notes = [self.pack(sales_order, press) for press in presses]
			for note in notes:
				note.submit()
			self.assertEqual(tuple(note.grand_total for note in notes), totals)
			bills = [make_sales_invoice(note.name) for note in notes]
			for bill in bills:
				bill.insert()
				bill.submit()
			self.assertEqual(tuple(bill.grand_total for bill in bills), totals)

	def test_a_customer_who_pays_in_cash_pays_each_part_as_it_comes(self):
		# The whole 75.00 stood on both parts, so a customer could be asked for it twice.
		sales_order = self.both(
			9805,
			shipping_total="25.00",
			payment_method="cod",
			payment_method_title="Cash on delivery",
			transaction_id="",
			date_paid=None,
			date_paid_gmt=None,
			meta_data=engine_says("delivery", "store_pickup"),
		)
		order = self.kept(9805)
		whole, parcel, collected = (simple._money(amount, order.currency) for amount in (75, 65, 10))
		self.assertIn(
			f"Not paid yet: {whole} for the whole order.",
			self.on_form(self.keeper, "Sales Order", sales_order.name)["next"]["why"],
		)
		self.assertIn(
			f"not paid yet: {whole} for the whole order",
			next(row["line"] for row in self.home_rows("pack") if row["name"] == sales_order.name),
		)
		for press, amount in ((both_ways.pack_delivered, parcel), (both_ways.pack_collected, collected)):
			note = self.pack(sales_order, press)
			self.assertIn(f"Collect {amount} from the customer with these goods.", note.instructions)
			self.assertNotIn("Cash on delivery: collect", note.instructions)
			form = self.on_form(self.keeper, "Delivery Note", note.name)
			self.assertIn(
				f"Not paid yet: collect {amount} from the customer with these goods. {whole} is open",
				form["next"]["why"],
			)
			row = next(row for row in self.home_rows("hand") if row["name"] == note.name)
			self.assertIn(f"not paid yet: collect {amount}", row["line"])
			note.submit()
		self.assertIn(f"{whole} was to be collected", self.path(9805)["next"]["why"])

	def home_rows(self, key):
		groups = as_user(self.keeper, simple.home)["groups"]
		return next((group["rows"] for group in groups if group["key"] == key), [])

	def test_a_part_of_the_parcel_carries_its_part_of_it(self):
		sales_order = self.both(9803, shipping_total="25.00")
		first = self.pack(sales_order, both_ways.pack_delivered)
		first.items[0].qty = 1
		first.save()
		self.assertEqual(first.grand_total, 16.25)
		first.submit()
		self.assertEqual(self.pack(sales_order, both_ways.pack_delivered).grand_total, 48.75)

	def test_goods_that_were_collected_bring_none_of_it_back(self):
		sales_order = self.both(9804, shipping_total="25.00")
		bill = make_invoice_of_the_order(sales_order.name)
		bill.insert()
		bill.submit()
		self.assertEqual(bill.grand_total, 75)
		for item, total in ((self.pump, -10), (self.rope, -65)):
			credit = make_return_doc("Sales Invoice", bill.name)
			credit.items = [row for row in credit.items if row.item_code == item]
			credit.insert()
			self.assertEqual(credit.grand_total, total)
			credit.submit()


class TestAccounts(BothWaysCase):
	def test_each_part_gets_its_invoice_and_the_payment_is_booked_as_ever(self):
		self.payments_on()
		sales_order = self.both(9801, payment_method="paystack")
		payment = self.kept(9801).payment_entry
		self.assertTrue(payment)
		found = self.on_form(self.accounts, "Payment Entry", payment)
		self.assertEqual(self.first(found)["label"], "Book the payment")
		as_user(self.accounts, lambda: frappe.get_doc("Payment Entry", payment).submit())
		first = self.pack(sales_order, both_ways.pack_delivered)
		first.submit()
		self.invoice_of(first)
		found = self.path(9801)
		self.assertEqual(found["next"]["title"], "Get the part that the customer collects ready")
		second = self.pack(sales_order, both_ways.pack_collected)
		second.submit()
		self.invoice_of(second)
		# Both parts are gone; the shop is not told by itself (test_completed_at_the_shop.py).
		frappe.db.set_value("Bridge Store Order", {"order_number": "9801"}, "store_status", "completed")
		found = self.path(9801)
		self.assertEqual(
			{step["key"]: step["state"] for step in found["steps"]},
			dict.fromkeys(
				("order", "sales_order", "payment", "packed", "sent", "ready", "handed_over", "invoiced"),
				"done",
			),
		)
		self.assertEqual(
			(found["next"]["title"], found["next"]["tone"]), ("Sent out and handed over", "green")
		)
