# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Take down now: a file that should never have been public leaves the picture store at once.

For a supplier's invoice, a paper with somebody's name on it or a picture we may not use. **Delete now**
(`cleaning.py`) waits until nothing uses a file any more; this does not:

- the file is deleted whatever still uses it: a product, an Item, a shop or an order;
- it is not copied again, also not as another picture with the same file, while its record says
  **Taken Down**. Shops, Google's file and Items are not given another address of it either;
- the person is told which products and Items to repair, which shops still name it, and which
  addresses to clear in Cloudflare, whose network may go on showing a deleted file for a while.

It does not wait for the round that copies or cleans, which can take twenty minutes: the copying looks
again before it calls a file ready. What this cannot reach: a copy in somebody's browser, and a copy a
shop made for itself. The original in the PIM is not touched.
"""

import hashlib

import frappe
from frappe import _
from frappe.utils import cint, get_url, now_datetime

from cetech_commerce_bridge.picture_store import cleaning, copies
from cetech_commerce_bridge.picture_store.client import PictureStoreClient, StoreProblem
from cetech_commerce_bridge.picture_store.copies import ASSET, COPY, TAKEN_DOWN, WAITING
from cetech_commerce_bridge.sending import MANAGER_ROLES

MOST_NAMED = 50


@frappe.whitelist(methods=["POST"])
def take_down(name):
	"""The button on a copy. Pressed again, it deletes again and says again what is left to do.

	Returns ``files`` deleted, a ``problem`` when the store could not be reached (the file is then
	held back already, but still has to be deleted), and what is left to do: ``products``, ``items``,
	``shops``, ``addresses`` to clear, and ``still_open``, addresses outside the picture store.
	"""
	_check_manager()
	doc = frappe.get_doc(COPY, name)
	digest = doc.original_digest or _digest(doc)
	rows = _same(name, digest)
	for row in rows:
		if row.state != TAKEN_DOWN:
			row.update(
				{
					"state": TAKEN_DOWN,
					"original_digest": digest,
					"problem": None,
					"taken_down_on": now_datetime(),
					"taken_down_by": frappe.session.user,
				}
			)
			row.save(ignore_permissions=True)
	# Held back first, so that it stays so when the store does not answer.
	frappe.db.commit()  # nosemgrep: deleting files cannot be rolled back, so neither may this
	told = frappe._dict(files=0, problem=None)
	try:
		client = PictureStoreClient()
		cleaning._check_owner(client)
		for row in {row.public_url: row for row in rows if row.public_url}.values():
			told.files += cleaning.delete_files(row, client)
	except StoreProblem as exc:
		told.problem = str(exc)
	told.update(_left_to_do(rows, digest))
	copies._tell_the_stores()
	return told


@frappe.whitelist(methods=["POST"])
def allow_again(name):
	"""The way back, for a wrong press: the file is copied again and gets the same addresses."""
	_check_manager()
	doc = frappe.get_doc(COPY, name)
	if doc.state != TAKEN_DOWN:
		frappe.throw(_("This was not taken down."), frappe.ValidationError)
	for row in _same(name, doc.original_digest):
		row.update(
			{"state": WAITING, "tries": 0, "problem": None, "taken_down_on": None, "taken_down_by": None}
		)
		row.save(ignore_permissions=True)
	copies.start_round()


def _check_manager():
	if frappe.session.user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)


def _same(name, digest):
	"""The record and every other one of the very same file."""
	names = {name}
	if digest:
		names.update(frappe.get_all(COPY, filters={"original_digest": digest}, pluck="name"))
	return [frappe.get_doc(COPY, one, for_update=True) for one in sorted(names)]


def _digest(doc):
	"""The digest of a file that was not copied yet, so that it is held back everywhere; or None."""
	try:
		return hashlib.sha256(copies._original(doc)[1]).hexdigest()
	except Exception:
		frappe.clear_last_message()
		return None


def _left_to_do(rows, digest):
	folder = digest[:20] if digest else None
	links = {row.source_url for row in rows if row.source_url}
	addresses = {url for row in rows for url in cleaning.addresses_of(row)}
	assets = {row.media_asset for row in rows if row.media_asset}
	if links | addresses:
		assets.update(
			frappe.get_all(ASSET, filters={"external_url": ("in", list(links | addresses))}, pluck="name")
		)
	products = frappe.get_all(
		"PIM Product Media",
		filters={"media_asset": ("in", list(assets) or [""]), "enabled": 1},
		pluck="product_model",
		distinct=True,
		limit=MOST_NAMED,
	)
	items = frappe.get_all(
		"Item",
		filters={"image": ("in", list(links | addresses) or [""])},
		pluck="name",
		limit=MOST_NAMED,
	)
	shops = cleaning.shops_showing(folder) if folder else []
	return {
		"products": [
			{"name": name, "title": frappe.db.get_value("PIM Product Model", name, "product_name") or name}
			for name in sorted(set(products))
		],
		"items": items,
		"shops": sorted({store for store, _key in shops}),
		"addresses": sorted(addresses),
		"still_open": sorted(links | _open_originals(rows)),
	}


def _open_originals(rows):
	"""The originals anyone can open on this very site, because their file is not private."""
	found = set()
	for row in rows:
		file = row.file and frappe.db.get_value("File", row.file, ["file_url", "is_private"], as_dict=True)
		if file and file.file_url and not cint(file.is_private):
			found.add(get_url(file.file_url))
	return found
