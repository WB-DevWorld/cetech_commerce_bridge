# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""An order from paid to handed over, as each person is guided through it (guided/orders.py).

One function decides an order's steps and the next task of the person who looks; the list on Orders
and Shops, the order's page and the line on ERPNext's forms all ask it. So these tests ask it as a
sales person, a storekeeper and accounts, for an order the customer collects and one that is
delivered. No shop is reached: the stand-ins of the order tests answer. Sales Orders, Delivery Notes
and Payment Entries are ERPNext's own.
"""

import frappe
from cetech_pim.tests.factories import make_user
from erpnext.selling.doctype.sales_order.sales_order import make_delivery_note

from cetech_commerce_bridge import collection, dispatch, simple, wording
from cetech_commerce_bridge.guided import orders as guided
from cetech_commerce_bridge.tests.test_collection import FLAT_RATE, CollectCase, as_user
from cetech_commerce_bridge.tests.test_orders import CONNECTION
from cetech_commerce_bridge.tests.test_payments import cash_account
from cetech_commerce_bridge.woocommerce.orders import ORDER

KEYS = {
	"name",
	"number",
	"shop",
	"company",
	"kind",
	"kind_words",
	"customer",
	"total",
	"steps",
	"did",
	"next",
	"also",
	"others",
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

		packs = self.on_form(self.keeper, "Sales Order", draft.name)
		self.assertEqual(
			(self.first(packs)["action"], self.first(packs)["label"]), ("make_note", "Make its Delivery Note")
		)
		self.assertIn("someone with the Sales User role presses Ready to Collect", packs["next"]["why"])
		# A storekeeper has no press for Ready to Collect: it is not among the buttons.
		self.assertNotIn("ready_to_collect", [button["action"] for button in packs["next"]["buttons"]])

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

		# Handed over, once: nothing is left to press for anybody.
		as_user(self.keeper, submit, "Delivery Note", note.name)
		for user in (self.sales, self.lead):
			found = self.path(7101, user)
			self.assertEqual({state for _key, state in self.states(found)}, {"done"}, user.name)
			self.assertEqual(found["next"]["buttons"], [], user.name)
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
			[key for key, _state in self.states(found)], ["order", "sales_order", "packed", "sent"]
		)
		draft.submit()
		found = self.path(7201)
		self.assertEqual(self.steps(found)["packed"]["state"], "here")
		self.assertEqual(self.first(found)["label"], "Make its Delivery Note")
		self.assertEqual(found["queue"]["key"], "deliver")
		packs = self.on_form(self.keeper, "Sales Order", draft.name)
		self.assertEqual(self.first(packs)["action"], "make_note")
		self.assertEqual(packs["next"]["why"], "Pack the goods. Then make its Delivery Note here.")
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
		self.assertEqual({state for _key, state in self.states(found)}, {"done"})
		# Nothing names its Delivery Note on a run or a Shipment, so no step claims that it arrived.
		self.assertNotIn("arrived", self.steps(found))
		self.assertTrue(any("sent it out on" in line for line in found["did"]))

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
		self.assertEqual((board["action"], board["route"]), ("route", "dispatch-board"))

		def with_shipments(*statuses):
			facts = guided._facts(self.kept(7202))
			facts.shipments = [
				frappe._dict(name=f"SHIP-{index}", tracking_status=status)
				for index, status in enumerate(statuses)
			]
			return facts

		self.assertEqual(guided._on_the_way(with_shipments("In Progress"))[0], "waiting")
		self.assertEqual(guided._on_the_way(with_shipments("Delivered")), ("done", "the customer has it"))
		failed = with_shipments("Returned")
		self.assertEqual(guided._on_the_way(failed)[0], "blocked")
		card = as_user(self.sales, guided._failed_delivery, failed)
		self.assertEqual((card["title"], card["buttons"]), ("The delivery failed", []))
		self.assertEqual(card["who"], "Someone with the Stock Manager role does this.")
		# Sent again: it waits, and says that one delivery failed.
		again = with_shipments("Returned", "In Progress")
		self.assertEqual(guided._on_the_way(again), ("waiting", "a delivery failed. It is on its way again"))
		self.assertIsNone(guided._failed_delivery(again))
		# A rider's stop that is marked says the customer has it.
		facts = guided._facts(self.kept(7202))
		facts.stops = [frappe._dict(delivery_note=note.name, visited=1, parent="TRIP-1")]
		facts.visited = [note.name]
		self.assertEqual(guided._on_the_way(facts), ("done", "the customer has it"))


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
			self.assertEqual(self.actions(found), ["open", "deal_with"], status)
			button = self.first(found)
			self.assertEqual(
				(button["label"], button["doctype"], button["name"]),
				("Cancel or change the Sales Order", "Sales Order", sales_order.name),
				status,
			)
			self.assertIn("Nothing is cancelled until you cancel it there", button["does"])
			self.assertIn(sales_order.name, found["next"]["why"])
			steps = self.steps(found)
			for key in ("ready", "handed_over"):
				self.assertEqual(
					(steps[key]["state"], steps[key]["note"]),
					("blocked", "Blocked: the shop cancelled or refunded this order"),
					(status, key),
				)
			self.assertNotIn("here", [state for key, state in self.states(found)], status)

			# Somebody who may not decide is told who does, and has nothing to press.
			asked = self.path(number, self.sales)
			self.assertEqual(asked["next"]["buttons"], [], status)
			self.assertEqual(asked["next"]["who"], "A Sales Manager does this.", status)

			# On the Sales Order itself nothing opens it again: the words say what to do there.
			on_form = self.on_form(self.lead, "Sales Order", sales_order.name)
			self.assertEqual(self.actions(on_form), ["deal_with"], status)
			self.assertIn("Dealt With by Hand", on_form["next"]["tip"], status)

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

	def test_a_draft_sales_order_is_changed_or_deleted(self):
		draft = self.kept_order(7325)
		self.mark(7325, "refunded", draft.name)
		button = self.first(self.path(7325, self.lead))
		self.assertEqual(
			(button["action"], button["label"]), ("open", "Change or delete the draft Sales Order")
		)

	def test_its_draft_payment_is_not_offered_for_booking(self):
		self.payments_on()
		self.taken_back(7326, "refunded", payment_method="paystack")
		payment = self.kept(7326).payment_entry
		self.assertTrue(payment)
		found = self.path(7326, self.lead)
		self.assertEqual(
			(self.steps(found)["payment"]["state"], self.steps(found)["payment"]["note"]),
			("blocked", "Blocked: not to be booked: the shop cancelled or refunded this order"),
		)
		self.assertTrue(any("not to be booked" in line for line in found["others"]))
		books = self.on_form(self.accounts, "Payment Entry", payment)
		self.assertEqual(books["next"]["title"], "Do not book this payment as it is")
		self.assertEqual(books["next"]["buttons"], [])
		# The row among Payments to book says the same, and still opens the draft.
		[group] = [
			found for found in as_user(self.accounts, guided.home_groups, False) if found["key"] == "book"
		]
		[row] = [found for found in group["rows"] if found["name"] == payment]
		self.assertEqual(row["title"], "Order 7326: do not book this payment as it is")
		self.assertIn("the shop cancelled or refunded this order", row["line"])
		self.assertEqual(frappe.db.get_value("Payment Entry", payment, "docstatus"), 0)

	def test_a_part_refunded_order_keeps_its_payment_check(self):
		# Part of it was refunded: the Sales Order is changed and the order goes on (docs/ORDERS.md).
		self.taken_back(7327, "pending / partially_refunded", 1)
		found = self.path(7327, self.lead)
		self.assertEqual(found["next"]["title"], "Check the payment")
		self.assertEqual(self.actions(found)[0], "accept_payment")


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
		with self.assertRaises(frappe.PermissionError):
			as_user(self.accounts, simple.home)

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
			(False, "Check the Sales Order Someone with the Sales User role does this."),
		)

	def test_ready_to_collect_stays_with_whoever_may_change_the_sales_order(self):
		self.pick_up(7506)
		self.assertFalse(as_user(self.keeper, collection.may_press, self.kept(7506)))
		with self.assertRaises(frappe.PermissionError):
			as_user(self.keeper, collection.ready_to_collect, self.name(7506))
		self.assertEqual(self.first(self.path(7506))["action"], "ready_to_collect")
