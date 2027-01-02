// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// Wholesale and quantity prices on a Store Connection: read the B2BKing groups, read the store's
// price rules, send group prices now. `buttons` decides which are offered and touches no screen.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechStoreConnectionPrices = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Connection", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const GROUP = "Wholesale and quantity prices";
	const READ_GROUPS = "cetech_commerce_bridge.woocommerce.b2bking.read_groups_now";
	const READ_RULES = "cetech_commerce_bridge.woocommerce.price_lines.read_price_rules";
	const SEND_GROUP_PRICES = "cetech_commerce_bridge.woocommerce.b2bking.send_group_prices_now";
	const SEND_QUANTITY_PRICES = "cetech_commerce_bridge.woocommerce.quantity_tiers.send_quantity_prices_now";
	const SEND_CURRENCY_PRICES = "cetech_commerce_bridge.woocommerce.currency_prices.send_currency_prices_now";

	function buttons(doc, roles) {
		if (!doc || doc.__islocal || doc.__unsaved) {
			return [];
		}
		const manager = roles.includes("Administrator") || roles.includes("System Manager") || roles.includes("PIM Manager");
		const shown = [];
		if (manager) {
			shown.push("read_groups");
		}
		if (manager || roles.includes("Sales Manager")) {
			shown.push("read_rules");
		}
		if (manager && doc.send_group_prices) {
			shown.push("send_group_prices");
		}
		if (manager && doc.send_quantity_prices) {
			shown.push("send_quantity_prices");
		}
		if (manager && doc.send_currency_prices) {
			shown.push("send_currency_prices");
		}
		return shown;
	}

	function roles_of(frappe) {
		const roles = (frappe.user_roles || []).slice();
		if (frappe.session && frappe.session.user === "Administrator") {
			roles.push("Administrator");
		}
		return roles;
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const shown = buttons(frm.doc, roles_of(frappe));
		const store = frm.doc.external_instance;
		if (shown.includes("read_groups")) {
			frm.add_custom_button(
				translate("Read the B2BKing groups"),
				function () {
					frappe.call({
						method: READ_GROUPS,
						args: { store: store },
						freeze: true,
						freeze_message: translate("Asking the store..."),
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({ message: groups_found(r.message), indicator: "green" });
							}
						},
					});
				},
				translate(GROUP)
			);
		}
		if (shown.includes("read_rules")) {
			frm.add_custom_button(
				translate("Read the store's price rules"),
				function () {
					frappe.confirm(
						translate(
							"Read the store's wholesale prices, quantity prices and price rules, and list them beside ERPNext's? Nothing is changed at the store or in ERPNext. The last list for this store is replaced."
						),
						function () {
							frappe.call({
								method: READ_RULES,
								args: { store: store },
								freeze: true,
								freeze_message: translate("Reading the store's price rules..."),
								callback(r) {
									if (r.message) {
										read_rules_done(frm, r.message);
									}
								},
							});
						}
					);
				},
				translate(GROUP)
			);
		}
		if (shown.includes("send_group_prices")) {
			frm.add_custom_button(
				translate("Send group prices now"),
				function () {
					frappe.call({
						method: SEND_GROUP_PRICES,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({ message: group_prices_sent(r.message), indicator: "blue" });
							}
						},
					});
				},
				translate(GROUP)
			);
		}
		if (shown.includes("send_quantity_prices")) {
			frm.add_custom_button(
				translate("Send quantity prices now"),
				function () {
					frappe.call({
						method: SEND_QUANTITY_PRICES,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({ message: quantity_prices_sent(r.message), indicator: "blue" });
							}
						},
					});
				},
				translate(GROUP)
			);
		}
		if (shown.includes("send_currency_prices")) {
			frm.add_custom_button(
				translate("Send the prices for each currency now"),
				function () {
					frappe.call({
						method: SEND_CURRENCY_PRICES,
						args: { store: store },
						freeze: true,
						callback(r) {
							if (r.message) {
								frm.reload_doc();
								frappe.show_alert({ message: currency_prices_sent(r.message), indicator: "blue" });
							}
						},
					});
				},
				translate(GROUP)
			);
		}
	}

	// After Read the store's price rules: with nothing read, the reason is said here, on the
	// connection, and the empty list is not opened; otherwise the list opens and the note goes with it.
	function read_rules_done(frm, answer) {
		const frappe = globalThis.frappe;
		const note = answer.note || "";
		if (!answer.lines) {
			frm.reload_doc();
			frappe.msgprint({
				title: translate("Nothing to list"),
				message: note || translate("The store gave no price rules to list."),
				indicator: "orange",
			});
			return "stayed";
		}
		frappe.set_route("List", "Bridge Store Price Line", { external_instance: frm.doc.external_instance });
		if (note) {
			frappe.show_alert({ message: note, indicator: "blue" }, 20);
		}
		return "opened";
	}

	// What Send group prices now did, counted: put on the send list, and taken back (the re-run of
	// 4 Dec 2026, W.18: the pop-up said "0 group prices put on the send list." and not the 2 taken back).
	function group_prices_sent(counts) {
		const listed = (counts && counts.listed) || 0;
		const taken = (counts && counts.taken_back) || 0;
		let text =
			listed === 1
				? translate("1 group price put on the send list.")
				: translate("{0} group prices put on the send list.", [listed]);
		if (taken) {
			text +=
				" " +
				(taken === 1
					? translate("1 waiting group price taken back (it says why on the send list).")
					: translate("{0} waiting group prices taken back (each says why on the send list).", [taken]));
		}
		return text;
	}

	function quantity_prices_sent(counts) {
		const listed = ((counts && counts.listed) || 0) + ((counts && counts.ended) || 0);
		if (!listed) {
			return translate("Nothing to send. What was found is on this page, under Wholesale and Quantity Prices.");
		}
		return listed === 1
			? translate("Quantity prices of 1 product put on the send list.")
			: translate("Quantity prices of {0} products put on the send list.", [listed]);
	}

	function currency_prices_sent(counts) {
		const listed = (counts && counts.listed) || 0;
		if (!listed) {
			return translate("Nothing to send. What was found is on this page, under Prices for Each Currency.");
		}
		return listed === 1
			? translate("The prices of 1 product put on the send list.")
			: translate("The prices of {0} products put on the send list.", [listed]);
	}

	function groups_found(counts) {
		const found =
			counts.groups === 1
				? translate("1 group found at the store")
				: translate("{0} groups found at the store", [counts.groups]);
		const parts = [found];
		if (counts.new) {
			parts.push(counts.new === 1 ? translate("1 new") : translate("{0} new", [counts.new]));
		}
		if (counts.gone) {
			parts.push(
				counts.gone === 1
					? translate("1 no longer at the store")
					: translate("{0} no longer at the store", [counts.gone])
			);
		}
		let text = parts.join(", ") + ".";
		if (!counts.names_read) {
			text += " " + translate("The store did not show the groups' names.");
		}
		return text;
	}

	function translate(text, values) {
		let out = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		(values || []).forEach(function (value, index) {
			out = out.replace("{" + index + "}", value);
		});
		return out;
	}

	return {
		GROUP: GROUP,
		READ_GROUPS: READ_GROUPS,
		READ_RULES: READ_RULES,
		SEND_GROUP_PRICES: SEND_GROUP_PRICES,
		SEND_QUANTITY_PRICES: SEND_QUANTITY_PRICES,
		SEND_CURRENCY_PRICES: SEND_CURRENCY_PRICES,
		buttons: buttons,
		groups_found: groups_found,
		group_prices_sent: group_prices_sent,
		quantity_prices_sent: quantity_prices_sent,
		currency_prices_sent: currency_prices_sent,
		read_rules_done: read_rules_done,
		mount: mount,
	};
});
