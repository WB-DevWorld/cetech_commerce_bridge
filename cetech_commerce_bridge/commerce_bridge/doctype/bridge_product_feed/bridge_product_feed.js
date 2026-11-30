// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one product feed: a line that says what the last file was found to be, and the
// button that makes the file. `describe` and `summary` decide the words and touch no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeProductFeed = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Product Feed", {
			setup(frm) {
				frm.set_query("price_list", api.price_list_query);
			},
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHOD = "cetech_commerce_bridge.google_feed.feed.make_feed_file";

	const TEXT = {
		"Not Made Yet":
			"No file has been made yet. Make the file puts the approved listings of this sales surface into a file in Google's format, to download. Nothing is sent to Google.",
		"Passes Google's Rules":
			"The last file passes Google's format rules as this site checks them. Download it under Download. Google itself has not been asked, and nothing was sent.",
		"Has Problems":
			"The last file has problems: Google would refuse items in it as they are, or it holds no product. The lines below say what to change, or why a listing was left out. The file was saved all the same and can be downloaded under Download.",
	};

	const COLOUR = { "Not Made Yet": "blue", "Passes Google's Rules": "green", "Has Problems": "orange" };

	function describe(doc, canMake) {
		const result = (doc && doc.check_result) || "Not Made Yet";
		return {
			text: TEXT[result] || "",
			colour: COLOUR[result] || "gray",
			buttons: canMake && doc && !doc.__unsaved && !doc.__islocal ? ["make"] : [],
		};
	}

	function count(number, one, many) {
		return `${number} ${number === 1 ? one : many}`;
	}

	// What the server counted, in words that agree with their numbers.
	function summary(result) {
		const parts = [count(result.items_in, "item is in the file", "items are in the file")];
		if (result.items_with_problems) {
			parts.push(count(result.items_with_problems, "has problems", "have problems"));
		}
		parts.push(count(result.items_left_out, "listing was left out", "listings were left out"));
		return parts.join(", ") + ".";
	}

	function canMake(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	function price_list_query() {
		return { filters: { selling: 1, enabled: 1 } };
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		if (frm.is_new()) {
			return;
		}
		const view = describe(frm.doc, canMake(frappe));
		frm.set_intro(translate(view.text), view.colour);
		if (view.buttons.includes("make")) {
			frm.add_custom_button(translate("Make the file"), function () {
				frappe.call({
					method: METHOD,
					args: { feed: frm.doc.name },
					freeze: true,
					freeze_message: translate("Making the file. Nothing is sent anywhere."),
					callback(r) {
						frm.reload_doc();
						if (r.message) {
							frappe.show_alert({
								message: translate(summary(r.message)),
								indicator: r.message.check_result === "Passes Google's Rules" ? "green" : "orange",
							});
						}
					},
				});
			});
		}
	}

	function translate(text) {
		const fn = globalThis.__;
		return typeof fn === "function" ? fn(text) : text;
	}

	return { METHOD, TEXT, COLOUR, describe, summary, count, price_list_query, mount };
});
