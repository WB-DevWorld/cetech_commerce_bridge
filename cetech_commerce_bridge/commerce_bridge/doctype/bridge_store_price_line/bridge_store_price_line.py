# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

from frappe.model.document import Document


class BridgeStorePriceLine(Document):
	"""One price, tier or rule the store holds, as the last reading found it. Read only."""
