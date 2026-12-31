// The Dispatch Board and a rider's run, inside Orders and Shops (dispatch/board.py): store-home/runs lists
// the packed orders nobody has taken yet and the runs that are open, store-home/run/<Delivery Trip> is one
// run, from the hand-over of the parcels to the last door and the cash. What a page says and which presses it
// offers come from the server; a page is drawn again from the answer to each press.

;(function (root, factory) {
	const api = factory(root);
	if (typeof module === "object" && module.exports) module.exports = api;
	root.storeGuidedRuns = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
	const BOARD = "cetech_commerce_bridge.dispatch.board.";
	const CASH = "cetech_commerce_bridge.dispatch.cash.";
	// Why a delivery fails, most often. The last one asks for words. The rider's page offers the same.
	const REASONS = ["Nobody was there", "The customer wants it on another day", "The address was not found", "The customer does not want it", "Something else"];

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

	const line = (text) => (text ? '<span class="cb-muted">' + esc(text) + "</span>" : "");
	const back = (to, label) => '<button type="button" class="cb-btn link cb-back" data-go="' + esc(to) + '">‹ ' + esc(label) + "</button>";
	const phoneHtml = (number) => (number ? '<a href="tel:' + esc(String(number).replace(/[^+\d]/g, "")) + '">' + esc(number) + "</a>" : "");

	function press(act, label, primary, more) {
		return '<button type="button" class="cb-btn' + (primary ? " primary" : "") + '" data-run="' + esc(act) + '"' + (more || "") + ">" + esc(label) + "</button>";
	}

	// ---- The board ----------------------------------------------------------------------------

	function boardHtml(data, chosen) {
		let html = back("", t("Return to Orders and Shops")) + "<h1>" + esc(t("Dispatch Board")) + "</h1>";
		if (data.off) {
			return (
				html +
				'<div class="cb-empty"><p>' +
				esc(t("The Dispatch Board is not used here yet. A System Manager switches it on in Bridge Dispatch Settings.")) +
				'</p><div class="cb-buttons"><button type="button" class="cb-btn primary" data-go="">' +
				esc(t("Go to Orders and Shops")) +
				"</button></div></div>"
			);
		}
		html += '<p class="cb-muted">' + esc([t("Packed orders go out from here, with one of our riders or a courier."), data.packing_team ? t("Packed by: {0}.", [data.packing_team]) : ""].filter(Boolean).join(" ")) + "</p>";
		if (data.runs.length) {
			html += '<section class="cb-card"><h2>' + esc(t("Riders' runs")) + ' <span class="cb-count">' + data.runs.length + "</span></h2>";
			data.runs.forEach(function (run) {
				html += '<button type="button" class="cb-row" data-go="run/' + esc(run.trip) + '"><span class="cb-row-main"><span class="cb-row-name">' + esc(run.title) + "</span>" + line(run.line) + '</span><span class="cb-count" aria-hidden="true">›</span></button>';
			});
			html += "</section>";
		}
		html += '<section class="cb-card"><h2>' + esc(t("Packed orders to send out")) + ' <span class="cb-count">' + data.count + "</span></h2>";
		if (!data.orders.length) {
			html += '<p class="cb-muted">' + esc(t("No packed order waits. One comes here once its Delivery Note is submitted.")) + "</p>";
		} else {
			html += "<p>" + esc(t("Tick the orders that go together.")) + "</p>";
			html += data.orders.map((row) => orderHtml(row, chosen.notes.includes(row.delivery_note))).join("");
			if (data.count > data.orders.length) html += '<p class="cb-muted">' + esc(t("The first {0} are shown, the oldest first.", [data.orders.length])) + "</p>";
		}
		html += "</section>" + '<div class="cb-take-holder">' + takeHtml(data, chosen) + "</div>";
		if (data.handed.length) {
			html += '<section class="cb-card"><h2>' + esc(t("Taken off today: the customer has it")) + "</h2>";
			data.handed.forEach(function (row) {
				html += '<div class="cb-row"><span class="cb-row-main"><span class="cb-row-name">' + esc(row.title) + "</span></span>" + press("not-after-all", t("Put it back"), false, ' data-note="' + esc(row.delivery_note) + '"') + "</div>";
			});
			html += "</section>";
		}
		return html;
	}

	function orderHtml(row, ticked) {
		return (
			'<label class="cb-row cb-tick"><input type="checkbox" data-run-note="' +
			esc(row.delivery_note) +
			'"' +
			(ticked ? " checked" : "") +
			'><span class="cb-row-main"><span class="cb-row-name">' +
			esc([row.title, row.customer].filter(Boolean).join(" · ")) +
			"</span>" +
			(row.came_back ? '<span class="cb-why">' + esc(row.came_back) + "</span>" : "") +
			line(row.goods) +
			(row.address ? line(row.where) : '<span class="cb-why">' + esc(t("No address yet. Sales staff write one on the customer, and then it can go.")) + "</span> " + press("open", t("Open the customer"), false, ' data-doctype="Customer" data-name="' + esc(row.customer_id) + '"')) +
			'</span><span class="cb-row-end">' +
			(row.to_collect ? "<strong>" + esc(row.to_collect_words) + "</strong>" + line(t("not paid yet")) : line(t("Paid"))) +
			"</span></label>"
		);
	}

	// Who takes the ticked orders: one box and one dark button, named by what it makes. Nothing is ticked:
	// nothing stands here, because there is nothing to press yet.
	function takeHtml(data, chosen) {
		if (!chosen.notes.length) return "";
		const many = chosen.notes.length;
		const riders = data.vehicle ? data.riders : [];
		const couriers = data.pickup_address && data.may_ship ? data.couriers : [];
		const who = chosen.who || (riders.length + couriers.length === 1 ? (riders.length ? "rider:" + riders[0].name : "courier:" + couriers[0]) : "");
		const option = (value, label) => '<option value="' + esc(value) + '"' + (value === who ? " selected" : "") + ">" + esc(label) + "</option>";
		let html = '<section class="cb-card cb-next cb-edge-blue cb-take" aria-live="polite"><h2>' + esc(many === 1 ? t("Who takes this order?") : t("Who takes these {0} orders?", [many])) + "</h2>";
		const missing = [];
		if (!data.vehicle) missing.push(t("Our riders cannot be chosen yet: Bridge Dispatch Settings names no Vehicle for Runs."));
		else if (!data.riders.length) missing.push(t("No rider can be chosen: a rider is an active Driver whose licence has not ended."));
		if (data.couriers.length && !data.may_ship) missing.push(t("A courier is not offered here: only a Stock Manager may make a Shipment."));
		else if (data.couriers.length && !data.pickup_address) missing.push(t("A courier cannot be chosen yet: Bridge Dispatch Settings does not say where they pick up."));
		html += missing.map((words) => '<p class="cb-muted">' + esc(words) + "</p>").join("");
		if (riders.length || couriers.length) {
			html += '<select class="cb-select" data-run-who aria-label="' + esc(t("Who takes them")) + '">' + option("", t("Choose a rider or a courier"));
			if (riders.length) html += '<optgroup label="' + esc(t("Our riders")) + '">' + riders.map((rider) => option("rider:" + rider.name, rider.label)).join("") + "</optgroup>";
			if (couriers.length) html += '<optgroup label="' + esc(t("Couriers")) + '">' + couriers.map((name) => option("courier:" + name, name)).join("") + "</optgroup>";
			html += "</select>";
		}
		const kind = who.split(":")[0];
		const name = who.slice(kind.length + 1);
		const unpaid = data.orders.filter((row) => chosen.notes.includes(row.delivery_note) && row.to_collect).map((row) => t("{0}: {1}", [row.title, row.to_collect_words]));
		if (unpaid.length && who && !(kind === "rider" && data.takes_cash)) {
			html += '<p class="cb-why">' + esc(t("Not paid yet: {0}.", [unpaid.join(", ")]) + " " + (kind === "rider" ? t("Our riders take no cash, so agree with the customer first how it is paid.") : t("A courier takes no money for us, so agree with the customer first how it is paid."))) + "</p>";
		}
		const nowhere = who ? data.orders.filter((row) => chosen.notes.includes(row.delivery_note) && !row.address).map((row) => row.title) : [];
		if (nowhere.length) html += '<p class="cb-why">' + esc(t("No address yet: {0}. Take the tick away, or have one written on the customer first.", [nowhere.join(", ")])) + "</p>";
		html += '<div class="cb-buttons">';
		if (nowhere.length) {
			// Nothing dark here: ERPNext takes no stop and no parcel without an address.
		} else if (kind === "rider") {
			const rider = data.riders.find((one) => one.name === name);
			html += press("make", t("Make the run of {0}", [rider ? rider.label : name]), true);
		} else if (kind === "courier") {
			html += press("courier", many === 1 ? t("Make its Shipment for {0}", [name]) : t("Make {0} Shipments for {1}", [many, name]), true);
		}
		html += press("has-it", many === 1 ? t("The customer has it already") : t("The customers have them already"), false) + "</div>";
		if (nowhere.length) return html + "</section>";
		if (kind === "rider") html += '<p class="cb-does">' + esc(t("It makes a draft Delivery Trip. Nothing leaves until you say so on the next page.")) + "</p>";
		if (kind === "courier") html += '<p class="cb-does">' + esc(t("It makes a draft Shipment for each order. Then book the courier and type its tracking number there.")) + "</p>";
		return html + "</section>";
	}

	// ERPNext lets a Shipment go only when it says what the parcel weighs, so it is asked for before the
	// Shipment is made, and not by a refusal when the courier stands at the door.
	function parcelFields(rows) {
		const fields = [];
		rows.forEach(function (row, at) {
			fields.push(rows.length > 1 ? { fieldtype: "Section Break", label: [row.title, row.customer].filter(Boolean).join(" · ") } : null);
			fields.push({ fieldtype: "Float", fieldname: "weight_" + at, label: t("What does one parcel weigh, in kg?"), reqd: 1, default: row.weight || undefined, description: at ? "" : t("Weigh it. ERPNext lets no parcel go without its weight.") });
			fields.push({ fieldtype: "Column Break" });
			fields.push({ fieldtype: "Int", fieldname: "count_" + at, label: t("How many parcels?"), reqd: 1, default: 1 });
		});
		return fields.filter(Boolean);
	}

	// What was typed, by Delivery Note, or null while one of them has no weight or no parcel yet.
	function parcels(rows, values) {
		const said = {};
		const good = rows.every(function (row, at) {
			said[row.delivery_note] = { weight: Number(values["weight_" + at]), count: Number(values["count_" + at]) };
			return said[row.delivery_note].weight > 0 && said[row.delivery_note].count >= 1;
		});
		return good ? said : null;
	}

	// The draft Shipments a press just made, where there is more than one: each is finished on its own form.
	function shipmentsHtml(made, courier) {
		let html = back("runs", t("Return to Dispatch Board")) + "<h1>" + esc(t("Shipments for {0}", [courier])) + "</h1>";
		html += '<section class="cb-card cb-next cb-edge-blue"><h2>' + esc(t("Finish each Shipment")) + "</h2><p>" + esc(t("Book the courier, then type its tracking number and link on each one and submit it once the courier has the goods.")) + "</p>";
		made.forEach(function (one) {
			html += '<button type="button" class="cb-row" data-run="open" data-doctype="Shipment" data-name="' + esc(one.shipment) + '"><span class="cb-row-main"><span class="cb-row-name">' + esc(one.title) + "</span>" + line(one.shipment) + '</span><span class="cb-count" aria-hidden="true">›</span></button>';
		});
		return html + "</section>";
	}

	// ---- A run --------------------------------------------------------------------------------

	function runHtml(page, shown) {
		const more = shown || {};
		const total = page.drops.length;
		let html = page.stock ? back("runs", t("Return to Dispatch Board")) : back("", t("Return to Orders and Shops"));
		html += "<h1>" + esc(t("Run of {0}", [page.rider])) + "</h1>";
		html += '<p class="cb-muted">' + esc([total === 1 ? t("1 order") : t("{0} orders", [total]), page.left_on ? t("left on {0}", [page.left_on]) : t("not left yet"), page.link_until ? t("link works until {0}", [page.link_until]) : ""].filter(Boolean).join(" · ")) + (page.phone ? " · " + phoneHtml(page.phone) : "") + "</p>";
		html += page.link ? linkHtml(page) : nextHtml(page, more);
		html += '<section class="cb-card"><h2>' + esc(t("The orders of this run")) + "</h2>";
		html += page.drops.map((drop) => dropHtml(drop, page, more.saying === drop.delivery_note ? more : null)).join("");
		return html + "</section>";
	}

	// The rider's link is in one answer only: until it is on its way there is nothing else to do here.
	function linkHtml(page) {
		return (
			'<section class="cb-card cb-next cb-edge-blue" aria-live="polite"><h2>' +
			esc(t("Send {0} the link of this run", [page.rider])) +
			"</h2><p>" +
			esc(t("With it the rider sees each door on their phone and says how it went. It is shown only now: if it gets lost, make a new one here.")) +
			'</p><input class="cb-link" readonly aria-label="' +
			esc(t("The rider's link")) +
			'" value="' +
			esc(page.link) +
			'"><div class="cb-buttons"><a class="cb-btn primary" target="_blank" rel="noopener noreferrer" href="' +
			esc(page.whatsapp) +
			'">' +
			esc(t("Send it by WhatsApp")) +
			"</a>" +
			press("copy", t("Copy the link"), false) +
			press("again", t("The rider has it"), false) +
			"</div></section>"
		);
	}

	function nextHtml(page, more) {
		const card = page.next;
		let html = '<section class="cb-card cb-next cb-edge-' + esc(card.tone) + '" aria-live="polite">';
		if (more.receipt) html += '<p class="cb-receipt" role="status">' + esc(more.receipt) + "</p>";
		html += "<h2>" + esc(card.title) + "</h2>";
		[card.why, card.tip].filter(Boolean).forEach((words) => (html += "<p>" + esc(words) + "</p>"));
		if (card.who) html += '<p class="cb-muted">' + esc(card.who) + "</p>";
		if (more.counting) return html + countHtml(page) + "</section>";
		if (card.buttons.length) {
			html += '<div class="cb-buttons">' + card.buttons.map((button, index) => press(button.action, button.label, !index && !button.minor, button.route ? ' data-route="' + esc(button.route) + '"' : "")).join("") + "</div>";
			if (card.buttons[0].does) html += '<p class="cb-does">' + esc(card.buttons[0].does) + "</p>";
		}
		return html + "</section>";
	}

	// The amount the rider wrote down stands in the title: whoever counts types what is in the hand.
	function countHtml() {
		return (
			'<form class="cb-ask" data-run-form="count"><label for="cb-counted">' +
			esc(t("How much did you count?")) +
			'</label><input id="cb-counted" class="cb-text" inputmode="decimal" autocomplete="off" required><div class="cb-buttons"><button class="cb-btn primary">' +
			esc(t("Book this cash")) +
			"</button>" +
			press("leave-it", t("Not now"), false) +
			"</div></form>"
		);
	}

	function dropHtml(drop, page, saying) {
		const tone = { delivered: "green", failed: "orange", open: "blue" }[drop.state];
		const label = { delivered: t("Delivered"), failed: t("Not delivered"), open: page.docstatus === 1 ? t("On the way") : t("To hand over") }[drop.state];
		let html = '<div class="cb-row cb-drop"><span class="cb-row-main"><span class="cb-row-name">' + esc([drop.title, drop.customer].filter(Boolean).join(" · ")) + "</span>";
		html += line(drop.goods);
		if (drop.state === "open") {
			html += '<span class="cb-muted">' + esc(drop.where) + (drop.phone ? " · " + phoneHtml(drop.phone) : "") + "</span>";
			html += line(drop.to_collect ? (page.takes_cash ? t("To collect: {0}", [drop.to_collect_words]) : t("Not paid yet: {0}", [drop.to_collect_words])) : t("Paid"));
			if (page.asks_code && drop.code && page.stock) html += line(t("Delivery code {0}: tell the customer, not the rider", [drop.code]));
			if (drop.too_many_codes) html += '<span class="cb-why">' + esc(t("Five wrong codes were typed. Ring the customer, then make the rider a new link or write down here how it went.")) + "</span>";
		}
		html += line(drop.words);
		if (drop.unpaid) html += '<span class="cb-why">' + esc(t("Still to pay: {0}", [drop.unpaid])) + "</span>";
		if (saying) html += sayHtml(drop, page, saying);
		else if (drop.state === "open" && page.docstatus === 1 && page.stock && !page.link) html += '<span class="cb-buttons">' + press("say", t("Say how it went"), false, ' data-note="' + esc(drop.delivery_note) + '"') + "</span>";
		return html + '</span><span class="cb-row-end"><span class="cb-pill cb-' + tone + '">' + esc(label) + "</span></span></div>";
	}

	// The rider rang: the person at the shop writes it down for them.
	function sayHtml(drop, page, saying) {
		const how = saying.how || "";
		const choice = (value, label) => '<label class="cb-choice"><input type="radio" name="cb-how" value="' + value + '"' + (how === value ? " checked" : "") + ">" + esc(label) + "</label>";
		let html = '<form class="cb-ask" data-run-form="say" data-note="' + esc(drop.delivery_note) + '"><fieldset><legend>' + esc(t("What does the rider say?")) + "</legend>" + choice("delivered", t("The customer has the goods")) + choice("failed", t("It could not be delivered")) + "</fieldset>";
		if (how === "delivered" && page.takes_cash && drop.to_collect) {
			html += '<label for="cb-cash">' + esc(t("Cash the rider took. To collect: {0}", [drop.to_collect_words])) + '</label><input id="cb-cash" class="cb-text" inputmode="decimal" autocomplete="off" required>' + '<p class="cb-does">' + esc(t("Write 0 if the customer gave nothing.")) + "</p>";
		}
		if (how === "failed") {
			const reason = saying.reason === undefined ? "" : String(saying.reason);
			const option = (value, words) => '<option value="' + value + '"' + (value === reason ? " selected" : "") + ">" + esc(t(words)) + "</option>";
			html += '<label for="cb-reason">' + esc(t("Why?")) + '</label><select id="cb-reason" class="cb-select" data-run-reason required>' + option("", "Choose what happened") + REASONS.map((words, index) => option(String(index), words)).join("") + "</select>";
			if (reason === String(REASONS.length - 1)) html += '<label for="cb-note">' + esc(t("In a few words")) + '</label><input id="cb-note" class="cb-text" maxlength="300" required>';
		}
		return html + '<div class="cb-buttons">' + (how ? '<button class="cb-btn primary">' + esc(how === "failed" ? t("Write down that it came back") : t("Write down that it arrived")) + "</button>" : "") + press("leave-it", t("Not now"), false) + "</div></form>";
	}

	// ---- The pages inside store-home ----------------------------------------------------------

	let state = { page: null, board: null, notes: [], who: "", more: {} };

	const shows = (where) => where === "runs" || where === "run";

	function load(read, route) {
		return route[1] === "run" ? read("run", { name: route[2] }) : read("runs", { ticked: route[2] || "" });
	}

	function pageHtml(route, answer) {
		if (route[1] === "run") {
			state = { page: answer, board: null, notes: [], who: "", more: {} };
			return runHtml(answer, {});
		}
		// The ticks stay while the page is read again, for the orders that still wait. The ones the address
		// names are ticked when the person comes with it.
		const waiting = (answer.orders || []).map((row) => row.delivery_note);
		const notes = route[2] ? route[2].split(",") : state.notes;
		state = { page: null, board: answer, notes: notes.filter((note) => waiting.includes(note)), who: state.who, more: {} };
		return boardHtml(answer, state);
	}

	function listen(el, ctx) {
		const frappe = ctx.frappe;

		function busy(on) {
			el.querySelectorAll("button").forEach((button) => (button.disabled = on));
		}

		function drawRun(more) {
			state.more = more || {};
			ctx.draw(runHtml(state.page, state.more));
		}

		// Every press answers with the page as it stands after it. A refusal is Frappe's own box with the
		// server's words; the page behind it is read again, because somebody else may have moved it.
		function send(method, args, then) {
			busy(true);
			return ctx
				.call(method, args)
				.then(then)
				.catch(function () {
					if (ctx.again && !state.more.saying && !state.more.counting) ctx.again();
				})
				.finally(() => busy(false));
		}

		function took(receipt) {
			return function (page) {
				state.page = page;
				drawRun({ receipt: receipt });
				el.scrollIntoView({ block: "start" });
			};
		}

		function tookBoard(board) {
			ctx.draw(pageHtml(["store-home", "runs"], board));
		}

		function take() {
			el.querySelector(".cb-take-holder").innerHTML = takeHtml(state.board, state);
		}

		function sendByCourier() {
			const courier = who().slice("courier:".length);
			const rows = state.board.orders.filter((row) => state.notes.includes(row.delivery_note));
			const dialog = new frappe.ui.Dialog({
				title: rows.length === 1 ? t("The parcel for {0}", [courier]) : t("The parcels for {0}", [courier]),
				fields: parcelFields(rows),
				primary_action_label: rows.length === 1 ? t("Make its Shipment") : t("Make their Shipments"),
				primary_action: function (values) {
					const said = parcels(rows, values || {});
					if (!said) return frappe.show_alert({ message: t("Type what one parcel weighs and how many there are. Nothing was made."), indicator: "orange" });
					dialog.hide();
					return makeShipments(courier, rows, said);
				},
			});
			dialog.show();
		}

		function makeShipments(courier, rows, said) {
			const titles = {};
			rows.forEach((row) => (titles[row.delivery_note] = row.title));
			return send(BOARD + "send_by_courier", { delivery_notes: JSON.stringify(state.notes), courier: courier, parcels: JSON.stringify(said) }, function (answer) {
				const made = Object.keys(answer.shipments).map((note) => ({ title: titles[note] || note, shipment: answer.shipments[note] }));
				state.notes = [];
				if (made.length === 1) return frappe.set_route("Form", "Shipment", made[0].shipment);
				return ctx.draw(shipmentsHtml(made, courier));
			});
		}

		// The one that can be chosen counts as chosen: the box shows it so.
		function who() {
			const box = el.querySelector("[data-run-who]");
			return state.who || (box && box.value) || "";
		}

		function has() {
			const notes = state.notes.slice();
			state.notes = [];
			const next = () => (notes.length ? ctx.call(BOARD + "has_it", { delivery_note: notes.shift() }).then((board) => (notes.length ? next() : board)) : null);
			busy(true);
			return next()
				.then(tookBoard)
				.catch(() => ctx.again && ctx.again())
				.finally(() => busy(false));
		}

		const presses = {
			make: () => send(BOARD + "make_run", { delivery_notes: JSON.stringify(state.notes), driver: who().slice("rider:".length) }, function (page) {
				state.notes = [];
				ctx.go("run/" + page.trip);
			}),
			courier: sendByCourier,
			"has-it": () => frappe.confirm(esc(state.notes.length === 1 ? t("Does the customer have the goods already? The order then waits here no longer, and its page says that it arrived.") : t("Do these customers have the goods already? The orders then wait here no longer, and their pages say that they arrived.")), has),
			"not-after-all": (data) => send(BOARD + "not_after_all", { delivery_note: data.note }, tookBoard),
			leave: () =>
				frappe.confirm(esc(t("Does {0} leave now, with the parcels in hand? A shop that is told how deliveries go is told at once.", [state.page.rider])), () =>
					send(BOARD + "leave", { delivery_trip: state.page.trip }, took(""))
				),
			new_link: () => send(BOARD + "new_link", { delivery_trip: state.page.trip }, took("")),
			stop_link: () => frappe.confirm(esc(t("The rider's link stops working now. Go on?")), () => send(BOARD + "stop_link", { delivery_trip: state.page.trip }, took(t("The link no longer works.")))),
			take_back: () =>
				frappe.confirm(esc(t("Is this run not needed after all? Its orders then wait on the Dispatch Board again.")), () =>
					send(BOARD + "take_back", { delivery_trip: state.page.trip }, () => ctx.go("runs"))
				),
			take_in: function () {
				drawRun({ counting: true });
				el.querySelector("#cb-counted").focus();
			},
			say: (data) => drawRun({ saying: data.note }),
			"leave-it": () => drawRun({}),
			again: () => ctx.again(),
			copy: () => frappe.utils.copy_to_clipboard(state.page.link),
			route: (data) => frappe.set_route(data.route),
			open: (data) => frappe.set_route("Form", data.doctype, data.name),
		};

		el.addEventListener("click", function (event) {
			const at = event.target.closest("[data-run]");
			if (!at || !el.contains(at) || !presses[at.dataset.run]) return;
			event.stopPropagation();
			event.preventDefault();
			presses[at.dataset.run](at.dataset);
		}, true);

		el.addEventListener("change", function (event) {
			const at = event.target;
			if (at.dataset.runNote) {
				const note = at.dataset.runNote;
				state.notes = state.notes.filter((one) => one !== note).concat(at.checked ? [note] : []);
				take();
			} else if (at.matches("[data-run-who]")) {
				state.who = at.value;
				take();
				el.querySelector("[data-run-who]").focus();
			} else if (at.name === "cb-how") {
				drawRun(Object.assign({}, state.more, { how: at.value }));
				el.querySelector('[name="cb-how"][value="' + at.value + '"]').focus();
			} else if (at.matches("[data-run-reason]")) {
				drawRun(Object.assign({}, state.more, { reason: at.value }));
				(el.querySelector("#cb-note") || el.querySelector("[data-run-reason]")).focus();
			}
		});

		el.addEventListener("submit", function (event) {
			const form = event.target;
			const kind = form.dataset.runForm;
			if (!kind) return;
			event.preventDefault();
			event.stopPropagation();
			const value = (id) => ((form.querySelector(id) || {}).value || "").trim();
			if (kind === "count") {
				send(CASH + "take_in", { delivery_trip: state.page.trip, counted: value("#cb-counted") }, took(t("The cash is booked.")));
				return;
			}
			const how = state.more.how;
			const reason = Number(state.more.reason || 0);
			const why = reason === REASONS.length - 1 ? value("#cb-note") : t(REASONS[reason]);
			send(BOARD + "say", { delivery_trip: state.page.trip, delivery_note: form.dataset.note, how: how, why: how === "failed" ? why : "", cash: value("#cb-cash") }, took(how === "failed" ? t("Written down. The order waits on the Dispatch Board again.") : t("Written down: the customer has the goods.")));
		}, true);
	}

	return { REASONS: REASONS, boardHtml: boardHtml, listen: listen, load: load, pageHtml: pageHtml, parcelFields: parcelFields, parcels: parcels, runHtml: runHtml, shipmentsHtml: shipmentsHtml, shows: shows, takeHtml: takeHtml };
});
