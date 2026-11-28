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
			onload(frm) {
				api.quiet_key_fields(frm);
			},
			refresh(frm) {
				api.quiet_key_fields(frm);
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHOD = "cetech_commerce_bridge.woocommerce.connection.test_connection";
	const IMPORT = "cetech_commerce_bridge.woocommerce.catalogue_import.start_import";
	const CHECK_AGAIN = "cetech_commerce_bridge.woocommerce.catalogue_import.check_again";
	const TAKE_IN = "cetech_commerce_bridge.woocommerce.take_in_imported.start_take_in";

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
			buttons:
				canTest && doc && !doc.__unsaved
					? result === "Works"
						? ["test", "import", "check_again"]
						: ["test", "check_again"]
					: [],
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
		add_check_again(frm, view);
		add_intake(frm, view);
		if (view.buttons.includes("import")) {
			frm.add_custom_button(translate("Bring in products (read only)"), function () {
				frappe.confirm(
					translate(
						"Read every product and variation of this store into the holding list, and match each to the PIM? Nothing is changed at the store, in the PIM or in ERPNext. It runs in the background and can take some minutes."
					),
					function () {
						frappe.call({
							method: IMPORT,
							args: { store: frm.doc.external_instance },
							freeze: true,
							callback(r) {
								if (r.message) {
									frappe.set_route("Form", "Bridge Import Run", r.message);
								}
							},
						});
					}
				);
			}, translate("Bringing in"));
		}
	}

	function add_check_again(frm, view) {
		if (!view.buttons.includes("check_again")) {
			return;
		}
		const frappe = globalThis.frappe;
		frm.add_custom_button(translate("Check the products again"), function () {
			frappe.confirm(
				translate(
					"Match every product already brought in from this store to the PIM again, and list again what to tidy? Nothing is asked of the store. It runs in the background."
				),
				function () {
					frappe.call({
						method: CHECK_AGAIN,
						args: { store: frm.doc.external_instance },
						callback() {
							frappe.show_alert({ message: translate("Checking again in the background."), indicator: "blue" });
						},
					});
				}
			);
		}, translate("Bringing in"));
	}

	function add_intake(frm, view) {
		if (!view.buttons.includes("check_again")) {
			return;
		}
		const frappe = globalThis.frappe;
		const store = frm.doc.external_instance;
		frm.add_custom_button(
			translate("Update the map"),
			function () {
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.intake.update_map",
					args: { store: store },
					freeze: true,
					callback(r) {
						const c = r.message || {};
						frappe.show_alert({
							message: translate("Map updated: {0} new lines, {1} suggested.").replace("{0}", c.new || 0).replace("{1}", c.suggested || 0),
							indicator: "green",
						});
						frappe.set_route("List", "Bridge Map Line", { external_instance: store });
					},
				});
			},
			translate("Bringing in")
		);
		frm.add_custom_button(
			translate("Take in as imported"),
			function () {
				frappe.prompt(
					[
						{
							fieldname: "intro",
							fieldtype: "HTML",
							options:
								"<p>" +
								translate(
									"Every product of this store's holding list becomes a draft product in the PIM, with the store's name, text, pictures, brand and choices, marked Imported, not yet refined. Each item is linked to the ERPNext Item that already has its code at the store; where there is none, the PIM makes it. Only lines of The Map a person confirmed are used. What cannot be read is listed in Intake Exceptions. It runs in the background, a batch at a time, and each batch can be undone. Nothing is changed at the store."
								) +
								"</p>",
						},
						{
							fieldname: "with_pictures",
							fieldtype: "Check",
							default: 1,
							label: translate("Take the pictures in too"),
							description: translate("Read from the store's own picture addresses. Without them the run is quicker and the products come in without pictures."),
						},
					],
					function (values) {
						frappe.call({
							method: TAKE_IN,
							args: { store: store, with_pictures: values.with_pictures ? 1 : 0 },
							freeze: true,
							callback(r) {
								if (r.message) {
									frappe.set_route("Form", "Bridge Take-In Run", r.message);
								}
							},
						});
					},
					translate("Take in as imported"),
					translate("Start")
				);
			},
			translate("Bringing in")
		);
		frm.add_custom_button(
			translate("Compare with the store now"),
			function () {
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.comparison.compare_now",
					args: { store: store },
					callback(r) {
						if (r.message) {
							frappe.set_route("Form", "Bridge Import Run", r.message);
						}
					},
				});
			},
			translate("Bringing in")
		);
		// Orders are a Sales Manager's: a PIM Manager is not offered what the server would refuse.
		if (frappe.user.has_role("System Manager") || frappe.user.has_role("Sales Manager")) {
			frm.add_custom_button(
				translate("Bring in orders (read only)"),
				function () {
					frappe.confirm(
						translate(
							"Read this store's orders into Store Orders? It reads only, but it brings in the customers' names, emails, phones and addresses."
						),
						function () {
							frappe.call({
								method: "cetech_commerce_bridge.woocommerce.orders.bring_in_orders",
								args: { store: store },
								callback() {
									frappe.show_alert({ message: translate("Reading orders in the background."), indicator: "blue" });
								},
							});
						}
					);
				},
				translate("Orders")
			);
			frm.add_custom_button(
				translate("Make draft Sales Orders"),
				function () {
					frappe.call({
						method: "cetech_commerce_bridge.woocommerce.orders.make_sales_orders",
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frappe.msgprint({
									title: translate("Store orders"),
									message: translate(
										"Draft Sales Orders made: {0}. Waiting for a person: {1}. Not paid yet: {2}. Left as Store Orders, placed before {3}: {4}. Nothing was submitted.",
										[
											r.message["Made"],
											r.message["Needs a Person"],
											r.message["Waiting"],
											frappe.datetime.str_to_user(frm.doc.drafts_from),
											r.message["older"] || 0,
										]
									),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Orders")
			);
		}
		if (frm.doc.send_stock) {
			frm.add_custom_button(
				translate("Send stock figures now"),
				function () {
					frappe.call({
						method: "cetech_commerce_bridge.woocommerce.stock.send_stock_now",
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: translate("{0} figures put on the send list.", [r.message.listed]),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		if (frm.doc.send_prices) {
			frm.add_custom_button(
				translate("Send prices now"),
				function () {
					frappe.call({
						method: "cetech_commerce_bridge.woocommerce.prices.send_prices_now",
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: translate("{0} prices put on the send list.", [r.message.listed]),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		frm.add_custom_button(
			translate("Suggest matches"),
			function () {
				frappe.call({
					method: "cetech_commerce_bridge.woocommerce.intake.suggest_matches",
					args: { store: store },
					callback() {
						frappe.show_alert({ message: translate("Suggesting in the background."), indicator: "blue" });
					},
				});
			},
			translate("Bringing in")
		);
	}

	// A store's key is not a login password. Frappe's strength meter would send what is typed
	// to the server to rate it, and call a key "Excellent" or "Weak". Neither is wanted here.
	const KEY_FIELDS = ["consumer_key", "consumer_secret"];

	function quiet_key_fields(frm) {
		KEY_FIELDS.forEach(function (name) {
			const control = frm.fields_dict && frm.fields_dict[name];
			if (control && typeof control.disable_password_checks === "function") {
				control.disable_password_checks();
				if (control.indicator) {
					control.indicator.addClass("hidden");
				}
			}
		});
	}

	function translate(text) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text);
		}
		return text;
	}

	return {
		METHOD: METHOD,
		IMPORT: IMPORT,
		CHECK_AGAIN: CHECK_AGAIN,
		TAKE_IN: TAKE_IN,
		TEXT: TEXT,
		COLOUR: COLOUR,
		KEY_FIELDS: KEY_FIELDS,
		describe: describe,
		mount: mount,
		quiet_key_fields: quiet_key_fields,
	};
});
