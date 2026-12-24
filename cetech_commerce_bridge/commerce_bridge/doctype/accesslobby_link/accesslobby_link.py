# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document

from cetech_commerce_bridge.signin import sessions


class AccessLobbyLink(Document):
	def on_trash(self):
		"""Taking the connection away ends what was opened with it."""
		sessions.end_for_user(self.user, "Connection taken away")
