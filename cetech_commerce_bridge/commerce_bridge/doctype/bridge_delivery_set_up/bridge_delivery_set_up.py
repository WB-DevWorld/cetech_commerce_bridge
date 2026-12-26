# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What one shop offers for delivery and pick-up in one country or place, in words (delivery_setup.py).

Saving one prices nothing and sends nothing. Only the button I have checked this set-up writes who
checked it and when; a change to what the customer is offered takes the check back.
"""

import frappe
from frappe import _
from frappe.model.document import Document

from cetech_commerce_bridge import delivery_setup
from cetech_commerce_bridge.delivery_setup import BY_ENGINE, BY_HAND, BY_MEDUSA
from cetech_commerce_bridge.markets import store_name
from cetech_commerce_bridge.store_kinds import MEDUSA, kind_of


class BridgeDeliverySetup(Document):
	def onload(self):
		self.set_onload("counts", delivery_setup.counts(self))
		self.set_onload("why_not", delivery_setup.why_not(self))
		self.set_onload("store_kind", kind_of(self.external_instance) if self.external_instance else None)
		self.set_onload("hold", delivery_setup.hold_is_on(self.external_instance))

	def validate(self):
		self.place = " ".join((self.place or "").split()) or None
		if not (self.external_instance and self.country):
			# The save asks for both, in its own words.
			return
		self._check_who_keeps_the_rules()
		self._check_it_is_the_only_one()
		self._check_choices()
		self.title = self._words()
		self._keep_the_check()

	def on_update(self):
		delivery_setup.release(self.external_instance)

	def on_trash(self):
		delivery_setup.release(self.external_instance)

	def _words(self):
		where = f"{self.country}, {self.place}" if self.place else self.country
		return f"{store_name(self.external_instance)}: {where}"[:140]

	def _check_who_keeps_the_rules(self):
		medusa = kind_of(self.external_instance) == MEDUSA
		if not self.managed_by:
			self.managed_by = BY_MEDUSA if medusa else BY_HAND
		if self.managed_by == BY_MEDUSA and not medusa:
			frappe.throw(
				_(
					"{0} is not a Medusa store, so its delivery choices are not kept at Medusa. Choose The Delivery Engine at the shop, or By hand."
				).format(store_name(self.external_instance)),
				frappe.ValidationError,
			)
		if self.managed_by == BY_ENGINE and medusa:
			frappe.throw(
				_(
					"{0} is a Medusa store, and the Delivery Engine is a WooCommerce plugin. Choose The shop's own delivery choices (Medusa), or By hand."
				).format(store_name(self.external_instance)),
				frappe.ValidationError,
			)

	def _check_it_is_the_only_one(self):
		for other in frappe.get_all(
			self.doctype,
			filters={
				"external_instance": self.external_instance,
				"country": self.country,
				"name": ("!=", self.name),
			},
			fields=["name", "place"],
		):
			if (other.place or "").casefold() == (self.place or "").casefold():
				frappe.throw(
					_(
						"There is already a delivery set-up for {0}. Open that one and change it, or name another country, region or town here."
					).format(self._words()),
					frappe.ValidationError,
				)

	def _check_choices(self):
		seen = set()
		for row in self.choices or []:
			row.title = " ".join((row.title or "").split())
			row.promise = " ".join((row.promise or "").split()) or None
			# Two choices of one name read from the shop are two of its options, for two areas.
			key = (row.title.casefold(), row.kind, row.shop_reference or "")
			if row.title and key in seen:
				frappe.throw(
					_("The choice {0} is in the list twice. Remove one of the two lines.").format(row.title),
					frappe.ValidationError,
				)
			seen.add(key)

	def _keep_the_check(self):
		"""Only the button writes who checked a set-up. What was checked is what the customer is
		offered: once that changes, the check no longer stands for it."""
		if self.flags.checked_by_a_person:
			return
		before = self.get_doc_before_save()
		self.confirmed_by = before.confirmed_by if before else None
		self.confirmed_on = before.confirmed_on if before else None
		if before and self.confirmed_on and _offer(before) != _offer(self):
			self.confirmed_by = self.confirmed_on = None
			frappe.msgprint(
				_(
					"What this set-up offers was changed, so it has to be checked again. Press I have checked this set-up once it is right."
				),
				alert=True,
			)


def _offer(doc):
	"""What a person checks: the shop, the place, who keeps the rules, and each choice with its promise."""
	return (
		doc.external_instance,
		doc.country,
		(doc.place or "").casefold(),
		doc.managed_by,
		tuple((row.title, row.kind, row.promise or "") for row in doc.choices or []),
	)
