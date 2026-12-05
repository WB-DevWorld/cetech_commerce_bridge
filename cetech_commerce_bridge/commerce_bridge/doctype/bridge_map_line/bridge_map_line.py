# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from cetech_pim.publication.identity import record_external_identity
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

TARGET = {"Category": ("pim_family", "pim_category"), "Attribute": ("pim_attribute",), "Brand": ("brand",)}
TARGET_FIELDS = tuple(field for fields in TARGET.values() for field in fields)
MAPPING = "PIM External Entity Mapping"
FROM_THE_STORE = ("external_instance", "kind", "shop_key", "shop_name", "product_count", "sample_values")


def keep_category_number(line):
	"""A store category mapped to a PIM category: keep the store's category number in the PIM.

	That is what a store plan needs before a product in that category can be sent. Only when the
	PIM category holds no number at this store yet, and the number is no other PIM category's:
	the PIM keeps one number for one record. Otherwise nothing is written, and the person is told.
	"""
	held = frappe.db.get_value(
		MAPPING,
		{
			"external_instance": line.external_instance,
			"internal_doctype": "PIM Category",
			"internal_name": line.pim_category,
			"external_entity_type": "category",
		},
		"external_id",
	)
	if held:
		if held != line.shop_key:
			frappe.msgprint(
				_(
					"PIM category {0} already has the store's category number {1}, so number {2} was not "
					"kept for it. Products are sent to category {1}."
				).format(line.pim_category, held, line.shop_key),
				alert=True,
			)
		return
	frappe.db.savepoint("bridge_map_category")
	try:
		record_external_identity(
			line.external_instance, "PIM Category", line.pim_category, line.shop_key, "category"
		)
	except frappe.ValidationError:
		frappe.db.rollback(save_point="bridge_map_category")
		frappe.clear_last_message()
		frappe.msgprint(
			_(
				"The store's category number {0} is already kept for another PIM category, so it was not "
				"kept for {1}."
			).format(line.shop_key, line.pim_category),
			alert=True,
		)


class BridgeMapLine(Document):
	"""One store category, attribute or brand, and what it becomes in the PIM.

	The store app fills it; a PIM Manager says which PIM record it is, or leaves it out.
	"""

	def __setup__(self):
		# What it becomes in the PIM is a PIM Manager's choice, or the store app's suggestion. Frappe
		# would fill these boxes of a new line from a User Permission of whoever updates the map, when
		# it is marked as default or is their only one for that kind of record (where and how:
		# `bridge_b2bking_group.py`), and the line would read as mapped. Frappe calls this as it makes
		# the line in memory, just after emptying the list.
		self.dont_update_if_missing = [*self.dont_update_if_missing, *TARGET_FIELDS]

	def validate(self):
		if self.flags.from_intake:
			if self.state == "Mapped" and not self.decided_by:
				self._decided()
			return
		before = self.get_doc_before_save()
		if before:
			changed = [
				field
				for field in FROM_THE_STORE
				if str(before.get(field) or "") != str(self.get(field) or "")
			]
			if changed:
				frappe.throw(
					_("What the store has is filled by the store app and cannot be changed here."),
					frappe.ValidationError,
				)
		targets = [field for field in TARGET.get(self.kind, ()) if self.get(field)]
		if self.state == "Leave Out":
			for field in TARGET.get(self.kind, ()):
				self.set(field, None)
		elif targets:
			self.state = "Mapped"
		elif self.state in ("Mapped", "Suggested"):
			frappe.throw(
				_("Say which PIM record it becomes, or set State to Leave Out."), frappe.ValidationError
			)
		self._decided()

	def _decided(self):
		self.decided_by = frappe.session.user
		self.decided_on = now_datetime()

	def on_update(self):
		if self.kind == "Category" and self.state == "Mapped" and self.pim_category:
			keep_category_number(self)

	def on_trash(self):
		frappe.throw(
			_("A map line is kept. To stop using one, set State to Leave Out."), frappe.ValidationError
		)
