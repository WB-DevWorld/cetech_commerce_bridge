// The simple pages of the store app: what needs this person, the orders, one order on one page, and
// whether a product is in each shop. Everything is read through cetech_commerce_bridge/simple.py; the
// buttons call the same functions as the full pages, which stay where they are. Whoever may write down
// what a customer asked for and could not get has the way to that form and its list.
//
// Addresses: store-home, store-home/orders, store-home/orders/<group>, store-home/order/<name>,
// store-home/products. The way before the product (a customer's request, buying, receiving) is drawn by
// public/js/store_guided_requests.js (`storeGuidedRequests`), which also has store-home/requests/<list>
// and store-home/request/<name>; this page only gives it its place.
//
// The Dispatch Board and a rider's run (store-home/runs, store-home/run/<Delivery Trip>) are drawn by
// public/js/store_guided_runs.js (`storeGuidedRuns`).
//
// An order's steps, its one next action and the way back are drawn by store_guided_orders.js
// (`storeGuided`), the same as over ERPNext's forms. Without either file the page is as it was.

(function (root, factory) {
	const api = factory(root);
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.frappe.pages && root.frappe.pages["store-home"]) {
		root.frappe.pages["store-home"].on_page_load = function (wrapper) {
			root.frappe.ui.make_app_page({ parent: wrapper, title: root.__("Orders and Shops"), single_column: true });
			wrapper.store_view = api.start(wrapper, root);
		};
		root.frappe.pages["store-home"].on_page_show = function (wrapper) {
			if (wrapper.store_view) wrapper.store_view.show(root.frappe.get_route());
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
	const METHOD = "cetech_commerce_bridge.simple.";
	const ORDERS = "cetech_commerce_bridge.woocommerce.orders.";
	const DELIVERY = "cetech_commerce_bridge.woocommerce.delivery.";
	const COLLECTION = "cetech_commerce_bridge.collection.";
	const CAME_BACK = "cetech_commerce_bridge.guided.came_back.";
	const CHANGED = "cetech_commerce_bridge.guided.changed.";
	const AFTER_SALE = "cetech_commerce_bridge.guided.after_sale.";
	const PAGE = "store-home";
	// What a customer asked for and could not get (customer_requests.py): its own form and list.
	const REQUEST = "Bridge Customer Request";

	const GROUPS = {
		payments: "Check these payments",
		stopped: "Orders that need help",
		paid: "Paid orders to start",
		// Money a person still has to confirm at the shop (waiting_money.py).
		money: "Orders that wait for their money",
		submit: "Sales Orders to check",
		deliver: "Orders to deliver",
		// Whether goods a customer brought back are sent again (guided/came_back.py).
		back: "Goods that came back",
		// What a customer wants done about an order (guided/after_sale.py).
		asked: "Customers who came back about an order",
		// Orders a person made ready that the customer has not collected yet (collection.py, D79).
		collect: "Waiting to be collected",
	};

	// The lists of buying (guided/buying.py) that are a storekeeper's: goods to receive, to put on the shelf and
	// to bring from another shop or store.
	const RECEIVING = ["receive", "shelf", "bring"];
	// ... and those of accounts: a supplier's bill and its payment (guided/bills.py).
	const BILLS = ["bills", "pay"];
	// ... and their part of a shop's order: the payment, the customer's invoice (guided/orders.py) and the
	// cash our riders bring back (dispatch/cash.py).
	const MONEY = ["book", "invoices", "between", "rider_cash"];

	// The way before the product (public/js/store_guided_requests.js). Absent in a test that loads this file alone.
	function guidedRequests() {
		return root.storeGuidedRequests || null;
	}

	// The list of buying or receiving somebody works through (public/js/store_guided_list.js), where it is loaded.
	function guidedList() {
		return root.storeGuidedList || null;
	}

	// The Dispatch Board and a rider's run (public/js/store_guided_runs.js), where it is loaded.
	function guidedRuns() {
		return root.storeGuidedRuns || null;
	}

	// The line of an order (public/js/store_guided_orders.js), where it is loaded.
	function guided() {
		return root.storeGuided || null;
	}

	function t(text, values) {
		let out = typeof root.__ === "function" ? root.__(text) : text;
		(values || []).forEach(function (value, index) {
			out = out.split("{" + index + "}").join(value);
		});
		return out;
	}

	function esc(text) {
		return String(text === undefined || text === null ? "" : text)
			.replace(/&/g, "&amp;")
			.replace(/</g, "&lt;")
			.replace(/>/g, "&gt;")
			.replace(/"/g, "&quot;")
			.replace(/'/g, "&#39;");
	}

	function pill(state) {
		return '<span class="cb-pill cb-' + esc(state.tone) + '">' + esc(state.label) + "</span>";
	}

	function muted(text) {
		return text ? '<span class="cb-muted">' + esc(text) + "</span>" : "";
	}

	function back(to, label) {
		return '<button class="cb-btn link cb-back" data-go="' + esc(to) + '">‹ ' + esc(label) + "</button>";
	}

	function search(value, label) {
		return (
			'<form class="cb-search" role="search"><input type="search" enterkeyhint="search" aria-label="' +
			esc(label) +
			'" placeholder="' +
			esc(label) +
			'" value="' +
			esc(value) +
			'"><button class="cb-btn small">' +
			esc(t("Find")) +
			"</button></form>"
		);
	}

	// One order in a list. Why it stopped stands under its name, so that nobody opens it to find out.
	function orderRow(row, plain) {
		return (
			'<a class="cb-row" href="/desk/' +
			PAGE +
			"/order/" +
			encodeURIComponent(row.name) +
			'" data-order="' +
			esc(row.name) +
			'"><span class="cb-row-main"><span class="cb-row-name">' +
			esc(t("Order {0}", [row.number]) + ": " + row.customer) +
			"</span>" +
			(row.why ? '<span class="cb-why">' + esc(shorter(row.why)) + "</span>" : "") +
			todoHtml(row.todo) +
			muted([row.shop, row.placed, row.way, row.collect].filter(Boolean).join(" · ")) +
			'</span><span class="cb-row-end"><strong>' +
			esc(row.total) +
			"</strong>" +
			(plain ? "" : pill(row.state)) +
			"</span></a>"
		);
	}

	// What comes next on the order: the action when it is this person's, else where it stands and who acts.
	function todoHtml(todo) {
		if (!todo || !todo.words) return "";
		return '<span class="cb-todo' + (todo.mine ? " mine" : "") + '">' + esc(todo.mine ? t("Next: {0}", [todo.words]) : todo.words) + "</span>";
	}

	// The first sentence of the reason: the order's own page has all of it.
	function shorter(text) {
		const first = String(text).split(/(?<=[.!?])\s+(?=[A-Z])/)[0];
		return first.length > 140 ? first.slice(0, 137).replace(/\s+\S*$/, "") + "…" : first;
	}

	function homeHtml(data) {
		// Requests, buying and receiving have their own rows, each opening its task; the count of
		// customers to tell is then not said twice, nor is the way to a new request.
		const requests = guidedRequests() && data.requests ? guidedRequests().homeHtml(data.requests, { noStart: true }) : "";
		const start = guidedRequests() && data.requests && data.requests.takes ? guidedRequests().startHtml() : "";
		const market = guidedRequests() ? guidedRequests().marketHtml(data.market) : "";
		const buying = guidedRequests() ? data.buying || [] : [];
		const mine = data.groups.filter((group) => group.mine && !(requests && group.key === "tell"));
		const waits = mine.length || (requests && data.requests.mine) || buying.length;
		const drawn = (groups) => groups.map((group) => (group.kind === "tasks" && guided() ? guided().tasksHtml(group) : orderGroup(group))).join("");
		const tasks = mine.filter((group) => group.kind === "tasks");
		// Each kind of work as one block. Which block comes first is the person's own work (`data.lead`).
		const lists = (wanted) => (guidedRequests() ? buying.filter((group) => wanted(group.key)).map(guidedRequests().buyingHtml).join("") : "");
		const blocks = {
			receive: lists((key) => RECEIVING.includes(key)),
			buying: lists((key) => !RECEIVING.includes(key) && !BILLS.includes(key)),
			bills: lists((key) => BILLS.includes(key)),
			book: drawn(tasks.filter((group) => MONEY.includes(group.key))),
			goods: drawn(tasks.filter((group) => !MONEY.includes(group.key))),
			orders: drawn(mine.filter((group) => !["list", "line", "tasks"].includes(group.kind))),
			requests: requests,
			start: start + market,
		};
		const order = {
			sales: ["start", "orders", "requests", "goods", "receive", "buying", "book", "bills"],
			stock: ["receive", "goods", "orders", "requests", "buying", "book", "bills", "start"],
			buying: ["buying", "receive", "requests", "orders", "goods", "book", "bills", "start"],
			accounts: ["book", "bills", "orders", "requests", "goods", "receive", "buying", "start"],
		};
		let html = '<div class="cb-top"><h1>' + esc(data.first_name ? t("Hello {0}", [data.first_name]) : t("Hello")) + "</h1>";
		html += '<p class="cb-muted">' + esc(waits ? t("Here is what needs you, first things first.") : t("Nothing is waiting for you.")) + "</p></div>";
		if (data.sees_orders) html += search("", t("Find an order: number, name or phone"));
		html += (order[data.lead] || order.sales).map((key) => blocks[key]).join("");
		html += linesCard("", mine.filter((group) => group.kind === "list" || group.kind === "line"));
		html += linesCard(t("Waiting for a Sales Manager"), data.groups.filter((group) => !group.mine));
		html += '<nav class="cb-ways" aria-label="' + esc(t("Look something up")) + '">';
		if (data.sees_orders) html += way("orders", t("All orders"), t("Newest first"));
		if (data.sees_products) html += way("products", t("Is a product in the shops?"), t("See where each one stands"));
		if (data.takes_requests) {
			if (!start) html += does("ask", t("A customer asks for something we do not have"), t("Write it down, so that buying can start"));
			html += does("asked", t("What customers asked for"), t("Every request and where it stands"));
		}
		html += "</nav>";
		if (data.shops.length) {
			html += '<section class="cb-card"><h2>' + esc(t("Your shops")) + "</h2>";
			data.shops.forEach(function (shop) {
				html +=
					'<a class="cb-row" href="/desk/bridge-store-connection/' +
					encodeURIComponent(shop.name) +
					'"><span class="cb-row-main"><span class="cb-row-name">' +
					esc(shop.title) +
					'</span><span class="cb-line"><i class="cb-dot cb-' +
					esc(shop.tone) +
					'" aria-hidden="true"></i>' +
					esc(shop.line) +
					"</span></span></a>";
			});
			html += "</section>";
		}
		return html;
	}

	function way(to, title, hint) {
		return '<button class="cb-way" data-go="' + to + '"><strong>' + esc(title) + "</strong>" + muted(hint) + "</button>";
	}

	// A way that opens a full page of Frappe's, not one of this page's own.
	function does(act, title, hint) {
		return '<button class="cb-way" data-act="' + act + '"><strong>' + esc(title) + "</strong>" + muted(hint) + "</button>";
	}

	function orderGroup(group) {
		let html = '<section class="cb-card" data-group="' + esc(group.key) + '"><h2>' + esc(group.title) + ' <span class="cb-count">' + group.count + "</span></h2>";
		// A line under the title, for the group that has one (how many are past their last day to collect).
		html += group.note ? '<p class="cb-muted">' + esc(group.note) + "</p>" : "";
		html += group.rows.map((row) => orderRow(row, true)).join("");
		if (group.count > group.rows.length) {
			html += '<button class="cb-btn link" data-go="orders/' + esc(group.key) + '">' + esc(t("See all {0}", [group.count])) + "</button>";
		}
		return html + "</section>";
	}

	// Groups in one card, a line each: what is counted in a list, or what somebody else does.
	function linesCard(title, groups) {
		if (!groups.length) return "";
		let html = '<section class="cb-card">' + (title ? "<h2>" + esc(title) + "</h2>" : "");
		groups.forEach(function (group) {
			html +=
				'<button class="cb-row" ' +
				(group.kind === "list" ? 'data-list="' + esc(group.key) : 'data-go="orders/' + esc(group.key)) +
				'"><span class="cb-row-main"><span class="cb-row-name">' +
				esc(group.title) +
				"</span>" +
				muted(group.note) +
				'</span><span class="cb-count">' +
				group.count +
				' <span aria-hidden="true">›</span></span></button>';
		});
		return html + "</section>";
	}

	function ordersHtml(view) {
		let html = back("", t("Return to Orders and Shops")) + "<h1>" + esc(view.group ? t(GROUPS[view.group]) : t("Orders")) + "</h1>";
		html += search(view.search, t("Order number, name or phone"));
		if (!view.rows.length) {
			html += '<p class="cb-empty">' + esc(view.search ? t('No order matches "{0}".', [view.search]) : t("No orders here.")) + "</p>";
		} else {
			html += '<section class="cb-card">' + view.rows.map((row) => orderRow(row, Boolean(view.group))).join("") + "</section>";
		}
		if (view.more) html += '<button class="cb-btn wide" data-act="more">' + esc(t("Show more")) + "</button>";
		return html;
	}

	function buttonHtml(button, index) {
		return (
			'<button class="cb-btn' +
			// A press that takes something back ("minor") is never the dark one, also when it stands alone.
			(index || button.minor ? "" : " primary") +
			'" data-step="' +
			index +
			'">' +
			esc(button.label) +
			"</button>"
		);
	}

	// What to do now, with its buttons beside it. On a phone the full page folds them under "...".
	function nextHtml(step) {
		let html = '<section class="cb-card cb-next cb-edge-' + esc(step.tone) + '" aria-live="polite"><h2>' + esc(step.title) + "</h2>";
		if (step.why) html += "<p>" + esc(step.why) + "</p>";
		if (step.tip) html += "<p>" + esc(step.tip) + "</p>";
		if (step.who) html += '<p class="cb-muted">' + esc(step.who) + "</p>";
		if (step.buttons.length) html += '<div class="cb-buttons">' + step.buttons.map(buttonHtml).join("") + "</div>";
		// What the first button does, in a sentence, where the server says it.
		if (step.buttons.length && step.buttons[0].does) html += '<p class="cb-does">' + esc(step.buttons[0].does) + "</p>";
		return html + '<div class="cb-ask" hidden></div></section>';
	}

	function askHtml(question, label) {
		return (
			'<form><label for="cb-note">' +
			esc(question) +
			'</label><textarea id="cb-note" rows="3" maxlength="500" required></textarea><div class="cb-buttons"><button class="cb-btn primary">' +
			esc(label) +
			'</button><button type="button" class="cb-btn" data-act="leave">' +
			esc(t("Not now")) +
			"</button></div></form>"
		);
	}

	function orderHtml(order) {
		// With the order's path: the list it was opened from by name, the whole way, its steps and who
		// did what over the one next action, and the way back under it.
		const path = guided() && order.path;
		const queue = path ? guided().queueOf(path) : null;
		let html = queue ? back(queue.route, t("Return to {0}", [queue.label])) : back("orders", t("Orders"));
		// The heading names the order once; the line under it says whose it is (with its path) or,
		// without one, the shop and the day.
		html += "<h1>" + esc(t("Order {0}", [order.number])) + "</h1>";
		if (path) html += guided().topHtml(path, { named: true, placed: order.placed });
		else html += '<p class="cb-muted">' + esc([order.shop, order.placed].filter(Boolean).join(" · ")) + "</p>";
		html += nextHtml(path ? path.next : order.next);
		if (path) html += guided().bottomHtml(path, { noQueue: true });

		if (!order.total) {
			// An order that ERPNext could not take over: nobody read its goods yet, and 0.00 would be wrong.
			html += '<section class="cb-card"><h2>' + esc(t("What was bought")) + '</h2><p class="cb-muted">' + esc(t("ERPNext has the order's number only. Its goods, its customer and its total stand in the shop.")) + "</p></section>";
			return html;
		}
		html += '<section class="cb-card"><h2>' + esc(t("What was bought")) + "</h2>";
		order.lines.forEach(function (line) {
			html +=
				'<div class="cb-row"><span class="cb-row-main"><span class="cb-row-name">' +
				esc(line.quantity + " × " + (line.name || t("No name given"))) +
				"</span>" +
				muted(line.code) +
				(line.way ? muted(line.way) : "") +
				(line.known ? "" : '<span class="cb-why">' + esc(t("Not known in ERPNext yet")) + "</span>") +
				"</span><strong>" +
				esc(line.total) +
				"</strong></div>";
		});
		html += '<dl class="cb-sums">';
		order.money.forEach(function (row) {
			html += "<dt>" + esc(row.label) + "</dt><dd>" + esc(row.amount) + "</dd>";
		});
		html += '<dt class="cb-total">' + esc(t("Total")) + '</dt><dd class="cb-total">' + esc(order.total) + "</dd></dl>";
		if (order.paid_by) {
			html += '<p class="cb-muted">' + esc(t("Payment method: {0}", [order.paid_by]) + (order.payment_reference ? " · " + order.payment_reference : "")) + "</p>";
		}
		html += "</section>";

		const customer = order.customer;
		const delivery = order.delivery;
		html += '<section class="cb-card"><h2>' + esc(t("Customer and delivery")) + '</h2><dl class="cb-facts">';
		html += fact(t("Name"), esc(customer.name));
		html += fact(t("Phone"), customer.phone && (guided() ? guided().phoneHtml(customer.phone) : '<a href="tel:' + esc(String(customer.phone).replace(/[^+\d]/g, "")) + '">' + esc(customer.phone) + "</a>"));
		html += fact(t("Email"), customer.email && '<a href="mailto:' + esc(customer.email) + '">' + esc(customer.email) + "</a>");
		// ERPNext refuses such an address, so nothing is sent to it: somebody asks the customer.
		html += fact(t("Email as typed"), customer.email_mistyped && esc(customer.email_mistyped) + " " + muted(t("This is no email address that works. Ask the customer for the right one.")));
		html += fact(t("Delivery"), esc(delivery.how));
		html += fact(t("When"), esc(delivery.when));
		// Somebody else than whoever ordered gets the goods: their name, and their own number where the shop has one.
		html += fact(t("Goes to"), delivery.who && esc([delivery.who, delivery.phone_of ? null : delivery.phone].filter(Boolean).join(" · ")));
		html += fact(t("Where"), esc(delivery.where));
		// Of an order that goes both ways: these goods wait for the customer, and the rest goes to the address.
		html += fact(t("To collect"), esc(delivery.collected));
		html += fact(t("Collect in cash"), esc(delivery.collect));
		html += fact(t("Their note"), esc(customer.note));
		html += "</dl></section>";

		html += '<section class="cb-papers" aria-label="' + esc(t("Its records")) + '">';
		order.papers.forEach(function (paper, index) {
			html += '<button class="cb-btn small" data-paper="' + index + '">' + esc(paper.label) + "</button>";
		});
		if (order.at_the_shop && guided()) html += '<button class="cb-btn small" data-act="shop">' + esc(t("This order in the shop")) + "</button>";
		return html + '<button class="cb-btn small" data-act="full">' + esc(t("Every detail")) + "</button></section>";
	}

	function fact(label, html) {
		return html ? "<dt>" + esc(label) + "</dt><dd>" + html + "</dd>" : "";
	}

	function productsHtml(view) {
		let html = back("", t("Return to Orders and Shops")) + "<h1>" + esc(t("Is it in the shops?")) + "</h1>";
		html += search(view.search, t("Product name or code"));
		if (!view.rows.length) {
			return html + '<p class="cb-empty">' + esc(view.search ? t('No product matches "{0}".', [view.search]) : t("There are no products yet.")) + "</p>";
		}
		if (!view.search) html += '<p class="cb-muted">' + esc(t("The products changed last. Search for any other.")) + "</p>";
		view.rows.forEach(function (row) {
			html += '<section class="cb-card"><h2>' + esc(row.title) + "</h2>";
			if (!row.approved) html += '<p class="cb-muted">' + esc(t("Not approved in the PIM yet, or open for changes.")) + "</p>";
			html += shopsHtml(row.shops) + "</section>";
		});
		return html + '<p class="cb-muted">' + esc(t("“The shop has it” means the shop accepted it. Look at the shop itself to see what customers see: a new product can arrive there hidden.")) + "</p>";
	}

	function shopsHtml(shops) {
		if (!shops.length) return '<p class="cb-muted">' + esc(t("No shop is connected yet.")) + "</p>";
		return shops
			.map(function (shop) {
				return '<div class="cb-row"><span class="cb-row-main"><span class="cb-row-name">' + esc(shop.title) + "</span>" + muted(shop.note) + "</span>" + pill(shop) + "</div>";
			})
			.join("");
	}

	// What stands on a page that did not open: why, and one way on. ``instead``: where this person does their
	// part of the order, or null. ``refused`` is for whoever has another job, ``another`` for a login that ERPNext
	// keeps to other companies than the order's.
	function notOpenedHtml(why, where, instead) {
		const home = (kind) => '<button class="cb-btn ' + kind + '" data-go="">' + esc(t("Go to Orders and Shops")) + "</button>";
		let words;
		let ways = home("primary");
		if (why === "refused" || why === "another") {
			words = why === "another" ? t("Another company sells this order, and your login is kept to the companies you work for.") : {
				order: t("This page is for whoever sells the shops' orders. Your login does not open it."),
				orders: t("This list is for whoever sells the shops' orders. Your login does not open it."),
			}[where] || t("Your login does not open this page.");
			if (instead) {
				words += " " + t("Your part of order {0} is on its Sales Order.", [instead.number]);
				ways = '<button class="cb-btn primary" data-act="instead">' + esc(t("Open the Sales Order")) + "</button> " + home("");
			} else {
				words += " " + t("What needs you is on your first page.");
			}
		} else if (why === "gone") {
			words = t("There is nothing at this address any more, or a part of the link is missing.");
		} else {
			words = t("This page could not be opened. Check your connection and try again.");
			ways = '<button class="cb-btn primary" data-act="again">' + esc(t("Try again")) + "</button>" + (where === "home" ? "" : " " + home(""));
		}
		return '<div class="cb-empty" role="alert"><p>' + esc(words) + '</p><div class="cb-buttons">' + ways + "</div></div>";
	}

	// ---- The page itself ----------------------------------------------------------------------

	function start(wrapper, scope) {
		const frappe = scope.frappe;
		const el = scope.document.createElement("div");
		el.className = "cb-simple";
		scope.$(wrapper).find(".layout-main-section").empty().append(el);
		let view = { name: "" };
		let asked = 0;
		// What was typed in the first page's box, for the list of orders that opens.
		let wanted = "";

		function call(method, args, options) {
			return new Promise(function (resolve, reject) {
				frappe.call(
					Object.assign(
						{
							method: method.indexOf(".") === -1 ? METHOD + method : method,
							args: args || {},
							callback: (response) => resolve(response.message),
							error: reject,
						},
						options || {}
					)
				);
			});
		}

		function go(to) {
			frappe.set_route.apply(frappe, [PAGE].concat(String(to || "").split("/").filter(Boolean)));
		}

		// The browser's tab names what is open. Frappe names it when the page is made and leaves it alone
		// after that, so a request opened from a Material Request stood in a tab named for the form.
		function tabTitle(name) {
			if (frappe.utils && frappe.utils.set_title) frappe.utils.set_title(String(name || "").trim() || t("Orders and Shops"));
		}

		// Drawing removes what had the focus: it goes to the heading, so that somebody on a keyboard or
		// a screen reader does not start again from the top of the menu.
		let lost = false;
		function draw(html) {
			const at = scope.document.activeElement;
			lost = lost || Boolean(at && at !== el && el.contains(at));
			el.innerHTML = html;
			const named = el.querySelector("h1");
			tabTitle(named && view.name !== "home" ? named.textContent : "");
			const heading = lost && named;
			if (!heading) return;
			lost = false;
			heading.tabIndex = -1;
			heading.focus({ preventScroll: true });
		}

		function show(route) {
			const where = route[1] || "home";
			const ticket = ++asked;
			function notOpened(why, instead) {
				view = { name: "failed", again: () => show(route), instead: instead && instead.sales_order };
				draw(notOpenedHtml(why, where, instead));
			}
			function open(promise, work) {
				promise.then(
					function (answer) {
						if (ticket !== asked) return;
						if (answer && answer.not_opened) return notOpened(answer.not_opened, answer.instead);
						work(answer);
					},
					() => ticket === asked && notOpened("", null)
				);
			}
			// Somebody passes on the address of a page, and the other person's login may not read it: until
			// 27 Dec 2026 a box named a record type and a permission, and the page blamed the connection.
			function read(what, args) {
				return call("opened", { what: what.split(".").pop(), args: JSON.stringify(args || {}) }).then(function (found) {
					if (found.refused || found.gone) return { not_opened: found.gone ? "gone" : found.another_company ? "another" : "refused", instead: found.instead };
					return found.answer;
				});
			}
			draw('<p class="cb-empty" role="status">' + esc(t("Opening…")) + "</p>");
			if (where === "orders") {
				const group = Object.prototype.hasOwnProperty.call(GROUPS, route[2]) ? route[2] : "";
				view = { name: "orders", group: group, search: wanted, rows: [], more: false };
				open(read("orders", { group: group, search: wanted }), (answer) => took(answer, true));
				wanted = "";
			} else if (where === "tasks" && guided()) {
				view = { name: "tasks" };
				open(read("tasks", { group: route[2] || "" }), function (group) {
					draw(guided().tasksPageHtml(group));
					guided().backAtRow(el);
				});
			} else if (where === "order" && route[2]) {
				view = { name: "order" };
				open(read("order", { name: route[2] }), tookOrder);
			} else if (where === "products") {
				view = { name: "products", search: "", rows: [] };
				open(read("products"), tookProducts);
			} else if (guidedRequests() && guidedRequests().shows(where)) {
				// One request, or one list of them: read and drawn by the guided file.
				view = { name: "guided" };
				open(guidedRequests().load(read, route), (answer) => draw(guidedRequests().pageHtml(route, answer)));
			} else if (guidedRuns() && guidedRuns().shows(where)) {
				view = { name: "guided" };
				open(guidedRuns().load(read, route), (answer) => draw(guidedRuns().pageHtml(route, answer)));
			} else {
				view = { name: "home" };
				open(call("home"), function (data) {
					view.groups = data.groups;
					draw(homeHtml(data));
					if (guidedList()) guidedList().backAtList(el);
				});
			}
		}

		function took(answer, afresh) {
			view.rows = afresh ? answer.rows : view.rows.concat(answer.rows);
			view.more = answer.more;
			draw(ordersHtml(view));
		}

		function tookOrder(order) {
			// The buttons pressed are the ones drawn: those of the order's path, where there is one.
			if (guided() && order.path) order.next = order.path.next;
			view.order = order;
			draw(orderHtml(order));
			if (guided() && order.path) guided().askNext(order.path, el);
		}

		function tookProducts(answer) {
			view.rows = answer.rows;
			draw(productsHtml(view));
		}

		// Frappe shows the server's own words in a dialog; the page stays as it is.
		function said() {}

		// A press was refused because somebody did it in the meantime: the page behind the words is read afresh.
		const again = () => show(frappe.get_route());

		// The presses of the requests' pages, and of the riders', are those files' own.
		[guidedList(), guidedRequests(), guidedRuns()].forEach((file) => file && file.listen(el, { frappe: frappe, call: call, draw: draw, go: go, again: again }));

		// After a press of the order's line: the order's page, or the list, as it stands now.
		const afresh = () => (view.order ? call("order", { name: view.order.name }).then(tookOrder) : again());

		function busy(on) {
			el.querySelectorAll("button").forEach(function (button) {
				button.disabled = on;
			});
		}

		// The presses of the store order itself. Any other press of its card opens, makes or changes a record of
		// ERPNext (Make its Delivery Note, Send it again), and is the order's line's own, the same as over
		// ERPNext's forms: this page once knew only its own, and those buttons did nothing but freeze it.
		function isOwn(step) {
			return !step.method && Object.prototype.hasOwnProperty.call(waysOf(view.order), step.action);
		}

		function waysOf(order, note) {
			return {
				make: [ORDERS + "make_sales_orders", { names: JSON.stringify([order.name]) }],
				accept_payment: [ORDERS + "accept_payment", { name: order.name, note: note }],
				deal_with: [ORDERS + "deal_with", { name: order.name, note: note }],
				make_again: [CHANGED + "make_again", { name: order.name, note: note }],
				delivery_note: [DELIVERY + "make_delivery_note", { name: order.name }],
				ready_to_collect: [COLLECTION + "ready_to_collect", { name: order.name }],
				not_ready_after_all: [COLLECTION + "not_ready_after_all", { name: order.name }],
				nothing_more: [CAME_BACK + "nothing_more", { sales_order: order.path && order.path.sales_order, note: note }],
				hold: [AFTER_SALE + "hold", { sales_order: order.path && order.path.sales_order }],
				not_after_all: [AFTER_SALE + "not_after_all", { sales_order: order.path && order.path.sales_order, note: note }],
			};
		}

		function doStep(step, note) {
			const order = view.order;
			const way = waysOf(order, note)[step.action];
			busy(true);
			const ticket = asked;
			return call(way[0], way[1])
				.then(function (answer) {
					if (step.action === "delivery_note" && answer && answer.name) {
						return frappe.set_route("Form", "Delivery Note", answer.name);
					}
					return call("order", { name: order.name }).then(function (fresh) {
						if (ticket !== asked) return;
						const next = guided() && fresh.path ? fresh.path.next : fresh.next;
						const same = next.title === order.next.title && next.why === order.next.why;
						tookOrder(fresh);
						// Pressed, and nothing moved: say so, or it looks as if the button did not work.
						frappe.show_alert(
							same
								? { message: t("It still waits for the same reason."), indicator: "orange" }
								: { message: t("Done"), indicator: "green" }
						);
						el.scrollIntoView({ block: "start" });
					});
				})
				.catch(said)
				.finally(function () {
					busy(false);
				});
		}

		el.addEventListener("click", function (event) {
			const at = event.target.closest("[data-go], [data-order], [data-list], [data-step], [data-paper], [data-act]");
			if (!at || !el.contains(at)) return;
			if (event.ctrlKey || event.metaKey || event.shiftKey) return;
			const data = at.dataset;
			if (guided() && String(data.act || "").indexOf("sg") === 0) {
				// A step, the way back, or something else that is open: the order's line knows it.
				event.preventDefault();
				// Frappe follows the address of every link that is pressed. A row that starts a new record has
				// the old one's address, and whichever of the two opened last stayed on the screen.
				if (data.make) event.stopPropagation();
				guided().clicked(at, view.order && view.order.path, { frappe: frappe, reload: afresh });
			} else if (data.order !== undefined) {
				event.preventDefault();
				// Kept, so that the order's page can name the list to return to.
				const group = at.closest("[data-group]");
				const rows = Array.from((group || el).querySelectorAll("[data-order]")).map((row) => row.dataset.order);
				if (guided()) guided().remember(data.order, group ? group.dataset.group : view.group || "", rows.slice(rows.indexOf(data.order) + 1));
				go("order/" + data.order);
			} else if (data.go !== undefined) {
				go(data.go);
			} else if (data.list) {
				const group = view.groups.find((row) => row.key === data.list);
				frappe.set_route("List", group.list, "List", group.filters);
			} else if (data.paper) {
				const paper = view.order.papers[Number(data.paper)];
				frappe.set_route("Form", paper.doctype, paper.name);
			} else if (data.step) {
				const step = view.order.next.buttons[Number(data.step)];
				if (step.action === "open") return frappe.set_route("Form", step.doctype, step.name);
				if (step.action === "route") return frappe.set_route(step.route);
				if (guided() && !isOwn(step)) return guided().act(step, view.order.path, { frappe: frappe, reload: afresh });
				// A press the shop may tell the customer about is asked once more (Ready to Collect), and so
				// is taking it back (Not Ready After All).
				if (step.confirm) return frappe.confirm(esc(step.confirm), () => doStep(step));
				if (!step.ask) return doStep(step);
				const box = el.querySelector(".cb-ask");
				box.innerHTML = askHtml(step.ask, step.label);
				box.hidden = false;
				el.querySelector(".cb-next > .cb-buttons").hidden = true;
				box.querySelector("textarea").focus();
				view.asking = step;
			} else if (data.act === "leave") {
				const box = el.querySelector(".cb-ask");
				box.hidden = true;
				box.innerHTML = "";
				const buttons = el.querySelector(".cb-next > .cb-buttons");
				buttons.hidden = false;
				buttons.querySelector("button").focus();
			} else if (data.act === "again") {
				view.again();
			} else if (data.act === "instead") {
				frappe.set_route("Form", "Sales Order", view.instead);
			} else if (data.act === "more") {
				busy(true);
				call("orders", { group: view.group, search: view.search, start: view.rows.length })
					.then((answer) => took(answer, false))
					.catch(said)
					.finally(() => busy(false));
			} else if (data.act === "shop") {
				guided().act({ action: "shop", url: view.order.at_the_shop }, null, { frappe: frappe });
			} else if (data.act === "full") {
				frappe.set_route("Form", "Bridge Store Order", view.order.name);
			} else if (data.act === "ask") {
				frappe.new_doc(REQUEST);
			} else if (data.act === "asked") {
				frappe.set_route("List", REQUEST, "List");
			}
		});

		el.addEventListener("submit", function (event) {
			event.preventDefault();
			if (event.target.closest(".cb-ask")) {
				const note = event.target.querySelector("textarea").value.trim();
				if (note) doStep(view.asking, note);
				return;
			}
			const typed = event.target.querySelector("input").value.trim();
			if (view.name === "home") {
				wanted = typed;
				go("orders");
				return;
			}
			view.search = typed;
			const ticket = ++asked;
			const method = view.name === "products" ? "products" : "orders";
			call(method, { search: view.search, group: view.group || "" })
				.then(function (answer) {
					if (ticket !== asked) return;
					if (method === "products") tookProducts(answer);
					else took(answer, true);
				})
				.catch(said);
		});

		return { show: show };
	}

	return {
		GROUPS: GROUPS,
		askHtml: askHtml,
		esc: esc,
		homeHtml: homeHtml,
		nextHtml: nextHtml,
		notOpenedHtml: notOpenedHtml,
		orderHtml: orderHtml,
		ordersHtml: ordersHtml,
		productsHtml: productsHtml,
		shorter: shorter,
		start: start,
	};
});
