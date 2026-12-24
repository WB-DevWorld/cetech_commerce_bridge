# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Delivery HQ: what the store app would send the one delivery authority, and how it checks a charge.

Frank approved the connected-mode design on 23 Dec 2026 (CETECH-ERPNext ADR-0012; contract in
CETECH-ERPNext ``docs/contracts/delivery-hq/``). Delivery HQ decides delivery prices and promises;
this app never prices a delivery. It gives HQ the places and product facts that ERPNext holds, and
checks each order's delivery charge against HQ's frozen record.

This first part talks to nobody. ``masters.py`` builds the four master sets in the contract's
shape, ``quote_check.py`` compares a charged amount with a frozen record, and **Delivery HQ
Settings** shows a preview of what would be sent. Nothing here is called by a scheduled job, a
document event, the send list or order reading. Sending to HQ comes in a later part, with its own
client, once HQ exists.
"""

SETTINGS = "Delivery HQ Settings"
ORIGIN_ROW = "Delivery HQ Origin"
CONTRACT_VERSION = "0.1"
