# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from cetech_pim.publication.identity import record_external_identity
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, escape_html, get_fullname, now_datetime

from cetech_commerce_bridge.sending import MANAGER_ROLES
from cetech_commerce_bridge.woocommerce.catalogue_import import plain_words

TARGET = {"Category": ("pim_family", "pim_category"), "Attribute": ("pim_attribute",), "Brand": ("brand",)}
TARGET_FIELDS = tuple(field for fields in TARGET.values() for field in fields)
MAPPING = "PIM External Entity Mapping"
LINE = "Bridge Map Line"
FROM_THE_STORE = ("external_instance", "kind", "shop_key", "shop_name", "product_count", "sample_values")
SENDING_FIELDS = ("sent_here", "sending_note", "sending_chosen_by")


def keep_category_number(line):
	"""A store category mapped to a PIM category: keep the store's category number in the PIM.

	That is what a store plan needs before a product in that category can be sent. The PIM keeps
	one number for one category, and a number for one category only. The first store category
	mapped to a PIM category keeps its number, with one exception: of several store categories of
	the same name mapped to one PIM category, the one with the most products is kept, unless a
	person chose another (`to_the_largest_of_its_name`). The staging shop has two "Building
	Materials", with 72 products and with 4, and the one with 4 had been kept (rehearsal of 5 Dec
	2026). Nothing is chosen silently: the person is told, and every line mapped to the PIM
	category says where its products are sent (`settle_sending`).
	"""
	held = _held(line.external_instance, line.pim_category)
	if not held:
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
					"kept for {1}. Choose another store category for {1}."
				).format(line.shop_key, _category_name(line.pim_category)),
				alert=True,
			)
	moved = to_the_largest_of_its_name(line.external_instance, line.pim_category)
	if moved:
		before, after = moved
		frappe.msgprint(
			_(
				"Products in PIM category {0} are now sent to store category {1} ({2}, {3}), the store's "
				"category of this name with the most products, in place of store category {4} ({5}). To "
				"send them to another, open its line and press Send products here."
			).format(
				_category_name(line.pim_category),
				after.shop_key,
				escape_html(after.shop_name),
				_products(after.product_count),
				before.shop_key,
				_products(before.product_count),
			),
			alert=True,
		)
	elif held and held.external_id != line.shop_key:
		frappe.msgprint(
			_(
				"PIM category {0} already has another store category's number, so this store category's "
				"number, {1}, was not kept for it. Products in PIM category {0} are sent to that other "
				"store category, named under Where Products Are Sent on this line. To send them to this "
				"one instead, press Send products here."
			).format(_category_name(line.pim_category), line.shop_key),
			alert=True,
		)
	settle_sending(line.external_instance, line.pim_category)


def to_the_largest_of_its_name(store, category):
	"""Move the PIM category's kept number to the same-named store category with the most products.

	Only from a store category mapped to it whose choice no person made, and only to one with
	more products. Returns (the line it was on, the line it is on now), or None when it stays.
	"""
	held = _held(store, category)
	if not held:
		return None
	holder = _line_of(store, held.external_id)
	if not holder or holder.sending_chosen_by or holder.state != "Mapped" or holder.pim_category != category:
		return None
	name = _same_name(holder.shop_name)
	larger = [
		line
		for line in _mapped_lines(store, category)
		if _same_name(line.shop_name) == name and cint(line.product_count) > cint(holder.product_count)
	]
	if not larger:
		return None
	target = larger[0]
	if _kept_for_another(store, category, target.shop_key):
		return None
	frappe.db.savepoint("bridge_map_largest")
	try:
		frappe.delete_doc(MAPPING, held.name, ignore_permissions=True, force=True)
		record_external_identity(store, "PIM Category", category, target.shop_key, "category")
	except frappe.ValidationError:
		frappe.db.rollback(save_point="bridge_map_largest")
		frappe.clear_last_message()
		return None
	return holder, target


def settle_sending(store, category):
	"""Write on each store category mapped to this PIM category whether its products are sent to it, and why.

	The store category whose number the PIM keeps is ticked; when others are mapped to the same
	PIM category, it names them, and each of them names the one products go to and how to choose
	it instead. Asks nothing of the store.
	"""
	if not category:
		return
	lines = _mapped_lines(store, category)
	held = _held(store, category)
	number = held.external_id if held else None
	holder = next((line for line in lines if line.shop_key == number), None)
	others = [line for line in lines if line is not holder]
	label = _category_name(category)
	largest = bool(holder) and _the_largest_of_its_name(holder, others)
	for line in lines:
		if line is holder:
			note = _sent_here(label, line, others, largest) if others else None
		elif holder:
			note = _sent_elsewhere(label, line, holder, largest)
		elif number:
			note = _(
				"Products in PIM category {0} are sent to store category {1}, not to this one. To send "
				"them here instead, press Send products here."
			).format(label, number)
		elif taken := _kept_for_another(store, category, line.shop_key):
			# Send products here would be refused on this line: say why, and what to do instead.
			note = _(
				"No store category is kept for PIM category {0} yet, so its products cannot be sent to "
				"the store. This store category's number, {1}, is kept for PIM category {2}: map "
				"another store category to {0}."
			).format(label, line.shop_key, _category_name(taken))
		else:
			note = _(
				"No store category is kept for PIM category {0} yet, so its products cannot be sent to "
				"the store. Press Send products here on the line of the store category they belong in."
			).format(label)
		frappe.db.set_value(
			LINE,
			line.name,
			{"sent_here": 1 if line is holder else 0, "sending_note": note},
			update_modified=False,
		)


@frappe.whitelist(methods=["POST"])
def send_products_here(line):
	"""A PIM Manager chooses this store category for its PIM category's products. The choice stays."""
	user = frappe.session.user
	if user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles(user))):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
	doc = frappe.get_doc(LINE, line)
	if doc.kind != "Category" or doc.state != "Mapped" or not doc.pim_category:
		frappe.throw(
			_(
				"Map this store category to a PIM category first, then choose it for that category's products."
			),
			frappe.ValidationError,
		)
	taken = _kept_for_another(doc.external_instance, doc.pim_category, doc.shop_key)
	if taken:
		frappe.throw(
			_(
				"The store's category number {0} is kept for PIM category {1}, so it cannot be kept for {2} "
				"too. Choose another store category for {2}."
			).format(doc.shop_key, _category_name(taken), _category_name(doc.pim_category)),
			frappe.ValidationError,
		)
	held = _held(doc.external_instance, doc.pim_category)
	if not held or held.external_id != doc.shop_key:
		if held:
			frappe.delete_doc(MAPPING, held.name, ignore_permissions=True, force=True)
		record_external_identity(
			doc.external_instance, "PIM Category", doc.pim_category, doc.shop_key, "category"
		)
	frappe.db.sql(
		f"""update `tab{LINE}` set sending_chosen_by = null
		where external_instance = %s and kind = 'Category' and pim_category = %s and name != %s""",
		(doc.external_instance, doc.pim_category, doc.name),
	)
	frappe.db.set_value(LINE, doc.name, "sending_chosen_by", user, update_modified=False)
	settle_sending(doc.external_instance, doc.pim_category)
	return _("Products in PIM category {0} are sent to this store category from now on.").format(
		_category_name(doc.pim_category)
	)


def _the_largest_of_its_name(holder, others):
	"""Whether the store category products go to has more products than every other of its name.

	Not so when the rule's move to a larger one was refused (as when the server's list of waiting
	work is full, and Frappe refuses the removal of the kept number): then it was the first mapped.
	"""
	name = _same_name(holder.shop_name)
	same = [other for other in others if _same_name(other.shop_name) == name]
	return bool(same) and all(cint(holder.product_count) > cint(other.product_count) for other in same)


def _sent_here(label, line, others, largest):
	listed = "; ".join(
		_("store category {0} ({1}, {2})").format(
			other.shop_key, escape_html(other.shop_name), _products(other.product_count)
		)
		for other in others
	)
	if line.sending_chosen_by:
		why = _("{0} chose this one.").format(escape_html(get_fullname(line.sending_chosen_by)))
	elif largest:
		why = _("Of the store's categories of this name, this one has the most products.")
	else:
		why = _("This one was the first mapped to {0}.").format(label)
	return _(
		"Products in PIM category {0} are sent to this store category. {1} Also mapped to {0}: {2}. To send "
		"them to one of those instead, open its line and press Send products here."
	).format(label, why, listed)


def _sent_elsewhere(label, line, holder, largest):
	there = _("store category {0} ({1}, {2})").format(
		holder.shop_key, escape_html(holder.shop_name), _products(holder.product_count)
	)
	if holder.sending_chosen_by:
		why = _("{0} chose that one.").format(escape_html(get_fullname(holder.sending_chosen_by)))
	elif largest and _same_name(holder.shop_name) == _same_name(line.shop_name):
		why = _("Of the store's categories of this name, that one has the most products.")
	elif largest:
		why = _("Of the store's categories named {0}, that one has the most products.").format(
			escape_html(holder.shop_name)
		)
	else:
		why = _("That one was the first mapped to {0}.").format(label)
	return _(
		"Products in PIM category {0} are sent to {1}, not to this one. {2} To send them here instead, "
		"press Send products here."
	).format(label, there, why)


def _held(store, category):
	"""The store category number the PIM keeps for this PIM category, with its record's name."""
	return frappe.db.get_value(
		MAPPING,
		{
			"external_instance": store,
			"internal_doctype": "PIM Category",
			"internal_name": category,
			"external_entity_type": "category",
		},
		["name", "external_id"],
		as_dict=True,
	)


def _kept_for_another(store, category, number):
	"""The other PIM category this store category number is kept for, if any."""
	return frappe.db.get_value(
		MAPPING,
		{
			"external_instance": store,
			"internal_doctype": "PIM Category",
			"internal_name": ("!=", category),
			"external_id": number,
			"external_entity_type": "category",
		},
		"internal_name",
	)


def _line_of(store, number):
	return frappe.db.get_value(
		LINE,
		{"external_instance": store, "kind": "Category", "shop_key": number},
		["name", "shop_key", "shop_name", "product_count", "state", "pim_category", "sending_chosen_by"],
		as_dict=True,
	)


def _mapped_lines(store, category):
	"""The store categories mapped to this PIM category, the one with the most products first."""
	return frappe.get_all(
		LINE,
		filters={"external_instance": store, "kind": "Category", "state": "Mapped", "pim_category": category},
		fields=["name", "shop_key", "shop_name", "product_count", "sending_chosen_by"],
		order_by="product_count desc, name asc",
	)


def _same_name(name):
	return plain_words(name).casefold()


def _category_name(category):
	"""The PIM category's name, ready to be shown in a message or a note."""
	name = frappe.db.get_value("PIM Category", category, "category_name") if category else None
	return escape_html(name or category or "")


def _products(count):
	count = cint(count)
	return _("1 product") if count == 1 else _("{0} products").format(count)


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
		before = self.get_doc_before_save()
		if before:
			# Where products are sent is written by the store app and by Send products here only.
			for field in SENDING_FIELDS:
				self.set(field, before.get(field))
		if self.flags.from_intake:
			if self.state == "Mapped" and not self.decided_by:
				self._decided()
			return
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
		if self.kind != "Category":
			return
		if self.state == "Mapped" and self.pim_category:
			keep_category_number(self)
		elif any(self.get(field) for field in SENDING_FIELDS):
			frappe.db.set_value(
				LINE,
				self.name,
				{"sent_here": 0, "sending_note": None, "sending_chosen_by": None},
				update_modified=False,
			)
		before = self.get_doc_before_save()
		if before and before.pim_category and before.pim_category != self.pim_category:
			# The store categories still mapped to the PIM category it left say afresh where theirs go.
			settle_sending(self.external_instance, before.pim_category)
		# What was just written went to the database only; the saved form is drawn from this
		# document, so it carries the new values too, and shows them without a reload (review of
		# 0.13.3, finding 3: the line products now go to still read unticked, with the button).
		now = frappe.db.get_value(LINE, self.name, SENDING_FIELDS, as_dict=True) or {}
		for field in SENDING_FIELDS:
			self.set(field, now.get(field))

	def on_trash(self):
		frappe.throw(
			_("A map line is kept. To stop using one, set State to Leave Out."), frappe.ValidationError
		)
