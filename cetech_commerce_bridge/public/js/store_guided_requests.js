// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The way before the product, on the screen: a customer's request, buying and receiving
// (guided/requests.py, which decides everything; nothing here holds a rule).
//
//   On the first page (store-home)   each person's lists, a row for each task, and the start of a
//                                    new request at the top
//   store-home/requests/<list>       one of those lists in full: the place a person returns to
//   store-home/request/<name>        one request: the whole way, its named steps, what happened, the
//                                    one thing to press or who has it, and the way back
//   On ERPNext's own forms           a banner on a Material Request, Purchase Order and Purchase
//                                    Receipt: store_guided_requests_form.js, loaded by those forms only
//
// The whole way and the steps are drawn by the PIM's `pimJourney` where it is there; where it is not,
// nothing is shown in their place and everything else works. The functions that end in Html turn the
// server's answer into the page's words and touch no screen. Looking at a page never saves anything.
;(function (root, factory) {
	const api = factory(root);
	if (typeof module === "object" && module.exports) module.exports = api;
	// Orders and Shops loads it, and each form that needs it: the first one stays.
	root.storeGuidedRequests = root.storeGuidedRequests || api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
	"use strict";

	const METHOD = "cetech_commerce_bridge.guided.requests.";
	const REQUESTS = "cetech_commerce_bridge.customer_requests.";
	const REQUEST = "Bridge Customer Request";
	const PAGE = "store-home";
	// Opened as they are made, without looking the links up again: what they were made from has decided.
	const AS_MADE = [
		"cetech_commerce_bridge.guided.once.receive",
		"cetech_commerce_bridge.guided.market.order_from",
		"cetech_commerce_bridge.guided.market.receipt_from",
		"cetech_commerce_bridge.guided.bills.bill_for",
		"cetech_commerce_bridge.guided.bills.payment_for",
		"cetech_commerce_bridge.guided.bring.to_bring",
	];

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

	function muted(text) {
		return text ? '<span class="cb-muted">' + esc(text) + "</span>" : "";
	}

	// The PIM's picture of the whole way and of a job's steps. Absent where the PIM is not installed.
	function journey() {
		return root.pimJourney || null;
	}

	function strip(station) {
		return station && journey() ? journey().strip(station) : "";
	}

	// ---- What a press carries -----------------------------------------------------------------

	// Everything a press needs stands on the button itself, so that a row works wherever it is drawn.
	function actionAttrs(action) {
		const pairs = { rq: action.kind };
		["doctype", "name", "method", "href"].forEach(function (key) {
			if (action[key]) pairs[key] = action[key];
		});
		// The shops and stores that hold the goods free, for a choice between several.
		if (action.places) pairs.places = JSON.stringify(action.places);
		return Object.keys(pairs)
			.map((key) => "data-" + key + '="' + esc(pairs[key]) + '"')
			.join(" ");
	}

	function actionButton(action, primary) {
		return '<button type="button" class="cb-btn' + (primary ? " primary" : "") + '" ' + actionAttrs(action) + ">" + esc(action.label) + "</button>";
	}

	// ---- The first page and the lists ---------------------------------------------------------

	// One task in a list: what needs doing, for which goods and customers, and one press opens it.
	function rowHtml(row) {
		const press = row.action ? actionAttrs(row.action) : 'data-go="' + esc(row.go) + '"';
		return (
			'<button type="button" class="cb-row" ' +
			press +
			(row.record ? ' data-record="' + esc(row.record) + '"' : "") +
			'><span class="cb-row-main"><span class="cb-row-name">' +
			esc(row.title) +
			"</span>" +
			(row.mark ? '<span class="cb-mark">' + esc(row.mark) + "</span>" : "") +
			(row.late ? '<span class="cb-why">' + esc(row.late) + "</span>" : "") +
			(row.stuck ? '<span class="cb-why">' + esc(row.stuck) + "</span>" : "") +
			muted([row.line, row.needed].filter(Boolean).join(" · ")) +
			'</span><span class="cb-count" aria-hidden="true">›</span></button>'
		);
	}

	function startHtml() {
		return (
			'<button type="button" class="cb-way cb-start" data-rq="new"><strong>' +
			esc(t("A customer asks for something we do not have")) +
			"</strong>" +
			muted(t("Write it down. Stock is checked at once, and buying starts if it is needed.")) +
			"</button>" +
			halfWrittenHtml()
		);
	}

	// Requests this person began to write and left before saving. Frappe keeps them until the browser's page is
	// loaded again and shows them nowhere, and the press above starts an empty one.
	function halfWritten() {
		const kept = (root.locals && root.locals[REQUEST]) || {};
		return Object.keys(kept)
			.map((name) => kept[name])
			.filter((doc) => doc.__islocal && (doc.customer_name || doc.phone || doc.email || doc.item || doc.asked_for));
	}

	function halfWrittenHtml() {
		return halfWritten()
			.map(function (doc) {
				const who = doc.customer_name || doc.phone || doc.email;
				const row = {
					title: who ? t("Not saved yet: what {0} asked for", [who]) : t("Not saved yet: a customer's request"),
					line: t("You began to write it. Go on with it, and save."),
					needed: doc.asked_for || doc.item,
					action: { kind: "open", doctype: REQUEST, name: doc.name },
				};
				return '<div class="cb-half-written">' + rowHtml(row) + '<button type="button" class="cb-btn link" ' + actionAttrs({ kind: "throw", name: doc.name }) + ">" + esc(t("Throw it away")) + "</button></div>";
			})
			.join("");
	}

	// For whoever orders: goods they brought from the market that no Material Request had asked for.
	function marketHtml(method) {
		if (!method) return "";
		return (
			'<button type="button" class="cb-way cb-start" data-rq="fresh" data-method="' +
			esc(method) +
			'"><strong>' +
			esc(t("I bought goods at the market with cash")) +
			"</strong>" +
			muted(t("Write down what you bought and what you paid. The storekeeper then counts it.")) +
			"</button>"
		);
	}

	// A new record that the server fills in, opened unsaved.
	function openFresh(frappe, options) {
		return frappe.call(
			Object.assign(
				{
					type: "GET",
					freeze: true,
					callback: function (r) {
						if (r.exc || !r.message) return;
						frappe.model.sync(r.message);
						frappe.set_route("Form", r.message.doctype, r.message.name);
					},
				},
				options
			)
		);
	}

	// This person's part of the way on the first page. Empty text when there is nothing to show.
	// A group of buying or receiving (guided/buying.py): its first rows, how many more there are, and
	// the way to ERPNext's own list with the same filter.
	function buyingHtml(group) {
		let html = '<section class="cb-card" data-buying="' + esc(group.key) + '" data-title="' + esc(group.title) + '"><h2>' + esc(group.title) + ' <span class="cb-count">' + group.count + "</span></h2>";
		html += group.rows.map(rowHtml).join("");
		if (group.more > 0) {
			html += '<p class="cb-muted cb-more">' + esc(t("and {0} more", [group.more])) + "</p>";
			(group.lists || []).forEach(function (list) {
				html +=
					'<button type="button" class="cb-btn link" data-rq="list" data-doctype="' +
					esc(list.doctype) +
					'" data-filters="' +
					esc(JSON.stringify(list.filters || {})) +
					'">' +
					esc(t("{0} ({1})", [list.label, list.count])) +
					"</button>";
			});
		}
		return html + "</section>";
	}

	// `options.noStart`: the page puts the way to a new request somewhere else (startHtml).
	function homeHtml(requests, options) {
		if (!requests) return "";
		let html = requests.takes && !(options && options.noStart) ? startHtml() : "";
		requests.groups.forEach(function (group) {
			html += '<section class="cb-card" data-queue="' + esc(group.key) + '"><h2>' + esc(group.title) + ' <span class="cb-count">' + group.count + "</span></h2>";
			html += group.rows.map(rowHtml).join("");
			if (group.count > group.rows.length) {
				html += '<button type="button" class="cb-btn link" data-go="requests/' + esc(group.key) + '">' + esc(t("See all {0}", [group.count])) + "</button>";
			}
			html += "</section>";
		});
		const waiting = requests.waiting;
		if (waiting && waiting.count) {
			html +=
				'<section class="cb-card"><button type="button" class="cb-row" data-go="requests/' +
				esc(waiting.key) +
				'"><span class="cb-row-main"><span class="cb-row-name">' +
				esc(waiting.title) +
				"</span>" +
				muted(t("Each one says who has it now.")) +
				'</span><span class="cb-count">' +
				waiting.count +
				' <span aria-hidden="true">›</span></span></button></section>';
		}
		return html ? '<div class="cb-guided-home">' + html + "</div>" : "";
	}

	function queueHtml(answer) {
		let html = '<button type="button" class="cb-btn link cb-back" data-go="">‹ ' + esc(t("Return to Orders and Shops")) + "</button>";
		html += "<h1>" + esc(answer.title) + "</h1>";
		if (!answer.rows.length) {
			html += '<p class="cb-empty">' + esc(t("Nothing is here now.")) + "</p>";
		} else {
			html += '<section class="cb-card">' + answer.rows.map(rowHtml).join("") + "</section>";
		}
		if (answer.more) html += '<p class="cb-muted">' + esc(t("These are the oldest. The others show once these are done.")) + "</p>";
		html += '<div class="cb-papers">';
		if (answer.takes) html += '<button type="button" class="cb-btn small" data-rq="new">' + esc(t("Write down a new request")) + "</button>";
		if (answer.key) html += '<button type="button" class="cb-btn small" data-go="requests">' + esc(t("Every request that is not finished")) + "</button>";
		html += '<button type="button" class="cb-btn small" data-rq="all">' + esc(t("All requests, finished ones too")) + "</button></div>";
		return html;
	}

	// ---- One request on one page --------------------------------------------------------------

	// Where a step stands, in words, for the plain row of steps.
	const STATE_WORDS = { done: "Done", here: "You are here", todo: "To do", open: "Open", waiting: "Waiting", blocked: "Blocked" };

	function stepsHtml(steps, shown) {
		const label = t("The steps of this request");
		if (!journey()) {
			// Without the PIM's picture of the steps, the same steps stand as a plain numbered row: each
			// still opens its step in one press and says in words where it stands.
			return (
				'<ol class="sg-steps cb-plain-steps" aria-label="' +
				esc(label) +
				'">' +
				steps
					.map(function (step) {
						return (
							'<li><button type="button" class="cb-btn link" data-act="rq-step" data-step="' +
							esc(step.key) +
							'"' +
							(step.key === shown ? ' aria-current="step"' : "") +
							"><strong>" +
							esc(step.label) +
							"</strong> · " +
							esc(step.note || t(STATE_WORDS[step.state] || "")) +
							(step.key === shown ? " · " + esc(t("shown below")) : "") +
							"</button></li>"
						);
					})
					.join("") +
				"</ol>"
			);
		}
		return journey().steps(
			steps.map(function (step) {
				return { key: step.key, label: step.label, number: step.number, state: step.state, note: step.note, shown: step.key === shown };
			}),
			{ label: label, act: "rq-step" }
		);
	}

	// What is next: the one thing to press with what it does, or who has it and how this person will know.
	function nextHtml(next, receipt) {
		const edge = next.state === "blocked" || next.state === "open" ? "orange" : next.state === "done" ? "green" : "blue";
		let html = '<section class="cb-card cb-next cb-edge-' + edge + '" aria-live="polite">';
		if (receipt) html += '<p class="cb-receipt" role="status">' + esc(receipt) + "</p>";
		// Whose turn it is stands over the task, so that nobody takes another person's task for their own.
		html += '<p class="cb-kicker">' + esc(next.state === "done" ? t("Where it stands") : next.mine ? t("What you do next") : t("What happens next")) + "</p>";
		html += "<h2>" + esc(next.title) + "</h2>";
		if (next.why) html += "<p>" + esc(next.why) + "</p>";
		// The light ones stand here also for somebody who only waits: the wait may rest on a mistake.
		const light = (next.also || []).map((also) => actionButton(also, false)).join("");
		if (next.action) html += '<div class="cb-buttons">' + actionButton(next.action, true) + light + "</div>";
		if (next.action && next.action.does) html += '<p class="cb-muted cb-does">' + esc(next.action.does) + "</p>";
		if (next.who) html += '<p class="cb-who"><strong>' + esc(t("Who has it now")) + ":</strong> " + esc(next.who) + "</p>";
		if (next.then) html += '<p class="cb-muted">' + esc(next.then) + "</p>";
		if (!next.action && light) html += '<div class="cb-buttons">' + light + "</div>";
		if (next.action || light) html += '<div class="cb-item-pick" hidden></div>';
		return html + "</section>";
	}

	function factHtml(fact) {
		let value = esc(fact.value);
		if (fact.kind === "phone") value = '<a href="tel:' + esc(String(fact.value).replace(/[^+\d]/g, "")) + '">' + value + "</a>";
		if (fact.kind === "email") value = '<a href="mailto:' + esc(fact.value) + '">' + value + "</a>";
		return "<dt>" + esc(fact.label) + "</dt><dd>" + value + "</dd>";
	}

	// The step on the screen: what happened at it, its records, and the way back to the present step.
	function stepHtml(step, total, current) {
		const words = step.note || (journey() ? journey().stateWords(step.state) : "");
		let html = '<section class="cb-card cb-step" tabindex="-1"><p class="cb-kicker">' + esc(t("Step {0} of {1}", [step.number, total])) + (words ? " · " + esc(words) : "") + "</p>";
		html += "<h2>" + esc(step.label) + "</h2>";
		step.said.forEach(function (line) {
			html += "<p>" + esc(line) + "</p>";
		});
		if (step.facts.length) html += '<dl class="cb-facts">' + step.facts.map(factHtml).join("") + "</dl>";
		if (step.records.length) {
			// One line for each ERPNext record: a button for whoever may open it, words for the others.
			html += '<ul class="cb-records">';
			step.records.forEach(function (record) {
				html += "<li>";
				html += record.open
					? '<button type="button" class="cb-btn small" data-rq="open" data-doctype="' + esc(record.doctype) + '" data-name="' + esc(record.name) + '">' + esc(record.words) + "</button>"
					: "<span>" + esc(record.words) + "</span>";
				if (record.made) html += " " + muted(record.made);
				html += "</li>";
			});
			html += "</ul>";
		}
		if (!step.said.length && !step.facts.length && !step.records.length) {
			html += '<p class="cb-muted">' + esc(step.state === "done" ? t("Nothing was noted at this step.") : t("Nothing has happened at this step yet.")) + "</p>";
		}
		if (current && current.key !== step.key) {
			html += '<div class="cb-buttons"><button type="button" class="cb-btn" data-rq="step" data-key="' + esc(current.key) + '">‹ ' + esc(t("Back to {0}", [current.label])) + "</button></div>";
		}
		return html + "</section>";
	}

	function happenedHtml(notes) {
		if (!notes.length) return "";
		let html = '<section class="cb-card"><h2>' + esc(t("What happened")) + '</h2><ol class="cb-happened">';
		notes.forEach(function (note) {
			html += "<li>" + muted([note.when, note.who].filter(Boolean).join(" · ")) + "<span>" + esc(note.text) + "</span></li>";
		});
		return html + "</ol></section>";
	}

	// `shown` is the step a person chose to look at; left out, it is the step the request stands at.
	function requestHtml(page, shown, receipt) {
		const current = page.steps.find((step) => step.shown) || page.steps[0];
		const step = page.steps.find((one) => one.key === shown) || current;
		const back = "requests" + (page.queue.key ? "/" + page.queue.key : "");
		let html = strip("request");
		html += '<button type="button" class="cb-btn link cb-back" data-go="' + esc(back) + '">‹ ' + esc(t("Return to {0}", [page.queue.title])) + "</button>";
		html += "<h1>" + esc(page.goods) + "</h1>";
		html += '<p class="cb-muted">' + esc([page.for_whom, page.company, page.place, page.name, page.status].filter(Boolean).join(" · ")) + "</p>";
		html += stepsHtml(page.steps, step.key);
		html += nextHtml(page.next, receipt);
		if (page.onward) {
			html += '<div class="cb-buttons cb-onward"><button type="button" class="cb-btn primary" data-go="' + esc(page.onward.go) + '">' + esc(t("Next: {0}", [page.onward.title])) + "</button></div>";
		}
		if (page.product && !page.product.approved) {
			html +=
				'<section class="cb-card"><p class="cb-kicker">' +
				esc(t("Where the goods go next")) +
				"</p><p>" +
				esc(t("{0} is not approved for the shops yet. Its page under Prepare product says what it still needs.", [page.product.title])) +
				'</p><div class="cb-buttons"><button type="button" class="cb-btn" data-rq="link" data-href="' +
				esc(page.product.href) +
				'">' +
				esc(t("Go on to the product: {0}", [page.product.title])) +
				"</button></div></section>";
		}
		html += stepHtml(step, page.steps.length, current);
		html += happenedHtml(page.happened);
		html += '<section class="cb-papers" aria-label="' + esc(t("Other things you can do")) + '">';
		html += '<button type="button" class="cb-btn small" data-rq="full" data-name="' + esc(page.name) + '">' + esc(t("Every detail")) + "</button>";
		if (page.may_close) html += '<button type="button" class="cb-btn small" data-rq="close">' + esc(t("Close Without Goods")) + "</button>";
		return html + "</section>";
	}

	// ---- The pages inside store-home ----------------------------------------------------------

	// What is on the screen now: the request's page, the step looked at, and what a press just did.
	let state = { page: null, shown: null };

	function shows(where) {
		return where === "request" || where === "requests";
	}

	function load(call, route) {
		if (route[1] === "request") return call(METHOD + "request", { name: route[2] });
		return call(METHOD + "queue", { group: route[2] || "" });
	}

	function pageHtml(route, answer) {
		if (route[1] !== "request") {
			state = { page: null, shown: null };
			return queueHtml(answer);
		}
		state = { page: answer, shown: null };
		return requestHtml(answer, null, null);
	}

	function toRoute(frappe, href) {
		// What stands after a question mark fills in the page: Frappe reads it from a whole address.
		if (String(href || "").includes("?")) return void frappe.set_route(href);
		const parts = String(href || "").replace(/^\/desk\//, "").split("/").filter(Boolean);
		frappe.set_route.apply(frappe, parts);
	}

	// The presses of these pages. `ctx` is store-home's: its frappe, its `call`, `draw` and `go`.
	function listen(el, ctx) {
		const frappe = ctx.frappe;

		function redraw(receipt) {
			ctx.draw(requestHtml(state.page, state.shown, receipt));
		}

		// After a press the server has answered with the request's page as it stands now.
		function took(before, fresh) {
			const same = fresh.next.key === before.next.key && fresh.status === before.status;
			state = { page: fresh, shown: null };
			// What the press did in the server's own words, where the status alone does not say it.
			redraw(fresh.did || (same ? t("It still waits for the same reason.") : t("Done. It now stands as: {0}.", [fresh.status])));
			el.scrollIntoView({ block: "start" });
		}

		function busy(on) {
			el.querySelectorAll("button").forEach(function (button) {
				button.disabled = on;
			});
		}

		function run(method, args) {
			const before = state.page;
			busy(true);
			return ctx
				.call(method, args)
				.then(function (answer) {
					if (answer && answer.steps) return took(before, answer);
					return ctx.call(METHOD + "request", { name: before.name }).then((fresh) => took(before, fresh));
				})
				.catch(function () {
					// Frappe has shown the server's own words. The page stays as it is.
				})
				.finally(() => busy(false));
		}

		// While the Item is being chosen, the buttons above the box step aside: one action stands out.
		function opener(hidden) {
			el.querySelectorAll(".cb-next > .cb-buttons, .cb-next > .cb-does").forEach(function (above) {
				above.hidden = hidden;
			});
		}

		// The box an Item is chosen in: any Item, or one of the versions of the product that was added.
		function itemBox() {
			const versions = state.page.next.action && state.page.next.action.versions;
			if (versions) {
				return {
					fieldtype: "Select",
					options: [{ label: "", value: "" }].concat(versions.map((version) => ({ label: version.label, value: version.item }))),
					label: t("Which version the customer wants"),
					fieldname: "item",
				};
			}
			return {
				fieldtype: "Link",
				options: "Item",
				label: t("Item"),
				fieldname: "item",
				get_query: () => ({ filters: { disabled: 0, has_variants: 0 } }),
			};
		}

		function pickItem(box) {
			opener(true);
			box.hidden = false;
			box.innerHTML =
				'<div class="cb-item-field"></div><div class="cb-buttons"><button type="button" class="cb-btn primary" data-rq="item-save">' +
				esc(state.page.next.action && state.page.next.action.versions ? t("Put this version on the request") : t("Put this Item on the request")) +
				'</button><button type="button" class="cb-btn" data-rq="item-leave">' +
				esc(t("Not now")) +
				"</button></div>";
			state.item = frappe.ui.form.make_control({
				parent: box.querySelector(".cb-item-field"),
				df: itemBox(),
				render_input: true,
			});
			if (state.item.$input) state.item.$input.trigger("focus");
		}

		// From which shop or store the goods are brought: asked only where several hold them.
		function askPlace(method, places) {
			const from = (place) => run(method, { name: state.page.name, place: place });
			if (places.length === 1) return from(places[0].value);
			return frappe.prompt(
				[
					{
						fieldname: "place",
						fieldtype: "Select",
						label: t("From which shop or store?"),
						description: t("How many stand free there. A storekeeper finds the move on their first page."),
						options: places,
						default: places[0].value,
						reqd: 1,
					},
				],
				(values) => from(values.place),
				t("Have them brought from another store"),
				t("Have them brought")
			);
		}

		el.addEventListener(
			"click",
			function (event) {
				const at = event.target.closest('[data-rq], [data-act="rq-step"]');
				if (!at || !el.contains(at)) return;
				// These are this file's own: store-home's handler is not to read them as an order's.
				event.stopPropagation();
				event.preventDefault();
				const data = at.dataset;
				const kind = data.rq || "step";
				if (kind === "new") return frappe.new_doc(REQUEST);
				if (kind === "throw") {
					return frappe.confirm(t("Throw away what you wrote? It was never saved."), function () {
						frappe.model.clear_doc(REQUEST, data.name);
						const row = at.closest(".cb-half-written");
						if (row) row.remove();
					});
				}
				if (kind === "fresh") return openFresh(frappe, { method: data.method });
				if (kind === "list") return frappe.set_route("List", data.doctype, JSON.parse(data.filters || "{}"));
				if (kind === "all") return frappe.set_route("List", REQUEST, "List");
				if (kind === "open") return frappe.set_route("Form", data.doctype, data.name);
				if (kind === "full") return frappe.set_route("Form", REQUEST, data.name);
				if (kind === "link") return toRoute(frappe, data.href);
				if (kind === "make") {
					const asked = frappe.model.open_mapped_doc(mapped(data.method, { source_name: data.name }));
					// Refused: somebody has done it since this page was read, so the page is read again.
					if (asked && asked.then && ctx.again) asked.then(null, ctx.again);
					return asked;
				}
				if (!state.page) return undefined;
				if (kind === "step") {
					state.shown = data.key || data.step;
					redraw(null);
					const panel = el.querySelector(".cb-step");
					if (panel) panel.focus({ preventScroll: false });
					return undefined;
				}
				if (kind === "press") return run(data.method, { name: state.page.name });
				if (kind === "bring") return askPlace(data.method, JSON.parse(data.places));
				if (kind === "item") return pickItem(el.querySelector(".cb-item-pick"));
				if (kind === "item-leave") {
					const box = el.querySelector(".cb-item-pick");
					box.hidden = true;
					box.innerHTML = "";
					opener(false);
					return undefined;
				}
				if (kind === "item-save") {
					const item = state.item && state.item.get_value();
					if (!item) return frappe.show_alert({ message: state.page.next.action && state.page.next.action.versions ? t("Choose the version first.") : t("Choose the Item first."), indicator: "orange" });
					return run(METHOD + "choose_item", { name: state.page.name, item: item });
				}
				if (kind === "close") {
					return frappe.prompt(
						[
							{
								fieldname: "why",
								fieldtype: "Small Text",
								label: t("Why is it closed?"),
								description: t("What it added to a draft Material Request is taken off. A submitted one is not changed."),
								reqd: 1,
							},
						],
						(values) => run(REQUESTS + "close_without_goods", { name: state.page.name, why: values.why }),
						t("Close Without Goods"),
						t("Close the request")
					);
				}
				return undefined;
			},
			true
		);
	}

	// ---- What the pages here and the forms share ---------------------------------------------

	// A new record made from another one, opened as ERPNext's own "Create" button opens it: an order
	// from a Material Request looks its links up again, a receipt from an order does not (a
	// storekeeper may not read every list an order points at, and ERPNext does not ask them to), and
	// neither does what was paid at the market or a supplier's bill (their tax lines would come back).
	function mapped(method, more) {
		const args = Object.assign({ method: method }, more);
		if (!AS_MADE.includes(method)) args.run_link_triggers = true;
		return args;
	}

	// Before it submits, ERPNext asks "Permanently Submit <number>?". A person who pressed a button
	// named by what it brings about is asked in that button's words instead. Only the question is
	// ours: the checks before it and everything after the yes are ERPNext's own `savesubmit`, and its
	// question is given back as soon as that one call has asked. The store app's line over an order's
	// forms asks the same way (store_guided_orders.js).
	function submitAsking(frm, frappe, label) {
		const ask = frappe && frappe.confirm;
		if (!label || typeof ask !== "function") return frm.savesubmit();
		const question = t("{0}? After this, {1} {2} cannot be changed, only cancelled.", [esc(label), esc(t(frm.doctype || "")), esc(frm.docname || "")]);
		frappe.confirm = function (message, yes, no) {
			frappe.confirm = ask;
			return ask.call(frappe, question, yes, no);
		};
		try {
			return frm.savesubmit();
		} finally {
			frappe.confirm = ask;
		}
	}

	return {
		REQUEST: REQUEST,
		submitAsking: submitAsking,
		actionAttrs: actionAttrs,
		buyingHtml: buyingHtml,
		esc: esc,
		homeHtml: homeHtml,
		listen: listen,
		load: load,
		mapped: mapped,
		marketHtml: marketHtml,
		muted: muted,
		nextHtml: nextHtml,
		openFresh: openFresh,
		pageHtml: pageHtml,
		queueHtml: queueHtml,
		requestHtml: requestHtml,
		rowHtml: rowHtml,
		shows: shows,
		startHtml: startHtml,
		stepHtml: stepHtml,
		strip: strip,
		t: t,
		toRoute: toRoute,
	};
});
