# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A company's settings, or what one place of it keeps differently (company_settings/__init__.py).

One record for the whole company, and one for each storefront, location, market or country that
differs. Saving one sends nothing anywhere: it changes what the store app answers when it is asked
for a setting.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import formatdate, getdate

from cetech_commerce_bridge.company_settings import FIELD, LEVELS, LOCATION, MARKET, WHOLE, catalogue


class BridgeCompanySettings(Document):
	def validate(self):
		if not (self.company and self.level):
			# The save asks for both, in its own words.
			return
		self._check_the_place()
		self._check_it_is_the_only_one()
		self._check_values()
		self._check_days()
		self._check_order()
		self.title = self.words()

	def words(self):
		"""The record in a few words: "CETECH Ghana: whole company", "CETECH Ghana: Matlao app (storefront)"."""
		if self.level == WHOLE:
			return _("{0}: whole company").format(self.company)[:140]
		return _("{0}: {1} ({2})").format(self.company, self.place(), _(self.level).lower())[:140]

	def place(self):
		"""The storefront, location, market or country this record is for; None for the whole company."""
		return self.get(FIELD[self.level]) if self.level in FIELD else None

	def _check_the_place(self):
		for level, fieldname in FIELD.items():
			if level != self.level:
				self.set(fieldname, None)
		if self.level == WHOLE:
			return
		if self.level not in FIELD:
			frappe.throw(
				_("{0} is not a level settings can be kept for. Choose one from the list.").format(
					self.level
				),
				frappe.ValidationError,
			)
		if not self.place():
			frappe.throw(
				_("Choose the {0} these settings are for.").format(_(self.level).lower()),
				frappe.ValidationError,
			)
		if self.level == LOCATION:
			owner = frappe.db.get_value("Warehouse", self.location, "company")
			if owner and owner != self.company:
				frappe.throw(
					_(
						"{0} is a warehouse of {1}, not of {2}. Choose a warehouse of {2}, or keep these settings under {1}."
					).format(self.location, owner, self.company),
					frappe.ValidationError,
				)
		if self.level == MARKET:
			owner = frappe.db.get_value("Bridge Market", self.market, "order_company")
			if owner and owner != self.company:
				frappe.throw(
					_(
						"The orders of the market {0} are booked by {1}, not by {2}. Choose a market of {2}, or keep these settings under {1}."
					).format(self.market, owner, self.company),
					frappe.ValidationError,
				)

	def _check_it_is_the_only_one(self):
		filters = {"company": self.company, "level": self.level, "name": ("!=", self.name)}
		if self.level in FIELD:
			filters[FIELD[self.level]] = self.place()
		other = frappe.db.get_value(self.doctype, filters, "name")
		if other:
			frappe.throw(
				_(
					"There are already settings for {0}. Open them and change them there: a company keeps one record for each place."
				).format(self.words()),
				frappe.ValidationError,
			)

	def _check_values(self):
		seen = set()
		for row in self.values or []:
			setting = catalogue.setting(row.setting)
			if not setting:
				frappe.throw(
					_("Line {0}: {1} is not a setting on the list. Choose one from the list.").format(
						row.idx, row.setting or _("(empty)")
					),
					frappe.ValidationError,
				)
			if setting.key in seen:
				frappe.throw(
					_("{0} is in the list twice. Remove one of the two lines.").format(_(setting.label)),
					frappe.ValidationError,
				)
			seen.add(setting.key)
			row.setting = setting.label
			try:
				row.value = catalogue.kept(setting, row.value)
			except ValueError as problem:
				frappe.throw(str(problem), frappe.ValidationError)
			row.note = " ".join((row.note or "").split()) or None

	def _check_days(self):
		seen = set()
		for row in self.closed_days or []:
			if not row.day:
				continue
			day = getdate(row.day)
			if day in seen:
				frappe.throw(
					_("{0} is in the list of days twice. Remove one of the two lines.").format(
						formatdate(day)
					),
					frappe.ValidationError,
				)
			seen.add(day)
			row.what = row.what or "Closed"
			row.description = " ".join((row.description or "").split()) or None

	def _check_order(self):
		if self.level != WHOLE:
			self.level_order = []
			return
		seen = set()
		for row in self.level_order or []:
			if row.level not in LEVELS:
				frappe.throw(
					_("Line {0} of Which Level Wins: choose Storefront, Location, Market or Country.").format(
						row.idx
					),
					frappe.ValidationError,
				)
			if row.level in seen:
				frappe.throw(
					_("{0} is in Which Level Wins twice. Each level goes there once.").format(_(row.level)),
					frappe.ValidationError,
				)
			seen.add(row.level)
