// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one delivery wish: the box For This Sales Channel Only offers the shops of the chosen
// Medusa store, by the name their orders get, and is put away for a store that is one shop
// (delivery_setup.py). `describe` decides all of it and touches no screen.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Product Delivery", {
			refresh(frm) {
				api.mount(frm, root.frappe);
			},
			external_instance(frm) {
				api.mount(frm, root.frappe);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const CHANNELS = "cetech_commerce_bridge.delivery_setup.channels_for_a_wish";
	const FIELD = "medusa_sales_channel";

	// {shown, options}: whether the box is shown, and what it offers. A wish that already names a
	// channel always shows it, also when the store's connection no longer lists that channel.
	function describe(doc, channels) {
		const offered = (channels || []).filter((row) => row && row.value);
		const chosen = (doc && doc[FIELD]) || "";
		const options = offered.map((row) => ({ value: row.value, label: row.label || row.value }));
		if (chosen && !options.some((row) => row.value === chosen)) {
			options.push({ value: chosen, label: chosen });
		}
		return { shown: Boolean(options.length), options: options };
	}

	function show(frm, channels) {
		const view = describe(frm.doc, channels);
		frm.toggle_display(FIELD, view.shown);
		const field = frm.fields_dict[FIELD];
		if (field && typeof field.set_data === "function") {
			field.set_data(view.options);
		} else {
			frm.set_df_property(FIELD, "options", view.options);
		}
	}

	function mount(frm, frappe) {
		const store = frm.doc.external_instance;
		if (!store) {
			show(frm, []);
			return;
		}
		frappe.call({
			method: CHANNELS,
			args: { store: store },
			callback(response) {
				// The store may have been changed while the answer was on its way.
				if (frm.doc.external_instance === store) {
					show(frm, response.message || []);
				}
			},
		});
	}

	return { CHANNELS: CHANNELS, FIELD: FIELD, describe: describe, mount: mount, show: show };
});
