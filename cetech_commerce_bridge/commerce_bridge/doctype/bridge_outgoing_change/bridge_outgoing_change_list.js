// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The send list: each line shows its status in the colour the page of the change uses. After an
// outage, a PIM Manager ticks the changes that stopped (filter by Store and Status first) and sends
// them again together, with Actions, Try again now. `offered`, `tooMany` and `summary` touch no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.listview_settings) {
		root.frappe.listview_settings["Bridge Outgoing Change"] = {
			add_fields: ["status", "held_for", "id_problem", "nothing_told"],
			get_indicator: api.indicator,
			onload(listview) {
				api.mount(listview);
			},
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const TRY_AGAIN_MANY = "cetech_commerce_bridge.sending.outbox.try_again_many";
	// The same number as MOST_AT_ONCE in sending/outbox.py, which refuses more.
	const MOST_AT_ONCE = 500;
	const ROLES = ["PIM Manager", "System Manager"];

	const COLOUR = {
		Waiting: "blue",
		Sending: "blue",
		Sent: "green",
		"Will Retry": "orange",
		"Needs Attention": "red",
		"Not Confirmed": "red",
		Replaced: "gray",
		Cancelled: "gray",
	};

	function indicator(doc) {
		if (doc.status === "Sent" && doc.id_problem) {
			// It reached the store, but a person has to look at the store's reference.
			return [translate("Sent, Reference Problem"), "orange", "status,=,Sent"];
		}
		if (doc.status === "Sent" && doc.nothing_told) {
			// Closed, but the store was told nothing: calling that Sent would send somebody looking for it there.
			return [translate("Nothing to Send"), "gray", "status,=,Sent"];
		}
		return [translate(doc.status), COLOUR[doc.status] || "gray", "status,=," + doc.status];
	}

	function offered(user, roles) {
		return user === "Administrator" || (roles || []).some((role) => ROLES.includes(role));
	}

	function tooMany(count) {
		if (count <= MOST_AT_ONCE) {
			return null;
		}
		return translate("{0} changes are ticked. At most {1} can be sent again at once: tick fewer, and send the rest after.", [
			count,
			MOST_AT_ONCE,
		]);
	}

	function summary(counts) {
		return translate(
			"To be sent again: {0}. Left as they were: {1}. Only a change that is Needs Attention or Will Retry is sent again. One that is Not Confirmed may already be at the store: open it and say whether it arrived.",
			[(counts && counts.again) || 0, (counts && counts.skipped) || 0]
		);
	}

	function mount(listview) {
		if (!offered(frappe.session.user, frappe.user_roles)) {
			return;
		}
		listview.page.add_actions_menu_item(translate("Try again now"), function () {
			run(listview);
		});
	}

	function run(listview) {
		const names = listview.get_checked_items(true);
		if (!names.length) {
			frappe.msgprint(translate("Tick the changes first."));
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
					label: translate("Note"),
					description: translate("What was put right, for whoever reads it later. The note goes on each change sent again."),
				},
			],
			function (values) {
				frappe.call({
					method: TRY_AGAIN_MANY,
					args: { names: names, note: values.note },
					freeze: true,
					callback: function (r) {
						frappe.msgprint({ title: translate("Try again now"), message: summary(r.message), indicator: "blue" });
						listview.clear_checked_items();
						listview.refresh();
					},
				});
			},
			translate("Try again now"),
			translate("Try again now")
		);
	}

	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		TRY_AGAIN_MANY: TRY_AGAIN_MANY,
		MOST_AT_ONCE: MOST_AT_ONCE,
		COLOUR: COLOUR,
		indicator: indicator,
		offered: offered,
		tooMany: tooMany,
		summary: summary,
		mount: mount,
	};
});
