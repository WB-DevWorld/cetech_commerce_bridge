"""The one thing the order's line changes on a courier's Shipment by itself: sending the goods again
after a delivery that failed.

ERPNext lets a Delivery Note be in one submitted Shipment only (its Shipment refuses a second: "is
already in Shipment"), so goods that came back cannot go out with a new one while the first stands.
They go out with the same Shipment: a new day of collection, and Tracking Status In Progress again.
Both fields may be changed on a submitted Shipment in ERPNext, the change is saved as the person who
presses and with their rights, and ERPNext's own record of the Shipment's changes keeps the failed
try, which is where "Everything so far" reads it from (guided/orders.py).

No rule, right, status or switch is new. Everything else on a Shipment is done in ERPNext's form.
"""

import frappe
from frappe import _
from frappe.utils import getdate, nowdate

SHIPMENT = "Shipment"
RETURNED = "Returned"
ON_ITS_WAY = "In Progress"


@frappe.whitelist(methods=["POST"])
def send_again(shipment, day):
	"""Shipment ``shipment`` says Returned: the courier collects the same goods again on ``day``."""
	if not shipment or not frappe.db.exists(SHIPMENT, shipment):
		frappe.throw(_("This Shipment was not found. Nothing was changed."))
	doc = frappe.get_doc(SHIPMENT, shipment)
	if not doc.has_permission("write"):
		frappe.throw(
			_("You may not change this Shipment. Someone with the Stock Manager role sends it again."),
			frappe.PermissionError,
		)
	if doc.docstatus != 1 or doc.tracking_status != RETURNED:
		frappe.throw(
			_(
				"Shipment {0} does not say that its goods came back, so there is nothing to send again. Nothing was changed."
			).format(doc.name)
		)
	if not day or getdate(day) < getdate(nowdate()):
		frappe.throw(
			_("The day the courier collects the goods again cannot be in the past. Nothing was changed.")
		)
	doc.pickup_date = getdate(day)
	doc.tracking_status = ON_ITS_WAY
	doc.save()
	return {"name": doc.name, "pickup_date": str(doc.pickup_date)}
