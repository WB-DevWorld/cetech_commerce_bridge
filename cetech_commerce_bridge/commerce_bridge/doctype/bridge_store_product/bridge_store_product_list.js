// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The holding list of a store's products: each line in the colour of how it matched, and the
// bulk steps of the intake. Choose lines, then Actions: confirm their suggested PIM products,
// or leave them for later. At most 200 at a time; each step is an intake batch that can be undone.
// `asking` and `done` say it in words and touch no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeStoreProductList = api;
	if (root.frappe && root.frappe.listview_settings) {
		root.frappe.listview_settings["Bridge Store Product"] = {
			add_fields: ["match_status", "gone_from_store", "suggestion", "intake_state"],
			get_indicator: api.indicator,
			onload(listview) {
				api.mount(listview);
			},
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHODS = {
		confirm: "cetech_commerce_bridge.woocommerce.intake.confirm_matches",
		take_in: "cetech_commerce_bridge.woocommerce.take_in.take_in_as_new",
		later: "cetech_commerce_bridge.woocommerce.intake.leave_for_later",
	};

	// What each step asks before it runs.
	const QUESTION = {
		confirm: "Confirm the suggested PIM product",
		take_in: "Make a new PIM product, with its items and their ERPNext Items,",
		later: "Leave for later",
	};

	// What each step says once it has run: for one store product, and for several.
	const DONE = {
		confirm: ["1 store product matched.", "{0} store products matched."],
		take_in: ["1 store product taken in as new.", "{0} store products taken in as new."],
		later: ["1 store product left for later.", "{0} store products left for later."],
	};

	function indicator(doc) {
		if (doc.gone_from_store) {
			return [translate("Gone From the Store"), "gray", "gone_from_store,=,1"];
		}
		if (doc.intake_state === "Matched by a Person") {
			return [translate("Matched by a Person"), "green", "intake_state,=,Matched by a Person"];
		}
		if (doc.intake_state === "Taken In as New") {
			return [translate("Taken In as New"), "green", "intake_state,=,Taken In as New"];
		}
		if (doc.intake_state === "Taken In as Imported") {
			return [__("Taken In as Imported"), "green", "intake_state,=,Taken In as Imported"];
		}
		if (doc.intake_state === "Left for Later") {
			return [translate("Left for Later"), "gray", "intake_state,=,Left for Later"];
		}
		const colour = { "Same Product": "green", "Possibly the Same": "orange", "New to the PIM": "blue" };
		if (doc.suggestion) {
			return [translate(doc.suggestion), colour[doc.suggestion] || "gray", "suggestion,=," + doc.suggestion];
		}
		return [translate(doc.match_status), "gray", "match_status,=," + doc.match_status];
	}

	function asking(step, count) {
		const label = translate(QUESTION[step]);
		if (count === 1) {
			return translate("{0} for the store product ticked? It is one intake batch, and it can be undone.", [label]);
		}
		return translate("{0} for the {1} store products ticked? It is one intake batch, and it can be undone.", [label, count]);
	}

	// No batch code on screen (the walk saw "1 matched in batch 9mb0diavoa."): the batch is reached
	// by a link in words, which opens it with Undo this batch.
	function done(step, count) {
		const [one, many] = DONE[step];
		return count === 1 ? translate(one) : translate(many, [count]);
	}

	const BATCH_LINK = "Open its intake batch, to see it or undo it.";

	function mount(listview) {
		const frappe = globalThis.frappe;
		const run = (step) => {
			const names = listview.get_checked_items(true);
			if (!names.length) {
				frappe.msgprint(translate("Tick the store products first."));
				return;
			}
			frappe.confirm(asking(step, names.length), () =>
				frappe.call({
					method: METHODS[step],
					args: { names: names },
					freeze: true,
					callback(r) {
						const link = r.message
							? ` <a href="/desk/bridge-intake-batch/${encodeURIComponent(r.message)}">${translate(BATCH_LINK)}</a>`
							: "";
						frappe.show_alert({ message: done(step, names.length) + link, indicator: "green" }, 15);
						listview.refresh();
					},
				})
			);
		};
		listview.page.add_actions_menu_item(translate("Confirm suggested matches"), () => run("confirm"));
		listview.page.add_actions_menu_item(translate("Take in as new"), () => run("take_in"));
		listview.page.add_actions_menu_item(translate("Leave for later"), () => run("later"));
	}

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return { METHODS: METHODS, BATCH_LINK: BATCH_LINK, indicator: indicator, asking: asking, done: done, mount: mount };
});
