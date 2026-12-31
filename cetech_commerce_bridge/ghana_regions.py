# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""The region of an address by its name.

A WooCommerce shop writes the region a customer chose as a code: a parcel for Kumasi goes to "AH", and that is
what stood on the order's page, on ERPNext's Address and on the printed Delivery Note. Here the code of a
region of Ghana gets its name (the codes are those of ISO 3166-2, which WooCommerce and Medusa both use; "BA"
is the older Brong-Ahafo that WooCommerce still offers). Whatever is no such code stays as the shop wrote it:
the codes of other countries, such as "CA" on an address in the United States, are what people write there.
"""

GHANA = {
	"AA": "Greater Accra",
	"AF": "Ahafo",
	"AH": "Ashanti",
	"BA": "Brong-Ahafo",
	"BE": "Bono East",
	"BO": "Bono",
	"CP": "Central",
	"EP": "Eastern",
	"NE": "North East",
	"NP": "Northern",
	"OT": "Oti",
	"SV": "Savannah",
	"TV": "Volta",
	"UE": "Upper East",
	"UW": "Upper West",
	"WN": "Western North",
	"WP": "Western",
}


def name_of(address):
	"""The region on a shop's address, WooCommerce's ``state`` or Medusa's ``province``, in words, or ""."""
	written = str(address.get("state") or address.get("province") or "").strip()
	country = str(address.get("country") or address.get("country_code") or "").strip().upper()
	if country != "GH":
		return written
	return GHANA.get(written.upper().removeprefix("GH-"), written)


def on_address(state, country):
	"""The region on an ERPNext Address by its name: one from before 28 Dec 2026 has the shop's code there."""
	return name_of({"state": state, "country": "GH" if country == "Ghana" else None})
