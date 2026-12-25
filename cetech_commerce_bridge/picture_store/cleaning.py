# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Takes out of the public picture store what nothing uses any more, so that nobody has to go there.

Once a day, for each copy, three questions:

- **Does the catalogue use it?** Yes while it is a picture or document of a product that is not
  archived or switched off, as it is now or in the latest prepared copy of a listing; or a linked
  picture the PIM or an ERPNext Item still shows. A copy no longer used is marked with the day.
- **Does a shop still show it?** Asked of the send list, once a copy has been unused for the days
  given on Picture Store (30): the last change of a product that the shop took still names it. It
  then stays until that product is sent again.
- **Does an order name it?** A store keeps, on each line of an order, the picture's address from the
  day it was put in the basket, and shows it to the customer for as long as the order is there. For
  used goods it is also what the customer was promised. So a picture named by an order the store app
  has read stays, however long ago that was.

A file that was taken down (`take_down.py`) is another matter: its files go whatever uses them, and its
record stays, because that is what keeps it from being copied again.

When all say no, its files are deleted from the store and its record here. Files another record
shares stay. Once a week the store's own list is read too, and files no record knows are deleted.

Three guards. Only the site whose mark is in the store deletes there, so that a practice site
made from a backup of the real one never does. A round that would delete unusually many deletes
nothing and asks a person. And the originals in the PIM are never touched.
"""

import datetime
import hashlib

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_url, now_datetime, today
from frappe.utils.synchronization import filelock

from cetech_commerce_bridge.picture_store.client import (
	OUR_FOLDER,
	OWNER_FILE,
	SETTINGS,
	PictureStoreClient,
	StoreProblem,
)
from cetech_commerce_bridge.picture_store.copies import (
	COPY,
	LOCK,
	ROUND_SECONDS,
	TAKEN_DOWN,
	_link_name,
	_linked_addresses,
	_name,
	is_on,
)
from cetech_commerce_bridge.sending import CHANGE, MANAGER_ROLES, SENT, WITHDRAWN_STATUSES

PRODUCT = "catalogue.product.save"
ORDER = "Bridge Store Order"
# A round that would delete more than this many copies, and more than this share of them, asks first.
MANY = 20
MANY_SHARE = 0.25
# A file no record knows is left this long, whatever put it there.
STRAY_DAYS = 2
# Also when the days on Picture Store are left empty.
DAYS = 30
STRAY_WEEKDAY = 6


def queue_clean_up():
	"""Scheduler, daily."""
	settings = frappe.get_single(SETTINGS)
	if cint(settings.enabled) and cint(settings.clean_up):
		_enqueue(strays=datetime.date.fromisoformat(today()).weekday() == STRAY_WEEKDAY)


@frappe.whitelist(methods=["POST"])
def clean_up_now():
	"""The button on Picture Store: a round now, also of the stray files, however many there are."""
	frappe.only_for("System Manager")
	if not is_on():
		frappe.throw(_("Switch the picture store on first."), frappe.ValidationError)
	_enqueue(strays=True, even_many=True)


def _enqueue(**kwargs):
	frappe.enqueue(
		"cetech_commerce_bridge.picture_store.cleaning.clean_up",
		queue="long",
		timeout=ROUND_SECONDS + 3600,
		job_id="bridge_picture_clean_up",
		deduplicate=True,
		**kwargs,
	)


def clean_up(strays=False, even_many=False, client=None, commit=True):
	"""One round. Returns ``copies`` and ``files`` deleted, and ``bytes`` freed."""
	gone = frappe._dict(copies=0, files=0, bytes=0, kept=0, ordered=0)
	if not is_on():
		return gone
	try:
		client = client or PictureStoreClient()
		with filelock(LOCK, timeout=ROUND_SECONDS + 600):
			_check_owner(client)
			_mark_unused()
			due = _due(gone)
			if not even_many and len(due) > MANY and len(due) > MANY_SHARE * frappe.db.count(COPY):
				_say(
					_(
						"Nothing was deleted: {0} copies are not used any more, which is unusually many. If that is right, a System Manager presses Clean up now."
					).format(len(due))
				)
			else:
				for name in due:
					_delete_copy(name, client, gone)
					if commit:
						frappe.db.commit()  # nosemgrep: its files are gone, whatever happens to the next
				if strays:
					_delete_strays(client, gone)
				_say(_result(gone))
	except StoreProblem as exc:
		_say(str(exc))
	if commit:
		frappe.db.commit()  # nosemgrep: what this background round found
	return gone


def _result(gone):
	text = _("{0} files deleted ({1} MB), of {2} pictures and documents no longer used.").format(
		gone.files, round(gone.bytes / 1024 / 1024, 1), gone.copies
	)
	if gone.kept:
		text += " " + _("{0} are kept because a shop still shows them.").format(gone.kept)
	if gone.ordered:
		text += " " + _("{0} are kept because an order shows them.").format(gone.ordered)
	return text


def _say(text):
	frappe.db.set_single_value(SETTINGS, {"last_clean_up": text, "last_clean_up_on": now_datetime()})


# ---------------------------------------------------------------- whose store it is


def _mark():
	"""This site, as a mark that says nothing to anyone who opens the file."""
	return hashlib.sha256(f"{frappe.local.site}|{get_url()}".encode()).hexdigest()


def _check_owner(client):
	found = client.owner()
	if found is None:
		client.put(OWNER_FILE, _mark().encode(), "text/plain", cache="no-store")
	elif found != _mark():
		raise StoreProblem(
			_(
				"Nothing was deleted: the files in this bucket belong to another site, or this site's address has changed. A practice site needs a bucket of its own. If this is the right site, a System Manager presses This site owns the bucket."
			)
		)


@frappe.whitelist(methods=["POST"])
def own_the_store():
	"""The button on Picture Store, after the site's address changed."""
	frappe.only_for("System Manager")
	try:
		PictureStoreClient().put(OWNER_FILE, _mark().encode(), "text/plain", cache="no-store")
	except StoreProblem as exc:
		frappe.throw(str(exc), frappe.ValidationError)


# ---------------------------------------------------------------- what is still used


def _mark_unused():
	names, folders = in_use()
	for row in frappe.get_all(COPY, fields=["name", "original_digest", "unused_since"]):
		used = row.name in names or (row.original_digest or "")[:20] in folders
		if used and row.unused_since:
			frappe.db.set_value(COPY, row.name, "unused_since", None, update_modified=False)
		elif not used and not row.unused_since:
			frappe.db.set_value(COPY, row.name, "unused_since", now_datetime(), update_modified=False)


def in_use():
	"""The copies the catalogue uses: their record names, and the folders of addresses kept as links."""
	names = set()
	for row in frappe.db.sql(
		"""select asset.name, asset.file, file.content_hash
		from `tabPIM Product Media` media
		join `tabPIM Media Asset` asset on asset.name = media.media_asset and asset.enabled = 1
		join `tabPIM Product Model` model on model.name = media.product_model
		join `tabFile` file on file.name = asset.file
		where media.enabled = 1 and model.enabled = 1 and model.lifecycle_status != 'Archived'""",
		as_dict=True,
	):
		names.add(_name(row.name, row.file, row.content_hash))
	codes = dict(frappe.get_all("PIM Media Asset", fields=["asset_code", "name"], as_list=True))
	for payload in _latest_prepared():
		for media in payload.get("media") or []:
			if media.get("file"):
				asset = codes.get(media.get("asset_code"))
				names.add(_name(asset, media["file"], media.get("content_hash")))
			elif media.get("external_url"):
				names.add(_link_name(media["external_url"].strip()))
	public = (frappe.db.get_single_value(SETTINGS, "public_address") or "").rstrip("/") + "/"
	folders = set()
	for address in _linked_addresses():
		names.add(_link_name(address))
		if address.startswith(public) and (ours := OUR_FOLDER.match(address.removeprefix(public))):
			folders.add(ours.group(1))
	return names, folders


def _latest_prepared():
	"""The latest prepared copy of each listing of a product that is not archived or switched off."""
	for payload in frappe.db.sql(
		"""select canonical_payload from (
			select snapshot.canonical_payload, row_number() over (
				partition by snapshot.listing order by snapshot.generated_on desc, snapshot.name desc
			) as place
			from `tabPIM Publication Snapshot` snapshot
			join `tabPIM Listing` listing on listing.name = snapshot.listing and listing.enabled = 1
			join `tabPIM Product Model` model on model.name = listing.product_model
			where model.enabled = 1 and model.lifecycle_status != 'Archived'
		) prepared where place = 1""",
		pluck=True,
	):
		yield frappe.parse_json(payload or "{}")


def _due(gone):
	"""The copies unused for long enough that no shop shows any more."""
	days = cint(frappe.db.get_single_value(SETTINGS, "clean_up_after_days")) or DAYS
	due = []
	for row in frappe.get_all(
		COPY,
		# "is set" too: Frappe takes an empty date for a very old one, and an empty one means in use.
		filters=[
			["unused_since", "is", "set"],
			["unused_since", "<", add_days(now_datetime(), -days)],
			["state", "!=", TAKEN_DOWN],
		],
		fields=["name", "original_digest"],
	):
		if row.original_digest and shops_showing(row.original_digest[:20]):
			gone.kept += 1
		elif row.original_digest and orders_showing(row.original_digest[:20]):
			gone.ordered += 1
		else:
			due.append(row.name)
	return due


def orders_showing(folder):
	"""Up to five orders, by their numbers at the store, whose lines name these files. No customer's
	name: whoever looks after pictures may not read orders."""
	return frappe.get_all(
		ORDER, filters={"store_record": ("like", f"%/{folder}/%")}, pluck="order_number", limit=5
	)


def shops_showing(folder):
	"""The products, as (store, business key), whose last word at a shop still names these files."""
	like = ("like", f"%/{folder}/%")
	found = {
		(row.external_instance, row.business_key)
		for row in frappe.get_all(
			CHANGE,
			filters={"operation": PRODUCT, "status": ("not in", WITHDRAWN_STATUSES)},
			or_filters={"payload": like, "files_shown": like},
			fields=["external_instance", "business_key"],
		)
	}
	return sorted(place for place in found if _still_shown(*place, f"/{folder}/"))


def _still_shown(store, key, part):
	newest = True  # the last change the shop took
	for change in frappe.get_all(
		CHANGE,
		filters={
			"external_instance": store,
			"operation": PRODUCT,
			"business_key": key,
			"status": ("not in", WITHDRAWN_STATUSES),
		},
		fields=["status", "payload", "files_shown"],
		order_by="revision desc, creation desc",
	):
		body = frappe.parse_json(change.payload or "{}")
		product = body.get("product") or {}
		if change.status == SENT:
			if newest and product.get("sales_channels") == []:
				return False  # out of every sales channel of a Medusa store: no customer sees it
			newest = False
		if part in (change.payload or "") or part in (change.files_shown or ""):
			return True
		if change.status != SENT:
			continue
		if "images" in product or (body.get("document") or {}).get("images"):
			return False  # the shop was given other pictures since
	return False


# ---------------------------------------------------------------- deleting


def _delete_copy(name, client, gone):
	"""Delete one copy: its record, and its files unless another record shares them."""
	doc = frappe.get_doc(COPY, name, for_update=True)
	if not doc.unused_since or doc.state == TAKEN_DOWN:
		return
	shared = doc.original_digest and frappe.db.exists(
		COPY, {"original_digest": doc.original_digest, "kind": doc.kind, "name": ("!=", name)}
	)
	if doc.public_url and not shared:
		gone.files += delete_files(doc, client)
		gone.bytes += cint(doc.stored_bytes)
	gone.copies += 1
	frappe.delete_doc(COPY, name, ignore_permissions=True, force=True, delete_permanently=True)


def addresses_of(doc):
	"""Every public address of one copy."""
	sizes = [size["url"] for size in frappe.parse_json(doc.sizes or "[]")]
	return list(dict.fromkeys(url for url in (doc.public_url, *sizes) if url))


def addresses_taken_down():
	"""Every public address of the files a person took down (``take_down.py``)."""
	rows = frappe.get_all(COPY, filters={"state": TAKEN_DOWN}, fields=["public_url", "sizes"])
	return [url for row in rows for url in addresses_of(row)]


def delete_files(doc, client):
	"""Delete the files of one copy from the store. Returns how many."""
	addresses = addresses_of(doc)
	for url in addresses:
		key = url.removeprefix(f"{client.public_address}/")
		if key == url:
			raise StoreProblem(
				_("Nothing more was deleted: {0} is not at this store's public address.").format(url)
			)
		client.delete(key)
	return len(addresses)


def _delete_strays(client, gone):
	"""Delete the files no record knows: of a copy that broke off, or of an older recipe."""
	known, down = set(), set()
	for row in frappe.get_all(
		COPY, filters={"original_digest": ("is", "set")}, fields=["original_digest", "state"]
	):
		(down if row.state == TAKEN_DOWN else known).add(row.original_digest[:20])
	before = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=STRAY_DAYS)
	strays = [
		(key, size)
		for key, put_on, size in client.files()
		if put_on < before and OUR_FOLDER.match(key).group(1) not in known
	]
	for key, size in strays:
		folder = OUR_FOLDER.match(key).group(1)
		if folder not in down and (shops_showing(folder) or orders_showing(folder)):
			continue
		client.delete(key)
		gone.files += 1
		gone.bytes += size


@frappe.whitelist(methods=["POST"])
def delete_now(name, also_ordered=0):
	"""The button on a copy: delete it now, without the waiting days, when nothing uses it.

	When only past orders still show it, nothing is deleted at first and ``orders`` names some: a person
	may have to take a picture away for good, so the button asks, and calls again with ``also_ordered``.
	"""
	if frappe.session.user != "Administrator" and not (MANAGER_ROLES & set(frappe.get_roles())):
		frappe.throw(_("Your login may not do this. Ask a PIM Manager."), frappe.PermissionError)
	with filelock(LOCK, timeout=20):
		_mark_unused()
		row = frappe.db.get_value(COPY, name, ["unused_since", "original_digest", "state"], as_dict=True)
		if not row:
			return
		if row.state == TAKEN_DOWN:
			frappe.throw(
				_(
					"This was taken down. The record stays, because it keeps the file from being copied again."
				),
				frappe.ValidationError,
			)
		if not row.unused_since:
			frappe.throw(
				_(
					"A product, a prepared listing or an Item still uses this. Take it off there first: on the product, Pictures or Documents and videos."
				),
				frappe.ValidationError,
			)
		if row.original_digest and (shops := shops_showing(row.original_digest[:20])):
			frappe.throw(
				_("A shop still shows this: {0}. Send that product again first.").format(
					frappe.utils.escape_html(", ".join(f"{store} ({key})" for store, key in shops[:5]))
				),
				frappe.ValidationError,
			)
		if row.original_digest and not cint(also_ordered):
			if orders := orders_showing(row.original_digest[:20]):
				return {"orders": orders}
		try:
			client = PictureStoreClient()
			_check_owner(client)
			_delete_copy(name, client, frappe._dict(copies=0, files=0, bytes=0))
		except StoreProblem as exc:
			frappe.throw(str(exc), frappe.ValidationError)
