# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Everything about a Medusa store (Medusa v2, the shop CETECH runs itself).

- ``client``: the one place that talks to a Medusa store, through its admin API.
- ``connection``: Test the connection, which only reads.
- ``locations``: which ERPNext company, warehouse and cost centre each Medusa stock location
  stands for, read from the location's own metadata at Medusa.
- ``stock``: what may be sold of each item at each location, put on the send list.
- ``sender``: hands a stock figure from the send list to the store.
- ``orders``: Medusa orders read into Store Orders, one for each company, then made into
  draft Sales Orders. Nothing is ever submitted.

Two ERPNext companies sell through the same Medusa (the owner's decision of 14 Dec 2026): each
has its own stock locations, whose metadata names the company, warehouse and cost centre.
ERPNext keeps the physical stock and the money; Medusa keeps the online reservations.
See docs/MEDUSA.md.
"""

SYSTEM_CODE = "medusa"
