// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one store connection: a line that says whether it was tested and how it went,
// and the button that tests it. `describe` decides both and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeStoreConnection = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Connection", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHOD = "cetech_commerce_bridge.woocommerce.connection.test_connection";

	const TEXT = {
		"Not Tested":
			"This connection has not been tried with the key it holds. Use Test the connection. The test only reads from the store.",
		Works: "The last test reached the store and the store accepted the key. The test only read from the store.",
		Refused:
			"The last test reached the store, but the store said no. What the Store Said gives the reason. A new key is entered by a System Manager.",
		"Could Not Reach":
			"The last test did not reach the store. Check the address on the store's External Instance, and that the store is up.",
	};

	const COLOUR = { "Not Tested": "blue", Works: "green", Refused: "red", "Could Not Reach": "orange" };

	function describe(doc, canTest) {
		const result = (doc && doc.last_test_result) || "Not Tested";
		return {
			text: TEXT[result] || "",
			colour: COLOUR[result] || "gray",
			buttons: canTest && doc && !doc.__unsaved ? ["test"] : [],
		};
	}

	function canTest(frappe) {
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
		const view = describe(frm.doc, canTest(frappe));
		frm.set_intro(translate(view.text), view.colour);
		if (view.buttons.includes("test")) {
			frm.add_custom_button(translate("Test the connection"), function () {
				frappe.call({
					method: METHOD,
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: translate("Asking the store..."),
					callback() {
						frm.reload_doc();
					},
				});
			});
		}
	}

	function translate(text) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text);
		}
		return text;
	}

	return { METHOD: METHOD, TEXT: TEXT, COLOUR: COLOUR, describe: describe, mount: mount };
});
