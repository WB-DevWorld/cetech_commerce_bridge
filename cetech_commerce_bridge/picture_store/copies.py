# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Copies of approved product pictures and documents in the public picture store.

A copy is asked for with a row from a listing's sealed copy, so only a file that was approved and
prepared for a shop is ever made public. For each picture, once:

- a JPEG of at most 2000 pixels on its longest side, for Google, WooCommerce and marketplaces;
- WebP files of 400, 800 and 1600 pixels, for pages: a phone loads the size it shows.

Nothing hidden in the original goes with them (place, camera, names), except the one word that says
a picture was made with AI (`made_with.py`), which Google asks shops to leave in.

A picture is never enlarged: a small original gives fewer sizes. The files' names begin with a
digest of the original, so an address always shows the same picture and can be kept for a year.
A changed picture gets new addresses. What nothing uses any more is deleted by `cleaning.py`, and a
file published by mistake is taken down by `take_down.py`: it is then never copied again.

- **A document** (a PDF) is copied as it is.
- **A picture that is only a link** is read from its website and copied, when a System Manager named
  that website on Picture Store. Anyone could open it already.
- **The same file twice**, on two products or once uploaded and once linked, is stored once: the
  second record gets the first one's addresses.

The making runs in the background (the long queue), never while someone waits for a page.
"""

import hashlib
import io
import json
import re
import time
import unicodedata
from urllib.parse import unquote, urlsplit

import frappe
from frappe import _
from frappe.utils import add_to_date, cint, now_datetime
from frappe.utils.synchronization import LockTimeoutError, filelock

from cetech_commerce_bridge.picture_store.client import (
	SETTINGS,
	FileRefused,
	PictureStoreClient,
	SiteDown,
	StoreProblem,
	linked_address,
	read_linked_picture,
)
from cetech_commerce_bridge.picture_store.made_with import mark_of
from cetech_commerce_bridge.sending import MANAGER_ROLES

COPY = "Bridge Picture Copy"
ASSET = "PIM Media Asset"
WAITING, READY, FAILED, TAKEN_DOWN = "Waiting", "Ready", "Failed", "Taken Down"
# Jumia's guide for international sellers takes at most 2000.
JPEG_SIDE = 2000
WEBP_SIDES = (400, 800, 1600)
JPEG_QUALITY = 88
WEBP_QUALITY = 80
# Part of every file's name. Raise it when the sizes or the quality change, so that addresses change too.
RECIPE = "p1"
# The folder of documents, which are stored as they are.
DOCUMENTS = "d1"
IMAGE, DOCUMENT = "Image", "Document"
# A round copies for at most this long; the next one, five minutes later at most, goes on.
ROUND_SECONDS = 20 * 60
# Of a round, linked pictures get this long: thousands of them must not keep the long queue to
# themselves, nor ask the website they are on without a break.
LINK_SECONDS = 10 * 60
LOCK = "bridge_picture_store"
MOST_TRIES = 5
# How long a product's change waits for its pictures before it goes without them.
PATIENCE_MINUTES = 60


def is_on():
	return bool(cint(frappe.db.get_single_value(SETTINGS, "enabled")))


# ---------------------------------------------------------------- asking


def copy_of(media):
	"""The public copy of one picture or document of a sealed listing, or None when it has none.

	``media`` is its row in the sealed copy. None when the store is off, for a document that is not a
	PDF, and for a picture held as a web address of a site that is not named on Picture Store. The
	answer has ``state``; when Ready also ``url`` (a picture's JPEG, with ``width`` and ``height``; or
	the document) and ``sizes`` (smallest first, each with ``url``, ``width`` and ``height``). One
	asked for the first time is put on the list. One that is Taken Down is shown nowhere, not by any
	other address of the file either.
	"""
	if not is_on() or media.get("asset_kind") not in (IMAGE, DOCUMENT):
		return None
	kind = media["asset_kind"]
	if not media.get("file"):
		return _linked_copy(media.get("external_url")) if kind == IMAGE else None
	if kind == DOCUMENT and (media.get("file_type") or "").lower() != "pdf":
		return None
	asset = frappe.db.get_value(ASSET, {"asset_code": media.get("asset_code")}, "name")
	if not asset:
		return None
	return _ask(
		_name(asset, media["file"], media.get("content_hash")),
		media_asset=asset,
		kind=kind,
		file=media["file"],
		content_hash=media.get("content_hash"),
	)


def _linked_copy(address):
	"""The copy of a picture on a named website, asked for if it is new; or None."""
	address = (address or "").strip()
	if ours := _already_ours(address):
		return ours
	if not linked_address(address, sites()):
		return None
	return _ask(_link_name(address), kind=IMAGE, source_url=address)


def _already_ours(address):
	"""The copy whose own JPEG address this is, when a record was given one of the store's addresses."""
	public = (frappe.db.get_single_value(SETTINGS, "public_address") or "").rstrip("/")
	if not public or not address.startswith(f"{public}/{RECIPE}/"):
		return None
	folder = address.removeprefix(f"{public}/{RECIPE}/").split("/")[0]
	if not re.fullmatch(r"[0-9a-f]{20}", folder):
		return None
	name = frappe.db.get_value(
		COPY, {"original_digest": ("like", f"{folder}%"), "state": ("in", (READY, TAKEN_DOWN))}, "name"
	)
	return _read(name) if name else None


def sites():
	"""The websites a System Manager named, whose linked pictures are copied too."""
	return frozenset((frappe.db.get_single_value(SETTINGS, "copy_from_sites") or "").split())


def _ask(name, **values):
	found = _read(name)
	if found:
		if found.unused_since:
			# In use again: the clean-up leaves it.
			frappe.db.set_value(COPY, name, "unused_since", None, update_modified=False)
		return found
	doc = frappe.get_doc(
		{
			"doctype": COPY,
			"state": WAITING,
			**values,
		}
	)
	try:
		doc.insert(ignore_permissions=True, set_name=name)
	except frappe.DuplicateEntryError:
		# Another round asked for the same picture at the same moment.
		frappe.clear_last_message()
	start_round()
	return frappe._dict(state=WAITING, patient=True)


def current_copy(asset):
	"""The copy of a picture as it is now, whatever its state, or None. Never asks for one."""
	if not is_on():
		return None
	row = frappe.db.get_value(ASSET, asset, ["file", "external_url"], as_dict=True)
	if not row:
		return None
	if not row.file:
		address = (row.external_url or "").strip()
		return _already_ours(address) or _read(_link_name(address))
	return _read(_name(asset, row.file, frappe.db.get_value("File", row.file, "content_hash")))


def ready_jpeg(asset):
	"""The public JPEG of a picture as it is now, when there is one. Never asks for a copy."""
	found = current_copy(asset)
	return found.url if found and found.state == READY else None


def _name(asset, file, content_hash):
	return hashlib.sha256(f"{asset}|{file}|{content_hash or ''}".encode()).hexdigest()[:32]


def _link_name(address):
	return hashlib.sha256(f"link|{address}".encode()).hexdigest()[:32]


def _read(name):
	row = frappe.db.get_value(
		COPY,
		name,
		["state", "public_url", "width", "height", "sizes", "creation", "unused_since"],
		as_dict=True,
	)
	if not row:
		return None
	return frappe._dict(
		state=row.state,
		url=row.public_url,
		width=row.width,
		height=row.height,
		unused_since=row.unused_since,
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
	"""Copy the pictures and documents that wait. Returns how many were copied.

	Files of approved products go first, oldest first: a shop waits for them. Linked pictures follow,
	the newest first, so that one a product asks for now does not stand behind thousands of old ones.

	A trouble with the store itself (its key, its address, no connection) stops the round and is
	kept on the settings: it says nothing about the picture, so no try is counted. A website that
	does not answer is left alone for the rest of the round, and no try is counted either.
	"""
	if not is_on():
		return 0
	try:
		# The clean-up (cleaning.py) never deletes while files are being put.
		with filelock(LOCK, timeout=5):
			return _copy_round(client, commit)
	except LockTimeoutError:
		return 0


def _copy_round(client, commit):
	copied = 0
	down = set()
	until = time.monotonic() + ROUND_SECONDS
	files = _waiting("not set", "tries asc, creation asc")
	links = _waiting("set", "tries asc, creation desc")
	if not files and not links:
		return 0
	try:
		client = client or PictureStoreClient()
		for names, seconds in ((files, ROUND_SECONDS), (links, LINK_SECONDS)):
			stop = min(until, time.monotonic() + seconds)
			for name in names:
				if time.monotonic() > stop:
					break
				copied += _copy(frappe.get_doc(COPY, name), client, down)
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


def _waiting(linked, order_by):
	return frappe.get_all(
		COPY, filters={"state": WAITING, "source_url": ("is", linked)}, order_by=order_by, pluck="name"
	)


def _say(problem):
	frappe.db.set_single_value(SETTINGS, {"last_problem": problem, "last_round_on": now_datetime()})


def _copy(doc, client, down):
	site = urlsplit(doc.source_url or "").hostname
	if site and site in down:
		return 0
	try:
		title, content = _original(doc)
		digest = hashlib.sha256(content).hexdigest()
		if _is_taken_down(doc, digest):
			return _leave_down(doc, digest)
		if _same_file(doc, digest, client):
			return 1
		files = [_document(content)] if doc.kind == DOCUMENT else renditions(content)
	except SiteDown:
		down.add(site)
		doc.db_set("problem", _("Its website did not answer. It is tried again by itself."))
		return 0
	except FileRefused as exc:
		return _failed(doc, str(exc))
	except frappe.ValidationError as exc:
		# Taken away or changed since the approval: trying again would find the same.
		return _failed(doc, str(exc), for_good=True)
	except Exception:
		return _failed(doc, _("The picture could not be opened. Is the file a whole picture?"))
	folder = f"{DOCUMENTS if doc.kind == DOCUMENT else RECIPE}/{digest[:20]}"
	stem = file_stem(title)
	sizes = []
	doc.stored_bytes = sum(len(file.content) for file in files)
	for file in files:
		key = f"{folder}/{stem}{f'-{file.side}' if file.side else ''}.{file.ending}"
		try:
			client.put(key, file.content, file.content_type)
		except FileRefused as exc:
			return _failed(doc, str(exc))
		if file.ending != "webp":
			doc.public_url = client.url(key)
			doc.width, doc.height = file.width, file.height
		else:
			sizes.append({"url": client.url(key), "width": file.width, "height": file.height})
	if _is_taken_down(doc, digest):
		# Somebody pressed Take down now while it was being copied.
		for file_url in (doc.public_url, *(size["url"] for size in sizes)):
			client.delete(file_url.removeprefix(client.url("")))
		return _leave_down(doc, digest)
	doc.sizes = json.dumps(sizes)
	doc.original_digest = digest
	return _ready(doc)


def _is_taken_down(doc, digest):
	"""Whether this file was taken down, on this record or on any other. Reads what is there now, not
	what was there when the round began."""
	return any(
		frappe.db.get_value(COPY, {**which, "state": TAKEN_DOWN}, "name", for_update=True)
		for which in ({"name": doc.name}, {"original_digest": digest})
	)


def _leave_down(doc, digest):
	frappe.db.set_value(COPY, doc.name, {"state": TAKEN_DOWN, "original_digest": digest, "problem": None})
	return 0


def _ready(doc):
	doc.state = READY
	doc.problem = None
	doc.copied_on = now_datetime()
	doc.save(ignore_permissions=True)
	return 1


def _same_file(doc, digest, client):
	"""True when the very same file is in the store already: ``doc`` then gets its addresses."""
	folder = DOCUMENTS if doc.kind == DOCUMENT else RECIPE
	same = frappe.db.get_value(
		COPY,
		{
			"original_digest": digest,
			"kind": doc.kind,
			"state": READY,
			"name": ("!=", doc.name),
			"public_url": ("like", f"{client.url(folder)}/%"),
		},
		["public_url", "width", "height", "sizes", "original_digest"],
		as_dict=True,
	)
	if not same:
		return False
	doc.update(same)
	return bool(_ready(doc))


def _failed(doc, why, for_good=False):
	doc.tries = cint(doc.tries) + 1
	doc.problem = why
	if for_good or doc.tries >= MOST_TRIES:
		doc.state = FAILED
	doc.save(ignore_permissions=True)
	return 0


def _original(doc):
	"""The file's title and its bytes, if it is still the file that was approved."""
	if doc.source_url:
		name = unquote(urlsplit(doc.source_url).path).rsplit("/", 1)[-1]
		return name.rsplit(".", 1)[0], read_linked_picture(doc.source_url, sites())
	asset = frappe.db.get_value(ASSET, doc.media_asset, ["asset_name", "file", "enabled"], as_dict=True)
	if not asset or not asset.enabled or asset.file != doc.file or not frappe.db.exists("File", doc.file):
		frappe.throw(_("The file was taken away or replaced after it was approved."), frappe.ValidationError)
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
	from cetech_commerce_bridge.picture_store.items import queue_items

	queue_items()


def renditions(content):
	"""The files to store for one picture: the JPEG first, then the WebP sizes, smallest first."""
	from PIL import Image, ImageOps

	image = Image.open(io.BytesIO(content))
	image.seek(0)
	mark = mark_of(image, content)
	image = ImageOps.exif_transpose(image)
	# A colour profile belongs to the colours it was made for: kept for RGB, dropped when converted.
	profile = image.info.get("icc_profile") if image.mode in ("RGB", "RGBA") else None
	if image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info:
		image = image.convert("RGBA")
		image = Image.alpha_composite(Image.new("RGBA", image.size, (255, 255, 255, 255)), image)
	image = image.convert("RGB")
	longest = max(image.size)
	files = [_rendition(image, min(longest, JPEG_SIDE), "jpg", profile, mark)]
	sides = [side for side in WEBP_SIDES if side < longest]
	if longest <= WEBP_SIDES[-1]:
		sides.append(longest)
	return files + [_rendition(image, side, "webp", profile, mark) for side in sides]


def _document(content):
	"""A document is stored as it is, once it is seen to be a PDF."""
	if not content.startswith(b"%PDF-"):
		frappe.throw(_("The document is not a PDF."), frappe.ValidationError)
	return frappe._dict(ending="pdf", content_type="application/pdf", content=content)


def _rendition(image, side, ending, profile, mark):
	from PIL import Image

	image = image.copy()
	image.thumbnail((side, side), Image.Resampling.LANCZOS)
	out = io.BytesIO()
	if ending == "jpg":
		image.save(
			out,
			"JPEG",
			quality=JPEG_QUALITY,
			optimize=True,
			progressive=True,
			icc_profile=profile,
			exif=b"",
			xmp=mark,
		)
	else:
		image.save(out, "WEBP", quality=WEBP_QUALITY, method=4, icc_profile=profile, exif=b"", xmp=mark)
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


# ---------------------------------------------------------------- pictures that are only links


@frappe.whitelist(methods=["POST"])
def copy_linked_pictures():
	"""Ask for a copy of every picture that is only a link to a named website: the PIM's pictures and
	the ones ERPNext Items show. One that failed before is tried again. Returns the counts."""
	frappe.only_for("System Manager")
	if not is_on() or not sites():
		frappe.throw(
			_("Switch the picture store on, and name the websites under Also Copy Pictures From, first."),
			frappe.ValidationError,
		)
	counts = {"asked": 0, "ready": 0, "elsewhere": 0}
	named = sites()
	known = dict(
		frappe.get_all(COPY, filters={"source_url": ("is", "set")}, fields=["name", "state"], as_list=True)
	)
	new, again = [], []
	for address in _linked_addresses():
		name = _link_name(address)
		ours = _already_ours(address)
		if known.get(name) == TAKEN_DOWN or (ours and ours.state == TAKEN_DOWN):
			continue
		if ours or known.get(name) == READY:
			counts["ready"] += 1
		elif not linked_address(address, named):
			counts["elsewhere"] += 1
		else:
			counts["asked"] += 1
			if name not in known:
				new.append((name, address))
			elif known[name] == FAILED:
				again.append(name)
	_ask_for_many(new)
	if again:
		frappe.db.set_value(COPY, {"name": ("in", again)}, {"state": WAITING, "tries": 0, "problem": None})
	start_round()
	return counts


def _ask_for_many(links):
	"""A waiting copy for each ``(name, address)``, in a few statements: a whole website's pictures are
	thousands, and the person who pressed the button waits."""
	now, user = now_datetime(), frappe.session.user
	frappe.db.bulk_insert(
		COPY,
		["name", "creation", "modified", "owner", "modified_by", "state", "kind", "source_url"],
		[(name, now, now, user, user, WAITING, IMAGE, address) for name, address in links],
		ignore_duplicates=True,
	)


def _linked_addresses():
	found = frappe.get_all(
		ASSET,
		filters={"enabled": 1, "asset_kind": IMAGE, "external_url": ("like", "http%")},
		pluck="external_url",
	)
	found += frappe.get_all("Item", filters={"image": ("like", "http%")}, pluck="image")
	return {address.strip() for address in found}


@frappe.whitelist(methods=["POST"])
def show_copies_on_items():
	"""Make each ERPNext Item whose picture is a link show the copy instead, once it is there.

	The link stays on the Picture Copies record. Nothing else of the Item changes. Returns how many
	Items were changed.
	"""
	frappe.only_for("System Manager")
	if not is_on():
		frappe.throw(_("Switch the picture store on first."), frappe.ValidationError)
	changed = 0
	for item in frappe.get_all("Item", filters={"image": ("like", "http%")}, fields=["name", "image"]):
		copy = _read(_link_name(item.image.strip()))
		if copy and copy.state == READY:
			frappe.db.set_value("Item", item.name, "image", copy.url, update_modified=False)
			changed += 1
	return changed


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
