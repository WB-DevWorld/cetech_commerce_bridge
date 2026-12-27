# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""Serial numbers, batches and expiry dates, written down where the goods are counted.

Found by receiving such goods as a storekeeper on the real screen (27 Dec 2026). The Purchase Receipt was
counted, saved and submitted, and only then ERPNext said "Serial No / Batch No are mandatory", with no word
on where to write them. The box for the batch is a list that a stock login may not read, and ERPNext's own
window for new batches keeps no expiry date at all, which is the one thing such goods are kept by.

So the line over a draft Purchase Receipt asks for them before the goods can go into stock
(``guided/requests.py``), and one window takes them for the whole delivery
(``public/js/store_guided_numbers.js``):

- **Serial numbers**: one for each piece, as many as were counted, those of damaged pieces apart.
- **A batch**: its number from the pack, the expiry date, and how many pieces came of it. A pack without a
  number gets one from the receipt. A delivery of several batches is split between them.

**What is refused, and why.** A number that is on another piece already; a batch that is on record with
another expiry date; goods that have expired as good ones. Each says what to do.

**Afterwards** the numbers follow the goods. The move from the checking area to the shelf and the return of
damaged goods to the supplier are filled in with the pieces that stand there now (``standing``,
``shared_out``), one row for each batch, so that a person corrects a quantity and never a list of ERPNext's.
Where fewer pieces go than numbers stand on a row, the person says which (``unsaid``).

**Rights.** Whoever may write the Purchase Receipt and make ERPNext's Serial and Batch Bundle, which is what
ERPNext asks for its own window. The batches are made as ERPNext makes those of an Item that numbers itself:
as a part of the receipt. An Item that numbers its goods by itself is not asked about.
"""

import json

import frappe
from erpnext.stock.doctype.batch.batch import get_batch_qty_for_stock, make_batch
from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import (
	create_serial_batch_no_ledgers,
)
from erpnext.stock.doctype.serial_no.serial_no import get_serial_nos
from frappe import _
from frappe.utils import cint, cstr, flt, formatdate, getdate, today

RECEIPT = "Purchase Receipt"
DELIVERY_NOTE = "Delivery Note"
BUNDLE = "Serial and Batch Bundle"
TINY = 0.000001
FLAGS = (
	"item_name",
	"has_serial_no",
	"serial_no_series",
	"has_batch_no",
	"create_new_batch",
	"has_expiry_date",
	"shelf_life_in_days",
)


def asked_for(item):
	"""``{serial, batch, expiry}``: what a person has to write down for this Item, or None. ERPNext makes the
	numbers of an Item with a series by itself, and the date of one that says how many days it keeps."""
	about = frappe.get_cached_value("Item", item, FLAGS, as_dict=True)
	if not about:
		return None
	undated = bool(cint(about.has_expiry_date) and not cint(about.shelf_life_in_days))
	serial = bool(cint(about.has_serial_no) and not about.serial_no_series)
	batch = bool(cint(about.has_batch_no) and (not cint(about.create_new_batch) or undated))
	if not (serial or batch):
		return None
	return frappe._dict(
		serial=serial, batch=batch, expiry=bool(batch and cint(about.has_expiry_date)), title=about.item_name
	)


def of_receipt(doc):
	"""One entry for each row of this Purchase Receipt whose numbers a person writes: what is asked for, what
	is written already, and whether it is ``done``."""
	found = []
	for row in doc.items:
		asks = asked_for(row.item_code)
		if not asks:
			continue
		good, bad = _pieces(row)
		if good <= TINY and bad <= TINY:
			continue
		line = frappe._dict(
			row=row.name,
			idx=row.idx,
			item=row.item_code,
			title=asks.title or row.item_name or row.item_code,
			unit=row.stock_uom,
			good=good,
			bad=bad,
			serial=asks.serial,
			batch=asks.batch,
			expiry=asks.expiry,
			serials=get_serial_nos(row.serial_no or ""),
			bad_serials=get_serial_nos(row.rejected_serial_no or ""),
			batches=_batches_of(row, good, bad) if asks.batch else [],
			known=[],
		)
		line.done = _complete(line)
		if asks.batch and not line.batches:
			line.known = _written_before(doc.name, line)
		found.append(line)
	return found


def _pieces(row):
	factor = flt(row.conversion_factor) or 1
	return flt(row.qty) * factor, flt(row.rejected_qty) * factor


def _complete(line):
	if line.serial and (len(line.serials) != line.good or len(line.bad_serials) != line.bad):
		return False
	if not line.batch:
		return True
	if line.expiry and any(not batch["expiry"] for batch in line.batches):
		return False
	return bool(line.batches) and _adds_up(line, line.batches)


def _adds_up(line, batches):
	return all(
		abs(sum(flt(batch[side]) for batch in batches) - line[side]) <= TINY for side in ("good", "bad")
	)


def _batches_of(row, good, bad):
	"""The batches that are written on a row: one in the row's own box, several in ERPNext's bundles."""
	pieces = {}
	if row.batch_no:
		pieces[row.batch_no] = {"good": good, "bad": bad}
	for side, bundle in (
		("good", row.serial_and_batch_bundle),
		("bad", row.get("rejected_serial_and_batch_bundle")),
	):
		if not bundle:
			continue
		for entry in frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": bundle, "batch_no": ("is", "set")},
			fields=["batch_no", "qty"],
			order_by="idx asc",
		):
			mine = pieces.setdefault(entry.batch_no, {"good": 0, "bad": 0})
			mine[side] += abs(flt(entry.qty))
	dates = (
		dict(
			frappe.get_all(
				"Batch",
				filters={"name": ("in", list(pieces))},
				fields=["name", "expiry_date"],
				as_list=True,
			)
		)
		if pieces
		else {}
	)
	return [
		{"batch": batch, "expiry": cstr(dates.get(batch) or ""), **counts} for batch, counts in pieces.items()
	]


def _written_before(receipt, line):
	"""The batches that this receipt had for these goods until its count was corrected: the window fills them
	in again, and asks how many pieces came of each."""
	known = frappe.get_all(
		"Batch",
		filters={"reference_doctype": RECEIPT, "reference_name": receipt, "item": line.item},
		fields=["name", "expiry_date"],
		order_by="creation asc",
	)
	alone = len(known) == 1
	return [
		{
			"batch": batch.name,
			"expiry": cstr(batch.expiry_date or ""),
			"good": line.good if alone else 0,
			"bad": line.bad if alone else 0,
		}
		for batch in known
	]


def count_changed(doc, method=None):
	"""``before_validate`` of a Purchase Receipt. Several batches of one row are kept in a list of ERPNext's
	that holds the pieces too, and once the count is corrected ERPNext refuses to save the receipt at all. The
	list is taken off the row instead: the line over the form asks for the batches again before the submit."""
	if doc.docstatus != 0 or cint(doc.is_return) or doc.is_new():
		return
	for row in doc.items:
		good, bad = _pieces(row)
		for field, pieces in (("serial_and_batch_bundle", good), ("rejected_serial_and_batch_bundle", bad)):
			bundle = row.get(field)
			if not bundle:
				continue
			held = frappe.db.get_value(BUNDLE, bundle, ["total_qty", "docstatus"], as_dict=True)
			if held and held.docstatus == 0 and abs(abs(flt(held.total_qty)) - pieces) > TINY:
				row.set(field, None)
				row.use_serial_batch_fields = 1
				doc.flags.setdefault("lists_left_behind", []).append(bundle)


def drop_left_behind(doc, method=None):
	"""``on_update`` of a Purchase Receipt: the lists that ``count_changed`` took off its rows."""
	for bundle in doc.flags.pop("lists_left_behind", None) or []:
		_drop(bundle)


@frappe.whitelist()
def window(name: str, doctype: str = RECEIPT):
	"""What the window on this draft asks for, with what is written already."""
	doc = _draft(doctype, name)
	return of_delivery(doc) if doctype == DELIVERY_NOTE else of_receipt(doc)


def _draft(doctype, name):
	if doctype not in (RECEIPT, DELIVERY_NOTE):
		frappe.throw(_("No serial numbers are written down on a {0} here.").format(_(doctype)))
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	frappe.has_permission(BUNDLE, "create", throw=True)
	if doc.docstatus != 0 or cint(doc.is_return):
		frappe.throw(
			_("{0} was submitted already. Its serial numbers and batches stay as they are.").format(doc.name)
			if doc.docstatus
			else _("{0} takes goods back: ERPNext knows their numbers.").format(doc.name),
			title=_("Nothing to write down"),
		)
	return doc


@frappe.whitelist(methods=["POST"])
def write(name: str, rows: str | list, doctype: str = RECEIPT):
	"""Write the numbers of a delivery on its draft Purchase Receipt, or the serial numbers of a parcel on
	its draft Delivery Note. ``rows``: ``[{row, serials, bad_serials, batches: [{batch, unnumbered, expiry,
	good, bad}]}]``. A row that is left empty stays for later; one that does not add up is refused, and
	nothing is written."""
	rows = [row for row in (json.loads(rows) if isinstance(rows, str) else rows) if isinstance(row, dict)]
	doc = _draft(doctype, name)
	if doctype == DELIVERY_NOTE:
		return _write_out(doc, rows)
	asked = {line.row: line for line in of_receipt(doc)}
	written = [frappe._dict(row) for row in rows if row.get("row") in asked]
	taken = {}
	before = _bundles(doc)
	renamed = []
	for given in written:
		line = asked[given.row]
		row = next(row for row in doc.items if row.name == line.row)
		serials, bad_serials = _lines(given.serials), _lines(given.bad_serials)
		batches = [_line_of(line, one) for one in given.batches or [] if isinstance(one, dict)]
		batches = [one for one in batches if one]
		if not (serials or bad_serials or batches):
			continue
		if line.serial:
			_check_serials(line, serials, bad_serials, taken)
		if line.batch:
			_check_batches(line, batches)
			for number, one in enumerate(batches, start=1):
				one.name, other = _batch(doc, row, line, one, number if len(batches) > 1 else None)
				if other:
					renamed.append(other)
		_put_on(doc, row, line, serials, bad_serials, batches)
	doc.save()
	for bundle in before - _bundles(doc):
		_drop(bundle)
	left = [line for line in of_receipt(doc) if not line.done]
	return {"said": " ".join([_("The numbers are written down."), *renamed]), "left": len(left)}


def _lines(numbers):
	if isinstance(numbers, list):
		numbers = "\n".join(cstr(number) for number in numbers)
	return [number.strip() for number in cstr(numbers).replace(",", "\n").split("\n") if number.strip()]


def _line_of(line, one):
	"""One batch as the person wrote it, or None for a line that was left empty."""
	batch, expiry = cstr(one.get("batch")).strip(), one.get("expiry") or None
	unnumbered = cint(one.get("unnumbered"))
	if not (batch or expiry or unnumbered):
		return None
	if not (batch or unnumbered):
		frappe.throw(
			_("{0}: write the batch number that is on the pack, or tick No number on the pack.").format(
				frappe.bold(line.title)
			),
			title=_("Batch number"),
		)
	return frappe._dict(
		batch="" if unnumbered else batch,
		expiry=getdate(expiry) if expiry else None,
		good=flt(one.get("good")),
		bad=flt(one.get("bad")),
	)


# What cannot be right
# --------------------


def _check_serials(line, serials, bad_serials, taken):
	_as_many(
		line,
		serials,
		line.good,
		_("{0}: {1} good pieces were counted, and serial numbers for {2} are written."),
	)
	_as_many(
		line,
		bad_serials,
		line.bad,
		_("{0}: {1} damaged pieces were counted, and serial numbers for {2} are written."),
	)
	_once(line, serials + bad_serials, taken)
	for known in frappe.get_all(
		"Serial No",
		filters={"name": ("in", serials + bad_serials)},
		fields=["name", "item_code", "warehouse"],
	):
		if known.item_code != line.item:
			frappe.throw(
				_("{0} is the number of a piece of {1} already. Look at the piece again.").format(
					frappe.bold(known.name), frappe.bold(known.item_code)
				),
				title=_("Another product has this number"),
			)
		if known.warehouse:
			frappe.throw(
				_("{0} is in stock already, in {1}. Look at the piece again.").format(
					frappe.bold(known.name), known.warehouse
				),
				title=_("In stock already"),
			)


def _as_many(line, serials, pieces, words):
	if len(serials) != pieces:
		frappe.throw(
			words.format(frappe.bold(line.title), _count(pieces), len(serials))
			+ " "
			+ _("Write one number for each piece, or correct the count first."),
			title=_("One number for each piece"),
		)


def _once(line, serials, taken):
	for number in serials:
		if number in taken:
			frappe.throw(
				_("{0} is written twice. Each piece has a number of its own.").format(frappe.bold(number)),
				title=_("Written twice"),
			)
		taken[number] = line.item


def _check_batches(line, batches):
	if line.serial and len(batches) > 1:
		frappe.throw(
			_(
				"{0}: these goods have serial numbers and a batch. Give the pieces of each batch a row of their own on the Purchase Receipt."
			).format(frappe.bold(line.title)),
			title=_("One batch for each row"),
		)
	if not _adds_up(line, batches):
		good, bad = (sum(one[side] for one in batches) for side in ("good", "bad"))
		words = _("{0}: {1} good pieces were counted, and {2} are written on the batches.").format(
			frappe.bold(line.title), _count(line.good), _count(good)
		)
		if abs(bad - line.bad) > TINY:
			words = _("{0}: {1} damaged pieces were counted, and {2} are written on the batches.").format(
				frappe.bold(line.title), _count(line.bad), _count(bad)
			)
		frappe.throw(words, title=_("The pieces do not add up"))
	names = [one.batch for one in batches if one.batch]
	if len(names) != len(set(names)):
		frappe.throw(
			_("{0}: the same batch is written twice. Write it once, with all its pieces.").format(
				frappe.bold(line.title)
			),
			title=_("Written twice"),
		)
	for one in batches:
		if line.expiry and not one.expiry:
			frappe.throw(
				_("{0}: write the expiry date that is on the pack.").format(frappe.bold(line.title)),
				title=_("Expiry date"),
			)
		if one.expiry and one.good and one.expiry < getdate(today()):
			frappe.throw(
				_(
					"{0}: this batch expired on {1}. Expired goods are not taken in as good ones: go back to the count and type them under Rejected Quantity."
				).format(frappe.bold(line.title), _day(one.expiry)),
				title=_("Expired already"),
			)


def _day(date):
	return formatdate(date, "d MMM yyyy")


def _count(pieces):
	return cstr(cint(pieces)) if flt(pieces) == cint(pieces) else cstr(flt(pieces))


# Writing
# -------


def _batch(doc, row, line, one, number):
	"""The ERPNext Batch for one line, made where there is none, and words where it had to take another
	name. ERPNext names a batch by its number alone: two products can carry the same one."""
	wanted = one.batch or "-".join(filter(None, (doc.name, cstr(row.idx), cstr(number or ""))))
	told = None
	owner = frappe.db.get_value("Batch", wanted, "item")
	if owner and owner != row.item_code:
		told = wanted
		wanted = f"{wanted} {row.item_code}"
		told = _("Batch {0} is on record for another product: this one is kept as {1}.").format(told, wanted)
	if not frappe.db.exists("Batch", wanted):
		return (
			make_batch(
				frappe._dict(
					item=row.item_code,
					batch_id=wanted,
					expiry_date=one.expiry,
					supplier=doc.supplier,
					reference_doctype=RECEIPT,
					reference_name=doc.name,
				)
			),
			told,
		)
	known = frappe.get_doc("Batch", wanted)
	if one.expiry and getdate(known.expiry_date) != one.expiry:
		ours = known.reference_doctype == RECEIPT and known.reference_name == doc.name
		if known.expiry_date and not ours:
			frappe.throw(
				_(
					"Batch {0} is on record with the expiry date {1}, and {2} is written here. Look at the pack again. If the date on record is wrong, ask whoever keeps the stock items to correct the batch."
				).format(
					frappe.bold(wanted),
					_day(known.expiry_date),
					_day(one.expiry),
				),
				title=_("Another expiry date"),
			)
		# Written on this same receipt before, or never dated: nothing was sold by the date it had.
		known.expiry_date = one.expiry
		known.save(ignore_permissions=True)
	return known.name, told


def _put_on(doc, row, line, serials, bad_serials, batches):
	row.serial_and_batch_bundle = row.rejected_serial_and_batch_bundle = None
	row.use_serial_batch_fields = 1
	if line.serial:
		row.serial_no = "\n".join(serials)
		row.rejected_serial_no = "\n".join(bad_serials)
	if line.batch:
		row.batch_no = batches[0].name if len(batches) == 1 else None
	if len(batches) < 2:
		return
	# Several batches of one row: ERPNext keeps them in a bundle for the good and one for the damaged pieces.
	row.use_serial_batch_fields = 0
	for side, field, place in (
		("good", "serial_and_batch_bundle", row.warehouse),
		("bad", "rejected_serial_and_batch_bundle", row.rejected_warehouse),
	):
		entries = [{"batch_no": one.name, "qty": one[side]} for one in batches if one[side]]
		if not entries:
			continue
		child = frappe._dict(row.as_dict(), is_rejected=1 if side == "bad" else 0)
		row.set(field, create_serial_batch_no_ledgers(entries, child, doc, place).name)
	frappe.clear_messages()


def _bundles(doc):
	return {
		name
		for row in doc.items
		for name in (row.serial_and_batch_bundle, row.rejected_serial_and_batch_bundle)
		if name
	}


def _drop(bundle):
	"""A bundle that this receipt's rows held before and hold no longer. One that was booked stays."""
	if frappe.db.get_value(BUNDLE, bundle, "docstatus") == 0:
		frappe.delete_doc(BUNDLE, bundle, ignore_permissions=True, delete_permanently=False)


# Out with an order
# -----------------


def of_delivery(doc):
	"""The rows of a draft Delivery Note whose goods have a serial number: which pieces are in the parcel.
	Without them ERPNext books the oldest numbers out, whatever was packed, and the customer's guarantee and
	a return go by a number that is on somebody else's piece."""
	found = []
	for row in doc.items:
		pieces = flt(row.stock_qty)
		if pieces <= TINY or not frappe.get_cached_value("Item", row.item_code, "has_serial_no"):
			continue
		if row.serial_and_batch_bundle and not row.serial_no:
			# Picked with ERPNext's own window.
			continue
		serials = get_serial_nos(row.serial_no or "")
		found.append(
			frappe._dict(
				row=row.name,
				idx=row.idx,
				item=row.item_code,
				title=row.item_name or row.item_code,
				good=pieces,
				bad=0,
				serial=True,
				batch=False,
				expiry=False,
				out=True,
				serials=serials,
				bad_serials=[],
				batches=[],
				known=[],
				place=row.warehouse,
				done=len(serials) == pieces,
			)
		)
	return found


def _write_out(doc, rows):
	asked = {line.row: line for line in of_delivery(doc)}
	taken = {}
	for given in rows:
		line, serials = asked.get(given.get("row")), _lines(given.get("serials"))
		if not line or not serials:
			continue
		_as_many(
			line,
			serials,
			line.good,
			_("{0}: {1} pieces are on the Delivery Note, and serial numbers for {2} are written."),
		)
		_check_out(line, serials, taken)
		row = next(row for row in doc.items if row.name == line.row)
		row.update({"serial_no": "\n".join(serials), "use_serial_batch_fields": 1})
	doc.save()
	left = [line for line in of_delivery(doc) if not line.done]
	return {"said": _("The numbers are written down."), "left": len(left)}


def _check_out(line, serials, taken):
	_once(line, serials, taken)
	known = {
		one.name: one
		for one in frappe.get_all(
			"Serial No", filters={"name": ("in", serials)}, fields=["name", "item_code", "warehouse"]
		)
	}
	for number in serials:
		one = known.get(number)
		if not one or one.item_code != line.item:
			frappe.throw(
				_("{0} is not on record as a number of {1}. Look at the piece again.").format(
					frappe.bold(number), frappe.bold(line.title)
				),
				title=_("Not this product"),
			)
		if one.warehouse != line.place:
			frappe.throw(
				_("{0} stands in {1}, and this order goes out of {2}. Take a piece from {2}.").format(
					frappe.bold(number), one.warehouse, line.place
				)
				if one.warehouse
				else _(
					"{0} is not in stock any more: it was sold or sent back. Look at the piece again."
				).format(frappe.bold(number)),
				title=_("Not on this shelf"),
			)


def batches_to_pack(doc):
	"""Which batches ERPNext books out for a draft Delivery Note, in words for whoever packs: the parcel has
	to hold the same ones. None where none of its goods have a batch."""
	said = []
	for row in doc.items:
		if flt(row.stock_qty) <= TINY:
			continue
		about = frappe.get_cached_value(
			"Item", row.item_code, ["has_batch_no", "has_serial_no"], as_dict=True
		)
		if not about or not cint(about.has_batch_no) or cint(about.has_serial_no):
			continue
		if written := _batches_of(row, flt(row.stock_qty), 0):
			batches = [frappe._dict(batch_no=one["batch"], qty=one["good"]) for one in written]
		else:
			batches = [
				frappe._dict(batch_no=batch, qty=count)
				for batch, count in _taken_first(row.item_code, row.warehouse, flt(row.stock_qty))
			]
		named = []
		for batch in batches:
			until = frappe.db.get_value("Batch", batch.batch_no, "expiry_date")
			named.append(
				_("{0} of batch {1} (expires {2})").format(_count(batch.qty), batch.batch_no, _day(until))
				if until
				else _("{0} of batch {1}").format(_count(batch.qty), batch.batch_no)
			)
		if named:
			said.append(f"{row.item_name or row.item_code}: {', '.join(named)}")
	return _("Pack these: {0}.").format("; ".join(said)) if said else None


# Afterwards: which pieces stand where
# ------------------------------------


def standing(came, place, pieces):
	"""Which numbered pieces of one row of a submitted Purchase Receipt stand in ``place`` now, at most
	``pieces`` of them: ``[{batch, serials, pieces}]``, one entry for each batch. None for goods that carry
	no number."""
	if not _numbered(came.item_code):
		return None
	lists = [name for name in (came.serial_and_batch_bundle, came.rejected_serial_and_batch_bundle) if name]
	entries = (
		frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": ("in", lists)},
			fields=["serial_no", "batch_no", "qty"],
			order_by="parent asc, idx asc",
		)
		if lists
		else []
	)
	return _still_there(came.item_code, place, pieces, entries)


def standing_anyhow(item, place, pieces):
	"""The same for goods that came without a Purchase Receipt: whatever carries a number there."""
	if not _numbered(item):
		return None
	if frappe.get_cached_value("Item", item, "has_serial_no"):
		entries = frappe.get_all(
			"Serial No",
			filters={"item_code": item, "warehouse": place},
			fields=["name as serial_no", "batch_no"],
			order_by="creation asc",
		)
	else:
		entries = [
			frappe._dict(batch_no=batch, qty=count) for batch, count in _batches_in(item, place).items()
		]
	return _still_there(item, place, pieces, entries)


def to_take(row, place, pieces, count):
	"""``row`` of a new move as one row for each batch that ERPNext would take from ``place``, by its own
	order for that (Pick Serial / Batch Based On). Pieces with a serial number are for the person to tick:
	where more stand there than go, the row carries them all and ``unsaid`` asks which."""
	if not place or not _numbered(row.item_code):
		return [row]
	if frappe.get_cached_value("Item", row.item_code, "has_serial_no"):
		here = standing_anyhow(row.item_code, place, pieces)
		serials = [number for group in here for number in group.serials]
		if len(serials) <= pieces:
			return shared_out(row, here, count)
		row.update({"use_serial_batch_fields": 1, "serial_no": "\n".join(serials)})
		return [row]
	taken = _taken_first(row.item_code, place, pieces)
	return shared_out(row, [frappe._dict(batch=b, serials=[], pieces=n) for b, n in taken], count)


def _taken_first(item, place, pieces):
	"""``[(batch, pieces)]`` in the order ERPNext takes the batches of an Item from a warehouse."""
	from erpnext.stock.doctype.serial_and_batch_bundle.serial_and_batch_bundle import get_auto_batch_nos

	return [
		(batch.batch_no, flt(batch.qty))
		for batch in get_auto_batch_nos(
			frappe._dict(
				item_code=item,
				warehouse=place,
				qty=pieces,
				based_on=frappe.get_single_value("Stock Settings", "pick_serial_and_batch_based_on"),
			)
		)
		or []
	]


def _numbered(item):
	about = frappe.get_cached_value("Item", item, ["has_serial_no", "has_batch_no"], as_dict=True)
	return bool(about and (cint(about.has_serial_no) or cint(about.has_batch_no)))


def _batches_in(item, place):
	found = {}
	# Also batches that have expired: they stand there, and a person moves them away.
	for row in (
		get_batch_qty_for_stock(
			item_code=item, warehouse=place, for_stock_levels=True, ignore_reserved_stock=True
		)
		or []
	):
		if flt(row.qty) > TINY:
			found[row.batch_no] = found.get(row.batch_no, 0) + flt(row.qty)
	return found


def _still_there(item, place, pieces, entries):
	numbers = [entry.serial_no for entry in entries if entry.serial_no]
	if numbers:
		here = set(
			frappe.get_all(
				"Serial No",
				filters={"name": ("in", numbers), "item_code": item, "warehouse": place},
				pluck="name",
			)
		)
		groups = {}
		for entry in entries:
			if entry.serial_no in here:
				groups.setdefault(entry.batch_no, []).append(entry.serial_no)
		return [
			frappe._dict(batch=batch, serials=serials, pieces=len(serials))
			for batch, serials in groups.items()
		]
	came = {}
	for entry in entries:
		if entry.batch_no:
			came[entry.batch_no] = came.get(entry.batch_no, 0) + abs(flt(entry.qty))
	if not came:
		return []
	left, found, here = pieces, [], _batches_in(item, place)
	for batch, count in came.items():
		some = min(count, here.get(batch, 0), left)
		if some > TINY:
			found.append(frappe._dict(batch=batch, serials=[], pieces=some))
			left -= some
	return found


def shared_out(row, groups, count):
	"""``row`` of a new record as one row for each of these groups, with its numbers in ERPNext's own boxes.
	``count(row, pieces)`` writes the quantity, in single pieces. A row whose numbers are not known stays as
	it is, without any."""
	mapped = row.get("serial_and_batch_bundle")
	row.update({"serial_no": None, "batch_no": None, "serial_and_batch_bundle": None})
	if mapped:
		# ERPNext copied the list of the receipt for this row, and nothing refers to the copy now.
		_drop(mapped)
	if not groups:
		return [row]
	rows = [row] + [frappe.copy_doc(row) for _more in groups[1:]]
	for one, group in zip(rows, groups, strict=True):
		if len(groups) > 1 or group.serials:
			count(one, group.pieces)
		one.update(
			{
				"use_serial_batch_fields": 1,
				"batch_no": group.batch,
				"serial_no": "\n".join(group.serials) or None,
			}
		)
	return rows


def unsaid(doc):
	"""The rows of this record that carry more or fewer serial numbers than pieces: a person says which."""
	return [
		row
		for row in doc.items
		if row.get("serial_no")
		and len(get_serial_nos(row.serial_no))
		!= abs(flt(row.get("transfer_qty") or row.get("stock_qty") or row.qty))
	]
