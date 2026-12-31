// The line of an order of a shop, wherever that order is shown: on its page of Orders and Shops and
// over ERPNext's own forms (Sales Order, Delivery Note, Payment Entry, Sales Invoice).
//
// It says the same five things everywhere, from one answer of the server
// (cetech_commerce_bridge/guided/orders.py, `path`): which order this is, of which shop and business;
// its named steps, each with where it stands in words; the one action that comes next, named by what
// it brings about, with a sentence on what the press does; who acts when it is somebody else; and the
// way back, to the step before and to the list the order is in.
//
// Looking is safe. Nothing here saves, submits or sends until a button is pressed, and every press is
// checked again by the server or by ERPNext's own form. A step opens its record and changes nothing.
//
// Where the PIM's `pimJourney` is loaded it draws the whole way and the steps, so that both apps show
// one picture. Without it the steps are a plain list and the whole way is left out.

;(function (root, factory) {
	const api = factory(root);
	if (typeof module === "object" && module.exports) module.exports = api;
	// Orders and Shops loads it, and each form that needs it: the first one stays.
	root.storeGuided = root.storeGuided || api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
	const METHOD = "cetech_commerce_bridge.guided.orders.for_document";
	const ORDERS = "cetech_commerce_bridge.woocommerce.orders.";
	const DELIVERY = "cetech_commerce_bridge.woocommerce.delivery.";
	const COLLECTION = "cetech_commerce_bridge.collection.";
	const CAME_BACK = "cetech_commerce_bridge.guided.came_back.";
	const CHANGED = "cetech_commerce_bridge.guided.changed.";
	const AFTER_SALE = "cetech_commerce_bridge.guided.after_sale.";
	const PAGE = "store-home";
	const ORDER = "Bridge Store Order";
	const RUN = "Bridge Dispatch Run";
	const FORMS = ["Sales Order", "Delivery Note", "Payment Entry", "Sales Invoice", "Shipment", "Warranty Claim"];
	const KEPT = "store-guided-queue";
	// How many rows after the one pressed are kept.
	const FOLLOWING = 40;
	const NEXT_IN = "cetech_commerce_bridge.simple.next_in";
	// The lists of Orders and Shops, under the names the page and the server use.
	const QUEUES = {
		payments: "Check these payments",
		stopped: "Orders that need help",
		paid: "Paid orders to start",
		submit: "Sales Orders to check",
		deliver: "Orders to deliver",
		back: "Goods that came back",
		asked: "Customers who came back about an order",
		collect: "Waiting to be collected",
	};
	// What kind of work a list is; every other one is about the orders themselves. In a small shop one login
	// often holds all three, and somebody who books payments is not sent off to pack.
	const WORK_OF_LIST = {
		"tasks/book": "accounts", "tasks/invoices": "accounts", "tasks/rider_cash": "accounts",
		"tasks/pack": "stock", "tasks/hand": "stock", "tasks/stay": "stock", "tasks/courier": "stock", "tasks/runs": "stock",
		"orders/deliver": "stock",
	};

	function t(text, values) {
		let out = typeof root.__ === "function" ? root.__(text) : text;
		(values || []).forEach(function (value, index) {
			out = out.split("{" + index + "}").join(value);
		});
		return out;
	}

	function esc(text) {
		return String(text === undefined || text === null ? "" : text)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;")
			.replace(/'/g, "&#39;");
	}

	// ---- What is drawn ------------------------------------------------------------------------

	// Which order this is: its number, shop and business, how it reaches the customer, and, for
	// somebody who may read the store order, the customer and the total.
	// `options.named`: the page's own heading names the order already, so it is not named a second time.
	// `options.placed`: when it was ordered, for that page.
	function whatHtml(path, options) {
		const o = options || {};
		const facts = [path.shop, path.company, path.kind_words, path.customer, path.total, o.placed ? t("ordered {0}", [o.placed]) : null].filter(Boolean);
		const name = o.named ? "" : "<strong>" + esc(t("Order {0}", [path.number])) + "</strong> ";
		return '<p class="sg-what">' + name + esc(facts.join(" · ")) + "</p>";
	}

	function stepsHtml(path) {
		const label = t("The steps of order {0}", [path.number]);
		if (root.pimJourney && root.pimJourney.steps) {
			return root.pimJourney.steps(path.steps, { label: label, act: "sg-step" });
		}
		return (
			'<ol class="sg-steps" aria-label="' +
			esc(label) +
			'">' +
			path.steps
				.map(function (step) {
					return "<li" + (step.shown ? ' aria-current="step"' : "") + "><strong>" + esc(step.label) + "</strong> " + esc(step.note) + "</li>";
				})
				.join("") +
			"</ol>"
		);
	}

	// Who did what: the last thing in sight, all of it one press away.
	function didHtml(path) {
		const did = path.did || [];
		if (!did.length) return "";
		return (
			'<details class="sg-did"><summary>' +
			esc(t("Last: {0}", [did[did.length - 1]])) +
			' <span class="sg-more">' +
			esc(t("Everything so far ({0})", [did.length])) +
			"</span></summary><ol>" +
			did.map((line) => "<li>" + esc(line) + "</li>").join("") +
			"</ol></details>"
		);
	}

	// The whole way, which order, its steps and what was done: the top of every place an order is shown.
	function topHtml(path, options) {
		const way = root.pimJourney && root.pimJourney.strip ? root.pimJourney.strip(path.phase || "fulfilment") : "";
		return way + whatHtml(path, options) + stepsHtml(path) + didHtml(path);
	}

	function buttonHtml(button, at, main) {
		return '<button type="button" class="sg-btn' + (main ? " primary" : "") + '" data-act="sg" data-sg="' + esc(at) + '">' + esc(button.label) + "</button>";
	}

	// What to do now. The first button is the one action; a sentence under it says what the press does.
	function cardHtml(card) {
		const buttons = card.buttons || [];
		let html = '<div class="sg-next sg-' + esc(card.tone || "blue") + '"><h3>' + esc(card.title) + "</h3>";
		if (card.why) html += "<p>" + esc(card.why) + "</p>";
		if (card.tip) html += "<p>" + esc(card.tip) + "</p>";
		if (card.who) html += '<p class="sg-who">' + esc(card.who) + "</p>";
		if (buttons.length) {
			// A press that takes something back ("minor") is never the dark one, also when it stands alone.
			html += '<div class="sg-buttons">' + buttons.map((button, index) => buttonHtml(button, "next:" + index, !index && !button.minor)).join("") + "</div>";
			html += doesHtml(buttons[0]);
		}
		return html + "</div>";
	}

	function doesHtml(button) {
		return button && button.does ? '<p class="sg-does">' + esc(button.does) + "</p>" : "";
	}

	// What else is open for this person, what waits for somebody else, and the way back.
	function bottomHtml(path, options) {
		let html = "";
		(path.also || []).forEach(function (card, index) {
			// The other part of an order that goes both ways has all of its presses: it may be done first.
			const buttons = (card.buttons || []).slice(0, card.every_button ? undefined : 1);
			html += '<div class="sg-also"><p><strong>' + esc(t("Also open for you: {0}", [card.title])) + "</strong> " + esc(card.why || "") + "</p>";
			if (buttons.length) html += '<div class="sg-buttons">' + buttons.map((button, at) => buttonHtml(button, "also:" + index + ":" + at, false)).join("") + "</div>";
			html += "</div>";
		});
		(path.others || []).forEach(function (line) {
			html += '<p class="sg-others">' + esc(line) + "</p>";
		});
		html += '<div class="sg-following" aria-live="polite"></div>';
		// What a customer says about the order is written down here (store_guided_after_sale.js): a light
		// button, since on most days nobody rings.
		if (path.asks) {
			html += '<div class="sg-also"><p>' + esc(path.asks.line) + '</p><div class="sg-buttons">' + buttonHtml(path.asks, "asks", false) + "</div></div>";
		}
		const queue = options && options.noQueue ? null : queueOf(path);
		if (!path.back && !queue) return html;
		html += '<nav class="sg-ways" aria-label="' + esc(t("The way back")) + '">';
		if (path.back) html += '<button type="button" class="sg-link" data-act="sg" data-sg="back">‹ ' + esc(path.back.label) + "</button>";
		if (queue) html += '<button type="button" class="sg-link" data-act="sg" data-sg="queue">' + esc(t("Return to {0}", [queue.label])) + "</button>";
		return html + "</nav>";
	}

	// Where the goods go, over the forms on which they are packed and sent: what the customer chose, the
	// place, the phone number to ring and what they wrote, such as the bus station.
	// What a customer typed as their phone number, each number to press on a phone: two in one box
	// ("0244123456/0200123456") are two people to ring, and one link of both rings nobody.
	function phoneHtml(typed) {
		const link = (text) => '<a href="tel:' + esc(text.replace(/[^+\d]/g, "")) + '">' + esc(text) + "</a>";
		const numbers = String(typed || "").split(/[/,;|&\n]+/).map((part) => part.trim()).filter((part) => part.replace(/\D/g, "").length > 4);
		return numbers.length > 1 ? numbers.map(link).join(" / ") : link(String(typed || "").trim());
	}

	function whereHtml(path) {
		const to = path.where_to;
		if (!to) return "";
		const parts = [];
		if (to.way) parts.push("<strong>" + esc(to.way) + "</strong>");
		if (to.when) parts.push(esc(to.when));
		if (to.who) parts.push(esc(t("for {0}", [to.who])));
		if (to.place) parts.push(esc(to.place));
		if (to.phone) {
			parts.push(
				phoneHtml(to.phone) +
				(to.phone_of ? " " + esc(t("(the number of {0}, who ordered)", [to.phone_of])) : "")
			);
		}
		let html = parts.length ? "<p>" + esc(t("Where it goes:")) + " " + parts.join(" · ") + "</p>" : "";
		// The shop's order got another address after its Sales Order was made: what to do about it.
		if (to.changed) html += "<p><strong>" + esc(to.changed) + "</strong></p>";
		// Of an order that goes both ways: these goods stay out of the parcel.
		if (to.collected) html += "<p><strong>" + esc(to.collected) + "</strong></p>";
		if (to.note) html += "<p>" + esc(t("The customer wrote:")) + " " + esc(to.note) + "</p>";
		if (to.paper) html += '<p><a href="' + esc(to.paper) + '" target="_blank" rel="noopener">' + esc(t("Print the paper for the parcel")) + "</a></p>";
		return '<div class="sg-where">' + html + "</div>";
	}

	// All of it, for an ERPNext form.
	function bannerHtml(path) {
		return '<section class="sg" aria-label="' + esc(t("This order of the shop")) + '">' + topHtml(path) + whereHtml(path) + cardHtml(path.next) + bottomHtml(path) + "</section>";
	}

	// A group of Orders and Shops whose rows are ERPNext documents: each opens its document in one press.
	function tasksHtml(group) {
		let html = '<section class="cb-card" ' + groupMark(group) + "><h2>" + esc(group.title) + ' <span class="cb-count">' + group.count + "</span></h2>";
		html += taskRowsHtml(group);
		if (group.count > group.rows.length && !group.counted_in_rows) {
			html += '<button type="button" class="cb-btn link" data-go="tasks/' + esc(group.key) + '">' + esc(t("See all {0}", [group.count])) + "</button>";
		}
		return html + "</section>";
	}

	// The same group with every row, on a page of its own (store-home/tasks/<group>).
	function tasksPageHtml(group) {
		let html = '<button type="button" class="cb-btn link cb-back" data-go="">‹ ' + esc(t("Return to Orders and Shops")) + "</button>";
		html += "<h1>" + esc(group.title || t("Nothing is waiting here")) + "</h1>";
		if (!group.rows.length) return html + '<p class="cb-empty">' + esc(t("Nothing in this list waits for you now.")) + "</p>";
		return html + '<section class="cb-card" ' + groupMark(group) + ">" + taskRowsHtml(group) + "</section>";
	}

	// Its name goes with the row that is pressed, so that the form can name the way back.
	function groupMark(group) {
		return 'data-group="' + esc(group.key) + '" data-title="' + esc(group.title) + '"';
	}

	function taskRowsHtml(group) {
		let html = group.note ? '<p class="cb-muted">' + esc(group.note) + "</p>" : "";
		group.rows.forEach(function (row) {
			// A row of the Dispatch Board or a rider's run is a page of this one, not a record of ERPNext.
			html +=
				'<a class="cb-row" href="' +
				(row.go
					? "/desk/" + PAGE + "/" + esc(row.go) + '" data-go="' + esc(row.go)
					: esc(address(row)) + '" data-act="sg-open" data-doctype="' + esc(row.doctype) + '" data-name="' + esc(row.name) + (row.make ? '" data-make="' + esc(row.make) : "")) +
				'"><span class="cb-row-main"><span class="cb-row-name">' +
				esc(row.title) +
				'</span><span class="cb-muted">' +
				esc(row.line) +
				"</span></span>" +
				(row.end ? '<span class="cb-row-end"><strong>' + esc(row.end) + "</strong></span>" : "") +
				"</a>";
		});
		return html;
	}

	function address(record) {
		if (record.doctype === ORDER) return "/desk/" + PAGE + "/order/" + encodeURIComponent(record.name);
		return "/desk/" + String(record.doctype).toLowerCase().replace(/ /g, "-") + "/" + encodeURIComponent(record.name);
	}

	// ---- The list an order was opened from --------------------------------------------------------

	function store() {
		try {
			return root.sessionStorage || null;
		} catch (error) {
			return null;
		}
	}

	// Kept for this tab only, so that Return goes back to the list the person was working through,
	// also after the order has moved on to another one.
	function keep(value) {
		const kept = store();
		if (!kept) return;
		try {
			kept.setItem(KEPT, JSON.stringify(value));
		} catch (error) {
			// A full or closed store: Return then goes to the list the order is in now.
		}
	}

	function keptList() {
		const kept = store();
		try {
			return (kept && JSON.parse(kept.getItem(KEPT) || "null")) || {};
		} catch (error) {
			return {};
		}
	}

	// `following`: the rows that stood after it, so that the next one goes on from there.
	function remember(name, key, following) {
		if (name) keep({ name: name, key: QUEUES[key] ? key : "", following: (following || []).slice(0, FOLLOWING) });
	}

	// A row of a list of documents was pressed: kept by its document, or as the new one it starts.
	function rememberTask(at) {
		const group = at.closest ? at.closest("[data-group]") : null;
		if (!group || !group.dataset.title) return;
		const rows = Array.from(group.querySelectorAll('[data-act="sg-open"]'));
		keepTask({ key: group.dataset.group, title: group.dataset.title }, at.dataset, rows.slice(rows.indexOf(at) + 1).map((row) => recordOf(row.dataset)));
	}

	function keepTask(task, record, following) {
		keep({ task: task, record: recordOf(record), makes: Boolean(record.make), following: (following || []).slice(0, FOLLOWING) });
	}

	function recordOf(row) {
		return row.doctype + "/" + row.name;
	}

	// On that document's form: from here on the list belongs to the order, whichever of its documents follows.
	// `record` is empty for a document that is not saved yet, which only a row that makes one opens.
	function belongs(path, record) {
		const from = keptList();
		if (from.task && !from.order && (from.makes ? !record : from.record === record)) keep(Object.assign(from, { order: orderOf(path) }));
	}

	// Back in a list: the row that was opened from it is in sight and in hand, if it still waits.
	function backAtRow(el) {
		const record = keptList().record;
		const row = record && Array.from(el.querySelectorAll('[data-act="sg-open"]')).find((one) => one.dataset.doctype + "/" + one.dataset.name === record);
		if (!row) return;
		row.scrollIntoView({ block: "center" });
		row.focus({ preventScroll: true });
	}

	function orderOf(path) {
		return path.shop + "/" + path.number;
	}

	// The list this order was opened from in this tab, or null.
	function cameFrom(path) {
		const from = keptList();
		if (from.task && from.order === orderOf(path)) {
			return { key: from.task.key, label: from.task.title, route: "tasks/" + from.task.key, record: from.record, following: from.following };
		}
		if (path.name && from.name === path.name && QUEUES[from.key]) {
			return { key: from.key, label: t(QUEUES[from.key]), route: "orders/" + from.key, record: from.name, following: from.following };
		}
		return null;
	}

	function queueOf(path) {
		const from = cameFrom(path);
		return from ? { key: from.key, label: from.label, route: from.route } : path.queue || null;
	}

	// ---- The next one of that list ----------------------------------------------------------------

	// Once this person's part of an order is done, the next piece of work of the list they came from is one
	// press away. Asked after the page stands, so that nobody waits for it. `drawn` is told when it is there.
	function askNext(path, el, drawn) {
		const from = cameFrom(path);
		const place = from && el.querySelector(".sg-following");
		if (!place) return;
		root.frappe
			.call({ method: NEXT_IN, args: { group: from.route, record: from.record, following: JSON.stringify(from.following || []) } })
			.then(function (response) {
				const answer = response && response.message;
				if (!answer || !place.isConnected) return;
				path.following = answer.next;
				place.innerHTML = followingHtml(path, from, answer);
				if (answer.next && !ownFirst(path, from)) {
					el.querySelectorAll(".sg-next .primary, .cb-next .primary").forEach((button) => button.classList.remove("primary"));
				}
				if (drawn) drawn();
			});
	}

	// What is still to do on this order goes first while it is the same kind of work as the list: whoever
	// packed it also hands it to the courier. Another kind of work waits on its own list, and the button for
	// it stays on the page, light. So does a card that waits, for a customer's money for one.
	function ownFirst(path, from) {
		if (path.next.waits || !(path.next.buttons || []).some((button) => !button.minor)) return false;
		return (path.next.work || "orders") === (WORK_OF_LIST[from.route] || "orders");
	}

	function followingHtml(path, from, answer) {
		if (!answer.next) return '<p class="sg-does">' + esc(t("{0}: nothing more waits there.", [from.label])) + "</p>";
		return (
			'<div class="sg-buttons">' +
			buttonHtml({ label: t("Next: {0}", [answer.next.title]) }, "following", !ownFirst(path, from)) +
			'</div><p class="sg-does">' +
			esc(answer.left === 1 ? t("The last one in {0}.", [from.label]) : t("{0} more wait in {1}.", [answer.left, from.label])) +
			"</p>"
		);
	}

	function goOn(path, context) {
		const from = keptList();
		const next = path.following;
		if (!next) return;
		const left = from.following || [];
		if (from.task) {
			keepTask(from.task, next, left.slice(left.indexOf(recordOf(next)) + 1));
			if (next.make) return make(context.frappe, next.make, next.name, context.reload);
		} else remember(next.name, from.key, left.slice(left.indexOf(next.name) + 1));
		open(context.frappe, next);
	}

	// ---- What a press does ------------------------------------------------------------------------

	function open(frappe, record) {
		if (!record || !record.name) return;
		if (record.doctype === ORDER) frappe.set_route(PAGE, "order", record.name);
		else if (record.doctype === RUN) frappe.set_route(PAGE, "run", record.name);
		else frappe.set_route("Form", record.doctype, record.name);
	}

	// A button that leads to the form it stands on, such as Change the Sales Order: a press that only opened
	// the same page again looked like nothing at all. It goes on to what is to be changed there.
	function isOpen(frm, record) {
		return Boolean(frm && record && frm.doc && frm.doctype === record.doctype && frm.doc.name === record.name);
	}

	// ERPNext's own window for a submitted order, where the form offers it; the lines themselves for a draft.
	function toTheGoods(frm) {
		const update = (frm.custom_buttons || {})[t("Update Items")];
		if (update) return update.trigger("click");
		return frm.scroll_to_field("items");
	}

	// The order or the product in the shop's own admin (woocommerce/admin_pages.py), in a tab of its own, so
	// that this page is still there when the person comes back.
	function openAtTheShop(address) {
		if (/^https?:\/\//.test(String(address || ""))) root.open(address, "_blank", "noopener,noreferrer");
	}

	// ERPNext's own new document, filled in from the one the button names. Nothing is saved by it.
	function make(frappe, method, name, again) {
		if (!method || !name) return undefined;
		const asked = frappe.model.open_mapped_doc({ method: method, source_name: name });
		// Refused: somebody has done it since this page was read, so the page is read again (guided/once.py).
		if (asked && asked.then && again) asked.then(null, again);
		return asked;
	}

	function goTo(frappe, route) {
		frappe.set_route.apply(frappe, [PAGE].concat(String(route || "").split("/").filter(Boolean)));
	}

	// The presses of the order's own page, made from a form. Each is the function the page calls.
	// Whoever packs an order may say it is ready to collect, and may not read the store order: that
	// person's press names the order's Sales Order (collection.py, `packs`).
	const BY_SALES_ORDER = ["ready_to_collect", "not_ready_after_all", "nothing_more", "hold", "not_after_all"];

	function ways(path, note) {
		const which = path.name ? { name: path.name } : { sales_order: path.sales_order };
		return {
			make: [ORDERS + "make_sales_orders", { names: JSON.stringify([path.name]) }],
			accept_payment: [ORDERS + "accept_payment", { name: path.name, note: note }],
			deal_with: [ORDERS + "deal_with", { name: path.name, note: note }],
			make_again: [CHANGED + "make_again", { name: path.name, note: note }],
			delivery_note: [DELIVERY + "make_delivery_note", { name: path.name }],
			ready_to_collect: [COLLECTION + "ready_to_collect", which],
			not_ready_after_all: [COLLECTION + "not_ready_after_all", which],
			nothing_more: [CAME_BACK + "nothing_more", { sales_order: path.sales_order, note: note }],
			hold: [AFTER_SALE + "hold", { sales_order: path.sales_order }],
			not_after_all: [AFTER_SALE + "not_after_all", { sales_order: path.sales_order, note: note }],
		};
	}

	// Goods that came back are booked into stock with ERPNext's own return, opened filled in from the
	// Delivery Note the button names. Nothing is booked until the person submits it.
	const FROM_THE_NOTE = {
		goods_back: "cetech_commerce_bridge.guided.once.goods_back",
	};
	const TO_INVOICE = "cetech_commerce_bridge.guided.invoices.take_it_off_the_invoice";
	const COURIER = "cetech_commerce_bridge.guided.courier.";

	// Goods that came back go out again with the same Shipment (guided/courier.py): the one thing
	// asked is the day the courier collects them.
	function sendAgain(button, context) {
		const frappe = context.frappe;
		if (!button.name) return;
		const tomorrow = frappe.datetime && frappe.datetime.add_days ? frappe.datetime.add_days(frappe.datetime.get_today(), 1) : null;
		return frappe.prompt(
			[{ fieldname: "day", fieldtype: "Date", label: button.ask_day || button.label, reqd: 1, default: tomorrow }],
			function (values) {
				frappe.call({
					method: COURIER + "send_again",
					args: { shipment: button.name, day: values.day },
					freeze: true,
					callback: function (response) {
						if (!response || !response.message) return;
						frappe.show_alert({ message: t("Done"), indicator: "green" });
						if (context.reload) context.reload();
					},
				});
			},
			button.label,
			button.label
		);
	}

	// A draft payment that names the Sales Order names its invoice instead (guided/invoices.py).
	function toInvoice(button, context) {
		const frappe = context.frappe;
		if (!button.name) return;
		frappe.call({
			method: TO_INVOICE,
			args: { payment: button.name },
			freeze: true,
			callback: function (response) {
				if (!response || !response.message) return;
				frappe.show_alert({ message: t("Done"), indicator: "green" });
				const frm = context.frm;
				if (frm && frm.doc && frm.doc.name === button.name) return context.reload && context.reload();
				open(frappe, { doctype: "Payment Entry", name: button.name });
			},
		});
	}

	// What came of a press on Make its draft Sales Order: the answer counts the orders by how they stand now
	// (woocommerce/orders.py). One that still waits says why on its page, so "Done" would not be true.
	function saysMade(frappe, answer) {
		const waits = answer && answer.Made === 0;
		frappe.show_alert(
			waits
				? { message: t("No draft Sales Order was made. The order says why."), indicator: "orange" }
				: { message: t("Done"), indicator: "green" },
			waits ? 10 : undefined
		);
	}

	// A product of the shop's order that ERPNext does not have: its window opens with the shop's code and
	// name filled in, and once it is saved the draft Sales Order is made (guided/line_items.py).
	function addItem(button, context) {
		const frappe = context.frappe;
		frappe.route_options = Object.assign({}, button.item);
		return frappe.ui.form.make_quick_entry("Item", function () {
			frappe.call({
				method: ORDERS + "make_sales_orders",
				args: { names: JSON.stringify([button.order]) },
				freeze: true,
				callback: function (response) {
					saysMade(frappe, response && response.message);
					if (context.reload) context.reload();
				},
			});
		});
	}

	// A press whose button names its function on the server and what it is about. `confirm` is asked first.
	// `gone`: the document it deletes; where that one is on the screen, the first page of Orders and Shops
	// comes next.
	function post(button, context) {
		const frappe = context.frappe;
		const go = () =>
			frappe.call({
				method: button.method,
				args: button.args,
				freeze: true,
				callback: function (response) {
					if (!response || !response.message) return;
					saysMade(frappe, response.message);
					const doc = context.frm && context.frm.doc;
					if (button.gone && doc && doc.doctype === button.gone.doctype && doc.name === button.gone.name) {
						frappe.model.clear_doc(doc.doctype, doc.name);
						return frappe.set_route(PAGE);
					}
					if (context.reload) context.reload();
				},
			});
		return button.confirm ? frappe.confirm(esc(button.confirm), go) : go();
	}

	// Whether this press can be made for this person: the order has a name they may use for it.
	function pressable(button, path) {
		return Boolean(path.name || (BY_SALES_ORDER.indexOf(button.action) >= 0 && path.sales_order));
	}

	function press(button, path, context, note) {
		const frappe = context.frappe;
		const way = ways(path, note)[button.action];
		if (!way || !pressable(button, path)) return;
		frappe.call({
			method: way[0],
			args: way[1],
			freeze: true,
			callback: function (response) {
				const answer = response && response.message;
				if (button.action === "delivery_note" && answer && answer.name) {
					return frappe.set_route("Form", "Delivery Note", answer.name);
				}
				saysMade(frappe, answer);
				const doc = context.frm && context.frm.doc;
				if (button.action === "make_again" && doc && doc.doctype === "Sales Order") {
					// The form shows the draft that was deleted: on to the new one, or to why there is none.
					// ERPNext may have given the new one the same number.
					if (answer && answer.sales_order === doc.name) return context.frm.reload_doc();
					frappe.model.clear_doc(doc.doctype, doc.name);
					return answer && answer.sales_order
						? frappe.set_route("Form", "Sales Order", answer.sales_order)
						: goTo(frappe, "order/" + path.name);
				}
				if (context.reload) context.reload();
			},
		});
	}

	// A form can stay open while somebody else changes the order: a customer rings and wants it cancelled,
	// while its parcel is packed. So the server is asked once more before a document is submitted. Where it
	// no longer offers this press, the line is drawn anew and says what comes now.
	function stillSo(button, frm, frappe, go) {
		return frappe.call({
			method: METHOD,
			args: { doctype: frm.doctype, name: frm.doc.name },
			freeze: true,
			callback: function (response) {
				const path = (response && response.message) || {};
				const cards = [path.next].concat(path.also || []);
				const offered = cards.some((card) => card && (card.buttons || []).some((one) => one.action === button.action));
				if (offered) return go();
				frappe.show_alert({ message: t("Something changed since you opened this. Read what comes next now."), indicator: "orange" }, 10);
				onForm(frm);
			},
		});
	}

	// One button of the line. `context`: {frappe, frm, reload}. On a form, Submit and Save are the
	// form's own, so ERPNext checks as it always does; before a submit it asks in the button's words
	// where the requests' script is loaded (its `submitAsking`), and in its own words where it is not.
	function act(button, path, context) {
		const frappe = context.frappe;
		const frm = context.frm;
		if (!button) return;
		if (button.action === "open") return isOpen(frm, button) ? toTheGoods(frm) : open(frappe, button);
		if (button.action === "route") return frappe.set_route(button.route);
		if (button.action === "post") return post(button, context);
		if (button.action === "shop") return openAtTheShop(button.url);
		if (button.action === "add_item") return addItem(button, context);
		if (button.action === "count") {
			// Loaded at the press: no other page or form needs the window that counts goods.
			return frappe.require("/assets/cetech_commerce_bridge/js/store_guided_count.js", () => root.storeGuidedCount.open(button, context));
		}
		if (button.action === "submit_here") {
			return frm && stillSo(button, frm, frappe, function () {
				const requests = root.storeGuidedRequests;
				return requests && requests.submitAsking ? requests.submitAsking(frm, frappe, button.label) : frm.savesubmit();
			});
		}
		if (button.action === "save_here") return frm && frm.save();
		if (button.action === "numbers_here") return frm && root.storeGuidedNumbers && root.storeGuidedNumbers.open(frm, root);
		if (button.action === "which_here") return frm && root.storeGuidedNumbers && root.storeGuidedNumbers.askWhich(frm, root);
		if (button.action === "broken_here") return frm && root.storeGuidedAfterSale && root.storeGuidedAfterSale.askBroken(frm, frappe, button.place);
		if (button.action === "set_here") {
			// One field of the form set to what the button says, and the form's own save: on a submitted
			// Shipment that is ERPNext's Update. Asked first, in the button's words.
			if (!frm || !button.field) return;
			const set = (more) => Promise.resolve(frm.set_value(Object.assign({ [button.field]: button.value }, button.also, more))).then(() => frm.save_or_update());
			if (button.asks_into) {
				// What was typed belongs in a field further down the form: it is asked here and written there.
				return frappe.prompt(
					[{ fieldtype: "Small Text", fieldname: "words", label: esc(button.ask), reqd: 1, default: frm.doc[button.asks_into] || "" }],
					(values) => set({ [button.asks_into]: values.words }),
					esc(button.label),
					esc(button.label)
				);
			}
			return button.confirm ? frappe.confirm(esc(button.confirm), () => set()) : set();
		}
		if (button.action === "make_note") {
			// On the Sales Order itself this is the form's own Create, Delivery Note, which asks for the day
			// where the lines have several. From any other place it is the same function by name.
			const here = frm && frm.doctype === "Sales Order" && frm.doc.name === button.name;
			// Only what stands on the shelf now, and the rest later.
			if (button.part) return frappe.model.open_mapped_doc({ method: button.part, source_name: button.name });
			if (here && frm.cscript && frm.cscript.make_delivery_note_based_on_delivery_date) {
				return frm.cscript.make_delivery_note_based_on_delivery_date(true);
			}
			return frappe.model.open_mapped_doc(
				Object.assign({ method: "cetech_commerce_bridge.guided.once.pack" }, here ? { frm: frm } : { source_name: button.name })
			);
		}
		if (button.action === "send_again") return sendAgain(button, context);
		if (button.action === "make") return make(frappe, button.method, button.name, context.reload);
		if (button.action === "payment_to_invoice") return toInvoice(button, context);
		if (FROM_THE_NOTE[button.action]) {
			if (!button.name) return;
			return frappe.model.open_mapped_doc({ method: FROM_THE_NOTE[button.action], source_name: button.name });
		}
		// Nothing is asked for a press that cannot be made.
		if (!pressable(button, path)) return;
		if (button.confirm) return frappe.confirm(esc(button.confirm), () => press(button, path, context));
		if (button.ask) {
			return frappe.prompt(
				[{ fieldname: "note", fieldtype: "Small Text", label: button.ask, reqd: 1 }],
				(values) => press(button, path, context, values.note),
				button.label,
				button.label
			);
		}
		return press(button, path, context);
	}

	// A press inside the line. `at` is the element with `data-act`. True when it was one of ours.
	function clicked(at, path, context) {
		const data = at.dataset;
		const frappe = context.frappe;
		if (data.act === "sg-open") {
			rememberTask(at);
			if (data.make) make(frappe, data.make, data.name, context.reload);
			else open(frappe, { doctype: data.doctype, name: data.name });
			return true;
		}
		if (!path) return false;
		if (data.act === "sg-step") {
			const step = path.steps.find((row) => row.key === data.step);
			if (step && step.record) open(frappe, step.record);
			else frappe.show_alert({ message: t("This step has no record that you can open yet."), indicator: "blue" });
			return true;
		}
		if (data.act !== "sg") return false;
		const parts = String(data.sg || "").split(":");
		if (parts[0] === "back") open(frappe, path.back);
		else if (parts[0] === "queue") goTo(frappe, (queueOf(path) || {}).route);
		else if (parts[0] === "following") goOn(path, context);
		else if (parts[0] === "asks") root.storeGuidedAfterSale && root.storeGuidedAfterSale.open(path.asks, context);
		else if (parts[0] === "next") act(path.next.buttons[Number(parts[1])], path, context);
		else if (parts[0] === "also") act(path.also[Number(parts[1])].buttons[Number(parts[2])], path, context);
		return true;
	}

	// ---- On an ERPNext form -----------------------------------------------------------------------

	// The Sales Order a Delivery Note that is not saved yet was made from.
	function madeFrom(frm) {
		const row = (frm.doc.items || []).find((item) => item.against_sales_order);
		return row ? row.against_sales_order : null;
	}

	// The Delivery Note a Shipment carries: for one not saved yet, what it was made from.
	function carries(frm) {
		const row = (frm.doc.shipment_delivery_note || []).find((line) => line.delivery_note);
		return row ? row.delivery_note : null;
	}

	// What an invoice, a credit note or a payment that is not saved yet was made from.
	function billedFrom(frm) {
		const row = (frm.doc.items || []).find((item) => item.delivery_note || item.sales_order);
		if (!row) return null;
		const made = row.delivery_note ? { delivery_note: row.delivery_note } : { sales_order: row.sales_order };
		if (frm.doc.is_return && frm.doc.return_against) made.return_against = frm.doc.return_against;
		return made;
	}

	function paysFor(frm) {
		const row = (frm.doc.references || []).find((line) => line.reference_doctype === "Sales Invoice" && line.reference_name);
		return row ? { sales_invoice: row.reference_name } : null;
	}

	// Which button of the form is the dark one (store_guided_lead.js, loaded by these forms only).
	function lead(frm) {
		if (root.storeGuidedLead) root.storeGuidedLead.drawn(frm, root.$);
	}

	function onForm(frm) {
		const frappe = root.frappe;
		const layout = frm.layout && frm.layout.wrapper;
		if (!layout || !layout.length) return;
		layout.children(".sg-holder").remove();
		const fresh = frm.is_new();
		const args = { doctype: frm.doctype, name: fresh ? null : frm.doc.name };
		if (fresh) {
			// A document not saved yet is answered for by what it was made from.
			// A return of goods is a Delivery Note too, and is answered for by the one it is against.
			if (frm.doctype === "Delivery Note" && frm.doc.is_return && frm.doc.return_against) args.return_against = frm.doc.return_against;
			else if (frm.doctype === "Delivery Note" && madeFrom(frm)) {
				args.sales_order = madeFrom(frm);
				// Of an order that goes both ways: which part is on it.
				args.rows = JSON.stringify((frm.doc.items || []).map((item) => item.so_detail).filter(Boolean));
			}
			else if (frm.doctype === "Shipment" && carries(frm)) args.delivery_note = carries(frm);
			else if (frm.doctype === "Sales Invoice" && !frm.doc.is_pos && billedFrom(frm)) Object.assign(args, billedFrom(frm));
			else if (frm.doctype === "Payment Entry" && paysFor(frm)) Object.assign(args, paysFor(frm));
			else return lead(frm);
		}
		const ticket = (frm.__store_guided = (frm.__store_guided || 0) + 1);
		frappe.call({
			method: METHOD,
			args: args,
			callback: function (response) {
				const path = response && response.message;
				if (ticket !== frm.__store_guided) return;
				layout.children(".sg-holder").remove();
				frm.cetech_leads = Boolean(path);
				if (!path) return lead(frm);
				const holder = root.document.createElement("div");
				holder.className = "sg-holder";
				belongs(path, fresh ? "" : frm.doctype + "/" + frm.doc.name);
				holder.innerHTML = bannerHtml(path);
				holder.addEventListener("click", function (event) {
					const at = event.target.closest("[data-act]");
					if (!at || !holder.contains(at)) return;
					event.preventDefault();
					clicked(at, path, { frappe: frappe, frm: frm, reload: () => frm.reload_doc() });
				});
				layout.prepend(holder);
				lead(frm);
				// A draft is work that is not finished, whatever list its row stood in before.
				if (frm.doc.docstatus) askNext(path, holder, () => lead(frm));
			},
		});
	}

	// Called by the forms' script (store_guided_form.js), once however many of them are opened.
	let wired = false;
	function wire() {
		if (wired || !root.frappe || !root.frappe.ui || !root.frappe.ui.form) return;
		wired = true;
		FORMS.forEach(function (doctype) {
			root.frappe.ui.form.on(doctype, { refresh: onForm });
		});
	}

	return {
		FORMS: FORMS,
		QUEUES: QUEUES,
		act: act,
		address: address,
		bannerHtml: bannerHtml,
		bottomHtml: bottomHtml,
		cardHtml: cardHtml,
		clicked: clicked,
		doesHtml: doesHtml,
		onForm: onForm,
		phoneHtml: phoneHtml,
		queueOf: queueOf,
		remember: remember,
		tasksHtml: tasksHtml,
		tasksPageHtml: tasksPageHtml,
		belongs: belongs,
		backAtRow: backAtRow,
		askNext: askNext,
		followingHtml: followingHtml,
		topHtml: topHtml,
		wire: wire,
	};
});
