// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// A Store Connection has over 100 boxes. At its top this page says in plain words what is on, and it
// offers three ready-made set-ups: a WooCommerce shop, a Medusa shop and a practice shop (D67,
// docs/STORE_CONNECTION.md). A set-up is a list of boxes with the value each gets. It shows the boxes
// that would change, with the value now and the new one; a press puts them on the form, and the
// person saves. It never allows sending, never types or changes a key and never makes a store Live.
// `changes`, `missing` and `summary` decide everything and touch no screen.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Store Connection", {
			refresh(frm) {
				api.mount(frm);
			},
			external_instance(frm) {
				api.draw(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const BUTTON = "Use a ready-made set-up";
	const WOOCOMMERCE = "woocommerce";
	const MEDUSA = "medusa";

	// Whatever a list below says, a set-up leaves these alone: only a person opens a store or types a key.
	const NEVER = [
		"external_instance", "key_access", "sending_allowed", "consumer_key", "consumer_secret", "medusa_secret_key",
		"paystack_secret_key", "webhook_secret", "trade_requests_from", "customer_requests_from",
	];

	// The boxes left out on purpose, each with what has to happen first.
	const LEFT_OUT = {
		read_orders_hourly: "A practice shop is often a copy of the real one, with real customers' names and phones. Bring in orders by hand when you need some.",
		tell_store_completed: "The shop then emails the customer. Read that email at the shop first.",
		tell_store_shipped: "The shop tells the customer each time. Read those messages at the shop first.",
		tell_engine_progress: "Needs the Delivery Engine's own switch and a key with its two rights at the shop. The engine emails the customer.",
		check_paystack: "Needs the Paystack key, which its owner types.",
		seo_fields: "Choose the plugin that this shop uses.",
		send_approved: "From then on nobody presses Send to the store: every approval goes. Send a few products by hand first, and look at them at the shop.",
		publish_arrivals: "New products then go on sale without a person looking at them at the shop. Look at a few arrivals first.",
		send_package_sizes: "The shop may work out delivery charges from them. Check a few products with whoever looks after the shop first.",
		send_local_words: "Needs a helper file at the shop, or customers do not see them.",
		send_product_details: "Needs the plugin CETECH Product Details at the shop. Try it on a practice shop with one product first.",
		send_group_prices: "Read the B2BKing groups and pair each with a price list first.",
		send_quantity_prices: "Somebody must first look in the shop that B2BKing takes prices there and not percentages. Try it on a practice shop with one product first.",
		send_currency_prices: "Needs WPML's several currencies at the shop. Look on a practice copy first at what a customer in each country sees and what is charged.",
		send_packs: "A basket with a pack and its single unit could sell more than there is in stock, until the people who look after the Medusa server have changed that.",
		send_categories: "The people who look after the Medusa server must first let the key reach categories.",
		send_product_facts: "Agree it first with everyone whose shop reads from this store.",
		send_key_features: "Agree it first with everyone whose shop reads from this store.",
		send_page_details: "Agree it first with everyone whose shop reads from this store: the short description shows in their lists.",
		several_sellers: "Needs a trial on a practice store, and shops that can show who sells what.",
		send_exchange_rate: "The Medusa server must be able to take the rate, and somebody has to enter it each day.",
		send_sale_prices: "The people who look after the Medusa server must first let the key make sales, and show them on product pages.",
		send_trade_prices: "Try it on a practice store with one trade group first.",
		// Orders the customer collects, and paid orders that submit themselves (D79).
		tell_store_ready_to_collect: "The shop then tells the customer that the order is ready. Agree that message with whoever looks after the shop first.",
		submit_paid_orders: "Nobody looks at such an order before its Sales Order is submitted. The owner decides it for each shop.",
		till_sales_too: "Only for a shop with a till of its own. The owner decides whether its till sales are booked in ERPNext.",
		// Each shop's own words, each company's SKU and where wholesale begins (shop_words.py).
		send_shop_words: "Agree it first with everyone whose shop reads from this store: each product with words for one shop is sent once more.",
		only_country_words: "Needs a Market with a country on this connection. Check first that no shop still shows another country's words on purpose.",
		send_company_skus: (doc) =>
			is_medusa(doc)
				? "The people who look after the Medusa server must first say that their side reads each company's SKU."
				: "A product at the shop gets another SKU with its next sending. Whoever uses the SKUs there, for labels, lists or advertising, has to know it first.",
		say_wholesale_from: "Agree it first with everyone whose shop reads from this store: above the last quantity price, customers then pay that price and not the price of one.",
		// A company's delivery days and times, sent to a Medusa store (medusa/delivery_settings.py).
		send_delivery_settings: "The people who look after the Medusa server must first say that their side takes them. Until then the store keeps its own days and times.",
	};

	const LATER_WOOCOMMERCE = ["tell_store_completed", "tell_engine_progress", "check_paystack", "seo_fields", "send_package_sizes", "send_local_words", "send_product_details", "send_group_prices", "send_quantity_prices", "send_currency_prices", "submit_paid_orders", "only_country_words", "send_company_skus", "till_sales_too", "send_approved", "publish_arrivals"];
	const LATER_MEDUSA = [
		"tell_store_shipped", "check_paystack", "send_package_sizes", "send_packs", "send_categories", "send_product_facts", "send_key_features",
		"send_page_details", "several_sellers", "send_exchange_rate", "send_sale_prices", "send_trade_prices",
		"tell_store_ready_to_collect", "submit_paid_orders",
		"send_shop_words", "only_country_words", "send_company_skus", "say_wholesale_from", "send_delivery_settings",
	];
	const ORDERS = { read_orders_hourly: 1, read_orders_every_five_minutes: 1, make_payment_entries: 1 };
	const WOOCOMMERCE_GOODS = { send_stock: 1, send_prices: 1, take_off_stopped: 1, compare_daily: 1 };
	const MEDUSA_GOODS = { send_products: 1, send_stock: 1, send_tax_lines: 1, compare_daily: 1 };

	const SET_UPS = [
		{
			name: "WooCommerce shop",
			kinds: [WOOCOMMERCE],
			about: "Stock and prices go to the shop, stopped products come off sale there, and its paid orders become drafts here.",
			values: { [WOOCOMMERCE]: Object.assign({}, WOOCOMMERCE_GOODS, ORDERS, { keep_delivery_details: 1 }) },
			later: { [WOOCOMMERCE]: LATER_WOOCOMMERCE },
		},
		{
			name: "Medusa shop",
			kinds: [MEDUSA],
			about: "Products with their prices, stock and tax lines go to the shop, and its paid orders become drafts here. New products arrive there as drafts.",
			values: { [MEDUSA]: Object.assign({}, MEDUSA_GOODS, ORDERS, { tell_store_completed: 1 }) },
			later: { [MEDUSA]: LATER_MEDUSA },
		},
		{
			name: "Practice shop",
			kinds: [WOOCOMMERCE, MEDUSA],
			about: "Goods go to a shop that is only for trying things out. No orders are read and no payments are made.",
			values: { [WOOCOMMERCE]: WOOCOMMERCE_GOODS, [MEDUSA]: MEDUSA_GOODS },
			later: { [WOOCOMMERCE]: ["read_orders_hourly"], [MEDUSA]: ["read_orders_hourly"] },
		},
	];

	// What the save asks for once a box is on (bridge_store_connection.py), or what it cannot work without.
	const NEEDS = {
		order_company: (doc) => doc.read_orders_hourly && !doc.market && !is_medusa(doc),
		order_warehouse: (doc) => doc.read_orders_hourly && !doc.market && !is_medusa(doc),
		drafts_from: (doc) => doc.read_orders_hourly,
		payment_accounts: (doc) => doc.make_payment_entries,
		medusa_surfaces: (doc) => is_medusa(doc) && doc.send_products,
		store_price_list: (doc) => !doc.market && (is_medusa(doc) ? doc.send_products : doc.send_prices),
		stock_warehouses: (doc) => !doc.market && !is_medusa(doc) && doc.send_stock,
	};

	// What is on, in plain words. `goes`: to the store, so it waits while sending is not open.
	// `kind`: only a store of that kind does it, whatever is ticked.
	const SWITCHES = {
		sending_allowed: {},
		send_products: { goes: 1, kind: MEDUSA, says: "Approved products, with their prices, every hour." },
		publish_new_products: { goes: 1, kind: MEDUSA, needs: "send_products", says: "A new product is on sale there at once, not first a draft." },
		send_packs: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Packs of several units." },
		send_categories: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Each product's categories." },
		send_product_facts: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Specifications, search words and handling." },
		send_key_features: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Key features." },
		send_page_details: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Short description, model number, uses and barcodes." },
		several_sellers: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Several companies may sell the same product." },
		send_stock: { goes: 1, says: "How many of each product can be sold, soon after it changes." },
		send_prices: {
			goes: 1,
			kind: WOOCOMMERCE,
			says: (doc) =>
				Number(doc.adds_tax_on_top)
					? "No price: the shop adds tax on top of its prices, and ERPNext's have it inside. Its tax settings are changed first."
					: "Prices, every hour.",
		},
		prices_beyond_the_pim: { goes: 1, kind: WOOCOMMERCE, needs: "send_prices", says: "Prices also to its products that are not in the PIM." },
		send_group_prices: { goes: 1, kind: WOOCOMMERCE, says: "Wholesale prices for each B2BKing group, every hour." },
		send_quantity_prices: { goes: 1, kind: WOOCOMMERCE, says: "Quantity prices from ERPNext's Pricing Rules, every hour, for a shop with B2BKing." },
		quantity_prices_are_prices: { goes: 1, kind: WOOCOMMERCE, needs: "send_quantity_prices", says: "Somebody looked in the shop: it takes quantity prices as prices, not as percentages." },
		send_currency_prices: { goes: 1, kind: WOOCOMMERCE, says: "A price for each currency from its own price list, every hour, for a shop with WPML." },
		add_vat_to_group_prices: { goes: 1, kind: WOOCOMMERCE, needs: "send_group_prices", says: "VAT is added to the wholesale prices." },
		send_trade_prices: { goes: 1, kind: MEDUSA, says: "Trade prices for business customers, every hour." },
		set_trade_customer_groups: { goes: 1, kind: MEDUSA, says: "Business customers are put in their trade group." },
		send_sale_prices: { goes: 1, kind: MEDUSA, says: "Sale prices for everyone, every hour." },
		send_tax_lines: { goes: 1, kind: MEDUSA, says: "Each company's tax lines." },
		send_exchange_rate: { goes: 1, kind: MEDUSA, says: "The day's exchange rate." },
		send_package_sizes: { goes: 1, says: "Packed sizes and weights, with each product sent." },
		send_local_words: { goes: 1, kind: WOOCOMMERCE, says: "Words for places and for this shop, with each product sent." },
		send_product_details: { goes: 1, kind: WOOCOMMERCE, says: "Product details, key features and the model for the shop's own fields, with each product sent." },
		// Each shop's own words, each company's SKU and where wholesale begins (shop_words.py).
		send_shop_words: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Each shop's own words and search phrases, for every shop whose line names its sales surface." },
		only_country_words: { goes: 1, says: "Of the words for places, only those for the country this shop sells in." },
		// At a Medusa store beside each seller, so only with several; at a WooCommerce shop as the product's SKU.
		send_company_skus: { goes: 1, needs: (doc) => !is_medusa(doc) || Number(doc.several_sellers), says: company_skus },
		say_wholesale_from: { goes: 1, kind: MEDUSA, needs: "send_products", says: "Above the last quantity price that price still holds, and the shop is told where wholesale begins." },
		send_approved: { goes: 1, kind: WOOCOMMERCE, says: "Each product after its approval, by itself." },
		publish_arrivals: { goes: 1, kind: WOOCOMMERCE, says: "New products go on sale by themselves once they are complete at the shop." },
		take_off_stopped: { goes: 1, kind: WOOCOMMERCE, says: "Products stopped in the PIM come off sale." },
		tell_store_completed: { goes: 1, says: "That an order was delivered." },
		tell_store_shipped: { goes: 1, kind: MEDUSA, needs: "tell_store_completed", says: "That an order was shipped, and that it arrived." },
		tell_engine_progress: { goes: 1, kind: WOOCOMMERCE, says: "How each delivery goes, to the Delivery Engine." },
		tell_store_ready_to_collect: { goes: 1, kind: MEDUSA, says: "That an order is ready to collect, and that it was collected." },
		read_orders_hourly: {
			says: (doc) =>
				doc.read_orders_every_five_minutes
					? "New orders are read every five minutes, and become draft Sales Orders."
					: "New orders are read every hour, and become draft Sales Orders.",
		},
		// Said with the reading above, which it only makes faster.
		read_orders_every_five_minutes: {},
		till_sales_too: { kind: WOOCOMMERCE, says: "Sales at the shop's own till become draft Sales Orders too." },
		keep_delivery_details: { kind: WOOCOMMERCE, says: "What the Delivery Engine recorded is kept with each order." },
		read_customer_groups: { kind: WOOCOMMERCE, says: "A customer's wholesale group at the shop sets their Customer Group here." },
		make_payment_entries: { says: "Paid orders get a draft Payment Entry, for a person to check." },
		check_paystack: { says: "New payments are looked up at Paystack." },
		submit_paid_orders: { says: "A paid order's Sales Order is submitted by itself, when it is exactly as the shop's order." },
		receive_trade_requests: { kind: MEDUSA, says: "Requests for a trade account come in as Leads." },
		receive_customer_requests: { says: "What customers asked the shop for and could not get comes in as Customer Requests." },
		// The shop reads; nothing is sent (company_settings/for_shops.py).
		give_company_settings: { kind: WOOCOMMERCE, says: "The shop reads the company's closed days and delivery times, as ERPNext worked them out for it." },
		send_delivery_settings: { goes: 1, kind: MEDUSA, says: "Each company's closed days and delivery times, as ERPNext worked them out for each shop of the store." },
		compare_daily: { says: "Once a day the shop is compared with what was sent, and what differs is listed." },
		hold_until_delivery: { says: "A product the shop does not have yet waits until a delivery set-up for the shop has been checked." },
		remove_old_records: { says: "Old records of stock figures and prices sent are removed." },
	};

	// Why nothing goes to the store (the send list's own reasons), and who does what about it.
	const HELD = {
		"Sending Not Allowed for This Store": "Sending to This Store Is Allowed is not ticked, or the key may only read.",
		"Store Not Live": "Its External Instance is not set to Live.",
		"Store Switched Off": "Its External Instance or External System is switched off.",
	};

	function is_medusa(doc) {
		return doc.store_kind === MEDUSA;
	}

	// Whose SKUs go, and how many of the shop's products have none yet (the server counts them on load).
	function company_skus(doc) {
		if (is_medusa(doc)) return "Each company's own SKU, beside each seller of an item.";
		const is = doc.__onload && doc.__onload.company_skus;
		if (!is) return "Each product with the SKU of the company that sells in this shop.";
		const words = translate("Each product with the SKU of {0}, the company that sells in this shop.", [is.company]);
		if (!is.without) return words;
		return words + " " + (is.without === 1 ? translate("1 of them has none yet and keeps the PIM's code.") : translate("{0} of them have none yet and keep the PIM's code.", [is.without]));
	}

	function kind_of(doc) {
		return is_medusa(doc) ? MEDUSA : WOOCOMMERCE;
	}

	// The set-ups for this store's kind; none before a store is chosen.
	function offered(doc) {
		return doc && doc.store_kind ? SET_UPS.filter((one) => one.kinds.includes(kind_of(doc))) : [];
	}

	// The boxes this set-up would change on this form: [{field, now, becomes}]. It switches on and
	// never off: a box that it does not name keeps what it has.
	function changes(doc, set_up) {
		const values = set_up.values[kind_of(doc)] || {};
		return Object.keys(values)
			.filter((field) => !NEVER.includes(field) && Number(doc[field] || 0) !== values[field])
			.map((field) => ({ field: field, now: Number(doc[field] || 0), becomes: values[field] }));
	}

	// The boxes still empty that a person fills in before the save, once these changes are on the form.
	function missing(doc, rows) {
		const after = Object.assign({}, doc);
		rows.forEach((row) => (after[row.field] = row.becomes));
		const empty = (value) => !value || (Array.isArray(value) && !value.length);
		return Object.keys(NEEDS).filter((field) => NEEDS[field](after) && empty(doc[field]));
	}

	function left_out(doc, set_up) {
		return (set_up.later[kind_of(doc)] || []).map((field) => ({ field: field, why: typeof LEFT_OUT[field] === "function" ? LEFT_OUT[field](doc) : LEFT_OUT[field], on: Boolean(Number(doc[field]) || (field === "seo_fields" && doc[field] && doc[field] !== "None")) }));
	}

	// {held, goes: [...], other: [...]}: why nothing is sent now (or ""), what goes to the store, and the rest.
	function summary(doc) {
		const said = { held: "", goes: [], other: [] };
		const closed = Number(doc.sending_allowed) && doc.key_access === "Read and Write" ? [] : ["Sending Not Allowed for This Store"];
		// The box on the form is newer than what the server said about it when the page was loaded.
		const server = doc.__onload && doc.__onload.sending_held;
		if (server && server !== "Sending Not Allowed for This Store") closed.push(server);
		said.held = closed.map((reason) => translate(HELD[reason] || reason)).join(" ");
		Object.keys(SWITCHES).forEach(function (field) {
			const one = SWITCHES[field];
			if (!one.says || !Number(doc[field]) || (one.kind && one.kind !== kind_of(doc)) || (one.needs && !Number(typeof one.needs === "function" ? one.needs(doc) : doc[one.needs]))) {
				return;
			}
			said[one.goes ? "goes" : "other"].push(typeof one.says === "function" ? one.says(doc) : one.says);
		});
		if (!is_medusa(doc) && doc.seo_fields && doc.seo_fields !== "None") {
			said.goes.push("The search title and description, with each product sent.");
		}
		return said;
	}

	// On the screen
	// -------------

	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	function escape(value) {
		return String(value === null || value === undefined ? "" : value)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;")
			.replace(/'/g, "&#39;");
	}

	function list(lines) {
		return "<ul>" + lines.map((line) => "<li>" + line + "</li>").join("") + "</ul>";
	}

	function said(lines) {
		return list(lines.map((line) => escape(translate(line))));
	}

	function summary_html(doc) {
		if (!doc.store_kind) {
			return "<p>" + escape(translate("Choose the store below. Then a ready-made set-up can switch on the usual boxes for you.")) + "</p>";
		}
		const is = summary(doc);
		let html = "<p><strong>";
		html += escape(translate(is.held ? "Nothing goes to this store now." : "Sending to this store is open."));
		html += "</strong>" + (is.held ? " " + escape(is.held) : "") + "</p>";
		if (is.goes.length) {
			html += "<p>" + escape(translate(is.held ? "Ready to go to the store once sending is open:" : "Goes to the store:")) + "</p>" + said(is.goes);
		}
		if (is.other.length) {
			html += "<p>" + escape(translate("Done here, whether sending is open or not:")) + "</p>" + said(is.other);
		}
		if (!is.goes.length && !is.other.length) {
			html += "<p>" + escape(translate("No box is switched on yet.")) + "</p>";
		}
		return html;
	}

	function draw(frm) {
		const control = frm.fields_dict && frm.fields_dict.what_is_on;
		if (control && control.$wrapper) {
			control.$wrapper.html(summary_html(frm.doc));
		}
	}

	// What the window shows for one set-up. `label` gives a box its words on the form.
	function preview_html(doc, set_up, label) {
		const rows = changes(doc, set_up);
		const words = (field) => "<strong>" + escape(label(field)) + "</strong>";
		const value = (on) => escape(translate(on ? "On" : "Off"));
		let html = "<p>" + escape(translate(set_up.about)) + "</p>";
		if (!rows.length) {
			html += "<p>" + escape(translate("Every box of this set-up is on already. There is nothing to change.")) + "</p>";
		} else {
			html += '<table class="table table-bordered"><thead><tr>';
			html += ["Box", "Now", "Becomes"].map((head) => '<th scope="col">' + escape(translate(head)) + "</th>").join("");
			html += "</tr></thead><tbody>";
			html += rows.map((row) => "<tr><td>" + escape(label(row.field)) + "</td><td>" + value(row.now) + "</td><td>" + value(row.becomes) + "</td></tr>").join("");
			html += "</tbody></table><p>" + escape(translate("Every other box stays as it is.")) + "</p>";
			html += "<p>" + escape(translate(starts(doc))) + "</p>";
			if (rows.some((row) => row.field === "read_orders_hourly")) {
				html += "<p>" + escape(translate("Orders are read from the store soon after you save, with the customers' names, phones and addresses. Bring in one practice order by hand first, and look at its draft Sales Order.")) + "</p>";
			}
			const to_fill = missing(doc, rows);
			if (to_fill.length) {
				html += "<h5>" + escape(translate("Still to fill in")) + "</h5>" + list(to_fill.map(words));
			}
		}
		const later = left_out(doc, set_up);
		html += "<h5>" + escape(translate("Left out on purpose")) + "</h5>";
		html += list(later.map((row) => words(row.field) + ": " + escape(translate(row.why)) + (row.on ? " " + escape(translate("It is on now, and stays on.")) : "")));
		return html;
	}

	function starts(doc) {
		return summary(doc).held
			? "Nothing goes to the store until a System Manager opens sending. No set-up does that."
			: "Sending to this store is open: what you switch on starts to go there soon after you save.";
	}

	function open(frm) {
		const frappe = globalThis.frappe;
		const choices = offered(frm.doc);
		if (!choices.length) {
			frappe.msgprint({ message: translate("Choose the store first, in the box Store. The set-ups depend on its kind."), indicator: "orange" });
			return;
		}
		const label = (field) => translate(frappe.meta.get_label(frm.doctype, field, frm.doc.name));
		const chosen = () => choices.find((one) => one.name === dialog.get_value("set_up")) || choices[0];
		const show = function () {
			dialog.fields_dict.preview.$wrapper.html(preview_html(frm.doc, chosen(), label));
			dialog.get_primary_btn().prop("disabled", !changes(frm.doc, chosen()).length);
		};
		const dialog = new frappe.ui.Dialog({
			title: translate(BUTTON),
			fields: [
				{
					fieldname: "set_up",
					fieldtype: "Select",
					label: translate("Set-up"),
					options: choices.map((one) => ({ value: one.name, label: translate(one.name) })),
					default: choices[0].name,
					change: show,
				},
				{ fieldname: "preview", fieldtype: "HTML" },
			],
			primary_action_label: translate("Put these on the form"),
			primary_action() {
				const set_up = chosen();
				dialog.hide();
				return apply(frm, set_up);
			},
		});
		dialog.show();
		show();
		return dialog;
	}

	// Puts the changes on the form and saves nothing: the person fills in what is missing and saves.
	function apply(frm, set_up) {
		const frappe = globalThis.frappe;
		const values = {};
		changes(frm.doc, set_up).forEach((row) => (values[row.field] = row.becomes));
		return Promise.resolve(frm.set_value(values)).then(function () {
			draw(frm);
			frappe.show_alert({ message: translate("The boxes are ticked on the form. Nothing is saved yet: look them over, then press Save."), indicator: "blue" }, 10);
		});
	}

	function mount(frm) {
		draw(frm);
		const frappe = globalThis.frappe;
		const manager = frappe.user && frappe.user.has_role("System Manager");
		const may_write = frm.perm && frm.perm[0] && frm.perm[0].write;
		if (manager && may_write) {
			// Alone on a new connection. Later in the group: with every button on its own, Save stood past
			// the edge of a laptop's screen.
			frm.add_custom_button(translate(BUTTON), () => open(frm), frm.doc.__islocal ? undefined : translate("Set up"));
		}
	}

	return {
		BUTTON, NEVER, LEFT_OUT, SET_UPS, NEEDS, SWITCHES, HELD, offered, changes, missing, left_out, summary, summary_html, preview_html, draw, open, apply, mount,
	};
});
