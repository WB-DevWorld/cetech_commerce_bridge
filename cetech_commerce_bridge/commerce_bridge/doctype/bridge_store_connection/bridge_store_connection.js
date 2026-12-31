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
			setup(frm) {
				api.set_queries(frm);
			},
			onload(frm) {
				api.quiet_key_fields(frm);
			},
			refresh(frm) {
				api.quiet_key_fields(frm);
				api.mount(frm);
			},
		});
		root.frappe.ui.form.on("Bridge B2BKing Group", {
			b2bking_groups_add(frm, cdt, cdn) {
				return api.empty_new_group_row(cdt, cdn);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const METHOD = "cetech_commerce_bridge.woocommerce.connection.test_connection";
	const IMPORT = "cetech_commerce_bridge.woocommerce.catalogue_import.start_import";
	const CHECK_AGAIN = "cetech_commerce_bridge.woocommerce.catalogue_import.check_again";
	const STOP_NOW = "cetech_commerce_bridge.woocommerce.stops.stop_now";
	const LOOK_AT_ARRIVALS = "cetech_commerce_bridge.woocommerce.arrivals.look_now";
	const TAKE_IN = "cetech_commerce_bridge.woocommerce.take_in_imported.start_take_in";

	// A Medusa store (Kind of Store `medusa`) has a folder of its own on the server. Its page offers
	// the test, the orders and the stock figures; what is WooCommerce's alone (bringing products in,
	// the map, prices) is not offered for it.
	const MEDUSA = {
		test: "cetech_commerce_bridge.medusa.connection.test_connection",
		bring_in_orders: "cetech_commerce_bridge.medusa.orders.bring_in_orders",
		make_sales_orders: "cetech_commerce_bridge.medusa.orders.make_sales_orders",
		send_stock_now: "cetech_commerce_bridge.medusa.stock.send_stock_now",
		send_products_now: "cetech_commerce_bridge.medusa.products.send_products_now",
		send_tax_lines_now: "cetech_commerce_bridge.medusa.tax_lines.send_tax_lines_now",
		send_delivery_settings_now: "cetech_commerce_bridge.medusa.delivery_settings.send_now",
		compare_now: "cetech_commerce_bridge.medusa.comparison.compare_now",
	};
	const WOOCOMMERCE = {
		test: METHOD,
		bring_in_orders: "cetech_commerce_bridge.woocommerce.orders.bring_in_orders",
		make_sales_orders: "cetech_commerce_bridge.woocommerce.orders.make_sales_orders",
		send_stock_now: "cetech_commerce_bridge.woocommerce.stock.send_stock_now",
	};

	function is_medusa(doc) {
		return Boolean(doc && doc.store_kind === "medusa");
	}

	function methods_for(doc) {
		return is_medusa(doc) ? MEDUSA : WOOCOMMERCE;
	}

	const TEXT = {
		"Not Tested":
			"This connection has not been tried with the key it holds. Use Test the connection. The test only reads from the store.",
		"No Key":
			"No key has been entered for this store yet, so the last test asked the store nothing. A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection.",
		Works: "The last test reached the store and the store accepted the key. The test only read from the store.",
		Refused:
			"The last test reached the store, but the store said no. What the Store Said gives the reason. A new key is entered by a System Manager.",
		"Could Not Reach":
			"The last test did not reach the store. Check the address on the store's External Instance, and that the store is up.",
	};

	const COLOUR = { "Not Tested": "blue", "No Key": "orange", Works: "green", Refused: "red", "Could Not Reach": "orange" };

	// Not tested, and no key held: said plainly, with what to do (the re-run of 4 Dec 2026).
	const NO_KEY_YET =
		"No key has been entered for this store yet, so the connection has not been tested. A System Manager enters the store's key under The Store's Key on the Store Connection and saves, then presses Test the connection. The test only reads from the store.";

	// The question before Take in as imported. Only products the shop has published are taken in;
	// the others are held back under the kind Not Published at the Store (`take_in_imported.py`).
	const TAKE_IN_QUESTION =
		"Every product of this store's holding list that is published at the store becomes a draft product in the PIM, with the store's name, text, pictures, brand and choices, marked Imported, not yet refined. A product not published there, such as one pending review or a draft, is held back and listed in Intake Exceptions as Not Published at the Store; the line there says what to do. Each item is linked to the ERPNext Item that already has its code at the store; where there is none, the PIM makes it. Only lines of The Map a person confirmed are used. What cannot be read is listed in Intake Exceptions. It runs in the background, a batch at a time, and each batch can be undone. Run it again later: a product taken in before is not made twice, and a change at the store since then is listed in Intake Exceptions, not copied. Nothing is changed at the store.";

	// The server's own refusal of Bring in orders without a day (`orders.no_day_words`), word for word.
	const NO_ORDER_DAY =
		"No orders were read: no day is chosen in Only Orders Placed From on the Store Connection. The store app reads only the orders placed from that day, so that the store's older orders and their customers' details are not brought in. A System Manager chooses the day under Orders on the Store Connection and saves, then presses Bring in orders (read only).";

	// The page knows the saved connection has no day: the box is empty and nothing is unsaved. With
	// unsaved changes the saved day is not known here, so the question is asked and the server decides.
	function order_day_missing(frm) {
		const unsaved = typeof frm.is_dirty === "function" ? frm.is_dirty() : Boolean(frm.doc && frm.doc.__unsaved);
		return !(frm.doc && frm.doc.drafts_from) && !unsaved;
	}

	function describe(doc, canTest) {
		const result = (doc && doc.last_test_result) || "Not Tested";
		// The page is told by the server whether a key is held; without word of it, nothing changes.
		const noKey = result === "Not Tested" && doc && doc.__onload && doc.__onload.key_held === false;
		const may = canTest && doc && !doc.__unsaved;
		let buttons = [];
		if (may && is_medusa(doc)) {
			buttons = ["test", "orders_and_stock"];
		} else if (may) {
			buttons = result === "Works" ? ["test", "import", "check_again"] : ["test", "check_again"];
		}
		return {
			text: noKey ? NO_KEY_YET : TEXT[result] || "",
			colour: noKey ? "orange" : COLOUR[result] || "gray",
			buttons: buttons,
		};
	}

	function canTest(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	// The boxes offer only what the save accepts: selling price lists, and Customer Groups a
	// customer can be in, not the headings of the tree (the re-run of 4 Dec 2026, W.8 and W.9: the
	// box offered Sheets Buying, which the save then refused).
	const QUERIES = {
		store_price_list: { selling: 1, enabled: 1 },
		sale_price_list: { selling: 1, enabled: 1 },
		order_price_list: { selling: 1, enabled: 1 },
		fee_item: { is_stock_item: 0, is_sales_item: 1, disabled: 0, has_variants: 0 },
	};
	const GROUP_QUERIES = {
		price_list: { selling: 1, enabled: 1 },
		customer_group: { is_group: 0 },
	};

	function set_queries(frm) {
		Object.keys(QUERIES).forEach(function (fieldname) {
			frm.set_query(fieldname, function () {
				return { filters: QUERIES[fieldname] };
			});
		});
		Object.keys(GROUP_QUERIES).forEach(function (fieldname) {
			frm.set_query(fieldname, "b2bking_groups", function () {
				return { filters: GROUP_QUERIES[fieldname] };
			});
		});
		// Units as ERPNext's own forms offer them. One that the Item of the row does not have is refused
		// when the form is saved, and the refusal names those it has.
		frm.set_query("unit", "shop_numbers", function (doc, cdt, cdn) {
			const row = (doc.shop_numbers || []).find((line) => line.name === cdn) || {};
			return {
				query: "erpnext.controllers.queries.get_item_uom_query",
				filters: { item_code: row.item || "" },
			};
		});
	}

	// A row added by hand to B2BKing Groups starts with no Customer Group and no price list: Frappe's
	// page fills a new row's empty boxes from the site's defaults and the person's own (Selling
	// Settings' Default Customer Group, Individual on the pilot), and only a person pairs a group.
	// The server leaves them as they come too (`bridge_b2bking_group.py`).
	// Emptied with frappe.model.set_value, which also redraws both boxes. Add row (and Insert Below,
	// Insert Above, Duplicate) draws the row and opens its editor before this runs, so emptying the
	// row alone left the editor and the row showing Individual over an empty box (on-screen check
	// of 0.13.3).
	const GROUP_BOXES_LEFT_EMPTY = ["customer_group", "price_list"];

	function empty_new_group_row(cdt, cdn) {
		const frappe = globalThis.frappe;
		const row = frappe.get_doc(cdt, cdn);
		if (!row) {
			return;
		}
		const filled = GROUP_BOXES_LEFT_EMPTY.filter((fieldname) => row[fieldname]);
		if (!filled.length) {
			return;
		}
		const empty = {};
		filled.forEach((fieldname) => (empty[fieldname] = null));
		return frappe.model.set_value(cdt, cdn, empty);
	}

	// For a reader who may not change the connection (a PIM Manager), the Market box says who
	// chooses it, in place of how to choose it (the re-run of 4 Dec 2026, M.10).
	const MARKET_FOR_READERS = "The market this store sells in. Only a System Manager chooses or changes it: ask one if it should change.";

	function say_who_chooses_the_market(frm) {
		if (!(frm.perm && frm.perm[0] && frm.perm[0].write) && typeof frm.set_df_property === "function") {
			frm.set_df_property("market", "description", translate(MARKET_FOR_READERS));
		}
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		if (frm.is_new()) {
			return;
		}
		say_who_chooses_the_market(frm);
		const view = describe(frm.doc, canTest(frappe));
		frm.set_intro(translate(view.text), view.colour);
		if (view.buttons.includes("test")) {
			frm.add_custom_button(translate("Test the connection"), function () {
				frappe.call({
					method: methods_for(frm.doc).test,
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
		if (view.buttons.includes("orders_and_stock")) {
			add_orders_and_stock(frm, frm.doc.external_instance);
		}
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
							message: mapWords(c),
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
							options: "<p>" + translate(TAKE_IN_QUESTION) + "</p>",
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
							return;
						}
						frappe.show_alert({
							message: translate(
								"Comparing its stock and prices in the background. Load this page again in a few minutes: What the Comparison Found says how it went, and the list Differences has a line for each."
							),
							indicator: "blue",
						});
					},
				});
			},
			translate("Bringing in")
		);
		add_orders_and_stock(frm, store);
		frm.add_custom_button(
			translate("Shop prices beside ERPNext's"),
			function () {
				frappe.set_route("query-report", "Shop Prices Beside ERPNext Prices", { store: store });
			},
			translate("Bringing in")
		);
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
									message: listedWords("prices", r.message.listed, takenBack(r.message)),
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

	// Orders and stock figures, for a store of either kind: each kind's own server methods.
	function add_orders_and_stock(frm, store) {
		const frappe = globalThis.frappe;
		const methods = methods_for(frm.doc);
		// Orders are a Sales Manager's: a PIM Manager is not offered what the server would refuse.
		if (frappe.user.has_role("System Manager") || frappe.user.has_role("Sales Manager")) {
			frm.add_custom_button(
				translate("Bring in orders (read only)"),
				function () {
					// With no day saved the server refuses (`orders.no_day_words`): say so at once, ask nothing.
					if (order_day_missing(frm)) {
						frappe.msgprint({ message: translate(NO_ORDER_DAY), indicator: "red" });
						return;
					}
					frappe.confirm(
						translate(
							"Read this store's orders into Store Orders? It reads only, but it brings in the customers' names, emails, phones and addresses."
						),
						function () {
							frappe.call({
								method: methods.bring_in_orders,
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
						method: methods.make_sales_orders,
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
		// New products that go on sale by themselves (woocommerce/arrivals.py).
		if (!is_medusa(frm.doc) && frm.doc.publish_arrivals) {
			frm.add_custom_button(
				translate("Look at new arrivals now"),
				function () {
					frappe.call({
						method: LOOK_AT_ARRIVALS,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frappe.show_alert(translate("Looked. What was found stands under New and Approved Products."));
								frm.reload_doc();
							}
						},
					});
				},
				translate("Sending")
			);
		}
		// Products the PIM keeps back (woocommerce/stops.py).
		if (!is_medusa(frm.doc) && frm.doc.take_off_stopped) {
			frm.add_custom_button(
				translate("Take stopped products off sale now"),
				function () {
					frappe.confirm(
						translate(
							"Take every product that the PIM keeps back off sale at this store, however many? Customers no longer see them. Nothing is deleted. To sell one again, publish it at the store."
						),
						function () {
							frappe.call({
								method: STOP_NOW,
								args: { store: store },
								freeze: true,
								callback(r) {
									if (r.message) {
										frm.reload_doc();
									}
								},
							});
						}
					);
				},
				translate("Sending")
			);
		}
		if (frm.doc.send_stock) {
			frm.add_custom_button(
				translate("Send stock figures now"),
				function () {
					frappe.call({
						method: methods.send_stock_now,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: listedWords("stock", r.message.listed),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		// Trade prices for business customers (24 Dec 2026, docs/TRADE_PRICES.md).
		if (is_medusa(frm.doc) && frm.doc.send_trade_prices) {
			frm.add_custom_button(
				translate("Send trade prices now"),
				function () {
					frappe.call({
						method: "cetech_commerce_bridge.medusa.trade_prices.send_trade_prices_now",
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: listedWords("trade_prices", r.message.listed),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		// Sale prices for everyone (24 Dec 2026, docs/MEDUSA.md).
		if (is_medusa(frm.doc) && frm.doc.send_sale_prices) {
			frm.add_custom_button(
				translate("Send sale prices now"),
				function () {
					frappe.call({
						method: "cetech_commerce_bridge.medusa.sale_prices.send_sale_prices_now",
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: listedWords("sale_prices", r.message.listed),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		// Each company's tax lines, from its ERPNext template (18 Dec 2026).
		if (is_medusa(frm.doc) && frm.doc.send_tax_lines) {
			frm.add_custom_button(
				translate("Send tax lines now"),
				function () {
					frappe.call({
						method: methods.send_tax_lines_now,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: listedWords("tax_lines", r.message.listed),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		// Each company's delivery days and times, worked out for each shop of the store (26 Dec 2026).
		if (is_medusa(frm.doc) && frm.doc.send_delivery_settings) {
			frm.add_custom_button(
				translate("Send delivery days and times now"),
				function () {
					frappe.call({
						method: methods.send_delivery_settings_now,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({
									message: listedWords("delivery_settings", r.message.listed),
									indicator: "blue",
								});
							}
						},
					});
				},
				translate("Sending")
			);
		}
		// What customers see at a Medusa store, held against what was sent (medusa/comparison.py).
		if (is_medusa(frm.doc)) {
			frm.add_custom_button(
				translate("Compare with the store now"),
				function () {
					frappe.call({
						method: methods.compare_now,
						args: { store: store },
						callback() {
							frappe.show_alert({
								message: translate(
									"Comparing in the background. Load this page again in a minute: What the Comparison Found says how it went, and the list Differences has a line for each."
								),
								indicator: "blue",
							});
						},
					});
				},
				translate("Sending")
			);
		}
		// A Medusa store's products, from the PIM's approved listings (18 Dec 2026).
		if (is_medusa(frm.doc) && frm.doc.send_products) {
			frm.add_custom_button(
				translate("Send products now"),
				function () {
					frappe.prompt(
						[
							{
								fieldname: "product",
								fieldtype: "Link",
								options: "PIM Product Model",
								label: translate("Only This Product"),
								description: translate("Leave this empty to work out every product listed for this store."),
							},
							{
								fieldname: "again",
								fieldtype: "Check",
								default: 0,
								label: translate("Send Even If Nothing Changed"),
								description: translate("Puts back what was sent before, when someone changed a price, a text or a sales channel at the store."),
							},
						],
						function (values) {
							frappe.call({
								method: methods.send_products_now,
								args: { store: store, product: values.product || null, again: values.again ? 1 : 0 },
								freeze: true,
								callback(r) {
									if (r.message) {
										frm.reload_doc();
										frappe.show_alert({
											message: listedWords("products", r.message.listed),
											indicator: "blue",
										});
									}
								},
							});
						},
						translate("Send products"),
						translate("Put on the send list")
					);
				},
				translate("Sending")
			);
		}
	}

	// What Update the map found, in words: 1 new line, 2 new lines.
	function mapWords(counts) {
		const fresh = (counts && counts.new) || 0;
		const suggested = (counts && counts.suggested) || 0;
		return fresh === 1
			? translate("Map updated: 1 new line, {0} suggested.", [suggested])
			: translate("Map updated: {0} new lines, {1} suggested.", [fresh, suggested]);
	}

	// How many went on the send list, in words: 1 price, 2 prices.
	const LISTED = {
		stock: ["1 stock figure put on the send list.", "{0} stock figures put on the send list."],
		prices: ["1 price put on the send list.", "{0} prices put on the send list."],
		products: ["1 product put on the send list.", "{0} products put on the send list."],
		tax_lines: ["1 company's tax lines put on the send list.", "{0} companies' tax lines put on the send list."],
		delivery_settings: ["1 company's delivery days and times put on the send list.", "{0} companies' delivery days and times put on the send list."],
		trade_prices: ["1 trade group's prices put on the send list.", "{0} trade groups' prices put on the send list."],
		sale_prices: ["1 sale put on the send list.", "{0} sales put on the send list."],
	};

	// How many waiting prices and sale prices were taken back, said with the count put on the list.
	const TAKEN_BACK = ["1 waiting price taken back (it says why on the send list).", "{0} waiting prices taken back (each says why on the send list)."];

	function takenBack(counts) {
		return ((counts && counts.taken_back) || 0) + ((counts && counts.sales_taken_back) || 0);
	}

	function listedWords(kind, count, taken) {
		const [one, many] = LISTED[kind];
		let text = count === 1 ? translate(one) : translate(many, [count || 0]);
		if (taken) {
			text += " " + (taken === 1 ? translate(TAKEN_BACK[0]) : translate(TAKEN_BACK[1], [taken]));
		}
		return text;
	}

	// A store's key is not a login password. Frappe's strength meter would send what is typed
	// to the server to rate it, and call a key "Excellent" or "Weak". Neither is wanted here.
	const KEY_FIELDS = ["consumer_key", "consumer_secret", "medusa_secret_key", "webhook_secret", "paystack_secret_key"];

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

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		METHOD: METHOD,
		MEDUSA: MEDUSA,
		WOOCOMMERCE: WOOCOMMERCE,
		methods_for: methods_for,
		is_medusa: is_medusa,
		IMPORT: IMPORT,
		CHECK_AGAIN: CHECK_AGAIN,
		TAKE_IN: TAKE_IN,
		TEXT: TEXT,
		NO_KEY_YET: NO_KEY_YET,
		COLOUR: COLOUR,
		KEY_FIELDS: KEY_FIELDS,
		describe: describe,
		mapWords: mapWords,
		listedWords: listedWords,
		mount: mount,
		quiet_key_fields: quiet_key_fields,
		QUERIES: QUERIES,
		GROUP_QUERIES: GROUP_QUERIES,
		set_queries: set_queries,
		GROUP_BOXES_LEFT_EMPTY: GROUP_BOXES_LEFT_EMPTY,
		empty_new_group_row: empty_new_group_row,
		MARKET_FOR_READERS: MARKET_FOR_READERS,
		say_who_chooses_the_market: say_who_chooses_the_market,
		TAKE_IN_QUESTION: TAKE_IN_QUESTION,
		NO_ORDER_DAY: NO_ORDER_DAY,
		order_day_missing: order_day_missing,
	};
});
