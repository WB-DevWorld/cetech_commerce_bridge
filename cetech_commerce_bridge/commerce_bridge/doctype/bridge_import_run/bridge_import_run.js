// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one import run: where it stands, a way to stop it, and the way to what it found.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeImportRun = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Import Run", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const STOP = "cetech_commerce_bridge.woocommerce.catalogue_import.stop_import";

	const TEXT = {
		Waiting: "This import starts in a moment. Load the page again to follow it.",
		Running:
			"Reading the store now, page by page. The numbers below grow as it goes; load the page again to follow it. Nothing is changed at the store, in the PIM or in ERPNext.",
		Finished:
			"Every product and variation was read. Open the store products to see each one, how it matched, and what to tidy.",
		Stopped: "A PIM Manager stopped this import. What it had read is kept.",
		Failed: "This import did not read everything. Error says why. What was read before is kept.",
	};

	const COLOUR = { Waiting: "blue", Running: "blue", Finished: "green", Stopped: "gray", Failed: "red" };

	function describe(doc, canStop) {
		const status = (doc && doc.status) || "Waiting";
		const buttons = ["products"];
		if (canStop && (status === "Waiting" || status === "Running") && !(doc && doc.stop_requested)) {
			buttons.unshift("stop");
		}
		return { text: TEXT[status] || "", colour: COLOUR[status] || "gray", buttons: buttons };
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const canStop =
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager");
		const view = describe(frm.doc, canStop);
		frm.set_intro(translate(view.text), view.colour);
		if (view.buttons.includes("stop")) {
			frm.add_custom_button(translate("Stop this import"), function () {
				frappe.call({ method: STOP, args: { run: frm.doc.name }, callback: () => frm.reload_doc() });
			});
		}
		frm.add_custom_button(translate("Store products"), function () {
			frappe.set_route("List", "Bridge Store Product", { external_instance: frm.doc.external_instance });
		});
	}

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return { STOP: STOP, TEXT: TEXT, COLOUR: COLOUR, describe: describe, mount: mount };
});
