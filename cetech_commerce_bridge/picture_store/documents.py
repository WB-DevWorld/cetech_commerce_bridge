# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""A product's manuals, datasheets and videos, as addresses a shop's page can link to."""

import frappe
from frappe.utils import cint, get_url

from cetech_commerce_bridge.picture_store import copies

ASSET = "PIM Media Asset"


def documents_of(media):
	"""``documents`` and ``videos`` of a sealed listing: each a ``title``, ``kind`` and ``url``.

	A document's address is its copy in the public picture store, an https address the PIM holds, or
	a public file of this site; a private one with no copy is left out. A video is the web address
	the PIM holds (YouTube). ``waiting``: a document is being copied; ``patient``: and is new enough
	to wait for.
	"""
	found = frappe._dict(documents=[], videos=[], waiting=False, patient=False)
	for row in media or []:
		if row.get("asset_kind") not in ("Document", "Video"):
			continue
		copy = copies.copy_of(row)
		if copy and copy.state == copies.WAITING:
			found.waiting = True
			found.patient = found.patient or copy.patient
			continue
		if copy and copy.state == copies.TAKEN_DOWN:
			continue
		url = copy.url if copy and copy.state == copies.READY else _own_address(row)
		if url:
			title = frappe.db.get_value(ASSET, {"asset_code": row.get("asset_code")}, "asset_name")
			line = {"title": title or row.get("file_name") or "", "kind": row.get("media_role"), "url": url}
			(found.videos if row["asset_kind"] == "Video" else found.documents).append(line)
	return found


def _own_address(row):
	if row.get("external_url"):
		url = str(row["external_url"]).strip()
	elif row.get("file"):
		file = frappe.db.get_value("File", row["file"], ["file_url", "is_private"], as_dict=True)
		if not file or cint(file.is_private) or not str(file.file_url or "").startswith("/files/"):
			return None
		url = get_url(file.file_url)
	else:
		return None
	return url if url.startswith("https://") else None
