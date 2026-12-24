# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Packing and delivering customer orders (CETECH-ERPNext ADR-0013). Off until Bridge Dispatch Settings says.

- ``router.py``: for each paid order line, where it will come from (a comment on the Sales Order).
- ``board.py``: the shop's packed orders, made into riders' runs (Delivery Trips) with a link each.
- ``rider.py``: what the rider page reads and writes, by the run's link only.
"""

import frappe

SETTINGS = "Bridge Dispatch Settings"
RUN = "Bridge Dispatch Run"


def settings():
	return frappe.get_cached_doc(SETTINGS)
