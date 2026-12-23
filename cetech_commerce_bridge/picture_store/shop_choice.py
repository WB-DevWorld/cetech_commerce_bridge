# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""What one shop shows of a product's pictures, videos and documents, as chosen in the PIM (PIM D42).

The PIM applies the choice when it seals a listing: the sealed ``media`` holds what the shop shows, in
its order. What a list cannot say is **Kept in the Shop**: an empty list would wipe what the shop has.
The sealed copy then says ``media_choice: {"pictures": "kept", ...}``, and nothing at all is sent about
them. A sealed copy without ``media_choice`` shows the shared set.
"""

KEPT = "kept"


def keeps_pictures(payload):
	return ((payload or {}).get("media_choice") or {}).get("pictures") == KEPT


def keeps_documents(payload):
	"""Videos and documents are one choice."""
	return ((payload or {}).get("media_choice") or {}).get("videos_and_documents") == KEPT


def media_of(model, surface):
	"""What the PIM chose for a storefront that has no listing of its own; None when it does not say
	(an older PIM, or a product that is not approved as it stands)."""
	try:
		from cetech_pim.api import media_for_shop
	except ImportError:
		return None
	return media_for_shop(model, surface) if model and surface else None
