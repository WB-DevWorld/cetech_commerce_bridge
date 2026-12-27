// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// Goods with a serial number or a batch, at ERPNext's till (till_numbers.py says what the server does).
//
// A number scanned twice   was counted as two pieces, and ERPNext refused the sale once the money was
//                          given. It is said at the scan, and the cart stays as it was.
// A number that was sold   or that stands in another place went into the cart too, and was refused as late.
//                          It is asked for at the scan.
// Which piece it is        was not in the cart. Its serial number or batch now stands under its name. Where
//                          the product was pressed and no number scanned, ERPNext takes the oldest number:
//                          the cashier is asked to look whether it is on the piece.
// More pieces than numbers was refused after the money too. Checkout asks for the missing ones first.
// The batch box            of a line needs the right to read batches, and showed a red message to a cashier
//                          who only wanted another quantity. It is left out where that right is missing:
//                          ERPNext takes the oldest batch by itself.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.$) api.wire(root);
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const TILL = "point-of-sale";

	const numbersOf = (row) => String((row && row.serial_no) || "").split("\n").map((one) => one.trim()).filter(Boolean);

	// What names the piece: its serial numbers, or its batch.
	function pieceOf(row, __) {
		const numbers = numbersOf(row);
		if (numbers.length) return __(numbers.length > 1 ? "Serial numbers {0}" : "Serial number {0}", [numbers.join(", ")]);
		return row && row.batch_no ? __("Batch {0}", [row.batch_no]) : "";
	}

	// Said over the lines of the cart, until the next thing goes into it: a message in the corner would lie
	// over the total and the dark button.
	function say(root, pos, message) {
		const { frappe } = root;
		pos.cart.$component.find(".store-cart-says").remove();
		if (!message) return;
		pos.cart.$component
			.find(".cart-label")
			.after(`<div class="store-cart-says" role="alert" style="padding:0 0 10px;color:var(--text-on-orange,#8a4b00)">${frappe.utils.escape_html(message)}</div>`);
		frappe.utils.play_sound("error");
	}

	// Why this scan cannot go into the cart, or nothing.
	async function whyNot(root, pos, item) {
		const { __ } = root;
		const number = item && item.serial_no;
		if (!number || number === "null") return "";
		if ((pos.frm.doc.items || []).some((row) => numbersOf(row).includes(number))) {
			return __("{0} is in the cart already. Each piece has a number of its own.", [number]);
		}
		const { message } = await root.frappe.call({
			method: "cetech_commerce_bridge.till_numbers.why_not",
			args: { number, warehouse: pos.settings.warehouse },
		});
		return message || "";
	}

	// The first line that has more or fewer pieces than numbers, in words, or nothing.
	function missing(doc, __) {
		if (doc.is_return) return "";
		const row = (doc.items || []).find((one) => one.has_serial_no && numbersOf(one).length && numbersOf(one).length !== Number(one.qty));
		if (!row) return "";
		const numbers = numbersOf(row).length;
		if (numbers > row.qty) return __("{0}: more serial numbers than pieces. Press the line and take out the numbers that stay here.", [row.item_name]);
		return __("{0}: {1} of {2} pieces have a serial number. Press the line and choose Auto Fetch Serial Numbers, or scan each piece.", [row.item_name, numbers, row.qty]);
	}

	function guard(root, pos) {
		if (pos.storeNumbers) return;
		pos.storeNumbers = true;
		const { frappe, __ } = root;

		const own = pos.on_cart_update.bind(pos);
		pos.on_cart_update = async (args) => {
			const { item, field, value } = args || {};
			const adds = field === "qty" && value === "+1" && !pos.frm.doc.is_return;
			const why = adds ? await whyNot(root, pos, item) : "";
			say(root, pos, why);
			if (why) return undefined;
			const row = await own(args);
			const [number] = adds && !(item && item.serial_no) ? numbersOf(row).slice(-1) : [];
			if (number) say(root, pos, __("Is {0} on this piece? If not, take the line out and scan the number of the piece.", [number]));
			return row;
		};

		const checkout = pos.save_and_checkout.bind(pos);
		pos.save_and_checkout = (...args) => {
			const why = missing(pos.frm.doc, __);
			say(root, pos, why);
			if (!why) return checkout(...args);
			// ERPNext swaps the button for Edit Cart once this is through, as for a sale it could not save.
			setTimeout(() => pos.cart.toggle_checkout_btn(true), 300);
			return undefined;
		};

		const draw = pos.cart.update_item_html.bind(pos.cart);
		pos.cart.update_item_html = (item, remove) => {
			const drawn = draw(item, remove);
			const row = !remove && (pos.frm.doc.items || []).find((one) => one.name === item.name);
			const piece = row && pieceOf(row, __);
			if (piece) {
				pos.cart
					.get_cart_item(item)
					.find(".item-name-desc")
					.append(`<div class="store-piece text-muted" style="font-size:var(--text-sm);overflow-wrap:anywhere">${frappe.utils.escape_html(piece)}</div>`);
			}
			return drawn;
		};

		const { item_details: box } = pos;
		const mayChoose = () => frappe.model.can_read("Batch") || frappe.model.can_select("Batch");
		const fields = box.get_form_fields.bind(box);
		box.get_form_fields = (item) => fields(item).filter((name) => name !== "batch_no" || mayChoose());
		const another = box.make_batch_selection_btn.bind(box);
		box.make_batch_selection_btn = (item) => (mayChoose() ? another(item) : undefined);
	}

	function pressed(root) {
		const pos = root.cur_pos;
		if (!pos || (root.frappe.get_route() || [])[0] !== TILL || !pos.frm || !pos.cart || !pos.item_details) return false;
		guard(root, pos);
		return true;
	}

	function wire(root) {
		if (root.storeTillNumbersWired) return;
		root.storeTillNumbersWired = true;
		// Nothing gets into the cart without a press or a scan, and a scanner types.
		["click", "keydown"].forEach((event) => root.document.addEventListener(event, () => void pressed(root), true));
	}

	return { guard, missing, numbersOf, pieceOf, pressed, whyNot, wire };
});
