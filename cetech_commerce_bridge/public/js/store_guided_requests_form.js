// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The way before the product, on ERPNext's own forms (guided/requests.py, which decides everything):
//
//   On a Material Request, Purchase Order and Purchase Receipt   a banner: what this form is for, the
//                                    one action, and "Return to the request", which needs no
//                                    browser history
//   On a Request for Quotation and a Supplier Quotation   the same, with the suppliers' prices side by
//                                    side (guided/prices.py)
//   On a Purchase Invoice and a supplier's Payment Entry   what accounts do with a supplier's bill
//                                    (guided/bills.py), only where goods or a supplier stand behind it
//   On a Stock Entry                 the same, only where it moves goods out of the checking area or
//                                    brings them from another shop or store (guided/bring.py)
//   On a Bridge Customer Request     what to do on the full form, and the way back to its own page
//
// Only these forms load it (doctype_js in hooks.py), so that no other page carries its weight. What it
// shares with the pages inside store-home comes from store_guided_requests.js, which stands before it there.
;(function (root, factory) {
	const node = typeof module === "object" && module.exports;
	const shared = node ? require("./store_guided_requests.js") : root.storeGuidedRequests;
	// The pieces of goods with a serial number. Asked for at each press and never kept: only the forms that
	// move goods load that file, and this one runs once, for whichever form was opened first.
	const pieces = () => (node ? require("./store_guided_numbers.js") : root.storeGuidedNumbers);
	const worked = node ? require("./store_guided_list.js") : root.storeGuidedList;
	const api = factory(root, shared, pieces, worked);
	if (typeof module === "object" && module.exports) module.exports = api;
	// Once, however many of the forms are opened.
	if (shared && !root.storeGuidedRequestsForm) api.wire();
	root.storeGuidedRequestsForm = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root, shared, pieces, worked) {
	"use strict";

	const { REQUEST, esc, mapped, muted, openFresh, strip, submitAsking, t, toRoute } = shared || {};
	const METHOD = "cetech_commerce_bridge.guided.requests.";
	const FORMS = ["Material Request", "Request for Quotation", "Supplier Quotation", "Purchase Order", "Purchase Receipt", "Stock Entry", "Purchase Invoice", "Payment Entry"];
	const PAGE = "store-home";
	const MAKE_ORDER = "cetech_commerce_bridge.guided.once.order";

	// ---- The banner on ERPNext's forms --------------------------------------------------------

	// The suppliers' answers, the best one first. The main button orders from the one the server names
	// first; every other price has its own light button beside it.
	function pricesHtml(answers) {
		if (!answers || !answers.length) return "";
		return (
			'<ul class="cb-prices" aria-label="' +
			esc(t("The prices side by side")) +
			'">' +
			answers
				.map(function (answer, index) {
					return (
						"<li><span><strong>" +
						esc(answer.title) +
						"</strong> " +
						esc(answer.price) +
						(answer.lowest ? ' <span class="cb-lowest">' + esc(t("Lowest")) + "</span>" : "") +
						"<br>" +
						muted(answer.line) +
						"</span>" +
						(answer.action
							? '<button type="button" class="btn btn-default btn-sm" data-rq="price" data-index="' + index + '">' + esc(answer.action.label) + "</button>"
							: "") +
						"</li>"
					);
				})
				.join("") +
			"</ul>"
		);
	}

	// `list`: the list of the first page this form was opened from (store_guided_list.js), or null.
	function bannerHtml(banner, list) {
		const task = banner.task;
		let html = '<div class="cb-guide" role="region" aria-label="' + esc(t("Where this form stands on the way")) + '">' + strip(banner.station);
		if (banner.about) {
			html += '<p class="cb-guide-about"><strong>' + esc(banner.heading || t("For customers who asked.")) + "</strong> " + esc(banner.about) + "</p>";
			html += '<ul class="cb-guide-requests">';
			banner.requests.forEach(function (request) {
				const title = request.go
					? '<a href="/desk/' + PAGE + "/" + esc(request.go) + '" data-go="' + esc(request.go) + '">' + esc(request.title) + "</a>"
					: request.form
						? '<a href="/desk/sales-order/' + encodeURIComponent(request.form) + '">' + esc(request.title) + "</a>"
						: esc(request.title);
				html += "<li>" + title + " " + muted(request.status) + "</li>";
			});
			if (banner.more) html += "<li>" + muted(t("and {0} more", [banner.more])) + "</li>";
			html += "</ul>";
		}
		html += '<p class="cb-kicker">' + esc(task.who ? t("What happens next") : t("What to do here")) + '</p><p class="cb-guide-title">' + esc(task.title) + "</p>";
		if (task.why) html += "<p>" + esc(task.why) + "</p>";
		if (task.help && task.help.length) {
			html += '<ul class="cb-guide-help">' + task.help.map((line) => "<li>" + esc(line) + "</li>").join("") + "</ul>";
		}
		html += pricesHtml(task.answers);
		const ways = [];
		if (task.action) ways.push('<button type="button" class="btn btn-primary btn-sm" data-rq="do">' + esc(task.action.label) + "</button>");
		(task.also || []).forEach(function (also, index) {
			ways.push('<button type="button" class="btn btn-default btn-sm" data-rq="also" data-index="' + index + '">' + esc(also.label) + "</button>");
		});
		if (banner.back) ways.push('<button type="button" class="btn btn-default btn-sm" data-rq="back">‹ ' + esc(banner.back.label) + "</button>");
		// The way back to the one request or order behind it stands beside the way back to the list. Of two lists the
		// one it was opened from is enough.
		const backs = list ? [banner.return, worked.wayBack(list)].filter((way) => way.list || /^(request|order)\//.test(way.go)) : [banner.return];
		backs.forEach(function (way) {
			ways.push('<button type="button" class="btn btn-default btn-sm" data-go="' + esc(way.go) + '"' + (way.list ? ' data-list="1"' : "") + ">" + esc(way.label) + "</button>");
		});
		html += '<div class="cb-guide-ways">' + ways.join("") + "</div>";
		if (task.action && task.action.does) html += '<p class="cb-muted">' + esc(task.action.does) + "</p>";
		if (task.who) html += '<p class="cb-who"><strong>' + esc(t("Who has it now")) + ":</strong> " + esc(task.who) + (task.then ? " " + esc(task.then) : "") + "</p>";
		if (task.products && task.products.length) {
			html += '<p class="cb-muted">' + esc(t("The products on this receipt:")) + " ";
			html += task.products
				.map((row) => '<a href="/desk/pim-home/product/' + encodeURIComponent(row.product) + '">' + esc(row.title) + "</a>" + (row.approved ? " " + esc(t("(approved)")) : ""))
				.join(", ");
			html += "</p>";
		}
		return html + '<div class="cb-guide-following" aria-live="polite"></div></div>';
	}

	// What a form's one action does: ERPNext's own save, submit and "Create" paths, nothing else.
	function act(frm, scope, action) {
		const frappe = scope.frappe;
		if (action.kind === "submit") {
			// ERPNext refuses to ask any supplier while it is told to send an e-mail it cannot send.
			(action.untick || []).forEach((name) => frappe.model.set_value("Request for Quotation Supplier", name, "send_email", 0));
			return submitAsking(frm, frappe, action.label);
		}
		if (action.kind === "answer") return writePrice(frm, scope, action);
		if (action.kind === "report") return frappe.set_route("query-report", action.report, action.filters);
		if (action.kind === "save") return frm.save();
		if (action.kind === "link") return toRoute(frappe, action.href);
		if (action.kind === "open") return frappe.set_route("Form", action.doctype, action.name);
		if (action.kind === "apart") return askApart(frm, scope, action.place);
		if (action.kind === "day") return askDay(frm, scope);
		if (action.kind === "which") return pieces().askWhich(frm, scope);
		if (action.kind === "numbers") return pieces().open(frm, scope);
		if (action.kind === "press") return pressed(frm, frappe, action);
		if (action.kind === "call") return called(frm, frappe, action);
		if (action.kind === "make") {
			const own = !action.name || action.name === frm.doc.name;
			// The Material Request's own button asks for the supplier where its Items have several.
			if (action.method === MAKE_ORDER && own && frm.events && frm.events.make_purchase_order) return frm.events.make_purchase_order(frm);
			// Made from another record than the one that is open, where the action names it.
			const from = own ? { frm: frm } : { source_name: action.name };
			return frappe.model.open_mapped_doc(mapped(action.method, from));
		}
		return undefined;
	}

	// A press about the customer's request behind the form: its page then says what is next.
	function pressed(frm, frappe, action) {
		return frappe.call({
			method: action.method,
			args: { name: action.request },
			freeze: true,
			callback: function () {
				// A form that was never saved is not wanted any more: the browser is not to ask about it.
				if (frm.is_new && frm.is_new() && frm.beforeUnloadListener) {
					root.removeEventListener("beforeunload", frm.beforeUnloadListener, { capture: true });
				}
				return frappe.set_route(PAGE, "request", action.request);
			},
		});
	}

	// A press that changes the draft on the screen. Where nothing was left of it, it is deleted.
	function called(frm, frappe, action) {
		return frappe.call({
			method: action.method,
			args: action.args,
			freeze: true,
			callback: function (response) {
				if (!response || !response.message || response.message.kept) return frm.reload_doc();
				frappe.model.clear_doc(frm.doctype, frm.doc.name);
				return frappe.set_route(PAGE);
			},
		});
	}

	// A new Supplier Quotation for this one supplier, with the goods filled in, as ERPNext's own
	// Create, Supplier Quotation makes it after asking which supplier. Nothing is saved.
	function writePrice(frm, scope, action) {
		return openFresh(scope.frappe, { method: action.method, args: { source_name: action.name, for_supplier: action.supplier } });
	}

	// The day the supplier names now, for the goods that are still to come (guided/late.py writes it).
	function askDay(frm, scope) {
		const frappe = scope.frappe;
		const dialog = new frappe.ui.Dialog({
			title: t("When does the supplier bring the goods?"),
			fields: [
				{
					fieldtype: "Date",
					fieldname: "day",
					label: t("The day the supplier names now"),
					description: t("Each customer's request that waits for these goods says the new day."),
					reqd: 1,
				},
			],
			primary_action_label: t("Save the new day"),
			primary_action: function (values) {
				return frappe.call({
					method: "cetech_commerce_bridge.guided.late.new_day",
					args: { name: frm.doc.name, day: values.day },
					freeze: true,
					callback: function (r) {
						dialog.hide();
						if (r.message) frappe.show_alert({ message: esc(r.message.said), indicator: "green" }, 10);
						frm.reload_doc();
					},
				});
			},
		});
		dialog.show();
		return dialog;
	}

	// What a row of the move for damaged goods takes from the row they were counted in. Not a list of
	// ERPNext's for its batches, and not the Material Request: nobody asked for broken goods.
	const SAME = [
		"item_code", "item_name", "description", "item_group", "uom", "stock_uom", "conversion_factor", "s_warehouse",
		"basic_rate", "batch_no", "use_serial_batch_fields", "expense_account", "cost_center", "reference_purchase_receipt",
	];

	// Which rows change when a person found some of the goods bad. ``typed`` is one answer for each row: a
	// number in the row's own unit, or the serial numbers that were ticked. Nothing is written here.
	function split(rows, typed, place) {
		const changed = [];
		const added = [];
		let numbers = false;
		rows.forEach(function (row, index) {
			const ticked = Array.isArray(typed[index]) ? typed[index] : null;
			const factor = Number(row.conversion_factor) || 1;
			const bad = ticked ? ticked.length / factor : Number(typed[index]) || 0;
			const qty = Number(row.qty) || 0;
			if (bad <= 0) return;
			if (bad >= qty) {
				changed.push({ row: row, field: "t_warehouse", value: place });
				return;
			}
			// The numbers first: ERPNext counts the row anew from them.
			if (ticked) changed.push({ row: row, field: "serial_no", value: pieces().numbersOf(row).filter((one) => !ticked.includes(one)).join("\n") });
			changed.push({ row: row, field: "qty", value: Number((qty - bad).toFixed(9)) });
			if (!ticked && (row.serial_no || row.serial_and_batch_bundle)) {
				// A row that a person filled in by hand: which pieces are the bad ones is for them to pick.
				numbers = true;
				changed.push({ row: row, field: "serial_no", value: null }, { row: row, field: "serial_and_batch_bundle", value: null });
			}
			const apart = { qty: bad, transfer_qty: bad * factor, t_warehouse: place };
			SAME.forEach(function (field) {
				if (row[field] !== undefined && row[field] !== null) apart[field] = row[field];
			});
			if (ticked) apart.serial_no = ticked.join("\n");
			added.push(apart);
		});
		return { changed: changed, added: added, numbers: numbers };
	}

	function tooMany(rows, typed) {
		return rows.filter((row, index) => !Array.isArray(typed[index]) && ((Number(typed[index]) || 0) > (Number(row.qty) || 0) || Number(typed[index]) < 0));
	}

	// "3", and "2 Carton" where the row does not count single pieces.
	function counted(row) {
		return row.uom && row.stock_uom && row.uom !== row.stock_uom ? row.qty + " " + t(row.uom) : String(row.qty);
	}

	// The rows of the move are written by this, so that nobody has to add a row and fill in its warehouses.
	function askApart(frm, scope, place) {
		const frappe = scope.frappe;
		const { numbersOf, ticks, titleOf } = pieces();
		const rows = (frm.doc.items || []).filter((row) => row.item_code && Number(row.qty) > 0 && row.t_warehouse !== place);
		if (!rows.length) return undefined;
		const intro = t("They go to {0} in a row of their own. Nobody can sell them from there, and a buyer settles them with the supplier.", [place]);
		const dialog = new frappe.ui.Dialog({
			title: t("How many came damaged or wrong?"),
			fields: [{ fieldtype: "HTML", fieldname: "intro", options: "<p>" + esc(intro) + "</p>" }].concat(
				rows.map((row, index) =>
					numbersOf(row).length
						? ticks("bad_" + index, esc(titleOf(row)) + ". " + esc(t("Tick the ones that are damaged or wrong")), row)
						: {
								fieldtype: "Float",
								fieldname: "bad_" + index,
								label: esc(t("{0} ({1} on this move)", [titleOf(row), counted(row)])),
							}
				)
			),
			primary_action_label: t("Put them apart"),
			primary_action: function (values) {
				const typed = rows.map((row, index) => (numbersOf(row).length ? values["bad_" + index] || [] : values["bad_" + index]));
				const over = tooMany(rows, typed);
				if (over.length) {
					return frappe.msgprint(esc(t("There are only {0} of {1} on this move. Type that many or fewer.", [counted(over[0]), over[0].item_name || over[0].item_code])));
				}
				dialog.hide();
				return putApart(frm, scope, split(rows, typed, place));
			},
		});
		dialog.show();
		return dialog;
	}

	function putApart(frm, scope, found) {
		const frappe = scope.frappe;
		if (!found.changed.length) return undefined;
		found.added.forEach((row) => frm.add_child("items", row));
		// The pieces were just ticked: the smaller quantity asks for nothing again.
		frm.cetech_which = true;
		const done = found.changed.map((one) => frappe.model.set_value(one.row.doctype, one.row.name, one.field, one.value));
		return Promise.all(done).then(function () {
			frm.cetech_which = false;
			frm.dirty();
			frm.refresh_field("items");
			if (found.numbers) frappe.msgprint(esc(t("These goods have serial or batch numbers. Pick the numbers of each row again before you save.")));
			// A move that was saved before is asked about by its name: the line follows with the next save.
			if (frm.is_new()) mount(frm, scope);
		});
	}

	// The next piece of work of the list, opened as its row on the first page opens it.
	function goOn(frm, scope, next) {
		if (!next) return undefined;
		const undo = worked.goOn(next);
		if (!next.action) return scope.frappe.set_route.apply(scope.frappe, [PAGE].concat(next.go.split("/")));
		const asked = act(frm, scope, next.action);
		// Refused: somebody has done it since this was read, so the line is read again.
		if (asked && asked.then) {
			asked.then(null, function () {
				undo();
				mount(frm, scope);
			});
		}
		return asked;
	}

	// Which button of the form is the dark one (store_guided_lead.js, loaded by these forms only).
	function lead(frm, scope) {
		if (root.storeGuidedLead) root.storeGuidedLead.drawn(frm, scope.$);
	}

	function place(frm) {
		const wrapper = frm.$wrapper || (frm.wrapper && root.$ && root.$(frm.wrapper));
		if (!wrapper) return null;
		wrapper.find(".cb-guide").remove();
		return wrapper.find(".form-layout").first();
	}

	// A payment is asked about only where it is one with a supplier: the money of a shop's orders has a
	// line of its own (store_guided_orders.js).
	function concerns(frm) {
		return frm.doctype !== "Payment Entry" || frm.doc.party_type === "Supplier";
	}

	// Asked afresh on every refresh, so that after a save or a submit the banner says what is next.
	function mount(frm, scope) {
		const frappe = scope.frappe;
		// Frappe keeps one form for all records of a type: the line of the one before goes first.
		const at = place(frm);
		frm.cetech_guide = (frm.cetech_guide || 0) + 1;
		if (!at || !at.length || !concerns(frm)) return;
		const ticket = frm.cetech_guide;
		const fresh = frm.is_new();
		const args = { doctype: frm.doctype };
		if (fresh) {
			args.company = frm.doc.company;
			if (frm.doc.purpose) args.kind = frm.doc.purpose;
			if (frm.doc.payment_type) args.kind = frm.doc.payment_type;
			if (frm.doc.is_return) args.kind = "Return";
			if (frm.doc.supplier || frm.doc.party) args.party = frm.doc.supplier || frm.doc.party;
			if (frm.doc.return_against) args.against = frm.doc.return_against;
			args.items = JSON.stringify(
				(frm.doc.items || frm.doc.references || []).map(function (row) {
					return {
						item_code: row.item_code,
						// A payment: the bills it is for.
						reference_doctype: row.reference_doctype,
						reference_name: row.reference_name,
						warehouse: row.warehouse,
						// A Stock Entry: from where, to where, and the receipt the goods came by.
						s_warehouse: row.s_warehouse,
						t_warehouse: row.t_warehouse,
						reference_purchase_receipt: row.reference_purchase_receipt,
						// A supplier's bill: the delivery it is for.
						purchase_receipt: row.purchase_receipt,
						material_request: row.material_request,
						purchase_order: row.purchase_order,
						request_for_quotation: row.request_for_quotation,
						supplier_quotation: row.supplier_quotation,
						schedule_date: row.schedule_date,
						// For the sentence on how a pack or a carton is counted.
						qty: row.qty,
						uom: row.uom,
						stock_uom: row.stock_uom,
						conversion_factor: row.conversion_factor,
					};
				})
			);
		} else {
			args.name = frm.doc.name;
		}
		frappe.call({
			method: METHOD + "banner",
			args: args,
			callback: function (r) {
				const banner = r.message;
				if (ticket !== frm.cetech_guide) return;
				const target = place(frm);
				frm.cetech_leads = Boolean(banner);
				frm.cetech_damaged = (banner && banner.task && banner.task.damaged) || null;
				if (!banner || !target || !target.length) return lead(frm, scope);
				const list = worked.of(frm.doc);
				const box = scope.$(bannerHtml(banner, list));
				let next = null;
				target.prepend(box);
				box.on("click", "[data-rq], [data-go]", function (event) {
					event.preventDefault();
					const data = event.currentTarget.dataset;
					if (data.list) worked.returning();
					if (data.rq === "following") return goOn(frm, scope, next);
					if (data.go !== undefined) return frappe.set_route.apply(frappe, [PAGE].concat(data.go.split("/").filter(Boolean)));
					if (data.rq === "back") return frappe.set_route("Form", banner.back.doctype, banner.back.name);
					if (data.rq === "price") return act(frm, scope, banner.task.answers[Number(data.index)].action);
					if (data.rq === "also") return act(frm, scope, banner.task.also[Number(data.index)]);
					return act(frm, scope, banner.task.action);
				});
				lead(frm, scope);
				worked.askNext(frm, frappe, list).then(function (answer) {
					if (!answer || ticket !== frm.cetech_guide) return;
					next = answer.next;
					const dark = Boolean(next) && !worked.ownFirst(frm, list, banner.task.action);
					if (dark) box.find(".btn-primary").removeClass("btn-primary").addClass("btn-default");
					box.find(".cb-guide-following").html(worked.nextHtml(answer, dark));
					if (!next) box.find("[data-list]").text(worked.wayBack(list, true).label);
					lead(frm, scope);
				});
			},
			error: function () {
				// The form works without its banner.
			},
		});
	}

	// What is turned down goes to the company's warehouse for damaged goods, which the server names where
	// it is clear (guided/checking.py). ERPNext asks for it on every row and refuses to save without it.
	// A warehouse that a person chose, on the row or for the whole receipt, stays.
	function rejected(frm, cdt, cdn, scope) {
		const frappe = scope.frappe;
		const row = frappe.get_doc(cdt, cdn);
		const place = frm.cetech_damaged;
		if (!row || !place || !(Number(row.rejected_qty) > 0) || row.rejected_warehouse || frm.doc.rejected_warehouse) return undefined;
		frappe.show_alert({ message: esc(t("What came damaged or wrong goes to {0}.", [place])), indicator: "blue" });
		return frappe.model.set_value(cdt, cdn, "rejected_warehouse", place);
	}

	// ---- The request's own full form ----------------------------------------------------------

	function onRequestHtml(doc) {
		if (!doc || doc.__islocal) {
			return (
				'<div class="cb-guide">' +
				strip("request") +
				'<p class="cb-kicker">' +
				esc(t("What to do here")) +
				'</p><p class="cb-guide-title">' +
				esc(t("Write down who asked, for what and where they want it, then save")) +
				"</p><p>" +
				esc(t("Saving checks the stock at once. You are then shown what happens next: tell the customer, or who buys the goods.")) +
				'</p><div class="cb-guide-ways"><button type="button" class="btn btn-default btn-sm" data-go="">' +
				esc(t("Return to Orders and Shops")) +
				"</button></div></div>"
			);
		}
		return (
			'<div class="cb-guide">' +
			strip("request") +
			'<p class="cb-guide-title">' +
			esc(t("Every detail of this request")) +
			"</p><p>" +
			esc(t("Its own page says where it stands, what is next and who has it. Correct a detail here, save, and go back.")) +
			'</p><div class="cb-guide-ways"><button type="button" class="btn btn-primary btn-sm" data-go="request/' +
			esc(doc.name) +
			'">‹ ' +
			esc(t("Return to this request's page")) +
			"</button></div></div>"
		);
	}

	function mountOnRequest(frm, scope) {
		const at = place(frm);
		if (!at || !at.length) return;
		const box = scope.$(onRequestHtml(frm.doc));
		at.prepend(box);
		box.on("click", "[data-go]", function (event) {
			event.preventDefault();
			const go = event.currentTarget.dataset.go;
			scope.frappe.set_route.apply(scope.frappe, [PAGE].concat(go.split("/").filter(Boolean)));
		});
		lead(frm, scope);
	}

	// A request that was just written down goes to its own page, which says what is next.
	function afterFirstSave(frm, scope) {
		if (!frm.cetech_first_save || frm.is_new()) return;
		frm.cetech_first_save = false;
		const name = frm.doc.name;
		scope.setTimeout(function () {
			scope.frappe.set_route(PAGE, "request", name);
		}, 0);
	}

	// ERPNext puts the company's usual purchase tax on every new form without tax lines, also on one that
	// was made without them on purpose: goods from the market, where nobody charged VAT and none may be
	// claimed (guided/market.py says so on the new record).
	function withoutTax(frm) {
		const own = frm.cscript && frm.cscript.apply_default_taxes;
		if (typeof own !== "function") return;
		frm.cscript.apply_default_taxes = function () {
			const told = frm.doc.__onload;
			if (frm.is_new() && told && told.cetech_without_tax) return undefined;
			return own.apply(this, arguments);
		};
	}

	function wire() {
		const form = root.frappe && root.frappe.ui && root.frappe.ui.form;
		if (!form || typeof form.on !== "function") return;
		FORMS.forEach(function (doctype) {
			form.on(doctype, {
				refresh(frm) {
					mount(frm, root);
				},
			});
		});
		["Purchase Order", "Purchase Receipt", "Purchase Invoice"].forEach(function (doctype) {
			form.on(doctype, {
				setup(frm) {
					withoutTax(frm);
				},
			});
		});
		form.on("Purchase Receipt Item", {
			rejected_qty(frm, cdt, cdn) {
				return rejected(frm, cdt, cdn, root);
			},
		});
		form.on(REQUEST, {
			refresh(frm) {
				mountOnRequest(frm, root);
			},
			before_save(frm) {
				frm.cetech_first_save = Boolean(frm.is_new());
			},
			after_save(frm) {
				afterFirstSave(frm, root);
			},
		});
	}

	return {
		FORMS: FORMS,
		act: act,
		askApart: askApart,
		afterFirstSave: afterFirstSave,
		bannerHtml: bannerHtml,
		mount: mount,
		mountOnRequest: mountOnRequest,
		pricesHtml: pricesHtml,
		onRequestHtml: onRequestHtml,
		putApart: putApart,
		rejected: rejected,
		split: split,
		tooMany: tooMany,
		wire: wire,
		withoutTax: withoutTax,
		writePrice: writePrice,
	};
});
