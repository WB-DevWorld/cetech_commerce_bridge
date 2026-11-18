# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime

TARGET = {"Category": ("pim_family", "pim_category"), "Attribute": ("pim_attribute",), "Brand": ("brand",)}
FROM_THE_STORE = ("external_instance", "kind", "shop_key", "shop_name", "product_count", "sample_values")


class BridgeMapLine(Document):
	"""One store category, attribute or brand, and what it becomes in the PIM.

	The store app fills it; a PIM Manager says which PIM record it is, or leaves it out.
	"""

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

	def on_trash(self):
		frappe.throw(
			_("A map line is kept. To stop using one, set State to Leave Out."), frappe.ValidationError
		)
