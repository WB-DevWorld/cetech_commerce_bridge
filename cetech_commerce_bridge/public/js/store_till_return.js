// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A customer brings goods back, at ERPNext's till.
//
// ERPNext opens its return as a cart of negative numbers. Bringing back one of three pieces meant typing
// -1, which the till's own keys cannot, and goods that came back broken could go nowhere but on the shelf.
// While a return is open, the place of the goods for sale asks the two questions there are: how many come
// back of each line, and whether they are broken. The cart beside it, the money and the documents stay
// ERPNext's own (till_returns.py says what else was in the way).
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.$) api.wire(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const TILL = "point-of-sale";
	const LINKS = ["sales_invoice_item", "pos_invoice_item"];

	const lineOf = (row) => LINKS.map((link) => row[link]).find(Boolean);

	// One entry for each line of the sale that still can come back, with the row of the return it is on.
	function lines(sale, doc) {
		return sale.lines
			.map((line) => ({
				...line,
				numbers: line.numbers || [],
				most: Math.max(line.sold - line.back, 0),
				row: (doc.items || []).find((row) => lineOf(row) === line.name),
			}))
			.filter((line) => line.most > 0)
			.map((line) => ({ ...line, count: line.row ? Math.abs(Number(line.row.qty)) : 0, ticked: numbersOf(line.row) }));
	}

	// The serial numbers that are on a row of the return.
	const numbersOf = (row) => String((row && row.serial_no) || "").split("\n").map((one) => one.trim()).filter(Boolean);

	// What somebody typed, as a number of pieces that can come back.
	function pieces(typed, most) {
		const count = Math.abs(Number(String(typed).replace(",", ".")));
		return Number.isFinite(count) ? Math.min(count, most) : null;
	}

	// What goes back each way: all of it on the first way that paid for that much, or else shared out in turn.
	function moneyBack(total, ways) {
		const whole = ways.find((one) => one.amount + 0.005 >= total);
		const back = Object.fromEntries(ways.map((one) => [one.way, 0]));
		let left = total;
		for (const one of whole ? [whole] : ways) {
			back[one.way] = Math.min(one.amount, left);
			left = Math.round((left - back[one.way]) * 100) / 100;
		}
		// The till rounds to whole cedis: what is over goes with the first way.
		if (left) back[(whole || ways[0]).way] += left;
		return back;
	}

	function atTill(root, frm) {
		const pos = root.cur_pos;
		return Boolean((root.frappe.get_route() || [])[0] === TILL && pos && frm && frm === pos.frm);
	}

	const open = (frm) => Boolean(frm.doc.is_return && frm.doc.return_against && !frm.doc.docstatus);

	function html(root, state, doc) {
		const { frappe, __ } = root;
		const esc = (text) => frappe.utils.escape_html(String(text));
		const money = (amount) => frappe.format(amount, { fieldtype: "Currency" }, { only_value: true }, doc);
		const rows = lines(state.sale, doc).map((line) => {
			const name = esc(line.item);
			const price = line.row || state.out[line.name] || {};
			const known = [__("{0} {1} sold", [line.sold, __(line.unit)]), __("{0} each", [money(Math.abs(price.rate || 0))])];
			if (line.back) known.push(__("{0} came back before", [line.back]));
			if ((line.batches || []).length) known.push(__("batch {0}", [line.batches.join(", ")]));
			const broken = Boolean(line.row && state.sale.broken && line.row.warehouse === state.sale.broken);
			const step = (by, sign, label) =>
				`<button type="button" class="btn btn-default" data-step="${by}" aria-label="${esc(label)}" style="min-width:44px;min-height:44px">${sign}</button>`;
			// Pieces with a number of their own are not counted but named: each is one.
			const howMany = `<div style="display:flex;gap:6px;align-items:center">
					${step(-1, "−", __("One less of {0}", [line.item]))}
					<input type="text" inputmode="decimal" class="form-control" value="${line.count}" aria-label="${esc(__("How many of {0} come back", [line.item]))}" style="width:64px;height:44px;text-align:center">
					${step(1, "+", __("One more of {0}", [line.item]))}
				</div>`;
			const which = `<fieldset style="flex:1 0 100%;margin:0"><legend class="text-muted" style="font-size:inherit;margin:0 0 4px;border:0">${esc(__("Tick the numbers that come back:"))}</legend>
				<div style="display:flex;flex-wrap:wrap;gap:4px 20px">${line.numbers
					.map(
						(number) =>
							`<label style="margin:0;display:flex;gap:8px;align-items:center;min-height:44px"><input type="checkbox" data-number="${esc(number)}" aria-label="${esc(__("{0} of {1}", [number, line.item]))}" ${line.ticked.includes(number) ? "checked" : ""}> ${esc(number)}</label>`,
					)
					.join("")}</div></fieldset>`;
			return `<li data-line="${esc(line.name)}" style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;padding:14px 0;border-top:1px solid var(--border-color)">
				<div style="flex:1 1 200px"><strong>${name}</strong><div class="text-muted">${known.map(esc).join(" · ")}</div></div>
				${line.numbers.length ? which : howMany}
				${state.says && state.says.line === line.name ? `<div role="status" style="flex:1 0 100%;color:var(--text-on-orange,#8a4b00)">${esc(state.says.text)}</div>` : ""}
				${
					state.sale.broken && line.count
						? `<label style="flex:1 0 100%;margin:0;display:flex;gap:8px;align-items:center;min-height:32px"><input type="checkbox" data-broken ${broken ? "checked" : ""}> ${esc(__("Broken or used: not for sale again"))}</label>`
						: ""
				}
			</li>`;
		});
		return `<div class="store-return" style="padding:var(--padding-lg,20px);overflow:auto;width:100%">
			<h3 tabindex="-1" style="margin:0 0 6px;outline:none">${esc(__("What does the customer bring back?"))}</h3>
			<p class="text-muted">${esc(__("From sale {0} of {1}, {2}.", [doc.return_against, frappe.datetime.str_to_user(state.sale.day), state.sale.customer]))}</p>
			${state.says && !state.says.line ? `<p role="status" style="color:var(--text-on-orange,#8a4b00)">${esc(state.says.text)}</p>` : ""}
			<ul style="list-style:none;margin:0;padding:0">${rows.join("")}</ul>
			<p class="text-muted" style="margin-top:14px">${esc(
				state.sale.broken
					? __("What is good goes back on the shelf and can be sold again. For some good and some broken pieces of one line, make a return for the good ones first, then another for the broken ones.")
					: __("What comes back goes on the shelf and can be sold again. Tell a storekeeper about broken pieces."),
			)}</p>
			<p class="text-muted">${esc(__("An exchange is a return first, and then a new sale."))}</p>
			<button type="button" class="btn btn-default" data-stop style="min-height:44px">${esc(__("Stop: nothing is brought back"))}</button>
		</div>`;
	}

	// The two dark buttons of the till say what they do now, and get ERPNext's words back afterwards. While a
	// count is being worked out the first one waits: the money would open with the amount before it.
	function buttons(root, frm, on, busy) {
		const { frappe, __ } = root;
		const pos = root.cur_pos;
		const total = Math.abs(Number(frm.doc.rounded_total) || Number(frm.doc.grand_total) || 0);
		const amount = frappe.format(total, { fieldtype: "Currency" }, { only_value: true }, frm.doc);
		const next = (frm.doc.items || []).length ? __("Next: give back {0}", [amount]) : __("Say first what comes back");
		pos.cart.$component
			.find(".checkout-btn")
			.text(on ? next : __("Checkout"))
			.css("pointer-events", busy ? "none" : "");
		pos.payment.$component.find(".submit-order-btn").text(on ? __("The money is given back: finish the return") : __("Complete Order"));
	}

	function draw(root, frm) {
		const pos = root.cur_pos;
		const state = pos.storeReturn;
		const $goods = pos.item_selector.$component;
		// Drawn anew after each press: whoever works with the keys stays where they were.
		const now = root.document.activeElement;
		const at = now && now.closest && now.closest(".store-return") && now.getAttribute("aria-label");
		$goods.find(".store-return").remove();
		$goods.children().removeClass("hidden");
		buttons(root, frm, Boolean(state));
		if (!state) return;
		$goods.children().addClass("hidden");
		$goods.append(html(root, state, frm.doc));
		if (at) $goods.find(`[aria-label="${root.CSS.escape(at)}"]`).trigger("focus");
	}

	// ERPNext answers in several calls, each started by the one before it.
	async function answered(root) {
		const { frappe } = root;
		for (let round = 0; round < 20; round++) {
			await frappe.after_ajax();
			await new Promise((resolve) => setTimeout(resolve, 0));
			if (!frappe.request.ajax_count) return;
		}
	}

	// ERPNext gives the first return of a sale that was paid one way back that way. Of a sale paid two ways it
	// leaves both at 0, and the second return of a Mobile Money sale it puts on the till's cash.
	function shareOut(root, frm) {
		const { ways } = root.cur_pos.storeReturn.sale;
		if (!ways.length) return false;
		const total = Math.abs(Number(frm.doc.rounded_total) || Number(frm.doc.grand_total) || 0);
		const rows = frm.doc.payments || [];
		const paidWith = (row) => ways.some((one) => one.way === row.mode_of_payment && one.amount + 0.005 >= Math.abs(row.amount));
		const sum = rows.reduce((all, row) => all - Number(row.amount), 0);
		if (Math.abs(sum - total) < 0.005 && rows.every((row) => !Number(row.amount) || paidWith(row))) return false;
		const back = moneyBack(total, ways);
		frm.clear_table("payments");
		ways.forEach((one) => frm.add_child("payments", { mode_of_payment: one.way, type: one.type, account: one.account, amount: back[one.way] ? -back[one.way] : 0 }));
		frm.cscript.calculate_paid_amount();
		frm.dirty();
		return true;
	}

	async function takeOut(root, frm, row) {
		const { frappe } = root;
		root.cur_pos.storeReturn.out[lineOf(row)] = { ...row };
		await frappe.model.set_value(row.doctype, row.name, "qty", 0);
		await answered(root);
		frappe.model.clear_doc(row.doctype, row.name);
		root.cur_pos.update_cart_html(row, true);
	}

	function putBack(root, frm, line) {
		const kept = root.cur_pos.storeReturn.out[line];
		const row = frm.add_child("items");
		Object.keys(kept).forEach((key) => {
			if (!["name", "idx", "parent", "parenttype", "parentfield", "doctype", "docstatus", "qty"].includes(key) && !key.startsWith("__")) row[key] = kept[key];
		});
		delete root.cur_pos.storeReturn.out[line];
		return row;
	}

	// One change after the other: each is worked out by ERPNext before the next begins.
	function change(root, frm, work) {
		const state = root.cur_pos.storeReturn;
		buttons(root, frm, true, true);
		state.busy = (state.busy || Promise.resolve())
			.then(work)
			.then(() => answered(root))
			.catch((error) => root.console && root.console.error(error))
			.then(() => root.cur_pos.storeReturn === state && draw(root, frm));
		return state.busy;
	}

	function setNumbers(root, frm, line, numbers) {
		delete root.cur_pos.storeReturn.says;
		return change(root, frm, async () => {
			let row = (frm.doc.items || []).find((one) => lineOf(one) === line);
			if (!numbers.length) return row && takeOut(root, frm, row);
			row = row || putBack(root, frm, line);
			row.use_serial_batch_fields = 1;
			row.serial_and_batch_bundle = null;
			row.serial_no = numbers.join("\n");
			await root.frappe.model.set_value(row.doctype, row.name, "qty", -numbers.length);
			await answered(root);
			root.cur_pos.update_cart_html(row);
		});
	}

	function setCount(root, frm, line, count) {
		delete root.cur_pos.storeReturn.says;
		return change(root, frm, async () => {
			const { frappe } = root;
			let row = (frm.doc.items || []).find((one) => lineOf(one) === line);
			if (!count) return row && takeOut(root, frm, row);
			row = row || putBack(root, frm, line);
			await frappe.model.set_value(row.doctype, row.name, "qty", -count);
			await answered(root);
			root.cur_pos.update_cart_html(row);
		});
	}

	function setBroken(root, frm, line, broken) {
		delete root.cur_pos.storeReturn.says;
		return change(root, frm, async () => {
			const pos = root.cur_pos;
			const row = (frm.doc.items || []).find((one) => lineOf(one) === line);
			if (row) await root.frappe.model.set_value(row.doctype, row.name, "warehouse", broken ? pos.storeReturn.sale.broken : pos.settings.warehouse);
		});
	}

	// The page of the money saved the return as a draft. Left there, somebody would finish it by mistake.
	async function stop(root) {
		const { frappe, __ } = root;
		const pos = root.cur_pos;
		const { doctype, name, __islocal } = pos.frm.doc;
		pos.storeReturn = null;
		if (!__islocal && frappe.model.can_delete(doctype)) {
			await frappe.xcall("frappe.client.delete", { doctype, name });
			frappe.model.clear_doc(doctype, name);
		} else if (!__islocal) {
			frappe.show_alert({ message: __("Nothing was booked. {0} stays in Recent Orders under Draft.", [name]), indicator: "blue" }, 8);
		}
		return pos.load_new_invoice_on_pos();
	}

	// Said on the page, beside what it is about: a message in the corner would lie over the dark button.
	function say(root, frm, text, line) {
		root.cur_pos.storeReturn.says = { text, line };
		draw(root, frm);
	}

	// Goods that are scanned or pressed during a return would count its pieces the wrong way. And every sale
	// or return that ERPNext opens at the till ends with its cart being filled: that is where we look at it.
	//
	// A handler on the form's own events (refresh, set_pos_data) is no way in. ERPNext asks twice for the
	// till's settings, and any handler there made the two overlap: the late answer put the sale on the till
	// of the site's default company, with that company's prices and tax.
	function guardCart(root, pos) {
		if (pos.storeGuarded) return;
		pos.storeGuarded = true;
		// The money is worked out last, when the count is known, just before the page of the money opens.
		const pay = pos.payment.checkout.bind(pos.payment);
		pos.payment.checkout = (...args) => {
			if (pos.storeReturn && open(pos.frm)) shareOut(root, pos.frm);
			return pay(...args);
		};
		const fill = pos.cart.load_invoice.bind(pos.cart);
		pos.cart.load_invoice = (...args) => {
			const filled = fill(...args);
			shown(root, pos.frm);
			return filled;
		};
		const own = pos.on_cart_update.bind(pos);
		pos.on_cart_update = (args) => {
			if (!pos.storeReturn || !open(pos.frm)) return own(args);
			say(root, pos.frm, root.__("A return is open. Finish it or stop it first, then sell something new."));
			return Promise.resolve();
		};
		// Straight after a sale ERPNext opened the list and kept the place beside it hidden: a sale that was
		// pressed there showed nothing, until somebody had pressed New Order first.
		const list = pos.toggle_recent_order_list.bind(pos);
		pos.toggle_recent_order_list = (show) => {
			list(show);
			if (!show || pos.frm.doc.docstatus !== 1) return;
			pos.order_summary.toggle_component(true);
			pos.order_summary.toggle_summary_placeholder(true);
		};
		// ERPNext opens the list at the sales somebody left half done. The paid ones are what is looked for.
		if (!pos.recent_order_list.$component.is(":visible")) pos.recent_order_list.status_field.set_value("Paid");
	}

	function pressed(root) {
		const pos = root.cur_pos;
		if (!pos || !atTill(root, pos.frm) || !pos.item_selector || !pos.cart || !pos.payment || !pos.recent_order_list) return false;
		guardCart(root, pos);
		return true;
	}

	async function shown(root, frm) {
		if (!atTill(root, frm)) return false;
		const pos = root.cur_pos;
		if (!open(frm)) {
			if (pos.storeReturn !== undefined) {
				pos.storeReturn = null;
				draw(root, frm);
			}
			return false;
		}
		const of = frm.doc.return_against;
		if (!pos.storeReturn || pos.storeReturn.of !== of) {
			const { message } = await root.frappe.call({
				method: "cetech_commerce_bridge.till_returns.what_was_sold",
				args: { doctype: frm.doc.doctype, name: of },
			});
			if (!open(frm) || frm.doc.return_against !== of) return false;
			await answered(root);
			pos.storeReturn = { of, sale: message, out: {} };
			// ERPNext also puts lines on it of which nothing is left to bring back.
			for (const row of [...frm.doc.items]) if (!Number(row.qty)) await takeOut(root, frm, row);
		}
		draw(root, frm);
		// ERPNext closed its list of sales by itself, and the button in the corner still said to hide it.
		if (pos.page && pos.page.btn_secondary) pos.page.btn_secondary.text(root.__("Recent Orders"));
		return true;
	}

	function wire(root) {
		const { frappe, $ } = root;
		if (root.storeTillReturnWired) return;
		root.storeTillReturnWired = true;
		// Nobody opens a return or the list of past sales without a press, by hand or on a key.
		["click", "keydown"].forEach((event) => root.document.addEventListener(event, () => void pressed(root), true));
		const line = (event) => $(event.currentTarget).closest("[data-line]").attr("data-line");
		const most = (name) => lines(root.cur_pos.storeReturn.sale, root.cur_pos.frm.doc).find((one) => one.name === name);
		const $page = $(root.document);
		$page.on("click.store_return", ".store-return [data-step]", (event) => {
			const one = most(line(event));
			const count = pieces(one.count + Number(event.currentTarget.dataset.step), one.most);
			setCount(root, root.cur_pos.frm, one.name, one.count + Number(event.currentTarget.dataset.step) < 0 ? 0 : count);
		});
		$page.on("change.store_return", ".store-return input[type=text]", (event) => {
			const one = most(line(event));
			const typed = event.currentTarget.value;
			const count = pieces(typed, one.most);
			setCount(root, root.cur_pos.frm, one.name, count === null ? one.count : count);
			if (count !== null && pieces(typed, Infinity) > one.most) {
				say(root, root.cur_pos.frm, root.__("At most {0} can come back: the customer has no more of them.", [one.most]), one.name);
			}
		});
		$page.on("change.store_return", ".store-return input[data-number]", (event) => {
			const one = most(line(event));
			const { number } = event.currentTarget.dataset;
			const now = event.currentTarget.checked ? [...one.ticked, number] : one.ticked.filter((other) => other !== number);
			// In the order of the sale, whatever order they were ticked in.
			setNumbers(root, root.cur_pos.frm, one.name, one.numbers.filter((other) => now.includes(other)));
		});
		$page.on("change.store_return", ".store-return input[data-broken]", (event) => setBroken(root, root.cur_pos.frm, line(event), event.currentTarget.checked));
		$page.on("click.store_return", ".store-return [data-stop]", () => stop(root));
		// A line of the cart opens ERPNext's boxes for a sale: during a return its question is asked beside it.
		root.document.addEventListener(
			"click",
			(event) => {
				const at = event.target.closest && event.target.closest(".cart-item-wrapper");
				const pos = root.cur_pos;
				if (!at || !pos || !pos.storeReturn || !open(pos.frm)) return;
				const row = pos.frm.doc.items.find((one) => one.name === at.getAttribute("data-row-name"));
				event.stopPropagation();
				const box = row && root.document.querySelector(`.store-return [data-line="${lineOf(row)}"] input`);
				if (box) box.focus();
			},
			true,
		);
	}

	return { buttons, draw, guardCart, html, lines, moneyBack, numbersOf, pieces, pressed, setNumbers, shareOut, shown, wire };
});
