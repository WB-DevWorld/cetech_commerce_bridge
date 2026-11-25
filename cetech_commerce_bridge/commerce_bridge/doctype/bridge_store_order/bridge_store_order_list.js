// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The list of store orders: Dealt With by Hand for many ticked orders at once, with one note, for a
// Sales Manager or System Manager. An order ticked that does not wait for a person is left as it
// was and counted. `offered`, `tooMany` and `summary` decide what is shown and touch no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeStoreOrderList = api;
	if (root.frappe && root.frappe.listview_settings) {
		root.frappe.listview_settings["Bridge Store Order"] = {
			onload(listview) {
				api.mount(listview);
			},
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const DEAL_WITH_MANY = "cetech_commerce_bridge.woocommerce.orders.deal_with_many";
	// The same number as MOST_DEALT_WITH_AT_ONCE in woocommerce/orders.py, which refuses more.
	const MOST_AT_ONCE = 500;
	const ROLES = ["Sales Manager", "System Manager"];

	function offered(user, roles) {
		return user === "Administrator" || (roles || []).some((role) => ROLES.includes(role));
	}

	function tooMany(count) {
		if (count <= MOST_AT_ONCE) {
			return null;
		}
		return translate(
			"{0} store orders are ticked. At most {1} can be marked at once: tick fewer, and mark the rest after.",
			[count, MOST_AT_ONCE]
		);
	}

	function asking(count) {
		if (count === 1) {
			return translate("This note goes on the store order ticked. If it does not wait for a person, it is left as it was.");
		}
		return translate(
			"This note goes on the {0} store orders ticked. Any that do not wait for a person are left as they were.",
			[count]
		);
	}

	function summary(counts) {
		return translate(
			"Marked as dealt with: {0}. Left as they were, because they did not wait for a person: {1}.",
			[(counts && counts.marked) || 0, (counts && counts.skipped) || 0]
		);
	}

	function mount(listview) {
		if (!offered(frappe.session.user, frappe.user_roles)) {
			return;
		}
		listview.page.add_actions_menu_item(translate("Dealt With by Hand"), function () {
			run(listview);
		});
	}

	function run(listview) {
		const names = listview.get_checked_items(true);
		if (!names.length) {
			frappe.msgprint(translate("Tick the store orders first."));
			return;
		}
		const refusal = tooMany(names.length);
		if (refusal) {
			frappe.msgprint(refusal);
			return;
		}
		frappe.prompt(
			[
				{
					fieldname: "note",
					fieldtype: "Small Text",
					label: translate("What did you do?"),
					description: asking(names.length),
					reqd: 1,
				},
			],
			function (values) {
				frappe.call({
					method: DEAL_WITH_MANY,
					args: { names: names, note: values.note },
					freeze: true,
					callback: function (r) {
						frappe.msgprint({
							title: translate("Dealt With by Hand"),
							message: summary(r.message),
							indicator: "green",
						});
						listview.clear_checked_items();
						listview.refresh();
					},
				});
			},
			translate("Dealt With by Hand")
		);
	}

	function translate(text, args) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text, args);
		}
		return text.replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		DEAL_WITH_MANY: DEAL_WITH_MANY,
		MOST_AT_ONCE: MOST_AT_ONCE,
		offered: offered,
		tooMany: tooMany,
		asking: asking,
		summary: summary,
		mount: mount,
	};
});
