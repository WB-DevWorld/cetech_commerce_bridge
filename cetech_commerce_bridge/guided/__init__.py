# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The guided way of staff through the store app's part of the work (the owner's walk of staging,
26 Dec 2026: nobody is to hunt for a button, work out which step comes next, or guess the way back).

Nothing in this package holds a rule of its own. Each module reads the ordinary records with the
person's own rights and says, in staff words, where a thing stands, what comes next and who does it.
One module for each stretch of the way:

- ``requests``: before the product. A customer's request, buying and receiving: what is next, whose
  turn it is, and the way back, on the request's own page and over ERPNext's own forms.
- ``product_shops``: two answers for the PIM's page of a product (its hooks ``pim_product_delivery``
  and ``pim_product_in_shops``): what a shop offers for delivery, and how far the product has come at
  each shop, with a Try again for the one shop that did not take it. `docs/FOR_THE_PIM.md`.
- ``orders``: after the product. The steps of one order from paid to handed over, and the next task
  for the person who looks (the one function behind the queue, the order's page and the line on
  ERPNext's own forms).
"""
