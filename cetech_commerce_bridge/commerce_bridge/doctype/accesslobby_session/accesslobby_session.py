# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

import frappe
from frappe.model.document import Document
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now


class AccessLobbySession(Document):
	@staticmethod
	def clear_old_logs(days=30):
		"""Frappe's Log Settings call this each day. No session lasts longer than half a day."""
		table = frappe.qb.DocType("AccessLobby Session")
		frappe.db.delete(table, filters=(table.creation < (Now() - Interval(days=days))))
