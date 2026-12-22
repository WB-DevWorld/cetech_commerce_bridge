# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Copies of approved product pictures in the public picture store.

A copy is asked for with a picture's row from a listing's sealed copy, so only a picture that was
approved and prepared for a shop is ever made public. For each one, once:

- a JPEG of at most 2048 pixels on its longest side, for Google and WooCommerce;
- WebP files of 400, 800 and 1600 pixels, for pages: a phone loads the size it shows.

A picture is never enlarged: a small original gives fewer sizes. The files' names begin with a
digest of the original, so an address always shows the same picture and can be kept for a year.
A changed picture gets new addresses. Nothing is deleted from the store.

The making runs in the background (the long queue), never while someone waits for a page.
"""

import hashlib
import io
import json
import re
import time
import unicodedata

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime

from cetech_commerce_bridge.picture_store.client import (
	SETTINGS,
	FileRefused,
	PictureStoreClient,
	StoreProblem,
)
from cetech_commerce_bridge.sending import MANAGER_ROLES

COPY = "Bridge Picture Copy"
ASSET = "PIM Media Asset"
WAITING, READY, FAILED = "Waiting", "Ready", "Failed"
JPEG_SIDE = 2048
WEBP_SIDES = (400, 800, 1600)
JPEG_QUALITY = 88
WEBP_QUALITY = 80
# Part of every file's name. Raise it when the sizes or the quality change, so that addresses change too.
RECIPE = "p1"
# A round copies for at most this long; the next one, five minutes later at most, goes on.
ROUND_SECONDS = 20 * 60
MOST_TRIES = 5
# How long a product's change waits for its pictures before it goes without them.
PATIENCE_MINUTES = 60


def is_on():
	return bool(cint(frappe.db.get_single_value(SETTINGS, "enabled")))


# ---------------------------------------------------------------- asking


def copy_of(media):
	"""The public copy of one picture of a sealed listing, or None when the store is off or it has none.

	``media`` is the picture's row in the sealed copy. A picture held as a web address has no copy.
	The answer has ``state``; when Ready also ``jpeg`` and ``sizes`` (smallest first, each with
	``url``, ``width`` and ``height``). A picture asked for the first time is put on the list.
	"""
	if not is_on() or media.get("asset_kind") != "Image" or not media.get("file"):
		return None
	asset = frappe.db.get_value(ASSET, {"asset_code": media.get("asset_code")}, "name")
	if not asset:
		return None
	name = _name(asset, media["file"], media.get("content_hash"))
	found = _read(name)
	if found:
		return found
	doc = frappe.get_doc(
		{
			"doctype": COPY,
			"media_asset": asset,
			"file": media["file"],
			"content_hash": media.get("content_hash"),
			"state": WAITING,
		}
	)
	try:
		doc.insert(ignore_permissions=True, set_name=name)
	except frappe.DuplicateEntryError:
		# Another round asked for the same picture at the same moment.
		frappe.clear_last_message()
	start_round()
	return frappe._dict(state=WAITING, patient=True)


def ready_jpeg(asset):
	"""The public JPEG of a picture as it is now, when there is one. Never asks for a copy."""
	if not is_on():
		return None
	file = frappe.db.get_value(ASSET, asset, "file")
	content_hash = frappe.db.get_value("File", file, "content_hash") if file else None
	found = _read(_name(asset, file, content_hash)) if file else None
	return found.jpeg if found and found.state == READY else None


def _name(asset, file, content_hash):
	return hashlib.sha256(f"{asset}|{file}|{content_hash or ''}".encode()).hexdigest()[:32]


def _read(name):
	row = frappe.db.get_value(COPY, name, ["state", "jpeg_url", "sizes", "creation"], as_dict=True)
	if not row:
		return None
	return frappe._dict(
		state=row.state,
		jpeg=row.jpeg_url,
		sizes=json.loads(row.sizes or "[]"),
		patient=row.creation > add_to_date(now_datetime(), minutes=-PATIENCE_MINUTES),
	)


# ---------------------------------------------------------------- making


def start_round():
	frappe.enqueue(
		"cetech_commerce_bridge.picture_store.copies.copy_waiting",
		queue="long",
		timeout=ROUND_SECONDS + 300,
		job_id="bridge_picture_copies",
		deduplicate=True,
		enqueue_after_commit=True,
	)


def queue_waiting():
	"""Scheduler, every five minutes: go on with pictures that still wait."""
	if is_on() and frappe.db.exists(COPY, {"state": WAITING}):
		start_round()


def copy_waiting(client=None, commit=True):
	"""Copy the pictures that wait, oldest first. Returns how many were copied.

	A trouble with the store itself (its key, its address, no connection) stops the round and is
	kept on the settings: it says nothing about the picture, so no try is counted.
	"""
	if not is_on():
		return 0
	copied = 0
	until = time.monotonic() + ROUND_SECONDS
	names = frappe.get_all(COPY, filters={"state": WAITING}, order_by="tries asc, creation asc", pluck="name")
	if not names:
		return 0
	try:
		client = client or PictureStoreClient()
		for name in names:
			if time.monotonic() > until:
				break
			copied += _copy(frappe.get_doc(COPY, name), client)
			if commit:
				frappe.db.commit()  # nosemgrep: each picture stands alone, and its files are already public
	except StoreProblem as exc:
		_say(str(exc))
	else:
		_say("")
	if commit:
		frappe.db.commit()  # nosemgrep: what this background round found
	if copied:
		_tell_the_stores()
	return copied


def _say(problem):
	frappe.db.set_single_value(SETTINGS, {"last_problem": problem, "last_round_on": now_datetime()})


def _copy(doc, client):
	try:
		title, content = _original(doc)
		files = renditions(content)
	except frappe.ValidationError as exc:
		# Taken away or changed since the approval: trying again would find the same.
		return _failed(doc, str(exc), for_good=True)
	except Exception:
		return _failed(doc, _("The picture could not be opened. Is the file a whole picture?"))
	folder = f"{RECIPE}/{hashlib.sha256(content).hexdigest()[:20]}"
	stem = file_stem(title)
	sizes = []
	for file in files:
		key = f"{folder}/{stem}-{file.side}.{file.ending}"
		try:
			client.put(key, file.content, file.content_type)
		except FileRefused as exc:
			return _failed(doc, str(exc))
		if file.ending == "jpg":
			doc.jpeg_url = client.url(key)
		else:
			sizes.append({"url": client.url(key), "width": file.width, "height": file.height})
	doc.sizes = json.dumps(sizes)
	doc.state = READY
	doc.problem = None
	doc.copied_on = now_datetime()
	doc.save(ignore_permissions=True)
	return 1


def _failed(doc, why, for_good=False):
	doc.tries = cint(doc.tries) + 1
	doc.problem = why
	if for_good or doc.tries >= MOST_TRIES:
		doc.state = FAILED
	doc.save(ignore_permissions=True)
	return 0


def _original(doc):
	"""The picture's title and its bytes, if it is still the picture that was approved."""
	asset = frappe.db.get_value(ASSET, doc.media_asset, ["asset_name", "file", "enabled"], as_dict=True)
	if not asset or not asset.enabled or asset.file != doc.file or not frappe.db.exists("File", doc.file):
		frappe.throw(
			_("The picture was taken away or replaced after it was approved."), frappe.ValidationError
		)
	file = frappe.get_doc("File", doc.file)
	if doc.content_hash and file.content_hash != doc.content_hash:
		frappe.throw(_("The file was changed after the product was approved."), frappe.ValidationError)
	# The file's own bytes, read from disk: Frappe's get_content would turn them into text.
	with open(file.get_full_path(), "rb") as handle:
		return asset.asset_name, handle.read()


def _tell_the_stores():
	"""Products that waited for these pictures go to Medusa now, not at the next hourly round."""
	frappe.enqueue(
		"cetech_commerce_bridge.medusa.products.queue_due_stores",
		queue="long",
		job_id="bridge_products_after_pictures",
		deduplicate=True,
	)


def renditions(content):
	"""The files to store for one picture: the JPEG first, then the WebP sizes, smallest first."""
	from PIL import Image, ImageOps

	image = Image.open(io.BytesIO(content))
	image.seek(0)
	image = ImageOps.exif_transpose(image)
	# A colour profile belongs to the colours it was made for: kept for RGB, dropped when converted.
	profile = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
	if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
		image = image.convert("RGBA")
		image = Image.alpha_composite(Image.new("RGBA", image.size, (255, 255, 255, 255)), image)
	image = image.convert("RGB")
	longest = max(image.size)
	files = [_rendition(image, min(longest, JPEG_SIDE), "jpg", profile)]
	sides = [side for side in WEBP_SIDES if side < longest]
	if longest <= WEBP_SIDES[-1]:
		sides.append(longest)
	return files + [_rendition(image, side, "webp", profile) for side in sides]


def _rendition(image, side, ending, profile):
	from PIL import Image

	image = image.copy()
	image.thumbnail((side, side), Image.Resampling.LANCZOS)
	out = io.BytesIO()
	if ending == "jpg":
		image.save(
			out, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True, icc_profile=profile, exif=b""
		)
	else:
		image.save(out, "WEBP", quality=WEBP_QUALITY, method=4, icc_profile=profile, exif=b"")
	return frappe._dict(
		side=side,
		ending=ending,
		content_type="image/jpeg" if ending == "jpg" else "image/webp",
		content=out.getvalue(),
		width=image.width,
		height=image.height,
	)


def file_stem(title):
	"""The picture's title as a file name: small plain letters, digits and dashes."""
	plain = unicodedata.normalize("NFKD", title or "").encode("ascii", "ignore").decode().lower()
	return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:80].strip("-") or "picture"


# ---------------------------------------------------------------- the test button


@frappe.whitelist(methods=["POST"])
def test_picture_store():
	"""Store a small text file and read it back from the public address. Returns what to tell the person."""
	frappe.only_for("System Manager")
	content = b"CETECH picture store test"
	key = f"{RECIPE}/test/store-test.txt"
	try:
		client = PictureStoreClient()
		client.put(key, content, "text/plain", cache="no-store")
		if client.read_public(key) != content:
			raise StoreProblem(_("The public address gave back something else. Check the public address."))
	except StoreProblem as exc:
		return {"ok": False, "message": str(exc)}
	return {
		"ok": True,
		"message": _("It works: a test file was stored and read back from the public address."),
	}


@frappe.whitelist(methods=["POST"])
def try_again(name):
	"""Put a picture that failed back on the list, for the button on its record."""
	if frappe.session.user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
	doc = frappe.get_doc(COPY, name)
	if doc.state != FAILED:
		frappe.throw(_("Only a picture that failed can be tried again."), frappe.ValidationError)
	doc.state = WAITING
	doc.tries = 0
	doc.problem = None
	doc.save(ignore_permissions=True)
	start_round()
