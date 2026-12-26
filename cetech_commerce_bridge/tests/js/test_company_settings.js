// The page Company Settings (commerce_bridge/page/company_settings): what a person reads on it.
// The owner, 26 Dec 2026: a company's settings hold everywhere, a storefront, location, market or
// country keeps only what differs, every value says where it comes from, and a closed day never
// stops a customer ordering or paying.
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");

global.__ = (text) => text;

const page = require(path.resolve(__dirname, "..", "..", "commerce_bridge", "page", "company_settings", "company_settings.js"));

function setting(values) {
	return Object.assign(
		{
			key: "same_day_until",
			label: "Same-day Delivery: Paid Before",
			about: "An order paid before this time is promised for the same day.",
			group: "Delivery Days and Times",
			kind: "time",
			kept: "15:00",
			words: "3:00 pm",
			level: null,
			target: null,
			record: null,
			passed_over: [],
			differs: [],
			built_in: "15:00",
			built_in_words: "3:00 pm",
		},
		values
	);
}

function company(values) {
	return Object.assign(
		{
			companies: ["CETECH Ghana", "Consolidated Businesses"],
			company: "CETECH Ghana",
			can_write: true,
			settings: [setting()],
			about_groups: { "Delivery Days and Times": "ERPNext works out the day promised to a customer with these." },
			days: [],
			elsewhere: [],
			holiday_list: "Ghana 2027",
			order: ["Storefront", "Location", "Market", "Country"],
			levels: {
				Storefront: [
					{ target: "Matlao app", record: "abc", enabled: true, settings: 1, days: 2 },
					{ target: "CETECH web store", record: null, enabled: true, settings: 0, days: 0 },
				],
				Location: [],
				Market: [],
				Country: [],
			},
			choices: { Storefront: ["CETECH web store", "Matlao app"], Location: ["Stores - CG"], Market: [], Country: ["Ghana", "Togo"] },
			whole: null,
		},
		values
	);
}

test("where a value comes from is said in words", () => {
	assert.equal(page.fromWords({ level: null }), "The usual value");
	assert.equal(page.fromWords({ level: "Whole Company" }), "From the company");
	assert.equal(page.fromWords({ level: "Storefront", target: "Matlao app" }), "From Matlao app (storefront)");
	assert.equal(page.fromWords({ level: "Country", target: "Togo" }), "From Togo (country)");
	assert.equal(page.dayFromWords({ why: "holiday_list", level: "Whole Company" }), "From the company's holiday list in ERPNext");
	assert.equal(page.dayFromWords({ why: "shop_list" }), "From the shop's own holiday list");
	assert.equal(page.dayFromWords({ why: "weekday" }), "No delivery on this day of the week");
	assert.equal(page.dayFromWords({ why: "place", level: "Location", target: "Stores - CG" }), "From Stores - CG (location)");
});

test("numbers agree with their words", () => {
	assert.equal(page.placeLine({ record: null }), "Follows the company in everything");
	assert.equal(page.placeLine({ record: "a", enabled: true, settings: 1, days: 0 }), "1 setting differs");
	assert.equal(page.placeLine({ record: "a", enabled: true, settings: 2, days: 1 }), "2 settings differ · 1 day differs");
	assert.equal(page.placeLine({ record: "a", enabled: false, settings: 2, days: 1 }), "Its exceptions are set aside (not enabled)");
});

test("the company's page says the usual value, who differs, and how to change it", () => {
	const html = page.companyHtml(
		company({
			settings: [setting({ differs: [{ level: "Storefront", target: "Matlao app", record: "abc", kept: "16:00", words: "4:00 pm", note: null }] })],
		})
	);
	assert.match(html, /<h1>Settings of CETECH Ghana<\/h1>/);
	assert.match(html, /The usual value/);
	assert.match(html, /Differs at:.*Matlao app \(storefront\)<\/a>: 4:00 pm/);
	assert.match(html, /data-act="change" data-key="same_day_until">Change</);
	// Nothing was chosen for the company, so there is nothing to go back from.
	assert.doesNotMatch(html, /Back to the usual value/);
	// The tab of a level says how many of its places differ.
	assert.match(html, /Storefronts <span class="cs-count">1 differs<\/span>/);
	// The order of who wins, with the company always last.
	assert.match(html, /When Two Exceptions Disagree/);
	assert.match(html, /data-act="down" data-level="Storefront"/);
	assert.doesNotMatch(html, /data-act="up" data-level="Storefront"/);
	assert.match(html, /Always last/);
});

test("a value chosen for the company can go back to the usual one", () => {
	const html = page.companyHtml(company({ settings: [setting({ level: "Whole Company", kept: "14:00", words: "2:00 pm" })] }));
	assert.match(html, /Chosen for the company/);
	assert.match(html, /data-act="follow" data-key="same_day_until">Back to the usual value</);
});

test("somebody who may only read gets no button that changes anything", () => {
	const html = page.companyHtml(company({ can_write: false, days: [{ day: "2027-01-01", words: "Friday, 1 January 2027", open: false, why: "place", level: "Whole Company", differs: [] }] }));
	assert.doesNotMatch(html, /data-act="(change|follow|add-day|follow-day|up|down)"/);
	// And is told why, and who can.
	assert.match(html, /You can read these settings\. A System Manager or a PIM Manager changes them\./);
	assert.doesNotMatch(page.companyHtml(company()), /You can read these settings/);
});

test("closed days say that customers can still order and pay", () => {
	const html = page.companyHtml(
		company({
			days: [
				{
					day: "2027-01-01",
					words: "Friday, 1 January 2027",
					open: false,
					why: "holiday_list",
					level: "Whole Company",
					target: "Ghana 2027",
					description: "New Year's Day",
					differs: [{ level: "Storefront", target: "Matlao app", record: "abc", open: true, description: null }],
				},
			],
			elsewhere: [{ day: "2027-01-04", words: "Monday, 4 January 2027", level: "Location", target: "Stores - CG", record: "def", open: false, description: "Stock count" }],
		})
	);
	assert.match(html, /Customers can still order and pay on it, at any hour: a closed day only moves the day they are promised\./);
	assert.match(html, /Friday, 1 January 2027/);
	assert.match(html, /From the company&#39;s holiday list in ERPNext/);
	assert.match(html, /Open at Matlao app \(storefront\)/);
	// A day of the holiday list is changed in ERPNext, so it has no Remove here.
	assert.doesNotMatch(html, /data-act="follow-day"/);
	assert.match(html, /In one place only/);
	assert.match(html, /Stock count/);
	assert.match(html, /href="\/desk\/holiday-list\/Ghana%202027"/);
	// ERPNext's list has the final say over a shop's own list, and serves staff holidays too: the
	// page says so, and one press keeps delivering on such a day (the owner, 26 Dec 2026).
	assert.match(html, /have no delivery either, in every shop\. ERPNext uses the same list for staff holidays, so a day added there for staff stops deliveries too\./);
	assert.match(html, /data-act="flip-day" data-day="2027-01-01" data-what="Open" data-description="New Year&#39;s Day">Deliver on this day all the same</);
	assert.match(html, /a day is closed when either closes it, so the shop&#39;s list cannot open a day that ERPNext closes/);
	assert.doesNotMatch(html, /stands in for/);
	// Kept open by the company, the day says what it overrules and how to take that away.
	const kept = page.companyHtml(
		company({
			days: [
				{
					day: "2027-01-01",
					words: "Friday, 1 January 2027",
					open: true,
					why: "place",
					level: "Whole Company",
					target: null,
					description: "New Year's Day",
					passed_over: [{ level: "Whole Company", target: "Ghana 2027", record: null, open: false, description: "New Year's Day", why: "holiday_list" }],
					differs: [],
				},
			],
		})
	);
	assert.match(kept, /The company&#39;s holiday list in ERPNext closes this day\. It is kept open here, so deliveries run\./);
	assert.match(kept, /data-act="follow-day" data-day="2027-01-01">Remove</);
	assert.doesNotMatch(kept, /data-act="flip-day"/);
	// Somebody who may only read gets the words and no button.
	const read = page.companyHtml(company({ can_write: false, days: [{ day: "2027-01-01", words: "Friday, 1 January 2027", open: false, why: "holiday_list", level: "Whole Company", target: "Ghana 2027", differs: [] }] }));
	assert.doesNotMatch(read, /data-act="flip-day"/);
});

test("the places of a level: who differs first, and a location is added only when it differs", () => {
	const storefronts = page.levelHtml(company(), "Storefront");
	assert.match(storefronts, /Matlao app<\/span><span class="cs-muted">1 setting differs · 2 days differ/);
	assert.match(storefronts, /CETECH web store<\/span><span class="cs-muted">Follows the company in everything/);
	assert.doesNotMatch(storefronts, /data-act="add-place"/);
	const locations = page.levelHtml(company(), "Location");
	assert.match(locations, /No location differs from the company\./);
	assert.match(locations, /data-act="add-place" data-level="Location">Add an exception for a location</);
});

test("one place says what differs there, what it takes from the company, and how to go back", () => {
	const html = page.placeHtml(company(), {
		company: "CETECH Ghana",
		level: "Storefront",
		target: "Matlao app",
		record: "abc",
		enabled: true,
		can_write: true,
		settings: [
			setting({ here: true, level: "Storefront", target: "Matlao app", kept: "16:00", words: "4:00 pm" }),
			setting({ key: "next_day_until", label: "Next-day Delivery: Paid By", here: false, level: "Whole Company", kept: "18:00", words: "6:00 pm" }),
		],
		days: [
			{ day: "2027-01-01", words: "Friday, 1 January 2027", open: false, why: "holiday_list", level: "Whole Company", here: false, description: "New Year's Day" },
			{ day: "2027-01-04", words: "Monday, 4 January 2027", open: false, why: "place", level: "Storefront", target: "Matlao app", here: true, description: "Stock count" },
			{
				day: "2027-03-06",
				words: "Saturday, 6 March 2027",
				open: true,
				why: "place",
				level: "Storefront",
				target: "Matlao app",
				here: true,
				description: "Independence Day",
				passed_over: [{ level: "Whole Company", target: "Ghana 2027", open: false, why: "holiday_list" }],
			},
		],
	});
	// A day kept here says so, and what it stands against, rather than naming the page it is on.
	assert.doesNotMatch(html, /From Matlao app/);
	assert.match(html, /The company&#39;s holiday list in ERPNext says closed, and was passed over\./);
	assert.match(html, /A storefront of CETECH Ghana\. It follows the company in everything, except where it says Differs here\./);
	assert.match(html, /Differs here/);
	assert.match(html, /data-act="follow" data-key="same_day_until">Follow the company again</);
	assert.match(html, /From the company/);
	assert.match(html, /data-act="change" data-key="next_day_until">Make it differ here</);
	assert.match(html, /data-act="flip-day" data-day="2027-01-01" data-what="Open"[^>]*>Open here on this day</);
	assert.match(html, /data-act="follow-day" data-day="2027-01-04">Follow the company again</);
	assert.match(html, /‹ Storefronts/);
});

test("a case shows who won and who was passed over", () => {
	const html = page.checkHtml(company(), { Storefront: "Matlao app", Country: "Togo" }, {
		order: ["Storefront", "Location", "Market", "Country"],
		settings: [
			setting({
				level: "Storefront",
				target: "Matlao app",
				kept: "16:00",
				words: "4:00 pm",
				passed_over: [
					{ level: "Country", target: "Togo", kept: "12:00", words: "12:00 noon" },
					{ level: "Whole Company", target: null, kept: "14:00", words: "2:00 pm" },
				],
			}),
		],
		days: [],
	});
	assert.match(html, /<option value="Matlao app" selected>/);
	assert.match(html, /<option value="Togo" selected>/);
	assert.match(html, /From Matlao app \(storefront\)/);
	assert.match(html, /Togo \(country\) says 12:00 noon, and was passed over\./);
	assert.match(html, /The company says 2:00 pm, and was passed over\./);
	assert.match(html, /The order of who wins: storefront, location, market, country, then the whole company\./);
	assert.doesNotMatch(html, /data-act="change"/);
});

test("a case names the shop's own holiday list when an exception was kept against it", () => {
	const html = page.dayHtml(
		{ day: "2027-01-01", words: "Friday, 1 January 2027", open: true, why: "place", level: "Storefront", target: "Matlao app", passed_over: [{ level: null, target: null, open: false, why: "shop_list" }] },
		"check",
		false
	);
	assert.match(html, /From Matlao app \(storefront\)/);
	assert.match(html, /The shop&#39;s own holiday list says closed, and was passed over\./);
});

// The page with stand-ins for the browser and for Frappe: what it asks the server for, in order.
test("a day closed where the goods leave from says so, and why the storefront's Open did not open it", () => {
	// The POII team's review, 26 Dec 2026: a warehouse closed for a stock count, a web store marked Open.
	const html = page.dayHtml(
		{
			day: "2027-01-05",
			words: "Tuesday, 5 January 2027",
			open: false,
			why: "place",
			level: "Location",
			target: "Main Store - CG",
			description: "Stock count",
			location_decides: true,
			passed_over: [
				{ level: "Storefront", target: "CETECH web store", open: true, why: "place" },
				{ level: "Whole Company", target: null, open: false, why: "place" },
			],
		},
		"check",
		false
	);
	assert.match(html, /The goods leave from Main Store - CG, which is closed on this day/);
	assert.match(html, /CETECH web store \(storefront\) says open, but that does not open the place the goods leave from\./);
	assert.match(html, /The company says closed, and was passed over\./);
	assert.match(html, />Closed</);
	// By its days of the week, in the same words.
	const weekday = page.dayHtml(
		{ day: "2027-01-02", words: "Saturday, 2 January 2027", open: false, why: "weekday", level: "Location", target: "Main Store - CG", location_decides: true, passed_over: [{ level: "Storefront", target: "Matlao app", open: true, why: "place" }] },
		"check",
		false
	);
	assert.match(weekday, /The goods leave from Main Store - CG, which has no delivery on this day of the week/);
	assert.match(weekday, /Matlao app \(storefront\) says open, but that does not open the place the goods leave from\./);
	// A location that closed a day nobody opened decides it as any place does.
	const plain = page.dayHtml({ day: "2027-01-05", words: "Tuesday, 5 January 2027", open: false, why: "place", level: "Location", target: "Main Store - CG", passed_over: [] }, "check", false);
	assert.match(plain, /From Main Store - CG \(location\)/);
});

test("a case says that a location's days of the week count beside the winner's", () => {
	const html = page.settingHtml(
		setting({
			level: "Storefront",
			target: "Matlao app",
			kept: "Mon, Tue, Wed, Thu, Fri, Sat, Sun",
			words: "Every day",
			passed_over: [{ level: "Whole Company", target: null, kept: "Mon, Tue, Wed, Thu, Fri, Sat", words: "Monday to Saturday" }],
			also_counts: [{ level: "Location", target: "Main Store - CG", kept: "Mon, Tue, Wed, Thu, Fri", words: "Monday to Friday" }],
		}),
		"check",
		false
	);
	assert.match(html, /Main Store - CG \(location\) says Monday to Friday, and that counts too: the goods leave from there, so a day needs both\./);
	assert.match(html, /The company says Monday to Saturday, and was passed over\./);
	assert.doesNotMatch(html, /Main Store - CG \(location\) says Monday to Friday, and was passed over/);
});

test("each place's page says what a closed location does, in the words that fit the place", () => {
	const base = { company: "CETECH Ghana", record: null, enabled: true, can_write: true, settings: [], days: [] };
	const storefront = page.placeHtml(company({}), Object.assign({ level: "Storefront", target: "Matlao app" }, base));
	assert.match(storefront, /A day that is closed at the location the goods leave from stays closed, whatever is written here\./);
	const location = page.placeHtml(company({}), Object.assign({ level: "Location", target: "Main Store - CG" }, base));
	assert.match(location, /A day closed here is closed for every order whose goods leave from here/);
	assert.doesNotMatch(location, /whatever is written here/);
	// And the company's page, where the order of who wins is chosen.
	assert.match(page.companyHtml(company({})), /One thing stands outside this order: a day closed at the location the goods leave from stays closed/);
});

test("a storefront's page says what each of its shops reads from here, and what it does not", () => {
	const base = { company: "CETECH Ghana", level: "Storefront", target: "Web store", record: null, enabled: true, can_write: true, settings: [], days: [] };
	const shops = [
		{ store: "woo_main", kind: "woocommerce", reads: false },
		{ store: "woo_north", kind: "woocommerce", reads: true },
		{ store: "medusa_main", kind: "medusa", reads: false },
		{ store: "medusa_north", kind: "medusa", reads: true },
	];
	const html = page.placeHtml(company({}), Object.assign({ shops }, base));
	assert.match(html, /<h2>What the Shop Reads from Here<\/h2>/);
	assert.match(html, /woo_main reads nothing from here yet: its closed days and times are set in the shop itself\. A System Manager switches the reading on, on the shop&#39;s Store Connection\./);
	assert.match(html, /The reading is switched on for woo_north: its delivery plugin can fetch the closed days from here, about once an hour\./);
	// The promise made to the Delivery Engine team: the page says what does not reach a WooCommerce shop yet.
	assert.match(html, /Cut-off times and days of the week do not reach this shop yet: they are still set in the shop itself\./);
	assert.match(html, /medusa_main is a Medusa store\. It is not sent these values yet/);
	assert.match(html, /A System Manager switches the sending on, on the store&#39;s Store Connection, once the people who look after the Medusa server say that it takes them\./);
	// A Medusa store that is sent them: every value goes, and the send list says whether it arrived.
	assert.match(html, /The sending is switched on for medusa_north, a Medusa store: it is sent the closed days, the days kept open, the days of the week and the cut-off times from here when they change, and once a day\./);
	assert.match(html, /the send list says whether the store took it\./);
	// The card stands before the settings, so that it is read before a value is changed.
	assert.ok(html.indexOf("What the Shop Reads from Here") < html.indexOf("Closed Days"));
	// No shop sells as the storefront, or the place is no storefront: no card.
	assert.doesNotMatch(page.placeHtml(company({}), Object.assign({ shops: [] }, base)), /What the Shop Reads from Here/);
	assert.doesNotMatch(page.placeHtml(company({}), base), /What the Shop Reads from Here/);
});

function opened(kept) {
	const asked = [];
	const listeners = {};
	const el = {
		innerHTML: "",
		addEventListener: (type, heard) => (listeners[type] = heard),
		contains: () => false,
		querySelector: () => null,
		querySelectorAll: () => [],
	};
	const chain = { find: () => chain, empty: () => chain, append: () => chain };
	const scope = {
		document: { createElement: () => el, activeElement: null },
		localStorage: kept && { getItem: (key) => kept[key] || null, setItem: (key, value) => (kept[key] = value) },
		$: () => chain,
		frappe: {
			routes: [],
			set_route: function () {
				scope.frappe.routes.push(Array.from(arguments));
			},
			call: function (options) {
				asked.push({ method: options.method.split(".").pop(), args: options.args });
				// The server chooses the first company for somebody who names none.
				Promise.resolve().then(() => options.callback({ message: company({ company: options.args.company || "CETECH Ghana" }) }));
			},
			show_alert: () => {},
		},
	};
	return { page: page.start({}, scope), asked: asked, listeners: listeners, el: el, scope: scope };
}

const settled = () => new Promise((resolve) => setTimeout(resolve, 0));

test("a company chosen on another tab stays chosen when the tab changes under it", async () => {
	const at = opened();
	at.page.show(["company-settings", "storefronts"]);
	await settled();
	assert.match(at.el.innerHTML, /Settings of CETECH Ghana/);
	// The person chooses the other company. The page goes to the first tab, and Frappe tells the
	// page of the new route a moment later, which reads everything again.
	at.listeners.change({ target: { dataset: { pick: "company" }, value: "Consolidated Businesses" } });
	assert.deepEqual(at.scope.frappe.routes, [["company-settings"]]);
	at.page.show(["company-settings"]);
	await settled();
	assert.deepEqual(
		at.asked.map((call) => call.args.company),
		["", "Consolidated Businesses", "Consolidated Businesses"]
	);
	assert.match(at.el.innerHTML, /Settings of Consolidated Businesses/);
});

test("the company looked at last is the one the page opens with next time", async () => {
	const kept = {};
	const first = opened(kept);
	first.page.show(["company-settings"]);
	await settled();
	first.listeners.change({ target: { dataset: { pick: "company" }, value: "Consolidated Businesses" } });
	await settled();
	assert.deepEqual(Object.values(kept), ["Consolidated Businesses"]);
	// The page opened anew, on one place of that company.
	const again = opened(kept);
	again.page.show(["company-settings", "storefronts", "Matlao app"]);
	await settled();
	assert.equal(again.asked[0].args.company, "Consolidated Businesses");
});

test("the full form of a record leads back to its place on the page, in its own company", () => {
	const form = require(path.resolve(__dirname, "..", "..", "commerce_bridge", "doctype", "bridge_company_settings", "bridge_company_settings.js"));
	assert.deepEqual(form.route({ level: "Whole Company", company: "CETECH Ghana" }), ["company-settings"]);
	assert.deepEqual(form.route({ level: "Location", location: "Stores - CG" }), ["company-settings", "locations", "Stores - CG"]);
	assert.deepEqual(form.route({ level: "Country", country: "Togo" }), ["company-settings", "countries", "Togo"]);
	const kept = {};
	const buttons = [];
	const routes = [];
	const scope = { __: (text) => text, localStorage: { setItem: (key, value) => (kept[key] = value) }, frappe: { set_route: (...parts) => routes.push(parts) } };
	const frm = { is_new: () => false, doc: { level: "Storefront", storefront: "Matlao app", company: "Consolidated Businesses" }, add_custom_button: (label, pressed) => buttons.push([label, pressed]) };
	form.offer_the_page(frm, scope);
	assert.equal(buttons[0][0], "Back to Company Settings");
	buttons[0][1]();
	assert.deepEqual(routes, [["company-settings", "storefronts", "Matlao app"]]);
	assert.deepEqual(Object.values(kept), ["Consolidated Businesses"]);
	// A record not saved yet has no place on the page.
	form.offer_the_page({ is_new: () => true, add_custom_button: () => assert.fail("no button") }, scope);
});

test("a level moves one step in the order of who wins", () => {
	const order = ["Storefront", "Location", "Market", "Country"];
	assert.deepEqual(page.moved(order, "Country", -1), ["Storefront", "Location", "Country", "Market"]);
	assert.deepEqual(page.moved(order, "Storefront", 1), ["Location", "Storefront", "Market", "Country"]);
	assert.deepEqual(page.moved(order, "Storefront", -1), order);
	assert.deepEqual(page.moved(order, "Country", 1), order);
	assert.deepEqual(order, ["Storefront", "Location", "Market", "Country"]);
});

test("the days of a kept value are ticked in the week's order", () => {
	assert.deepEqual(page.daysOf("Mon, Tue, Wed, Thu, Fri, Sat"), [0, 1, 2, 3, 4, 5]);
	assert.deepEqual(page.daysOf("Sun, Mon"), [0, 6]);
	assert.deepEqual(page.daysOf(""), []);
});

test("what a person typed is never drawn as markup", () => {
	const html = page.placeHtml(company(), {
		company: "CETECH Ghana",
		level: "Country",
		target: '<img src=x onerror="alert(1)">',
		record: null,
		enabled: true,
		can_write: false,
		settings: [],
		days: [{ day: "2027-01-04", words: "Monday, 4 January 2027", open: false, why: "place", level: "Whole Company", here: false, description: "<b>Stock</b>" }],
	});
	assert.doesNotMatch(html, /<img/);
	assert.doesNotMatch(html, /<b>Stock/);
});
