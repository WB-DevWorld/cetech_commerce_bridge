# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt


def picture_words(product_model):
	"""What each picture of an approved product shows, by its code (PIM D41, from cetech_pim after
	0.28); empty with an older PIM. For people who cannot see the picture, and for search."""
	try:
		from cetech_pim.api import picture_descriptions
	except ImportError:
		return {}
	return picture_descriptions(product_model) if product_model else {}
