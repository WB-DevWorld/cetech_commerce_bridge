# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe import _
from frappe.model.document import Document

TEST_FIELDS = (
	"last_test_result",
	"last_tested_on",
	"last_tested_by",
	"last_test_note",
	"store_version",
	"store_currency",
	"products_at_store",
)


class BridgeStoreConnection(Document):
	"""How the store app reaches one store. The key is kept in Frappe's encrypted password store."""

	def validate(self):
		address = (self.store_address or "").strip().lower()
		if not address.startswith("https://"):
			frappe.throw(
				_(
					"The store's address has to start with https://, so that the key never travels unprotected. "
					"Correct the Base URL on the store's External Instance."
				),
				frappe.ValidationError,
			)
		if not self.flags.from_connection_test:
			# A changed key has not been tried yet.
			before = self.get_doc_before_save()
			if (
				before is None
				or self.has_value_changed("consumer_key")
				or self.has_value_changed("consumer_secret")
			):
				for field in TEST_FIELDS:
					self.set(field, None)
				self.last_test_result = "Not Tested"
		self._check_key_shape()
		if self.sending_allowed and self.key_access != "Read and Write":
			frappe.throw(
				_(
					"Sending needs a key made for Read and Write. Make one in the store, enter it here and set "
					"What the Key May Do to Read and Write, or untick Sending to This Store Is Allowed."
				),
				frappe.ValidationError,
			)

		if self.send_prices:
			self._check_price_list()

	def _check_price_list(self):
		if not self.store_price_list:
			frappe.throw(
				_("Choose the Price List for the Store's Prices, or untick Send Prices to This Store."),
				frappe.ValidationError,
			)
		if not frappe.db.get_value("Price List", self.store_price_list, "selling"):
			frappe.throw(
				_("{0} is not a selling price list. Choose one used for selling.").format(
					self.store_price_list
				),
				frappe.ValidationError,
			)

	def _check_key_shape(self):
		"""WooCommerce keys start ck_ and cs_. Catch a key pasted into the wrong box, without showing it."""
		pairs = (("consumer_key", "ck_", _("Consumer Key")), ("consumer_secret", "cs_", _("Consumer Secret")))
		for field, prefix, label in pairs:
			value = self.get(field)
			if not value or set(str(value)) == {"*"}:
				continue
			if not str(value).startswith(prefix):
				frappe.throw(
					_(
						"A WooCommerce {0} starts with {1}. Check that it was pasted into the right box."
					).format(label, prefix),
					frappe.ValidationError,
				)
