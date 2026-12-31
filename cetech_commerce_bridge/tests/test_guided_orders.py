# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order from paid to handed over, as each person is guided through it (guided/orders.py).

One function decides an order's steps and the next task of the person who looks; the list on Orders
and Shops, the order's page and the line on ERPNext's forms all ask it. So these tests ask it as a
sales person, a storekeeper and accounts, for an order the customer collects and one that is
delivered. No shop is reached: the stand-ins of the order tests answer. Sales Orders, Delivery Notes
and Payment Entries are ERPNext's own.
"""

from unittest.mock import patch

import frappe
from cetech_pim.tests.factories import make_user
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

from cetech_commerce_bridge import collection, dispatch, simple, wording
from cetech_commerce_bridge.guided import addresses, invoices
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.tests.many import copies
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, CollectCase, as_user
from cetech_commerce_bridge.tests.test_orders import CONNECTION
from cetech_commerce_bridge.tests.test_payments import cash_account
from cetech_commerce_bridge.woocommerce.orders import ORDER

KEYS = {
	"name",
	"sales_order",
	"number",
	"shop",
	"company",
	"kind",
	"kind_words",
	"phase",
	"customer",
	"total",
	"where_to",
	"steps",
	"did",
	"next",
	"also",
	"others",
	"asks",
	"back",
	"queue",
}


def submit(doctype, name):
	"""Submitted as from its form. ERPNext keeps who did it in the record of the document's changes,
	which a test leaves out unless it asks."""
	doc = frappe.get_doc(doctype, name)
	doc.docstatus = 1
	doc.save(ignore_version=False)
	return doc


class GuidedCase(CollectCase):
	def setUp(self):
		super().setUp()
		self.keeper = make_user("guided.keeper@example.test", "Stock User")
		self.accounts = make_user("guided.accounts@example.test", "Accounts User")
		self.lead = make_user("guided.lead@example.test", "Sales Manager")

	def payments_on(self):
		"""The shop's connection makes draft Payment Entries for what was paid by Paystack (ADR-0010)."""
		connection = frappe.get_doc(CONNECTION, self.connection)
		connection.make_payment_entries = 1
		connection.set("payment_accounts", [])
		connection.append("payment_accounts", {"payment_method": "paystack", "account": cash_account()})
		connection.save(ignore_permissions=True)

	def path(self, number, user=None):
		return as_user(user or self.sales, lambda: guided.path(self.kept(number)))

	def on_form(self, user, doctype, name, **more):
		return as_user(user, guided.for_document, doctype, name, **more)

	def steps(self, found):
		return {step["key"]: step for step in found["steps"]}

	def states(self, found):
		return [(step["key"], step["state"]) for step in found["steps"]]

	def first(self, found):
		return found["next"]["buttons"][0]

	def draft_note(self, sales_order, user=None):
		def make():
			note = make_delivery_note(sales_order.name)
			note.insert()
			return note

		return as_user(user or self.keeper, make)

	def invoice_of(self, note):
		"""Accounts write and book the customer's invoice of a Delivery Note."""

		def write():
			invoice = invoices.invoice_for(note.name)
			invoice.insert()
			return submit("Sales Invoice", invoice.name)

		return as_user(self.accounts, write)


class TestAnOrderTheCustomerCollects(GuidedCase):
	def test_each_person_has_one_next_action_from_the_draft_to_the_hand_over(self):
		self.payments_on()
		draft = self.kept_order(7101, payment_method="paystack")

		# The draft Sales Order: sales staff check it and submit it; a storekeeper waits.
		found = self.path(7101)
		self.assertEqual(set(found), KEYS)
		self.assertEqual(
			(found["kind"], found["number"], found["name"]), ("collect", "7101", self.name(7101))
		)
		self.assertEqual(
			self.states(found),
			[
				("order", "done"),
				("sales_order", "here"),
				("payment", "todo"),
				("ready", "todo"),
				("handed_over", "todo"),
				("invoiced", "todo"),
			],
		)
		button = self.first(found)
		self.assertEqual(
			(button["action"], button["label"], button["doctype"], button["name"]),
			("open", "Check and submit the Sales Order", "Sales Order", draft.name),
		)
		self.assertTrue(button["does"])
		self.assertEqual(
			found["queue"], {"key": "submit", "label": "Sales Orders to check", "route": "orders/submit"}
		)
		on_form = self.on_form(self.sales, "Sales Order", draft.name)
		self.assertEqual(
			(self.first(on_form)["action"], self.first(on_form)["label"]),
			("submit_here", "Submit the Sales Order"),
		)
		self.assertTrue(self.steps(on_form)["sales_order"]["shown"])
		self.assertEqual(on_form["back"]["label"], "Back to order 7101")
		waits = self.on_form(self.keeper, "Sales Order", draft.name)
		self.assertEqual(waits["next"]["buttons"], [])
		self.assertEqual(waits["next"]["who"], "Someone with the Sales User role does this.")
		self.assertEqual(self.steps(waits)["sales_order"]["state"], "waiting")
		self.assertIn("Sales User", self.steps(waits)["sales_order"]["note"])
		# Somebody who may not read the store order is told no customer, no total and no way into it.
		self.assertEqual((waits["name"], waits["customer"], waits["total"]), (None, None, None))
		self.assertIsNone(self.steps(waits)["order"]["record"])

		# Submitted: the payment waits for accounts, the goods for whoever packs. Neither waits for the other.
		draft.submit()
		payment = self.kept(7101).payment_entry
		self.assertTrue(payment)
		found = self.path(7101)
		self.assertEqual(
			self.states(found),
			[
				("order", "done"),
				("sales_order", "done"),
				("payment", "waiting"),
				("ready", "here"),
				("handed_over", "todo"),
				("invoiced", "todo"),
			],
		)
		self.assertEqual(
			(self.first(found)["action"], self.first(found)["label"]),
			("ready_to_collect", "Ready to Collect"),
		)
		self.assertIn("packed and set aside", self.first(found)["does"])
		self.assertEqual(found["also"], [])
		self.assertTrue(any("Accounts" in line for line in found["others"]))

		books = self.on_form(self.accounts, "Payment Entry", payment)
		self.assertEqual(
			(self.first(books)["action"], self.first(books)["label"]), ("submit_here", "Book the payment")
		)
		self.assertEqual(len(books["next"]["buttons"]), 1)
		self.assertEqual(
			(self.steps(books)["payment"]["state"], self.steps(books)["payment"]["shown"]), ("here", True)
		)
		self.assertEqual(self.steps(books)["payment"]["note"], "You are here: its draft waits for you")
		self.assertEqual((books["name"], books["customer"], books["total"]), (None, None, None))
		self.assertEqual(books["back"]["label"], "Back to the Sales Order")

		# Whoever packs it says that it is set aside, as whoever sells it may (D79 point 7). A storekeeper
		# may not read the store order, so the page has its Sales Order to press by, and no name.
		packs = self.on_form(self.keeper, "Sales Order", draft.name)
		self.assertEqual(
			[(button["action"], button["label"]) for button in packs["next"]["buttons"]],
			[("ready_to_collect", "Ready to Collect"), ("make_note", "Make its Delivery Note")],
		)
		self.assertEqual((packs["name"], packs["sales_order"]), (None, draft.name))
		self.assertEqual(packs["next"]["title"], "Get it ready to collect")

		# Accounts book the payment; a storekeeper packs; sales staff say the goods are set aside.
		as_user(self.accounts, submit, "Payment Entry", payment)
		unsaved = self.on_form(self.keeper, "Delivery Note", None, sales_order=draft.name)
		self.assertEqual(
			(self.first(unsaved)["action"], self.first(unsaved)["label"]),
			("save_here", "Save the draft Delivery Note"),
		)
		note = self.draft_note(draft)
		self.press(7101)
		found = self.path(7101)
		self.assertEqual(
			self.states(found),
			[
				("order", "done"),
				("sales_order", "done"),
				("payment", "done"),
				("ready", "done"),
				("handed_over", "here"),
				("invoiced", "todo"),
			],
		)
		# The draft that is there is the one to hand over: no second Delivery Note is offered.
		button = self.first(found)
		self.assertEqual(
			(button["action"], button["label"], button["doctype"], button["name"]),
			("open", "Hand it over", "Delivery Note", note.name),
		)
		self.assertEqual(found["queue"]["key"], "collect")
		# What the card says about collecting stays, and the draft is said beside it.
		self.assertIn("Ready to collect since", found["next"]["why"])
		self.assertEqual(
			found["next"]["tip"], "Its Delivery Note is made as a draft. Submit it when the goods go."
		)
		self.assertTrue(any("marked it ready to collect" in line for line in found["did"]))
		self.assertTrue(any("booked the payment on" in line for line in found["did"]))
		hands = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertEqual(
			(self.first(hands)["action"], self.first(hands)["label"]), ("submit_here", "Hand it over")
		)
		self.assertIn("once", self.first(hands)["does"])
		self.assertTrue(self.steps(hands)["handed_over"]["shown"])

		# Handed over, once: nothing is left to press for them, and accounts write the invoice.
		as_user(self.keeper, submit, "Delivery Note", note.name)
		for user in (self.sales, self.lead, self.keeper):
			found = self.path(7101, user)
			self.assertEqual(self.states(found)[-2:], [("handed_over", "done"), ("invoiced", "waiting")])
			self.assertEqual(found["next"]["buttons"], [], user.name)
		self.invoice_of(note)
		for user in (self.sales, self.lead):
			found = self.path(7101, user)
			self.assertEqual({state for _key, state in self.states(found)}, {"done"}, user.name)
			# This shop is not told by itself (test_completed_at_the_shop.py): that is all there is to press.
			self.assertEqual(self.first(found)["label"], "Open this order in the shop", user.name)
		frappe.db.set_value(ORDER, self.name(7101), "store_status", "completed")
		self.assertEqual(self.path(7101, self.sales)["next"]["buttons"], [])
		self.assertEqual(self.on_form(self.keeper, "Delivery Note", note.name)["next"]["buttons"], [])
		self.assertTrue(any("handed it over on" in line for line in found["did"]))
		# Every step says where it stands in words.
		self.assertTrue(all(step["note"].startswith("Done") for step in found["steps"]))

	def test_a_refused_hand_over_leaves_the_order_waiting_with_the_same_next_action(self):
		sales_order = self.pick_up(7102)
		self.press(7102)
		note = self.draft_note(sales_order)
		before = self.path(7102)
		# Accounts read the Delivery Note and may not submit it: ERPNext refuses, and nothing is booked.
		with self.assertRaises(frappe.PermissionError):
			as_user(self.accounts, submit, "Delivery Note", note.name)
		self.assertEqual(frappe.db.get_value("Delivery Note", note.name, "docstatus"), 0)
		self.assertEqual(self.on_form(self.accounts, "Delivery Note", note.name)["next"]["buttons"], [])
		after = self.path(7102)
		self.assertEqual(self.states(after), self.states(before))
		self.assertEqual(self.steps(after)["handed_over"]["state"], "here")
		self.assertEqual((self.first(after)["label"], self.first(after)["name"]), ("Hand it over", note.name))
		self.assertFalse(any("handed it over" in line for line in after["did"]))
		self.assertEqual(after["queue"]["key"], "collect")

	def test_handing_over_twice_is_not_offered(self):
		sales_order = self.pick_up(7103)
		self.press(7103)
		self.deliver(sales_order)
		found = self.path(7103)
		self.assertEqual(found["next"]["buttons"], [])
		self.assertEqual(self.steps(found)["handed_over"]["state"], "done")
		self.assertEqual(len([line for line in found["did"] if "handed" in line]), 1)

	def test_an_order_handed_over_without_the_press_says_so(self):
		sales_order = self.pick_up(7104)
		self.deliver(sales_order)
		ready = self.steps(self.path(7104))["ready"]
		self.assertEqual(
			(ready["state"], ready["note"]), ("done", "Done: handed over without Ready to Collect")
		)


class TestAnOrderThatIsDelivered(GuidedCase):
	def test_it_is_packed_then_sent_out_and_has_no_payment_step_where_none_is_made(self):
		draft = self.kept_order(7201, shipping_lines=FLAT_RATE)
		found = self.path(7201)
		self.assertEqual(found["kind"], "deliver")
		self.assertEqual(
			[key for key, _state in self.states(found)],
			["order", "sales_order", "packed", "sent", "invoiced"],
		)
		draft.submit()
		found = self.path(7201)
		self.assertEqual(self.steps(found)["packed"]["state"], "here")
		self.assertEqual(self.first(found)["label"], "Make its Delivery Note")
		self.assertEqual(found["next"]["work"], "stock")
		self.assertEqual(found["queue"]["key"], "deliver")
		packs = self.on_form(self.keeper, "Sales Order", draft.name)
		self.assertEqual(self.first(packs)["action"], "make_note")
		self.assertEqual(packs["next"]["why"], "Pack the goods. Then make its Delivery Note.")
		# Ready to Collect is not offered for it, to anybody.
		for user in (self.sales, self.lead):
			actions = [button["action"] for button in self.path(7201, user)["next"]["buttons"]]
			self.assertNotIn("ready_to_collect", actions, user.name)

		note = self.draft_note(draft)
		found = self.path(7201)
		self.assertEqual(
			(self.steps(found)["packed"]["state"], self.steps(found)["sent"]["state"]), ("done", "here")
		)
		self.assertEqual((self.first(found)["label"], self.first(found)["name"]), ("Send it out", note.name))
		sends = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertEqual(
			(self.first(sends)["action"], self.first(sends)["label"]), ("submit_here", "Send it out")
		)
		self.assertTrue(self.steps(sends)["packed"]["shown"])

		as_user(self.keeper, submit, "Delivery Note", note.name)
		found = self.path(7201)
		self.assertEqual(
			self.states(found),
			[
				("order", "done"),
				("sales_order", "done"),
				("packed", "done"),
				("sent", "done"),
				("invoiced", "waiting"),
			],
		)
		# Nothing names its Delivery Note on a run or a Shipment, so no step claims that it arrived.
		self.assertNotIn("arrived", self.steps(found))
		self.assertTrue(any("sent it out on" in line for line in found["did"]))

	def test_what_a_rider_says_at_the_door_is_on_the_order(self):
		sales_order = self.pick_up(7203, shipping_lines=FLAT_RATE)
		note = self.deliver(sales_order)
		config = dispatch.settings()
		config.enabled, config.company = 1, sales_order.company
		config.flags.ignore_mandatory = True
		config.save(ignore_permissions=True)
		when = frappe.utils.now_datetime()
		run = frappe._dict(delivery_note=note.name, visited=0, parent="TRIP-1", creation=when, docstatus=1)
		gave_up = {
			"delivery_note": note.name,
			"trip": "TRIP-1",
			"when": when,
			"words": "Kofi gave up: the gate",
			"why": "the gate",
			"rider": "Kofi",
			"by": None,
		}

		def card(user, stops, tries=(), shipments=()):
			with (
				patch.object(guided, "_stops", return_value=[frappe._dict(row) for row in stops]),
				patch.object(guided, "_shipments", return_value=list(shipments)),
				patch.object(guided, "_may_open", return_value=False),
				patch.object(guided, "_run_of", lambda facts: (guided.RUN, facts.stops[-1].parent)),
				patch("cetech_commerce_bridge.dispatch.board.tries", return_value=list(tries)),
			):
				return as_user(user, lambda: guided.path(self.kept(7203)))["next"]

		def presses(found):
			return [(button.get("route"), bool(button.get("minor"))) for button in found["buttons"]]

		# With the rider: the run's page, as a light press, because the rider acts.
		on_the_way = card(self.keeper, [run])
		self.assertEqual(presses(on_the_way), [("store-home/run/TRIP-1", True)])
		self.assertIn("rider", on_the_way["who"])
		# Not delivered: it goes out again from the board, where this order is ticked already.
		failed = card(self.keeper, [run], [gave_up])
		self.assertIn("Kofi gave up: the gate.", failed["why"])
		self.assertEqual(presses(failed)[0], (f"store-home/runs/{note.name}", False))
		# On another run since: that run is what counts.
		again = card(self.keeper, [run, dict(run, parent="TRIP-2")], [gave_up])
		self.assertEqual(presses(again), [("store-home/run/TRIP-2", True)])

	def test_a_run_or_a_shipment_says_whether_it_arrived_and_a_failed_delivery_is_blocked(self):
		sales_order = self.pick_up(7202, shipping_lines=FLAT_RATE)
		note = self.deliver(sales_order)
		facts = guided._facts(self.kept(7202))
		self.assertIsNone(guided._on_the_way(facts))

		# Where the Dispatch Board is on, a Delivery Note that left waits there for a run or a courier.
		config = dispatch.settings()
		config.enabled, config.company = 1, sales_order.company
		config.flags.ignore_mandatory = True
		config.save(ignore_permissions=True)
		found = self.path(7202)
		self.assertEqual(self.steps(found)["arrived"]["state"], "waiting")
		self.assertIn("Dispatch Board", self.steps(found)["arrived"]["note"])
		self.assertEqual(found["next"]["title"], "Sent out, not with the customer yet")
		self.assertEqual(found["next"]["who"], "Stock staff do this on the Dispatch Board.")
		board = as_user(self.keeper, lambda: guided.path(self.kept(7202)))["next"]["buttons"][0]
		self.assertEqual((board["action"], board["route"]), ("route", f"store-home/runs/{note.name}"))
		# What a customer takes at the counter waits there for nobody.
		self.deliver(self.pick_up(7203))
		self.assertEqual(self.path(7203)["next"]["title"], "Handed over")

		def with_shipments(*statuses, told=()):
			facts = guided._facts(self.kept(7202))
			facts.shipments = [
				frappe._dict(name=f"SHIP-{index}", tracking_status=status, notes=[note.name], told=list(told))
				for index, status in enumerate(statuses)
			]
			return facts

		def actions(card):
			return [(button["action"], bool(button.get("minor"))) for button in card["buttons"]]

		self.assertEqual(guided._on_the_way(with_shipments("In Progress")), ("waiting", "with the courier"))
		self.assertEqual(guided._on_the_way(with_shipments("Delivered")), ("done", "the customer has it"))
		failed = with_shipments("Returned")
		self.assertEqual(guided._on_the_way(failed)[0], "blocked")
		# Sales staff may book the goods back, as ERPNext lets them; sending again is a Stock Manager's.
		# (The Shipments here are made up, so the rights are asked for Shipments as a kind.)
		asked = frappe.has_permission

		def of_the_kind(doctype, ptype="read", doc=None, **more):
			return asked(doctype, ptype, doc=None if doctype == "Shipment" else doc, **more)

		with patch.object(guided.frappe, "has_permission", side_effect=of_the_kind):
			card = as_user(self.sales, guided._failed_delivery, failed)
		self.assertEqual((card["title"], actions(card)), ("The delivery failed", [("goods_back", True)]))
		self.assertEqual(card["who"], "Someone with the Stock Manager role sends it again.")
		self.assertEqual(card["buttons"][0]["name"], note.name)
		# A Stock Manager has both ways on. Sending again is the one dark button, and it names the
		# Shipment: ERPNext lets a Delivery Note be in one Shipment, so the same one carries the goods
		# again. Booking back is a return against the Delivery Note the Shipment carried.
		with patch.object(guided.frappe, "has_permission", return_value=True):
			card = guided._failed_delivery(failed)
		self.assertEqual(actions(card), [("send_again", False), ("goods_back", True), ("open", True)])
		self.assertEqual([button["name"] for button in card["buttons"]], ["SHIP-0", note.name, "SHIP-0"])
		self.assertEqual(card["buttons"][0]["ask_day"], "Which day does the courier collect it again?")
		self.assertIsNone(card["who"])
		# A login ERPNext would refuse a return over the customer's address is not offered one.
		with (
			patch.object(guided.frappe, "has_permission", return_value=True),
			patch.object(guided.addresses, "closed", return_value=["ADDR-1"]),
		):
			card = guided._failed_delivery(failed)
		self.assertEqual(actions(card), [("send_again", False), ("open", True)])
		# A parcel the courier lost is neither sent again nor booked back: a person decides.
		with patch.object(guided.frappe, "has_permission", return_value=True):
			lost = guided._failed_delivery(with_shipments("Lost"))
		self.assertEqual((lost["title"], actions(lost)), ("The courier lost the parcel", [("open", True)]))
		self.assertIn("the money back at the shop", lost["why"])
		# Sent again with the same Shipment: it waits, and says that one delivery failed. Only the
		# Shipment's own record of its changes still tells that.
		again = with_shipments(
			"In Progress",
			told=[
				("2026-12-01 10:00:00", "somebody@example.test", "", "Returned"),
				("2026-12-01 11:00:00", "somebody@example.test", "Returned", "In Progress"),
			],
		)
		self.assertEqual(
			guided._on_the_way(again), ("waiting", "with the courier again, after a delivery that failed")
		)
		self.assertIsNone(guided._failed_delivery(again))
		# The goods were booked back into stock after the failure: nothing of that Delivery Note is on
		# its way any more, and nothing asks for the failed Shipment again.
		back = with_shipments("Returned")
		back.returns = [frappe._dict(name="RET-1", return_against=note.name)]
		self.assertIsNone(guided._on_the_way(back))
		self.assertIsNone(guided._failed_delivery(back))
		# A piece the customer sent back after it arrived changes nothing about the delivery.
		arrived = with_shipments("Delivered")
		arrived.returns = [frappe._dict(name="RET-2", return_against=note.name)]
		self.assertEqual(guided._on_the_way(arrived), ("done", "the customer has it"))
		# Two Delivery Notes, each with its own Shipment: both have to arrive.
		two = with_shipments("Delivered")
		two.notes = [*two.notes, frappe._dict(name="DN-OTHER", docstatus=1)]
		self.assertEqual(guided._on_the_way(two)[0], "waiting")
		# A rider's stop that is marked says the customer has it.
		facts = guided._facts(self.kept(7202))
		facts.stops = [frappe._dict(delivery_note=note.name, visited=1, parent="TRIP-1")]
		facts.visited = [note.name]
		self.assertEqual(guided._on_the_way(facts), ("done", "the customer has it"))


class TestACouriersShipment(GuidedCase):
	"""ERPNext's own Shipment, made, submitted and told how it ended as a Stock Manager does it."""

	def setUp(self):
		super().setUp()
		self.manager = make_user("guided.courier@example.test", "Stock User")
		self.manager.add_roles("Stock Manager")

	def shipment_of(self, note):
		"""A draft Shipment as ERPNext makes it from a Delivery Note, with what its form asks for."""
		from erpnext.stock.doctype.delivery_note.delivery_note import make_shipment

		doc = make_shipment(note.name)
		doc.pickup_address_name = doc.pickup_address_name or self.address_of("Company", doc.pickup_company)
		doc.delivery_address_name = doc.delivery_address_name or self.address_of(
			"Customer", doc.delivery_customer
		)
		doc.pickup_date = frappe.utils.nowdate()
		doc.pickup_from, doc.pickup_to = "09:00:00", "17:00:00"
		doc.description_of_content = "Goods of a test order"
		doc.append("shipment_parcel", {"weight": 1, "count": 1})
		doc.insert()
		return doc

	def address_of(self, doctype, name):
		linked = frappe.get_all(
			"Dynamic Link",
			filters={"link_doctype": doctype, "link_name": name, "parenttype": "Address"},
			pluck="parent",
			limit=1,
		)
		if linked:
			return linked[0]
		address = frappe.get_doc(
			{
				"doctype": "Address",
				"address_title": f"{name} courier test",
				"address_type": "Office",
				"address_line1": "1 Test Street",
				"city": "Accra",
				"country": "Ghana",
				"links": [{"link_doctype": doctype, "link_name": name}],
			}
		)
		address.insert(ignore_permissions=True)
		return address.name

	def say(self, shipment, **values):
		"""A change made on the submitted Shipment's form, kept in ERPNext's record of its changes."""

		def save():
			doc = frappe.get_doc("Shipment", shipment)
			doc.update(values)
			doc.save(ignore_version=False)

		as_user(self.manager, save)

	def rows(self, user=None):
		group = as_user(user or self.manager, guided._courier_group)
		return [(row["title"], row["name"]) for row in group["rows"]] if group else []

	def test_from_its_draft_to_the_customer_with_a_delivery_that_failed_between(self):
		from cetech_commerce_bridge.guided import courier

		sales_order = self.pick_up(7301, shipping_lines=FLAT_RATE)
		note = self.deliver(sales_order)

		# Not saved yet: the line says what ERPNext's form asks for, to whoever may make a Shipment.
		fresh = self.on_form(self.manager, "Shipment", None, delivery_note=note.name)
		self.assertEqual(fresh["next"]["title"], "Fill in this Shipment and save it")
		self.assertEqual(self.first(fresh)["action"], "save_here")
		self.assertEqual(
			fresh["back"],
			{"label": "Back to the Delivery Note", "doctype": "Delivery Note", "name": note.name},
		)
		self.assertIsNone(self.on_form(self.sales, "Shipment", None, delivery_note=note.name))

		# The draft: the order says the goods are not with the courier yet, and the form what to do.
		shipment = as_user(self.manager, self.shipment_of, note).name
		self.assertEqual(guided.order_of("Shipment", shipment), self.name(7301))
		step = self.steps(self.path(7301))["arrived"]
		self.assertEqual(
			(step["state"], step["note"]),
			("waiting", "Waiting: not with the courier yet: their Shipment is a draft"),
		)
		draft = self.on_form(self.manager, "Shipment", shipment)
		self.assertEqual(draft["next"]["title"], "Give it to the courier")
		self.assertEqual(
			(self.first(draft)["action"], self.first(draft)["label"]),
			("submit_here", "Say it is with the courier"),
		)
		self.assertEqual(self.rows(), [("Order 7301: finish its Shipment", shipment)])
		# Somebody who may not change Shipments has no such list, and is told who finishes it.
		self.assertEqual(self.rows(self.sales), [])
		self.assertEqual(
			self.path(7301)["next"]["who"], "Someone with the Stock Manager role finishes its Shipment."
		)

		# Submitted: with the courier. On its form, how it ended is one press, asked first.
		as_user(self.manager, submit, "Shipment", shipment)
		self.assertEqual(self.steps(self.path(7301))["arrived"]["note"], "Waiting: with the courier")
		out = self.on_form(self.manager, "Shipment", shipment)["next"]
		self.assertEqual(out["title"], "With the courier")
		self.assertEqual(
			[(b["action"], b["field"], b["value"], bool(b.get("minor"))) for b in out["buttons"]],
			[
				("set_here", "tracking_status", "Delivered", False),
				("set_here", "tracking_status", "Returned", True),
			],
		)
		self.assertTrue(all(button["confirm"] for button in out["buttons"]))
		self.assertIn("can be attached to this Shipment", out["tip"])
		self.assertEqual(self.rows(), [("Order 7301: say whether it arrived", shipment)])

		# The delivery failed: the order is blocked, and the failure stands first on the first page.
		self.say(shipment, tracking_status="Returned")
		found = self.path(7301)
		self.assertEqual(self.steps(found)["arrived"]["state"], "blocked")
		self.assertEqual(found["next"]["title"], "The delivery failed")
		self.assertIn("said on", found["did"][-1])
		self.assertIn("that the delivery failed and the goods came back", found["did"][-1])
		self.assertEqual(self.rows(), [("Order 7301: the delivery failed", shipment)])
		# On the failed Shipment's own form there is no button that opens the form one stands on.
		failed = self.on_form(self.manager, "Shipment", shipment)["next"]
		self.assertEqual([b["action"] for b in failed["buttons"]], ["send_again", "goods_back"])
		self.assertEqual(failed["buttons"][0]["name"], shipment)

		# Sending again: not for whoever may not change the Shipment, and not for a day that is past.
		tomorrow = frappe.utils.add_days(frappe.utils.nowdate(), 1)
		self.assertRaises(frappe.PermissionError, as_user, self.sales, courier.send_again, shipment, tomorrow)
		self.assertRaises(
			frappe.ValidationError,
			as_user,
			self.manager,
			courier.send_again,
			shipment,
			frappe.utils.add_days(frappe.utils.nowdate(), -1),
		)
		self.assertEqual(frappe.db.get_value("Shipment", shipment, "tracking_status"), "Returned")
		sent = as_user(self.manager, courier.send_again, shipment, tomorrow)
		self.assertEqual(sent, {"name": shipment, "pickup_date": str(tomorrow)})
		kept = frappe.db.get_value("Shipment", shipment, ["tracking_status", "pickup_date"], as_dict=True)
		self.assertEqual((kept.tracking_status, str(kept.pickup_date)), ("In Progress", str(tomorrow)))
		# It is with the courier, and nothing is left to send again.
		self.assertIsNone(guided._failed_delivery(guided._facts(self.kept(7301))))
		self.assertRaises(
			frappe.ValidationError, as_user, self.manager, courier.send_again, shipment, tomorrow
		)
		self.assertEqual(self.rows(), [("Order 7301: say whether it arrived", shipment)])

		# The customer has the goods: the order says Delivered, and the list is empty again.
		self.say(shipment, tracking_status="Delivered")
		found = self.path(7301)
		self.assertEqual(
			(self.steps(found)["arrived"]["state"], self.steps(found)["arrived"]["note"]),
			("done", "Done: the customer has it"),
		)
		self.assertEqual((found["next"]["title"], found["next"]["buttons"]), ("Delivered", []))
		self.assertIn("that the customer has the goods", found["did"][-1])
		self.assertEqual(self.rows(), [])
		# On the ended Shipment's form the order's own card stands, with nothing to press.
		self.assertEqual(self.on_form(self.manager, "Shipment", shipment)["next"]["buttons"], [])

	def test_goods_of_a_failed_delivery_are_booked_back_and_then_sent_with_a_new_note(self):
		from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_return

		sales_order = self.pick_up(7303, shipping_lines=FLAT_RATE)
		note = self.deliver(sales_order)
		shipment = as_user(self.manager, self.shipment_of, note).name
		as_user(self.manager, submit, "Shipment", shipment)
		self.say(shipment, tracking_status="Returned")

		# The return just made and not saved: the line is about the return, not about packing.
		fresh = self.on_form(self.manager, "Delivery Note", None, return_against=note.name)
		self.assertEqual(fresh["next"]["title"], "Check this return and save it")
		self.assertEqual(self.first(fresh)["action"], "save_here")
		self.assertEqual(
			fresh["back"],
			{"label": "Back to the Delivery Note", "doctype": "Delivery Note", "name": note.name},
		)
		self.assertIsNone(self.on_form(self.manager, "Delivery Note", None, return_against="No Such Note"))

		# Its draft: one press submits it, and the failed delivery leads to it instead of to a second one.
		def drafted():
			doc = make_sales_return(note.name)
			doc.insert()
			return doc

		back = as_user(self.manager, drafted)
		draft = self.on_form(self.manager, "Delivery Note", back.name)
		self.assertEqual(draft["next"]["title"], "Book the goods back into stock")
		self.assertEqual(self.first(draft)["action"], "submit_here")
		self.assertIn(note.name, draft["next"]["why"])
		failed = self.on_form(self.manager, "Shipment", shipment)["next"]
		self.assertEqual(
			(failed["buttons"][0]["doctype"], failed["buttons"][0]["name"]), ("Delivery Note", back.name)
		)
		self.assertNotIn("goods_back", [button["action"] for button in failed["buttons"]])

		# In stock again: nothing is on its way, and the next thing is agreed with the customer first.
		as_user(self.manager, submit, "Delivery Note", back.name)
		found = self.path(7303)
		self.assertNotIn("arrived", self.steps(found))
		self.assertNotEqual(self.steps(found)["sent"]["state"], "done")
		self.assertTrue(any("booked back into stock" in line for line in found["did"]), found["did"])
		again = self.on_form(self.manager, "Delivery Note", back.name)
		self.assertEqual(again["next"]["title"], "Send it again")
		self.assertIn("Agree a new delivery with the customer", again["next"]["why"])
		self.assertEqual(
			(self.first(again)["action"], self.first(again)["name"]), ("make_note", sales_order.name)
		)
		self.assertEqual(self.rows(), [])
		# Nobody has to say whether it is sent again: the list says what comes before packing it.
		(packs,) = (
			group for group in as_user(self.keeper, guided.home_groups, False) if group["key"] == "pack"
		)
		self.assertIn(
			"Order 7303: agree a new delivery, then send it again", [row["title"] for row in packs["rows"]]
		)

	def test_a_shipment_sent_again_says_so_from_its_own_record_of_changes(self):
		sales_order = self.pick_up(7302, shipping_lines=FLAT_RATE)
		note = self.deliver(sales_order)
		shipment = as_user(self.manager, self.shipment_of, note).name
		as_user(self.manager, submit, "Shipment", shipment)
		self.say(shipment, tracking_status="Returned")
		self.say(shipment, tracking_status="In Progress")
		found = self.path(7302)
		self.assertEqual(
			self.steps(found)["arrived"]["note"],
			"Waiting: with the courier again, after a delivery that failed",
		)
		told = [line for line in found["did"] if shipment in line]
		self.assertEqual(len(told), 2)
		self.assertIn("that the delivery failed and the goods came back", told[0])
		self.assertIn("sent it out again on", told[1])
		self.assertTrue(any("gave it to the courier on" in line for line in found["did"]))


class TestOnceTheGoodsHaveLeft(GuidedCase):
	def card(self, found):
		return (found["next"]["tone"], found["next"]["title"], found["next"]["why"])

	def test_it_says_sent_out_or_handed_over_and_delivered_only_when_something_records_it(self):
		sent = self.pick_up(7251, shipping_lines=FLAT_RATE)
		note = self.deliver(sent)
		left = "Nothing more needs doing for the goods. Its invoice is still to book."
		self.assertEqual(self.card(self.path(7251)), ("blue", "Sent out", left))
		handed = self.pick_up(7252)
		self.deliver(handed)
		self.assertEqual(self.card(self.path(7252)), ("blue", "Handed over", left))
		# A rider's stop that is marked says the customer has it: only then is it Delivered.
		order = self.kept(7251)
		facts = guided._facts(order)
		facts.stops = [frappe._dict(delivery_note=note.name, visited=1, parent="TRIP-1")]
		facts.visited = [note.name]
		card = as_user(self.sales, simple.next_step, order, ())
		guided._say_what_left(card, order, facts, None)
		self.assertEqual(card["title"], "Delivered")

	def test_a_payment_still_to_book_is_named_and_what_happened_last_is_told_last(self):
		self.payments_on()
		draft = self.kept_order(7253, payment_method="paystack", shipping_lines=FLAT_RATE)
		submit("Sales Order", draft.name)
		note = self.draft_note(draft)
		as_user(self.keeper, submit, "Delivery Note", note.name)
		payment = self.kept(7253).payment_entry
		self.assertTrue(payment)
		# The goods have gone and the money is not booked: the card of the goods does not say finished.
		keeper = self.on_form(self.keeper, "Sales Order", draft.name)
		self.assertEqual(
			self.card(keeper),
			("blue", "Sent out", "Nothing more needs doing for the goods. Its payment is still to book."),
		)
		self.assertEqual(keeper["next"]["buttons"], [])
		self.assertTrue(any("Accounts book the payment" in line for line in keeper["others"]))
		self.assertIn("sent it out on", keeper["did"][-1])
		# Accounts are led by the payment, and the goods are said beside it in the same words.
		accounts = self.path(7253, self.accounts)
		self.assertEqual(accounts["next"]["title"], "Book the payment")
		self.assertEqual(accounts["next"]["work"], "accounts")
		self.assertIn("For the goods: Sent out.", accounts["others"])
		# An order of plans or services has no goods to speak of.
		frappe.db.set_value("Sales Order", draft.name, "skip_delivery_note", 1)
		self.assertFalse([line for line in self.path(7253, self.accounts)["others"] if "goods" in line])
		frappe.db.set_value("Sales Order", draft.name, "skip_delivery_note", 0)
		# Booked after the goods left: that is what happened last, and now only the invoice is open.
		as_user(self.accounts, submit, "Payment Entry", payment)
		done = self.path(7253)
		self.assertEqual(
			self.card(done),
			("blue", "Sent out", "Nothing more needs doing for the goods. Its invoice is still to book."),
		)
		self.assertIn("booked the payment on", done["did"][-1])
		self.assertTrue(any("sent it out on" in line for line in done["did"][:-1]))

	def test_a_paid_order_without_its_draft_payment_says_so_after_the_goods_left(self):
		self.payments_on()
		# Paid by a method the connection names no account for: no draft Payment Entry is made.
		sales_order = self.pick_up(
			7254, payment_method="bacs", payment_method_title="Bank transfer", shipping_lines=FLAT_RATE
		)
		self.deliver(sales_order)
		order = self.kept(7254)
		self.assertTrue(order.date_paid)
		self.assertFalse(order.payment_entry)
		found = self.path(7254)
		self.assertEqual((found["next"]["tone"], found["next"]["title"]), ("orange", "Sent out"))
		self.assertIn("No draft Payment Entry was made for its payment", found["next"]["why"])
		self.assertEqual(self.steps(found)["payment"]["state"], "open")

	def test_an_order_that_a_coupon_made_free_has_no_payment_to_miss(self):
		self.payments_on()
		sales_order = self.pick_up(7255, price=0, shipping_lines=FLAT_RATE)
		self.deliver(sales_order)
		found = self.path(7255)
		self.assertNotIn("payment", self.steps(found))
		self.assertNotIn("Payment", found["next"]["why"])

	def test_sentences_with_a_time_are_told_as_they_happened(self):
		told = guided._as_they_happened(
			[
				("2026-12-26 20:24:00", "booked"),
				("2026-12-26 20:10:00", "ready"),
				("2026-12-26 20:15:00", "sent"),
				(None, "its shipment says"),
			]
		)
		self.assertEqual(told, ["ready", "sent", "its shipment says", "booked"])
		# One that nothing dates stays where it was named.
		self.assertEqual(
			guided._as_they_happened([(None, "first"), ("2026-12-26 20:10:00", "then")]), ["first", "then"]
		)
		self.assertEqual(guided._as_they_happened([]), [])


class TestAnAddressTheLoginMayNotRead(GuidedCase):
	"""ERPNext refuses a Delivery Note to a login that may not read the customer's address. The answer
	of ``guided/addresses.py`` is given here; its own tests ask it with real addresses."""

	def refused(self):
		return patch.object(addresses, "closed", return_value=["an address"])

	def actions(self, found):
		return [button["action"] for button in found["next"]["buttons"]]

	def test_no_button_leads_into_the_refusal_and_the_card_says_who_does_it(self):
		sales_order = self.pick_up(7261)
		self.assertEqual(
			self.actions(self.on_form(self.keeper, "Sales Order", sales_order.name)),
			["ready_to_collect", "make_note"],
		)
		with self.refused():
			found = self.on_form(self.keeper, "Sales Order", sales_order.name)
		# What needs no address stays theirs.
		self.assertEqual(self.actions(found), ["ready_to_collect"])
		self.assertEqual(found["next"]["who"], addresses.delivery_note_words())

		# A draft that somebody else made is not offered to this login for the hand-over either.
		note = self.draft_note(sales_order, self.sales)
		with self.refused():
			on_note = self.on_form(self.keeper, "Delivery Note", note.name)
		self.assertEqual(self.actions(on_note), ["ready_to_collect"])
		self.assertEqual(on_note["next"]["who"], addresses.delivery_note_words())
		self.assertEqual(
			self.actions(self.on_form(self.keeper, "Delivery Note", note.name))[-1], "submit_here"
		)

	def test_an_order_that_is_delivered_says_it_too_and_only_taking_back_is_never_the_main_button(self):
		sales_order = self.pick_up(7262, shipping_lines=FLAT_RATE)
		with self.refused():
			found = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual(found["next"]["buttons"], [])
		self.assertEqual(found["next"]["who"], addresses.delivery_note_words())
		# The step waits for somebody else, in a few words: the card says the rest.
		packed = self.steps(found)["packed"]
		self.assertEqual(
			(packed["state"], packed["note"]),
			("waiting", "Waiting: for someone who may read the customer's address"),
		)
		# An order that waits to be collected: Not Ready After All is left, and marked as the lesser press.
		waits = self.pick_up(7263)
		self.press(7263)
		with self.refused():
			found = self.on_form(self.keeper, "Sales Order", waits.name)
		self.assertEqual(
			[(button["action"], button.get("minor")) for button in found["next"]["buttons"]],
			[("not_ready_after_all", 1)],
		)
		# Taking it back is not the next action: the hand-over waits for somebody else.
		self.assertEqual(self.steps(found)["handed_over"]["state"], "waiting")
		self.assertNotIn("you do this next", self.steps(found)["handed_over"]["note"])

	def test_a_draft_sales_order_is_not_touched_by_it(self):
		draft = self.kept_order(7264)
		with self.refused():
			found = self.path(7264)
		self.assertEqual(self.first(found)["label"], "Check and submit the Sales Order")
		self.assertEqual(found["next"]["work"], "orders")
		self.assertIsNone(found["next"]["who"])
		self.assertTrue(draft.name)


class TestAnOrderThatGoesNoFurther(GuidedCase):
	def test_a_cancelled_sales_order_says_so_on_every_step_still_to_come(self):
		sales_order = self.pick_up(7301)
		sales_order.cancel()
		found = self.path(7301)
		steps = self.steps(found)
		self.assertEqual(
			(steps["sales_order"]["state"], steps["sales_order"]["note"]),
			("blocked", "Blocked: its Sales Order was cancelled"),
		)
		for key in ("ready", "handed_over"):
			self.assertEqual(steps[key]["note"], "Not done: the order was cancelled", key)
		self.assertEqual(found["next"]["title"], "Its Sales Order was cancelled")
		self.assertEqual(found["next"]["buttons"], [])
		self.assertTrue(any("cancelled" in line for line in found["did"]))
		self.assertEqual(found["queue"]["key"], "")

	def test_an_order_cancelled_at_the_shop_has_nothing_to_press(self):
		self.kept_order(7302)
		frappe.db.set_value(ORDER, self.name(7302), "intake_state", "Not for ERPNext")
		for user in (self.sales, self.lead):
			found = self.path(7302, user)
			self.assertEqual(found["next"]["title"], "Cancelled at the shop", user.name)
			self.assertEqual(found["next"]["buttons"], [], user.name)
			self.assertEqual(self.steps(found)["order"]["note"], "Blocked: cancelled at the shop", user.name)
			self.assertEqual(self.steps(found)["handed_over"]["note"], "Not done: the order was cancelled")


class TestAnOrderTheShopTookBack(GuidedCase):
	"""The shop cancelled or refunded an order after its Sales Order was made. Both readings leave it
	as Needs a Person with the shop's status; a Medusa order also has its payment marked."""

	def taken_back(self, number, status, payment_problem=0, **more):
		sales_order = self.pick_up(number, **more)
		self.mark(number, status, sales_order.name, payment_problem)
		return sales_order

	def mark(self, number, status, sales_order, payment_problem=0):
		frappe.db.set_value(
			ORDER,
			self.name(number),
			{
				"intake_state": "Needs a Person",
				"store_status": status,
				"payment_problem": payment_problem,
				"problem": wording.withdrawn_after_its_sales_order(status, sales_order),
			},
		)

	def actions(self, found):
		return [button["action"] for button in found["next"]["buttons"]]

	def test_it_leads_to_the_sales_order_and_never_to_accepting_a_payment(self):
		shops = (("refunded", 0), ("cancelled", 0), ("canceled / refunded", 1), ("pending / refunded", 1))
		for at, (status, payment_problem) in enumerate(shops):
			number = 7310 + at
			sales_order = self.taken_back(number, status, payment_problem)
			found = self.path(number, self.lead)
			self.assertEqual(found["next"]["title"], "Cancelled or refunded at the shop", status)
			self.assertEqual(self.actions(found), ["post", "deal_with"], status)
			button = self.first(found)
			self.assertEqual(
				(button["label"], button["method"], button["args"]),
				(
					"Cancel the Sales Order",
					"cetech_commerce_bridge.guided.withdrawn.finish",
					{"sales_order": sales_order.name},
				),
				status,
			)
			self.assertTrue(found["next"]["buttons"][1]["minor"])
			self.assertIn(sales_order.name, found["next"]["why"])
			steps = self.steps(found)
			for key in ("ready", "handed_over"):
				self.assertEqual(
					(steps[key]["state"], steps[key]["note"]),
					("blocked", "Blocked: the shop cancelled or refunded this order"),
					(status, key),
				)
			self.assertNotIn("here", [state for key, state in self.states(found)], status)

			# Whoever may cancel a Sales Order does it, and it is the same press on the Sales Order itself.
			self.assertEqual(self.actions(self.path(number, self.sales)), ["post"], status)
			on_form = self.on_form(self.lead, "Sales Order", sales_order.name)
			self.assertEqual(self.first(on_form), button, status)
			# Somebody who may not is told who does, and has nothing to press.
			asked = self.on_form(self.keeper, "Sales Order", sales_order.name)
			self.assertEqual(asked["next"]["buttons"], [], status)
			self.assertIn("Sales User", asked["next"]["who"], status)

	def test_once_its_sales_order_is_cancelled_only_dealt_with_by_hand_is_left(self):
		for at, (status, payment_problem) in enumerate((("refunded", 0), ("canceled / refunded", 1))):
			number = 7320 + at
			sales_order = self.pick_up(number)
			sales_order.cancel()
			self.mark(number, status, sales_order.name, payment_problem)
			found = self.path(number, self.lead)
			self.assertEqual(found["next"]["title"], "Cancelled or refunded at the shop", status)
			self.assertEqual(self.actions(found), ["deal_with"], status)
			self.assertIn("already cancelled", found["next"]["why"], status)

	def test_a_draft_sales_order_is_deleted(self):
		draft = self.kept_order(7325)
		self.mark(7325, "refunded", draft.name)
		button = self.first(self.path(7325, self.lead))
		self.assertEqual((button["action"], button["label"]), ("post", "Delete the draft Sales Order"))

	def test_its_draft_payment_says_what_the_shop_did_with_the_money(self):
		self.payments_on()
		self.taken_back(7326, "refunded", payment_method="paystack")
		payment = self.kept(7326).payment_entry
		self.assertTrue(payment)
		found = self.path(7326, self.lead)
		self.assertEqual(
			(self.steps(found)["payment"]["state"], self.steps(found)["payment"]["note"]),
			("open", "Open: the shop cancelled or refunded this order"),
		)
		self.assertTrue(any("Accounts look at its draft Payment Entry" in line for line in found["others"]))
		books = self.on_form(self.accounts, "Payment Entry", payment)
		# The shop shows no money given back: whether any came in is for a person to say.
		self.assertEqual(books["next"]["title"], "The order was cancelled: look at its payment")
		self.assertEqual(
			[button["label"] for button in books["next"]["buttons"]],
			["Book the payment", "No money came in: delete the draft"],
		)
		# The row among Payments to book says the same, and still opens the draft.
		[group] = [
			found for found in as_user(self.accounts, guided.home_groups, False) if found["key"] == "book"
		]
		[row] = [found for found in group["rows"] if found["name"] == payment]
		self.assertEqual(row["title"], "Order 7326: cancelled at the shop, look at its payment")
		self.assertIn("the shop cancelled or refunded this order", row["line"])
		self.assertEqual(frappe.db.get_value("Payment Entry", payment, "docstatus"), 0)

	def test_every_payment_to_book_is_in_reach_from_the_first_page(self):
		"""The page said "The first 20 are shown", and nothing led to the others."""
		self.payments_on()
		self.taken_back(7329, "refunded", payment_method="paystack")
		copies("Payment Entry", self.kept(7329).payment_entry, 24)
		copies(ORDER, self.name(7329), 24, unique=("payment_entry", "order_number"))
		(shown,) = (
			found for found in as_user(self.accounts, simple.home)["groups"] if found["key"] == "book"
		)
		self.assertEqual((shown["count"], len(shown["rows"])), (25, guided.ROWS_ON_LIST))
		page = as_user(self.accounts, simple.opened, "tasks", {"group": "book"})["answer"]
		self.assertEqual((page["title"], page["count"], len(page["rows"])), (shown["title"], 25, 25))
		# While it waits it is the work. Once it is booked, the next one goes on from where the person was.
		rows = [f"{row['doctype']}/{row['name']}" for row in page["rows"]]
		self.assertIsNone(as_user(self.accounts, simple.next_in, "tasks/book", rows[3], rows[4:]))
		frappe.db.set_value("Payment Entry", page["rows"][3]["name"], "docstatus", 1)
		frappe.db.set_value("Payment Entry", page["rows"][4]["name"], "docstatus", 1)
		found = as_user(self.accounts, simple.next_in, "tasks/book", rows[3], frappe.as_json(rows[4:]))
		self.assertEqual((found["left"], found["next"]["name"]), (23, page["rows"][5]["name"]))
		found = as_user(self.accounts, simple.next_in, "tasks/book", rows[3], ["Payment Entry/gone"])
		self.assertEqual(found["next"]["name"], page["rows"][0]["name"])
		self.assertEqual(
			as_user(self.keeper, simple.next_in, "tasks/book", rows[3]), {"left": 0, "next": None}
		)
		# Read with the rights of whoever asks: the address gives nobody a list that is not theirs.
		for user, key in ((self.keeper, "book"), (self.accounts, "pack"), (self.accounts, "nothing")):
			self.assertEqual(as_user(user, simple.tasks, key)["rows"], [], (user, key))

	def test_a_part_refunded_order_keeps_its_payment_check(self):
		# Part of it was refunded: the Sales Order is changed and the order goes on (docs/ORDERS.md).
		self.taken_back(7327, "pending / partially_refunded", 1)
		found = self.path(7327, self.lead)
		self.assertEqual(found["next"]["title"], "Check the payment")
		self.assertEqual(self.actions(found)[0], "accept_payment")
		# The sentence says to change the Sales Order first: it is one press away.
		way = found["next"]["buttons"][1]
		self.assertEqual(
			(way["action"], way["doctype"], way["name"]),
			("open", "Sales Order", self.kept(7327).sales_order),
		)

	def test_what_a_person_answered_is_told_after_the_refund_it_answered(self):
		# Walked on the practice system, 26 Dec 2026: sales staff checked a part refund, and the line
		# "Last:" still named the refund.
		from cetech_commerce_bridge.woocommerce.orders import accept_payment, deal_with

		self.taken_back(7328, "pending / partially_refunded", 1)
		name = self.name(7328)
		frappe.db.set_value(ORDER, name, {"refunded_total": 10, "problem": "The store refunded 10.00."})
		# While it waits for a person, the refund is the last thing that happened. This shop's record
		# does not tell when.
		waiting = self.path(7328, self.lead)["did"]
		self.assertRegex(waiting[-1], r"^The shop refunded .*10\.00\.$")
		as_user(self.lead, accept_payment, name, "One piece refunded, the Sales Order changed")
		checked = self.path(7328, self.lead)["did"]
		self.assertIn("checked the payment on", checked[-1])
		self.assertIn("The shop refunded", checked[-2])
		# A shop whose record tells when it gave the money back: that time places the sentence.
		record = {
			"payment_collections": [{"payments": [{"refunds": [{"created_at": "2026-12-01T09:30:00.000Z"}]}]}]
		}
		frappe.db.set_value(ORDER, name, "store_record", frappe.as_json(record))
		dated = self.path(7328, self.lead)["did"]
		self.assertIn("checked the payment on", dated[-1])
		told = next(line for line in dated if line.startswith("The shop refunded"))
		self.assertRegex(told, r" on 1 Dec, \d\d:\d\d\.$")
		# Dealt with by hand after a refund: that is what happened last.
		self.taken_back(7329, "pending / refunded", 1)
		other = self.name(7329)
		frappe.db.set_value(ORDER, other, "refunded_total", 40)
		as_user(self.lead, deal_with, other, "Refund booked by accounts")
		dealt = self.path(7329, self.lead)["did"]
		self.assertIn("dealt with it by hand on", dealt[-1])
		self.assertIn("The shop refunded", dealt[-2])

	def test_a_payment_checked_before_its_sales_order_is_told_before_it(self):
		sales_order = self.pick_up(7330)
		before = frappe.utils.add_to_date(sales_order.creation, hours=-1)
		frappe.db.set_value(
			ORDER, self.name(7330), {"payment_checked_on": before, "payment_checked_by": self.lead.name}
		)
		did = self.path(7330, self.lead)["did"]
		check = next(place for place, line in enumerate(did) if "checked the payment on" in line)
		made = next(place for place, line in enumerate(did) if line.startswith("Draft Sales Order"))
		self.assertLess(check, made)


class TestOneStepIsPresent(GuidedCase):
	"""A paid order has its payment to book and its goods to pack at the same time. Whoever may do
	both is still told one place where they are."""

	def here(self, found):
		return [step["key"] for step in found["steps"] if step["state"] == "here"]

	def test_only_the_step_shown_says_you_are_here(self):
		self.payments_on()
		draft = self.kept_order(7330, payment_method="paystack")
		submit("Sales Order", draft.name)
		payment = self.kept(7330).payment_entry
		both = make_user("guided.both@example.test", "Sales User")
		both.add_roles("Accounts User")

		# On the order's own page the goods lead; the payment is one more thing to do.
		found = self.path(7330, both)
		steps = self.steps(found)
		self.assertEqual(self.here(found), ["ready"])
		self.assertTrue(steps["ready"]["shown"])
		self.assertEqual(
			(steps["payment"]["state"], steps["payment"]["note"]),
			("todo", "To do: its draft waits for you too"),
		)
		self.assertEqual([card["title"] for card in found["also"]], ["Book the payment"])

		# On the draft Payment Entry the payment is where they are, and the goods come next.
		on_form = self.on_form(both, "Payment Entry", payment)
		steps = self.steps(on_form)
		self.assertEqual(self.here(on_form), ["payment"])
		self.assertTrue(steps["payment"]["shown"])
		self.assertEqual(steps["ready"]["state"], "todo")
		self.assertTrue(steps["ready"]["note"].startswith("To do: you do this next"), steps["ready"]["note"])

		# On the submitted Sales Order that form is shown, and no second step says "You are here".
		on_order = self.on_form(both, "Sales Order", draft.name)
		self.assertEqual(self.here(on_order), [])
		self.assertEqual([step["key"] for step in on_order["steps"] if step["shown"]], ["sales_order"])

	def test_accounts_are_at_the_payment_and_led_by_it(self):
		self.payments_on()
		draft = self.kept_order(7331, payment_method="paystack")
		submit("Sales Order", draft.name)
		found = self.path(7331, self.accounts)
		self.assertEqual(self.here(found), ["payment"])
		self.assertTrue(self.steps(found)["payment"]["shown"])
		self.assertEqual(found["next"]["title"], "Book the payment")
		self.assertTrue(any(line.startswith("For the goods:") for line in found["others"]))
		# Sales staff are at the goods, and the payment waits for accounts.
		found = self.path(7331)
		self.assertEqual(self.here(found), ["ready"])
		self.assertEqual(self.steps(found)["payment"]["state"], "waiting")


class TestWhoIsAnswered(GuidedCase):
	def test_looking_changes_nothing(self):
		self.payments_on()
		sales_order = self.pick_up(7401, payment_method="paystack")
		payment = self.kept(7401).payment_entry

		def stamps():
			return [
				frappe.db.get_value(doctype, name, ["modified", "docstatus"])
				for doctype, name in (
					(ORDER, self.name(7401)),
					("Sales Order", sales_order.name),
					("Payment Entry", payment),
				)
			] + [frappe.db.count("Delivery Note"), frappe.db.count("Version"), frappe.db.count("Comment")]

		before = stamps()
		self.path(7401)
		self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.on_form(self.keeper, "Delivery Note", None, sales_order=sales_order.name)
		self.on_form(self.accounts, "Payment Entry", payment)
		as_user(self.sales, simple.order, self.name(7401))
		as_user(self.accounts, simple.home)
		self.assertEqual(stamps(), before)

	def test_a_form_is_answered_only_for_a_document_of_a_shop_that_the_person_may_read(self):
		sales_order = self.pick_up(7402)
		# A PIM Manager reads store orders and no Sales Order.
		self.assertIsNone(self.on_form(self.manager, "Sales Order", sales_order.name))
		self.assertIsNone(self.on_form(self.manager, "Delivery Note", None, sales_order=sales_order.name))
		# Accounts read the Sales Order; they may not make a Delivery Note, so none is guided.
		self.assertIsNone(self.on_form(self.accounts, "Delivery Note", None, sales_order=sales_order.name))
		self.assertEqual(self.on_form(self.accounts, "Sales Order", sales_order.name)["next"]["buttons"], [])
		for doctype, name in (
			("Sales Order", "SAL-ORD-NONE"),
			("Item", "PROG-ROPE"),
			("Bridge Store Order", self.name(7402)),
		):
			self.assertIsNone(self.on_form(self.sales, doctype, name), doctype)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, simple.order, self.name(7402))

	def test_the_page_of_an_order_carries_its_path_and_keeps_what_it_had(self):
		self.kept_order(7403)
		page = as_user(self.sales, simple.order, self.name(7403))
		self.assertEqual(set(page["path"]), KEYS)
		# What the page gave before is as it was: the full page and the staff guide use these names.
		self.assertEqual(page["next"]["buttons"][0]["label"], "Open the Sales Order")
		self.assertEqual(page["path"]["next"]["buttons"][0]["label"], "Check and submit the Sales Order")


class TestOrdersAndShops(GuidedCase):
	def keys(self, user):
		return [group["key"] for group in as_user(user, simple.home)["groups"]]

	def test_accounts_see_payments_to_book_only_where_a_shop_makes_them(self):
		sales_order = self.pick_up(7501, payment_method="paystack")
		self.assertFalse(self.kept(7501).payment_entry)
		# They have the page for suppliers' bills (test_guided_bills.py), and no payment of a shop on it.
		self.assertEqual(self.keys(self.accounts), [])

		self.payments_on()
		self.pick_up(7502, payment_method="paystack")
		payment = self.kept(7502).payment_entry
		page = as_user(self.accounts, simple.home)
		self.assertEqual([group["key"] for group in page["groups"]], ["book"])
		self.assertFalse(page["sees_orders"] or page["sees_products"] or page["shops"])
		group = page["groups"][0]
		self.assertEqual((group["title"], group["count"], group["kind"]), ("Payments to book", 1, "tasks"))
		row = group["rows"][0]
		self.assertEqual((row["doctype"], row["name"]), ("Payment Entry", payment))
		self.assertEqual(row["title"], "Order 7502: check and book the payment")
		# Accounts are shown no order and no customer.
		for work in (simple.orders, simple.products):
			with self.assertRaises(frappe.PermissionError):
				as_user(self.accounts, work)
		with self.assertRaises(frappe.PermissionError):
			as_user(self.accounts, simple.order, self.name(7502))
		self.assertNotIn(sales_order.customer_name, frappe.as_json(page))
		# Booked: it leaves the list.
		as_user(self.accounts, lambda: frappe.get_doc("Payment Entry", payment).submit())
		self.assertEqual(self.keys(self.accounts), [])
		# Sales staff, who may not book, are not shown the group.
		self.assertNotIn("book", self.keys(self.sales))

	def test_a_storekeeper_sees_what_to_pack_and_what_to_hand_over_each_opened_in_one_press(self):
		collected = self.pick_up(7503)
		delivered = self.pick_up(7504, shipping_lines=FLAT_RATE)
		self.kept_order(7505)
		page = as_user(self.keeper, simple.home)
		groups = {group["key"]: group for group in page["groups"]}
		self.assertEqual([key for key in groups if key != "tell"], ["pack"])
		rows = {row["name"]: row for row in groups["pack"]["rows"]}
		# A draft Sales Order is not there: it is not checked yet.
		self.assertEqual(set(rows), {collected.name, delivered.name})
		self.assertEqual(rows[collected.name]["title"], "Order 7503: pack it and set it aside")
		self.assertEqual(rows[delivered.name]["title"], "Order 7504: pack it")
		self.assertEqual({row["doctype"] for row in rows.values()}, {"Sales Order"})
		self.assertNotIn(collected.customer_name, frappe.as_json(page))

		note = self.draft_note(delivered)
		groups = {group["key"]: group for group in as_user(self.keeper, simple.home)["groups"]}
		self.assertEqual([row["name"] for row in groups["pack"]["rows"]], [collected.name])
		row = groups["hand"]["rows"][0]
		self.assertEqual(
			(row["doctype"], row["name"], row["title"]),
			("Delivery Note", note.name, "Order 7504: send it out"),
		)
		# Somebody who reads store orders has these in the groups that were there, with the task named.
		keys = self.keys(self.sales)
		self.assertTrue({"deliver", "submit"} <= set(keys))
		self.assertFalse({"pack", "hand"} & set(keys))
		listed = as_user(self.sales, simple.orders, "submit")["rows"]
		self.assertEqual(
			[row["todo"] for row in listed if row["number"] == "7505"],
			[{"words": "Check and submit the Sales Order", "mine": True}],
		)
		# A PIM Manager reads the order and may not submit its Sales Order: the row says who does.
		for_manager = as_user(self.manager, simple.orders, "submit")["rows"]
		todo = next(row["todo"] for row in for_manager if row["number"] == "7505")
		self.assertEqual(
			(todo["mine"], todo["words"]),
			(False, "Check the Sales Order. Someone with the Sales User role does this."),
		)

	def test_the_order_that_waited_longest_is_on_the_list_however_many_newer_ones_there_are(self):
		"""The lists looked through the newest five hundred orders of a shop for the ones that wait, so the
		one nobody had sent dropped off every list once five hundred newer ones stood behind it."""
		waits = self.pick_up(7511, shipping_lines=FLAT_RATE)
		draft = self.kept_order(7512)
		for number in (7513, 7514):
			sent = self.pick_up(number, shipping_lines=FLAT_RATE)
			frappe.db.set_value("Sales Order", sent.name, {"per_delivered": 100, "status": "To Bill"})
		for number, day in ((7511, "2001-01-01"), (7512, "2001-01-02")):
			frappe.db.set_value(ORDER, self.name(number), "date_created", day)
		with patch.object(simple, "MOST_LOOKED_AT", 1):
			self.assertEqual(simple._at_stage("deliver"), [self.name(7511)])
			self.assertEqual(simple._at_stage("submit"), [self.name(7512)])
			groups = {group["key"]: group for group in as_user(self.keeper, simple.home)["groups"]}
			self.assertEqual([row["name"] for row in groups["pack"]["rows"]], [waits.name])
			listed = as_user(self.sales, simple.orders, "submit")["rows"]
			self.assertEqual([row["number"] for row in listed], ["7512"])
		self.assertEqual(draft.docstatus, 0)

	def test_a_storekeepers_page_asks_no_more_for_ten_orders_than_for_two(self):
		"""Counted on 27 Dec 2026: eight questions to the database for each order that waits."""

		def asked():
			as_user(self.keeper, simple.home)
			with patch.object(frappe.db, "sql", wraps=frappe.db.sql) as sql:
				groups = as_user(self.keeper, simple.home)["groups"]
			return len(next(group for group in groups if group["key"] == "pack")["rows"]), sql.call_count

		for number in (7521, 7522):
			self.pick_up(number)
		few, before = asked()
		for number in range(7523, 7531):
			self.pick_up(number, shipping_lines=FLAT_RATE)
		many, after = asked()
		self.assertEqual(many, few + 8)
		self.assertLessEqual(after, before + 2)

	def test_an_order_for_another_country_names_it_before_it_is_packed(self):
		away = {
			"first_name": "Maya",
			"address_1": "1200 Sample Street",
			"city": "Oakland",
			"state": "CA",
			"postcode": "94601",
		}
		company = frappe.db.get_value(CONNECTION, self.connection, "order_company")
		country = frappe.db.get_value("Company", company, "country")
		home = frappe.db.get_value("Country", country, "code")
		there = "us" if home != "us" else "ca"
		name = frappe.db.get_value("Country", {"code": there}, "name")
		for number, code in ((7541, there), (7542, home)):
			self.kept_order(
				number, shipping_lines=FLAT_RATE, shipping={**away, "country": code.upper()}
			).submit()
		page = as_user(self.sales, simple.order, self.name(7541))
		self.assertEqual(page["path"]["kind_words"], f"It is sent abroad, to {name}")
		self.assertEqual(page["delivery"]["where"], f"1200 Sample Street, Oakland, CA, 94601, {name}")
		page = as_user(self.sales, simple.order, self.name(7542))
		self.assertEqual(page["path"]["kind_words"], "It is delivered to the customer")
		self.assertEqual(page["delivery"]["where"], "1200 Sample Street, Oakland, CA")
		groups = {group["key"]: group for group in as_user(self.keeper, simple.home)["groups"]}
		lines = {row["title"]: row["line"] for row in groups["pack"]["rows"]}
		told = {title: line for title, line in lines.items() if "7541" in title or "7542" in title}
		self.assertEqual(
			sorted(f"sent abroad, to {name}" in line for line in told.values()), [False, True], told
		)

	def test_a_press_that_was_taken_back_stays_in_the_history(self):
		draft = self.kept_order(7161)
		draft.submit()
		self.press(7161)
		as_user(self.sales, collection.not_ready_after_all, self.name(7161))
		did = self.path(7161)["did"]
		self.assertFalse(any("marked it ready to collect" in line for line in did))
		self.assertRegex(did[-1], r" said on .+ that it was not ready to collect after all\.$")
		# Made ready again: both are told, in their order, and the line "Last:" names the newer one.
		self.press(7161)
		did = self.path(7161)["did"]
		self.assertIn("marked it ready to collect", did[-1])
		self.assertIn("not ready to collect after all", did[-2])

	def test_ready_to_collect_is_for_whoever_sells_the_order_and_whoever_packs_it(self):
		sales_order = self.pick_up(7506)
		self.assertTrue(as_user(self.keeper, collection.may_press, self.kept(7506)))
		self.assertEqual(self.first(self.path(7506))["action"], "ready_to_collect")
		# Accounts read the Sales Order and do neither: no press, and the card says who has it.
		found = self.on_form(self.accounts, "Sales Order", sales_order.name)
		self.assertEqual(found["next"]["buttons"], [])
		self.assertIn("the Sales User or the Stock User role presses Ready to Collect", found["next"]["why"])
		# The storekeeper presses on the Sales Order's form, and the order then waits to be collected.
		as_user(self.keeper, collection.ready_to_collect, sales_order=sales_order.name)
		waits = self.on_form(self.keeper, "Sales Order", sales_order.name)
		self.assertEqual(waits["next"]["title"], "Waiting to be collected")
		self.assertEqual(
			[(button["action"], bool(button.get("minor"))) for button in waits["next"]["buttons"]],
			[("make_note", False), ("not_ready_after_all", True)],
		)
		self.assertTrue(any("marked it ready to collect" in line for line in waits["did"]))
