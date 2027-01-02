// What each list of the store app is for, in one sentence, and the words of its empty list. The PIM
// draws them, with short help on the forms and the forms' buttons in sight on a phone
// (cetech_pim public/js/pim_every_page.js, whose head says what each word does).
(function (root, factory) {
	const pages = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = pages;
	}
	if (root.pimEveryPage) {
		Object.keys(pages).forEach(function (name) {
			root.pimEveryPage.describe(name, pages[name]);
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	return {
		"store-home": {
			title: "Orders and Shops",
			home: "Orders and Shops",
			who: "sales, buying, stock and accounts staff, and whoever prepares products",
		},
		"dispatch-board": {
			title: "Dispatch Board",
			who: "whoever sends goods out (the roles Stock User and Stock Manager)",
		},
		"company-settings": {
			title: "Company Settings",
			who: "whoever sets how a company sells (the roles Sales Manager, PIM Manager and System Manager)",
		},
		"staff-access": {
			title: "Staff Access",
			who: "administrators (the role System Manager)",
		},
		"Bridge Store Order": {
			title: "Store Orders",
			about: "Every order customers placed in the shops. Open one to see where it stands and what to do.",
			empty: "No order yet",
			none: "No order found",
			first: ["Make its draft Sales Order", "The payment is right", "Make its draft Delivery Note"],
		},
		"Bridge Store Customer": {
			title: "Store Customers",
			about: "Which ERPNext Customer each customer of a shop is. The store app fills this in.",
			empty: "No customer yet",
			none: "No customer found",
		},
		"Bridge Store Connection": {
			title: "Store Connections",
			about: "Each shop we are connected to, and whether it answers. Open one to test it or to choose what goes to it.",
			empty: "No shop is connected yet",
			none: "No shop found",
			add: "Connect a shop",
			first: ["Test the connection"],
			keep: ["key_access", "sending_allowed", "send_products", "several_sellers", "send_tax_lines", "send_exchange_rate", "send_package_sizes", "send_local_words", "send_product_details", "send_shop_words", "only_country_words", "send_company_skus", "say_wholesale_from", "take_off_stopped", "send_approved", "new_products_arrive_as", "publish_arrivals", "publish_new_products", "send_product_facts", "send_key_features", "send_page_details", "send_stock", "send_prices", "send_group_prices", "send_quantity_prices", "send_currency_prices", "make_payment_entries", "check_paystack", "tell_store_completed", "tell_store_shipped", "tell_engine_progress", "send_packs", "send_categories", "send_trade_prices", "send_sale_prices", "set_trade_customer_groups", "receive_trade_requests", "receive_customer_requests", "give_company_settings", "send_delivery_settings", "webhook_secret", "tell_store_ready_to_collect", "submit_paid_orders", "till_sales_too", "shop_numbers_up_to", "shop_numbers"],
		},
		"Bridge Customer Request": {
			title: "Customer Requests",
			about: "What customers asked for and could not get, and whom to tell. For an online shop's line, nobody here rings anyone.",
			empty: "No customer has asked for anything yet",
			none: "No request found",
			add: "Write down a request",
			first: ["Customer Told", "Close Without Goods"],
		},
		"Bridge Market": {
			title: "Markets",
			about: "Each country we sell in, with its currency, company, warehouses, price lists and tax.",
			empty: "No market yet",
			none: "No market found",
			add: "Add a market",
		},
		"Sales Region": {
			title: "Sales Regions",
			about: "The places sales are made, such as Ghana or Togo, so that the accounts show each one.",
			empty: "No sales region yet",
			none: "No sales region found",
			add: "Add a sales region",
		},
		"Sales Channel": {
			title: "Sales Channels",
			about: "Where customers place their orders: the shop till, the desk, the web store or the app.",
			empty: "No sales channel yet",
			none: "No sales channel found",
			add: "Add a sales channel",
		},
		"Bridge Outgoing Change": {
			title: "Outgoing Changes",
			about: "Every update meant for a shop. Those marked Needs Attention or Not Confirmed wait for a person.",
			empty: "Nothing has been sent to a shop yet",
			none: "No update found",
			first: ["Try again now"],
		},
		"Bridge Send Attempt": {
			title: "Send Attempts",
			about: "Each time an update was tried, and what the shop answered. Nothing here needs doing.",
			empty: "Nothing has been tried yet",
			none: "No attempt found",
		},
		"Bridge Incoming Message": {
			title: "Incoming Messages",
			about: "What the shops told us, such as a new order. Those marked Needs Attention wait for a person.",
			empty: "No message from a shop yet",
			none: "No message found",
			first: ["Try again now"],
		},
		"Bridge Handling Attempt": {
			title: "Handling Attempts",
			about: "Each time a shop's message was dealt with, and how it went. Nothing here needs doing.",
			empty: "No message has been dealt with yet",
			none: "No attempt found",
		},
		"Bridge Store Product": {
			title: "Store Products",
			about: "The shops' own products, as last read. Match each one to our product, or leave it for later.",
			empty: "No shop's products have been read yet",
			none: "No product found",
		},
		"Bridge Import Run": {
			title: "Import Runs",
			about: "Each time a shop's products were read, and what was found. Reading changes nothing.",
			empty: "No shop's products have been read yet",
			none: "No reading found",
		},
		"Bridge Map Line": {
			title: "The Map",
			about: "What each category, attribute and brand of a shop is called in the PIM. Confirm the suggestions first.",
			empty: "Nothing to map yet",
			none: "Nothing found",
		},
		"Bridge Intake Batch": {
			title: "Intake Batches",
			about: "Each step that matched or took in products. Open one to see what it did, or to undo it.",
			empty: "Nothing has been taken in yet",
			none: "No batch found",
		},
		"Bridge Take-In Run": {
			title: "Take-In Runs",
			about: "Each time a shop's products were made into draft PIM products, with what was held back.",
			empty: "Nothing has been taken in yet",
			none: "No run found",
			first: ["Go on"],
		},
		"Bridge Intake Exception": {
			title: "Intake Exceptions",
			about: "What could not be read when a shop's products were taken in. Each one says why.",
			empty: "Nothing to look at",
			none: "Nothing found",
		},
		"Bridge Approved Product": {
			title: "Approved Products",
			about: "For a shop that is sent approved products by themselves: which are on their way, and what the others wait for.",
			empty: "No approval has been followed yet",
			none: "Nothing found",
		},
		"Bridge New Arrival": {
			title: "New Arrivals",
			about: "Products the store app made at a shop, until customers see them there. Each says what is still missing.",
			empty: "Nothing new at a shop",
			none: "Nothing found",
		},
		"Bridge Difference": {
			title: "Differences",
			about: "Where a shop shows something other than what we sent. Put it right, then mark it.",
			empty: "No difference found",
			none: "No difference found",
		},
		"Bridge Store Price Line": {
			title: "Store Price Lines",
			about: "The shops' wholesale and quantity prices beside ERPNext's. Nothing here changes a price.",
			empty: "No price has been read yet",
			none: "No price found",
		},
		"Bridge Product Feed": {
			title: "Product Feeds",
			about: "Product files for Google. A file is made here and downloaded: nothing is sent to Google.",
			empty: "No product file yet",
			none: "No product file found",
			add: "Add a product file",
			first: ["Make the file"],
		},
		"Bridge Picture Copy": {
			title: "Picture Copies",
			about: "The pictures and documents copied for the shops. One that could not be copied says why.",
			empty: "Nothing has been copied yet",
			none: "Nothing found",
		},
		"PIM WooCommerce Publication Profile": {
			title: "Store Profiles",
			about: "How each product is listed on a WooCommerce shop: on its own, or with choices.",
			empty: "No store profile yet",
			none: "No store profile found",
			add: "Add a store profile",
		},
		"PIM WooCommerce Plan Snapshot": {
			title: "Captured Plans",
			about: "What a shop would be given for a product, kept as it was on the day, so that it can be checked.",
			empty: "No plan has been captured yet",
			none: "No plan found",
		},
		"Bridge Picture Store": { first: ["Test the store"], keep: ["enabled", "clean_up", "secret_access_key"] },
		"AccessLobby Settings": { first: ["Test the connection"], keep: ["enabled", "client_secret", "only_accesslobby", "password_users"] },
		"AccessLobby Link": {
			title: "AccessLobby Links",
			about: "Which AccessLobby account opens which user here. Each person connects their own; deleting a line disconnects them.",
			empty: "Nobody has connected an account yet",
			none: "No link found",
		},
		"AccessLobby Session": {
			title: "AccessLobby Sessions",
			about: "Sign-ins made with AccessLobby in the last 30 days, and why each one ended.",
			empty: "Nobody has signed in with AccessLobby yet",
			none: "No session found",
		},
		"Bridge Erasure": {
			title: "Erased Customers' Details",
			about: "Each time a customer's details were erased because the customer asked: who did it, when, and how many records.",
			empty: "Nothing has been erased yet",
			none: "Nothing found",
		},
		"Bridge Alerts": {},
		"What Customers Asked For": {
			about: "What customers asked for and could not get, added up for whoever buys. Nothing here changes a request.",
		},
		"Shop Sales of Our Goods": {
			about: "What the shop sold of your company's goods, and what is due to you. Choose your company and the days.",
		},
	};
});

// A page and a form open at their top. Frappe means that too, but it moves the window, and the Desk
// scrolls in a frame of its own: whoever pressed a row far down a list landed in the middle of the
// form, below the line that says what to do. Lists keep their place, as Frappe has it, and a page
// that only changes its own address (the PIM's product page) moves itself.
(function (root) {
	if (!root.jQuery || !root.document || !root.frappe) return;
	let last = "";
	root.jQuery(root.document).on("page-change", function (event, page) {
		const route = root.frappe.get_route() || [];
		const by_address = route[0] === "Form" || route[0] === "store-home";
		const here = by_address ? route.slice(0, 4).join("/") : route[0] + " " + ((page && page.id) || "");
		const same = here === last;
		last = here;
		if (same || !page || page.disable_scroll_to_top) return;
		const frame = root.document.querySelector(".main-section");
		if (frame) frame.scrollTop = 0;
	});
})(typeof globalThis !== "undefined" ? globalThis : this);

// In a window, the Tab key at the end of a table's row closes the row before what was typed there is taken
// (Frappe 16.60.2, grid_row.js: without a form behind it, the row is drawn again from what it held). The cash
// at the start of a shift became 0.00 that way. It is taken first, as a click elsewhere does.
(function (root) {
	if (!root.jQuery || !root.document || !root.document.addEventListener) return;
	root.document.addEventListener(
		"keydown",
		function (event) {
			const box = event.target;
			if (event.key !== "Tab" || !box || !box.matches || !box.matches(".modal .grid-row input")) return;
			// A name that is chosen from a list, and a tick, are taken by themselves.
			if (box.type === "checkbox" || box.getAttribute("data-fieldtype") === "Link") return;
			root.jQuery(box).trigger("change");
		},
		true,
	);
})(typeof globalThis !== "undefined" ? globalThis : this);
