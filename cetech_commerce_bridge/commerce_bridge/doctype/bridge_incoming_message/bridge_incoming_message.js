// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one incoming message: a line that says where it stands and what, if anything,
// a PIM Manager has to do, and the buttons for that. `describe` decides both and touches no
// screen, so it can be tested without a browser.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeIncomingMessage = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Incoming Message", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHODS = {
		try_again: "cetech_commerce_bridge.receiving.inbox.try_again",
		set_aside: "cetech_commerce_bridge.receiving.inbox.set_aside",
	};

	const HELD = {
		"Nothing Handles This Kind Yet":
			"This message is kept, but the part of the store app that acts on this kind of message is not installed yet. It waits here until it is. Nothing is needed from you.",
		"Store Switched Off":
			"This store, or the system it belongs to, is switched off. The message waits until a PIM Manager ticks Enabled on the store's External Instance and on its External System.",
		"An Earlier Message Is Not Finished":
			"An earlier message about the same thing has not been dealt with, and this one comes after it. Find the earlier one in the list: it may be waiting for a decision.",
	};

	const TEXT = {
		Received: "This message is kept and waits its turn. It is usually dealt with within a minute or two.",
		"Being Handled": "This message is being dealt with at this moment. Load the page again in a minute.",
		Handled: "This message has been dealt with. What Was Done says how. Nothing more is needed.",
		"Will Retry":
			"The last attempt to deal with this message failed, and nothing of it was kept. The next attempt is made after the time under Next Attempt After. To try sooner, use Try again now.",
		"Needs Attention":
			"This message has stopped: dealing with it failed as often as allowed, or it cannot be acted on as it is. Read Last Error. When the cause is put right, use Try again now. If nothing should be done with it, use Set aside.",
		"Set Aside": "A PIM Manager decided to leave this message alone. The Note says why.",
	};

	const COLOUR = {
		Received: "blue",
		"Being Handled": "blue",
		Handled: "green",
		"Will Retry": "orange",
		"Needs Attention": "red",
		"Set Aside": "gray",
	};

	const BUTTONS = {
		Received: ["set_aside"],
		"Will Retry": ["try_again", "set_aside"],
		"Needs Attention": ["try_again", "set_aside"],
	};

	const LABEL = {
		try_again: "Try again now",
		set_aside: "Set aside",
	};

	function describe(doc, canDecide) {
		const status = (doc && doc.status) || "Received";
		let text = TEXT[status] || "";
		if (status === "Received" && doc && doc.held_for && HELD[doc.held_for]) {
			text = HELD[doc.held_for];
		}
		return {
			text: text,
			colour: COLOUR[status] || "gray",
			buttons: canDecide ? (BUTTONS[status] || []).slice() : [],
		};
	}

	function canDecide(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		if (frm.is_new()) {
			return;
		}
		const view = describe(frm.doc, canDecide(frappe));
		if (view.text) {
			frm.set_intro(translate(view.text), view.colour);
		}
		view.buttons.forEach(function (key) {
			frm.add_custom_button(translate(LABEL[key]), function () {
				ACTIONS[key](frm);
			});
		});
	}

	function run(frm, method, args) {
		globalThis.frappe.call({
			method: method,
			args: Object.assign({ name: frm.doc.name }, args),
			freeze: true,
			callback() {
				frm.reload_doc();
			},
		});
	}

	const ACTIONS = {
		try_again(frm) {
			run(frm, METHODS.try_again, {});
		},
		set_aside(frm) {
			globalThis.frappe.prompt(
				[
					{
						fieldname: "note",
						fieldtype: "Small Text",
						label: "Note",
						reqd: 1,
						description: "Why nothing should be done with this message, for whoever reads it later.",
					},
				],
				function (values) {
					run(frm, METHODS.set_aside, { note: values.note });
				},
				translate("Set aside"),
				translate("Set aside")
			);
		},
	};

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		METHODS: METHODS,
		HELD: HELD,
		TEXT: TEXT,
		COLOUR: COLOUR,
		LABEL: LABEL,
		describe: describe,
		mount: mount,
	};
});
