// Company Settings: one list of settings for each company, and what a storefront, a location, a
// market or a country keeps differently. Everything is read and written through
// cetech_commerce_bridge/company_settings/page.py; the records stay reachable as full forms.
//
// Addresses: company-settings (the whole company), company-settings/storefronts, .../locations,
// .../markets, .../countries (the places of one level), company-settings/<level>/<name> (one place),
// company-settings/check (which value holds for one case, and where it comes from).

(function (root, factory) {
	const api = factory(root);
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.frappe.pages && root.frappe.pages["company-settings"]) {
		root.frappe.pages["company-settings"].on_page_load = function (wrapper) {
			root.frappe.ui.make_app_page({ parent: wrapper, title: root.__("Company Settings"), single_column: true });
			wrapper.settings_view = api.start(wrapper, root);
		};
		root.frappe.pages["company-settings"].on_page_show = function (wrapper) {
			if (wrapper.settings_view) wrapper.settings_view.show(root.frappe.get_route());
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
	const METHOD = "cetech_commerce_bridge.company_settings.page.";
	const PAGE = "company-settings";
	const KEPT = "cetech_company_settings_company";
	const RECORD = "Bridge Company Settings";
	const WHOLE = "Whole Company";
	const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
	const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
	// The owner's rule of 26 Dec 2026, said wherever closed days are shown: they never stop a sale.
	const CLOSED_MEANS =
		"No delivery is promised for a closed day. Customers can still order and pay on it, at any hour: a closed day only moves the day they are promised. These are the days from today on.";
	// Goods do not leave a closed warehouse, whatever a shop says (the POII team's review, 26 Dec 2026).
	const LOCATION_COUNTS =
		"A day that is closed at the location the goods leave from stays closed, whatever is written here. So do the days of the week written for that location.";
	const LOCATION_COUNTS_HERE =
		"A day closed here is closed for every order whose goods leave from here, and the days of the week written here count for it too. No storefront, market or country opens them.";

	// The four levels below the company, in the words of the page.
	const LEVELS = {
		Storefront: {
			slug: "storefronts",
			one: "storefront",
			many: "Storefronts",
			about: "A storefront is where the customer places the order: the web store, the app, the shop till, the desk.",
			add: "Add an exception for a storefront",
			none: "There are no storefronts yet. A storefront is a Sales Channel: a System Manager adds them under Sales Channel.",
		},
		Location: {
			slug: "locations",
			one: "location",
			many: "Locations",
			about: "A location is a warehouse or branch of the company that goods leave from. An exception for a group of warehouses holds for every warehouse under it.",
			add: "Add an exception for a location",
			none: "No location differs from the company.",
		},
		Market: {
			slug: "markets",
			one: "market",
			many: "Markets",
			about: "A market is a country and a currency the company's stores sell in.",
			add: "Add an exception for a market",
			none: "This company has no market yet. A System Manager adds them under Markets.",
		},
		Country: {
			slug: "countries",
			one: "country",
			many: "Countries",
			about: "The country the customer is in.",
			add: "Add an exception for a country",
			none: "No country differs from the company.",
		},
	};
	const BY_SLUG = {};
	Object.keys(LEVELS).forEach(function (level) {
		BY_SLUG[LEVELS[level].slug] = level;
	});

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

	function pill(tone, label) {
		return '<span class="cs-pill cs-' + tone + '">' + esc(label) + "</span>";
	}

	function muted(text) {
		return text ? '<span class="cs-muted">' + esc(text) + "</span>" : "";
	}

	function button(act, label, data, kind) {
		let attributes = "";
		Object.keys(data || {}).forEach(function (key) {
			attributes += " data-" + key + '="' + esc(data[key]) + '"';
		});
		return '<button class="cs-btn' + (kind ? " " + kind : "") + '" data-act="' + act + '"' + attributes + ">" + esc(label) + "</button>";
	}

	// "1 setting", "2 settings": numbers agree with their words.
	function counted(count, one, many) {
		return count === 1 ? t(one) : t(many, [count]);
	}

	function path(level, target) {
		const parts = [PAGE];
		if (level) parts.push(LEVELS[level].slug);
		if (target) parts.push(encodeURIComponent(target));
		return "/desk/" + parts.join("/");
	}

	// A place in a few words: "Matlao app (storefront)".
	function placeWords(level, target) {
		return t("{0} ({1})", [target, t(LEVELS[level].one)]);
	}

	// Where a value comes from, for the case shown.
	function fromWords(found) {
		if (!found.level) return t("The usual value");
		if (found.level === WHOLE) return t("From the company");
		return t("From {0}", [placeWords(found.level, found.target)]);
	}

	// Where a day's answer comes from.
	function dayFromWords(day) {
		// The location's word against somebody's Open: said with its reason.
		if (day.location_decides) {
			return t(day.why === "weekday" ? "The goods leave from {0}, which has no delivery on this day of the week" : "The goods leave from {0}, which is closed on this day", [day.target]);
		}
		if (day.why === "holiday_list") return t("From the company's holiday list in ERPNext");
		if (day.why === "shop_list") return t("From the shop's own holiday list");
		if (day.why === "weekday") return t("No delivery on this day of the week");
		if (day.level === WHOLE) return t("From the company");
		if (day.level) return t("From {0}", [placeWords(day.level, day.target)]);
		return "";
	}

	// The days of the week of a kept value ("Mon, Tue") as numbers, Monday 0.
	function daysOf(kept) {
		const wanted = String(kept || "")
			.split(",")
			.map((part) => part.trim());
		return DAYS.map((day, index) => (wanted.indexOf(day) === -1 ? -1 : index)).filter((index) => index !== -1);
	}

	// ---- The top of every view ---------------------------------------------------------------

	function topHtml(data, at) {
		let html = '<div class="cs-top"><h1>' + esc(t("Settings of {0}", [data.company])) + "</h1>";
		// Said once, on the first view: on a phone the other views begin with their own content.
		if (at === "") {
			html +=
				'<p class="cs-muted">' +
				esc(t("The company's settings hold everywhere. A storefront, a location, a market or a country keeps only what differs there, and follows the company in everything else.")) +
				"</p>";
		}
		if (!data.can_write) html += '<p class="cs-muted">' + esc(t("You can read these settings. A System Manager or a PIM Manager changes them.")) + "</p>";
		if (data.companies.length > 1) {
			html += '<label class="cs-pick"><span>' + esc(t("Company")) + '</span><select data-pick="company">';
			data.companies.forEach(function (company) {
				html += '<option value="' + esc(company) + '"' + (company === data.company ? " selected" : "") + ">" + esc(company) + "</option>";
			});
			html += "</select></label>";
		}
		html += '</div><nav class="cs-tabs" aria-label="' + esc(t("Levels")) + '">';
		html += tab("", t("The whole company"), at === "", "");
		Object.keys(LEVELS).forEach(function (level) {
			const differing = data.levels[level].filter((place) => place.record).length;
			html += tab(LEVELS[level].slug, t(LEVELS[level].many), at === level, differing ? counted(differing, "1 differs", "{0} differ") : "");
		});
		html += tab("check", t("Check a case"), at === "check", "");
		return html + "</nav>";
	}

	function tab(to, label, here, note) {
		return (
			'<a class="cs-tab' +
			(here ? " cs-here" : "") +
			'" href="/desk/' +
			PAGE +
			(to ? "/" + to : "") +
			'" data-go="' +
			esc(to) +
			'"' +
			(here ? ' aria-current="page"' : "") +
			">" +
			esc(label) +
			(note ? ' <span class="cs-count">' + esc(note) + "</span>" : "") +
			"</a>"
		);
	}

	// ---- One setting -------------------------------------------------------------------------

	// mode: "company" (the whole company's page), "place" (one place), "check" (one case).
	function settingHtml(setting, mode, canWrite) {
		let html = '<div class="cs-row" data-setting="' + esc(setting.key) + '"><div class="cs-row-main"><span class="cs-name">' + esc(t(setting.label)) + "</span>";
		html += muted(t(setting.about));
		if (mode === "company" && setting.differs.length) {
			html += '<span class="cs-differs">' + esc(t("Differs at:")) + " ";
			html += setting.differs
				.map(function (entry) {
					return '<a href="' + path(entry.level, entry.target) + '" data-go="' + esc(LEVELS[entry.level].slug + "/" + encodeURIComponent(entry.target)) + '">' + esc(placeWords(entry.level, entry.target)) + "</a>: " + esc(entry.words);
				})
				.join(" · ");
			html += "</span>";
		}
		if (mode === "check") {
			// What the location cannot do is not passed over: it counts beside the winner.
			(setting.also_counts || []).forEach(function (entry) {
				html += '<span class="cs-also">' + esc(t("{0} says {1}, and that counts too: the goods leave from there, so a day needs both.", [placeWords(entry.level, entry.target), entry.words])) + "</span>";
			});
			setting.passed_over.forEach(function (entry) {
				const who = entry.level === WHOLE ? t("The company") : placeWords(entry.level, entry.target);
				html += '<span class="cs-passed">' + esc(t("{0} says {1}, and was passed over.", [who, entry.words])) + "</span>";
			});
		}
		html += '</div><div class="cs-row-end"><strong>' + esc(setting.words) + "</strong>";
		if (mode === "company") {
			html += setting.level === WHOLE ? pill("blue", t("Chosen for the company")) : pill("gray", t("The usual value"));
		} else if (mode === "place") {
			html += setting.here ? pill("blue", t("Differs here")) : pill("gray", fromWords(setting));
		} else {
			html += pill(setting.level && setting.level !== WHOLE ? "blue" : "gray", fromWords(setting));
		}
		if (canWrite && mode === "company") {
			html += '<span class="cs-buttons">' + button("change", t("Change"), { key: setting.key });
			if (setting.level === WHOLE) html += button("follow", t("Back to the usual value"), { key: setting.key }, "link");
			html += "</span>";
		} else if (canWrite && mode === "place") {
			html += '<span class="cs-buttons">';
			html += setting.here ? button("change", t("Change"), { key: setting.key }) + button("follow", t("Follow the company again"), { key: setting.key }, "link") : button("change", t("Make it differ here"), { key: setting.key });
			html += "</span>";
		}
		return html + "</div></div>";
	}

	function groupsHtml(settings, mode, canWrite, about) {
		const groups = [];
		settings.forEach(function (setting) {
			let group = groups.find((entry) => entry.name === setting.group);
			if (!group) groups.push((group = { name: setting.group, rows: [] }));
			group.rows.push(setting);
		});
		return groups
			.map(function (group) {
				const note = about && about[group.name] ? '<p class="cs-muted">' + esc(t(about[group.name])) + "</p>" : "";
				return '<section class="cs-card"><h2>' + esc(t(group.name)) + "</h2>" + note + group.rows.map((row) => settingHtml(row, mode, canWrite)).join("") + "</section>";
			})
			.join("");
	}

	// ---- One day -----------------------------------------------------------------------------

	function dayHtml(day, mode, canWrite) {
		let html = '<div class="cs-row" data-day="' + esc(day.day) + '"><div class="cs-row-main"><span class="cs-name">' + esc(day.words) + "</span>";
		html += muted(day.description);
		html += muted(mode === "place" && day.here ? t("Differs here") : dayFromWords(day));
		if (mode === "company") {
			// A day of ERPNext's holiday list that the company keeps open for deliveries: say both.
			if (day.open && (day.passed_over || []).some((entry) => entry.why === "holiday_list")) {
				html += muted(t("The company's holiday list in ERPNext closes this day. It is kept open here, so deliveries run. Remove takes that away again."));
			}
			(day.differs || []).forEach(function (entry) {
				const same = entry.open === day.open;
				const words = entry.open ? (same ? "Open at {0} too" : "Open at {0}") : same ? "Closed at {0} too" : "Closed at {0}";
				html += '<span class="cs-differs"><a href="' + path(entry.level, entry.target) + '" data-go="' + esc(LEVELS[entry.level].slug + "/" + encodeURIComponent(entry.target)) + '">' + esc(t(words, [placeWords(entry.level, entry.target)])) + "</a></span>";
			});
		}
		if (mode === "check" || (mode === "place" && day.here)) {
			(day.passed_over || []).forEach(function (entry) {
				let who;
				if (entry.why === "holiday_list") who = t("The company's holiday list in ERPNext");
				else if (entry.why === "shop_list") who = t("The shop's own holiday list");
				else who = entry.level === WHOLE ? t("The company") : placeWords(entry.level, entry.target);
				let words = entry.open ? "{0} says open, and was passed over." : "{0} says closed, and was passed over.";
				if (day.location_decides && entry.open) words = "{0} says open, but that does not open the place the goods leave from.";
				html += '<span class="cs-passed">' + esc(t(words, [who])) + "</span>";
			});
		}
		html += '</div><div class="cs-row-end">' + (day.open ? pill("green", t("Open")) : pill("orange", t("Closed")));
		if (canWrite && mode === "company" && day.why === "place" && day.level === WHOLE) {
			html += '<span class="cs-buttons">' + button("follow-day", t("Remove"), { day: day.day }, "link") + "</span>";
		} else if (canWrite && mode === "company" && day.why === "holiday_list") {
			// A day of ERPNext's own list, which also serves staff holidays: one press keeps delivering on it.
			html += '<span class="cs-buttons">' + button("flip-day", t("Deliver on this day all the same"), { day: day.day, what: "Open", description: day.description || "" }) + "</span>";
		} else if (canWrite && mode === "place") {
			html += '<span class="cs-buttons">';
			if (day.here) html += button("follow-day", t("Follow the company again"), { day: day.day }, "link");
			else html += button("flip-day", day.open ? t("Close here on this day") : t("Open here on this day"), { day: day.day, what: day.open ? "Closed" : "Open", description: day.description || "" });
			html += "</span>";
		}
		return html + "</div></div>";
	}

	// ---- The whole company -------------------------------------------------------------------

	function companyHtml(data) {
		let html = topHtml(data, "");
		html += groupsHtml(data.settings, "company", data.can_write, data.about_groups);

		html += '<section class="cs-card"><h2>' + esc(t("Closed Days")) + "</h2>";
		html += '<p class="cs-muted">' + esc(t(CLOSED_MEANS)) + "</p>";
		if (!data.days.length) html += '<p class="cs-empty">' + esc(t("The company has no closed day from today on.")) + "</p>";
		html += data.days.map((day) => dayHtml(day, "company", data.can_write)).join("");
		if (data.elsewhere.length) {
			html += "<h3>" + esc(t("In one place only")) + "</h3>";
			data.elsewhere.forEach(function (entry) {
				html +=
					'<a class="cs-row" href="' +
					path(entry.level, entry.target) +
					'" data-go="' +
					esc(LEVELS[entry.level].slug + "/" + encodeURIComponent(entry.target)) +
					'"><span class="cs-row-main"><span class="cs-name">' +
					esc(entry.words) +
					"</span>" +
					muted(entry.description) +
					muted(placeWords(entry.level, entry.target)) +
					'</span><span class="cs-row-end">' +
					(entry.open ? pill("green", t("Open")) : pill("orange", t("Closed"))) +
					"</span></a>";
			});
		}
		if (data.can_write) html += '<div class="cs-buttons">' + button("add-day", t("Add a closed day for the whole company"), {}, "primary") + "</div>";
		html +=
			'<p class="cs-muted cs-foot">' +
			(data.holiday_list
				? esc(t("The days of the company's holiday list in ERPNext ({0}) have no delivery either, in every shop. ERPNext uses the same list for staff holidays, so a day added there for staff stops deliveries too. To deliver on one of them all the same, mark it Open here. The list itself is changed there:", [data.holiday_list])) + ' <a href="/desk/holiday-list/' + encodeURIComponent(data.holiday_list) + '">' + esc(t("Open the holiday list")) + "</a>"
				: esc(t("The company has no holiday list in ERPNext. The days written here are all its closed days."))) +
			'</p><p class="cs-muted">' +
			esc(t("A Medusa shop keeps a holiday list of its own, which comes with each of its orders. Both lists count for that order: a day is closed when either closes it, so the shop's list cannot open a day that ERPNext closes. A day written on this page still comes first.")) +
			"</p></section>";

		html += '<section class="cs-card"><h2>' + esc(t("When Two Exceptions Disagree")) + "</h2>";
		html += '<p class="cs-muted">' + esc(t("An order can belong to a storefront, a location, a market and a country at once. When two of them keep the same setting differently, the one higher in this list wins. The company comes last: it holds wherever nobody keeps an exception.")) + "</p>";
		html += '<p class="cs-muted">' + esc(t("One thing stands outside this order: a day closed at the location the goods leave from stays closed, and the days of the week written for that location always count. Goods do not leave a closed warehouse, whatever the shop says.")) + "</p><ol class=\"cs-order\">";
		data.order.forEach(function (level, index) {
			html += '<li><span class="cs-name">' + esc(t(LEVELS[level].many)) + "</span>";
			if (data.can_write) {
				html += '<span class="cs-buttons">';
				if (index) html += button("up", t("Move up"), { level: level }, "small");
				if (index < data.order.length - 1) html += button("down", t("Move down"), { level: level }, "small");
				html += "</span>";
			}
			html += "</li>";
		});
		html += '<li class="cs-last"><span class="cs-name">' + esc(t("The whole company")) + "</span>" + muted(t("Always last")) + "</li></ol></section>";
		return html;
	}

	// ---- The places of one level -------------------------------------------------------------

	function placeLine(place) {
		if (!place.record) return t("Follows the company in everything");
		if (!place.enabled) return t("Its exceptions are set aside (not enabled)");
		const parts = [];
		if (place.settings) parts.push(counted(place.settings, "1 setting differs", "{0} settings differ"));
		if (place.days) parts.push(counted(place.days, "1 day differs", "{0} days differ"));
		return parts.join(" · ") || t("Follows the company in everything");
	}

	function levelHtml(data, level) {
		const words = LEVELS[level];
		const places = data.levels[level];
		let html = topHtml(data, level);
		html += '<p class="cs-muted">' + esc(t(words.about)) + "</p>";
		if (!places.length) html += '<p class="cs-empty">' + esc(t(words.none)) + "</p>";
		else {
			html += '<section class="cs-card">';
			places.forEach(function (place) {
				html +=
					'<a class="cs-row" href="' +
					path(level, place.target) +
					'" data-go="' +
					esc(words.slug + "/" + encodeURIComponent(place.target)) +
					'"><span class="cs-row-main"><span class="cs-name">' +
					esc(place.target) +
					"</span>" +
					muted(placeLine(place)) +
					'</span><span class="cs-row-end">' +
					(place.record && place.enabled ? pill("blue", t("Differs")) : "") +
					'<span aria-hidden="true">›</span></span></a>';
			});
			html += "</section>";
		}
		// Every storefront and every market is listed; a location or a country is added when it differs.
		if (data.can_write && (level === "Location" || level === "Country")) {
			html += '<div class="cs-buttons">' + button("add-place", t(words.add), { level: level }, "primary") + "</div>";
		}
		return html;
	}

	// ---- One place ---------------------------------------------------------------------------

	// What reaches the shops that sell as this storefront, said for each of them, so that nobody takes
	// a change here for a change in the shop (company_settings/for_shops.py).
	function shopsHtml(place) {
		if (!(place.shops || []).length) return "";
		let html = '<section class="cs-card cs-shops"><h2>' + esc(t("What the Shop Reads from Here")) + "</h2>";
		place.shops.forEach(function (shop) {
			let words;
			if (shop.kind === "medusa" && shop.reads) {
				words = "The sending is switched on for {0}, a Medusa store: it is sent the closed days, the days kept open, the days of the week and the cut-off times from here when they change, and once a day. What is closed here is then closed in the shop, and what is kept open here stays open there. Its Store Connection says what was last sent, and the send list says whether the store took it.";
			} else if (shop.kind === "medusa") {
				words = "{0} is a Medusa store. It is not sent these values yet: it shows the times in fixed words of its own and keeps a holiday list of its own. For its orders ERPNext counts with the values here and with both holiday lists, and the draft order says when the customer read an earlier day. A System Manager switches the sending on, on the store's Store Connection, once the people who look after the Medusa server say that it takes them.";
			} else if (shop.reads) {
				words = "The reading is switched on for {0}: its delivery plugin can fetch the closed days from here, about once an hour. What is closed here is then closed in the shop, and what is kept open here stays open there. Cut-off times and days of the week do not reach this shop yet: they are still set in the shop itself.";
			} else {
				words = "{0} reads nothing from here yet: its closed days and times are set in the shop itself. A System Manager switches the reading on, on the shop's Store Connection.";
			}
			html += '<p class="cs-muted">' + esc(t(words, [shop.store])) + "</p>";
		});
		return html + "</section>";
	}

	function placeHtml(data, place) {
		const words = LEVELS[place.level];
		let html = topHtml(data, place.level);
		html += '<button class="cs-btn link cs-back" data-go="' + esc(words.slug) + '">‹ ' + esc(t(words.many)) + "</button>";
		html += "<h2 class=\"cs-place\">" + esc(place.target) + "</h2>";
		html += '<p class="cs-muted">' + esc(t("A {0} of {1}. It follows the company in everything, except where it says Differs here.", [t(words.one), place.company])) + "</p>";
		if (!place.enabled) html += '<p class="cs-warn" role="status">' + esc(t("The exceptions of this place are set aside, so none of them counts. Tick Enabled on its record to use them again.")) + "</p>";
		html += shopsHtml(place);
		html += groupsHtml(place.settings, "place", place.can_write, data.about_groups);

		html += '<section class="cs-card"><h2>' + esc(t("Closed Days")) + "</h2>";
		html += '<p class="cs-muted">' + esc(t(CLOSED_MEANS)) + "</p>";
		html += '<p class="cs-muted">' + esc(t(place.level === "Location" ? LOCATION_COUNTS_HERE : LOCATION_COUNTS)) + "</p>";
		if (!place.days.length) html += '<p class="cs-empty">' + esc(t("No closed day from today on, here or in the company.")) + "</p>";
		html += place.days.map((day) => dayHtml(day, "place", place.can_write)).join("");
		if (place.can_write) html += '<div class="cs-buttons">' + button("add-day", t("Add a day that differs here"), {}, "primary") + "</div>";
		html += "</section>";

		html += '<p class="cs-muted cs-foot">' + esc(t("An order also has a location, a market or a country of its own, and one of them can win over this one.")) + ' <a href="/desk/' + PAGE + '/check" data-go="check">' + esc(t("Check a case")) + "</a></p>";
		if (place.record) html += '<p class="cs-foot">' + button("record", t("Every detail of these exceptions"), { record: place.record }, "link") + "</p>";
		return html;
	}

	// ---- One case ----------------------------------------------------------------------------

	function checkHtml(data, where, answer) {
		let html = topHtml(data, "check");
		html += '<p class="cs-muted">' + esc(t("Choose where an order comes from. You see every setting that holds for it, and which level it comes from.")) + "</p>";
		html += '<form class="cs-card cs-case">';
		Object.keys(LEVELS).forEach(function (level) {
			html += '<label class="cs-pick"><span>' + esc(t(level)) + '</span><select name="' + esc(level) + '"><option value="">' + esc(t("Any")) + "</option>";
			data.choices[level].forEach(function (name) {
				html += '<option value="' + esc(name) + '"' + (where[level] === name ? " selected" : "") + ">" + esc(name) + "</option>";
			});
			html += "</select></label>";
		});
		html += '<div class="cs-buttons"><button class="cs-btn primary">' + esc(t("Show what holds")) + "</button></div></form>";
		if (!answer) return html;
		html += '<p class="cs-muted" role="status">' + esc(t("The order of who wins: {0}, then the whole company.", [answer.order.map((level) => t(LEVELS[level].one)).join(", ")])) + "</p>";
		html += groupsHtml(answer.settings, "check", false);
		html += '<section class="cs-card"><h2>' + esc(t("Closed Days")) + "</h2>";
		if (!answer.days.length) html += '<p class="cs-empty">' + esc(t("No closed day from today on for this case.")) + "</p>";
		html += answer.days.map((day) => dayHtml(day, "check", false)).join("");
		return html + "</section>";
	}

	// A level moved one step up or down in the order of who wins.
	function moved(order, level, step) {
		const next = order.slice();
		const from = next.indexOf(level);
		const to = from + step;
		if (from === -1 || to < 0 || to >= next.length) return next;
		next.splice(from, 1);
		next.splice(to, 0, level);
		return next;
	}

	// ---- The page itself ---------------------------------------------------------------------

	function start(wrapper, scope) {
		const frappe = scope.frappe;
		const el = scope.document.createElement("div");
		el.className = "cs-page";
		scope.$(wrapper).find(".layout-main-section").empty().append(el);
		let data = null;
		let view = { name: "company" };
		let asked = 0;
		// What was chosen under Check a case, kept while the person looks at other tabs.
		let where = {};
		// The company the person is looking at, remembered in this browser so that opening the
		// page again, or a link to one place, shows the same company. Empty: the server chooses.
		function remembered() {
			try {
				return (scope.localStorage && scope.localStorage.getItem(KEPT)) || "";
			} catch (error) {
				return "";
			}
		}
		function remember(company) {
			try {
				if (scope.localStorage) scope.localStorage.setItem(KEPT, company);
			} catch (error) {
				// A browser that keeps nothing: the page still works, from the first company.
			}
		}
		let chosen = remembered();

		function call(method, args, write) {
			return new Promise(function (resolve, reject) {
				frappe.call({
					method: METHOD + method,
					type: write ? "POST" : "GET",
					args: args || {},
					callback: (response) => resolve(response.message),
					error: reject,
				});
			});
		}

		function go(to) {
			frappe.set_route.apply(
				frappe,
				[PAGE].concat(
					String(to || "")
						.split("/")
						.filter(Boolean)
						.map(decodeURIComponent)
				)
			);
		}

		let lost = false;
		function draw(html) {
			const at = scope.document.activeElement;
			lost = lost || Boolean(at && at !== el && el.contains(at));
			el.innerHTML = html;
			const heading = lost && el.querySelector("h1");
			if (!heading) return;
			lost = false;
			heading.tabIndex = -1;
			heading.focus({ preventScroll: true });
		}

		function failed(again) {
			view = { name: "failed", again: again };
			draw('<div class="cs-empty" role="alert"><p>' + esc(t("This page could not be opened. Check your connection and try again.")) + "</p>" + button("again", t("Try again"), {}, "primary") + "</div>");
		}

		function render() {
			if (!data.company) {
				draw('<p class="cs-empty">' + esc(t("There is no company yet. Company settings need a company in ERPNext.")) + "</p>");
			} else if (view.name === "level") {
				draw(levelHtml(data, view.level));
			} else if (view.name === "place") {
				draw(placeHtml(data, view.place));
			} else if (view.name === "check") {
				draw(checkHtml(data, where, view.answer));
			} else {
				draw(companyHtml(data));
			}
		}

		// Read the company again, and the place being looked at, then draw.
		function load(company) {
			const ticket = ++asked;
			// The company chosen in the box, kept here: a change of tab that is still on its way
			// reads again, and must not bring the company before it back.
			if (company) chosen = company;
			return call("overview", { company: chosen }).then(function (answer) {
				if (ticket !== asked) return;
				data = answer;
				chosen = answer.company || "";
				remember(chosen);
				if (view.name === "place" && data.company) {
					return call("place", { company: data.company, level: view.level, target: view.target }).then(function (place) {
						if (ticket !== asked) return;
						view.place = place;
						render();
					});
				}
				if (view.name === "check" && view.answer && data.company) {
					return call("check", caseArgs()).then(function (found) {
						if (ticket !== asked) return;
						view.answer = found;
						render();
					});
				}
				render();
			});
		}

		function show(route) {
			const level = BY_SLUG[route[1]];
			if (level && route[2]) view = { name: "place", level: level, target: route.slice(2).join("/") };
			else if (level) view = { name: "level", level: level };
			else if (route[1] === "check") view = { name: "check", answer: view.name === "check" ? view.answer : null };
			else view = { name: "company" };
			if (!data) draw('<p class="cs-empty" role="status">' + esc(t("Opening…")) + "</p>");
			load().catch(() => failed(() => show(route)));
		}

		function caseArgs() {
			return {
				company: data.company,
				storefront: where.Storefront || "",
				location: where.Location || "",
				market: where.Market || "",
				country: where.Country || "",
			};
		}

		function busy(on) {
			el.querySelectorAll("button, select").forEach(function (control) {
				control.disabled = on;
			});
		}

		// A write: the page waits for the server, reads everything again, and only then says Done.
		function write(method, args, done) {
			busy(true);
			return call(method, Object.assign({ company: data.company }, args), true)
				.then(() => load())
				.then(function () {
					frappe.show_alert({ message: done || t("Saved"), indicator: "green" });
				})
				.catch(function () {
					// Frappe shows the server's own words in a dialog; the page stays as it is.
					busy(false);
				});
		}

		// The level and the place a button on this view writes for.
		function target() {
			return view.name === "place" ? { level: view.level, target: view.target } : { level: WHOLE };
		}

		function settingOf(key) {
			const settings = view.name === "place" ? view.place.settings : data.settings;
			return settings.find((setting) => setting.key === key);
		}

		function askValue(setting) {
			const at = target();
			const fields = [{ fieldtype: "HTML", options: '<p class="text-muted">' + esc(t(setting.about)) + "</p>" }];
			if (setting.kind === "weekdays") {
				const ticked = daysOf(setting.kept);
				DAYS.forEach(function (day, index) {
					fields.push({ fieldname: day, fieldtype: "Check", label: t(DAY_NAMES[index]), default: ticked.indexOf(index) === -1 ? 0 : 1 });
				});
			} else if (setting.kind === "time") {
				fields.push({ fieldname: "value", fieldtype: "Time", label: t(setting.label), reqd: 1, default: setting.kept + ":00", description: t("By the 24-hour clock: 15:00 is 3:00 pm.") });
			} else if (setting.kind === "number") {
				fields.push({ fieldname: "value", fieldtype: "Int", label: t(setting.label), reqd: 1, default: setting.kept });
			} else if (setting.kind === "yes_no") {
				fields.push({ fieldname: "value", fieldtype: "Select", label: t(setting.label), options: "Yes\nNo", reqd: 1, default: setting.kept });
			} else {
				fields.push({ fieldname: "value", fieldtype: "Data", label: t(setting.label), reqd: 1, default: setting.kept });
			}
			if (at.level !== WHOLE) fields.push({ fieldname: "note", fieldtype: "Data", label: t("Why it differs here (optional)") });
			const dialog = new frappe.ui.Dialog({
				title: at.level === WHOLE ? t("{0} for the whole company", [t(setting.label)]) : t("{0} at {1}", [t(setting.label), at.target]),
				fields: fields,
				primary_action_label: t("Save"),
				primary_action: function (values) {
					let value = values.value;
					if (setting.kind === "weekdays") {
						value = DAYS.filter((day) => values[day]).join(", ");
						if (!value) {
							frappe.msgprint(t("Tick at least one day of the week."));
							return;
						}
					}
					dialog.hide();
					write("keep", Object.assign({ setting: setting.key, value: value, note: values.note || "" }, at));
				},
			});
			dialog.show();
		}

		function askDay(preset) {
			const at = target();
			const dialog = new frappe.ui.Dialog({
				title: at.level === WHOLE ? t("A closed day for the whole company") : t("A day that differs at {0}", [at.target]),
				fields: [
					{ fieldname: "day", fieldtype: "Date", label: t("Day"), reqd: 1, default: (preset && preset.day) || "" },
					{
						fieldname: "what",
						fieldtype: "Select",
						label: t("On This Day"),
						options: "Closed\nOpen",
						reqd: 1,
						default: (preset && preset.what) || "Closed",
						description:
							t("Closed: no delivery is promised for this day. Open: there is delivery on this day here, although the company is closed or the day of the week has none.") +
							(at.level === WHOLE || at.level === "Location" ? "" : " " + t("Open does not open the location the goods leave from: where that is closed, the day stays closed.")),
					},
					{ fieldname: "description", fieldtype: "Data", label: t("What the Day Is"), default: (preset && preset.description) || "", description: t("For example Independence Day or Stock count. A shop that reads its days from here is given these words and may show them, so write nothing private.") },
				],
				primary_action_label: t("Save"),
				primary_action: function (values) {
					dialog.hide();
					write("keep_day", Object.assign({ day: values.day, what: values.what, description: values.description || "" }, at));
				},
			});
			dialog.show();
		}

		function askPlace(level) {
			const taken = data.levels[level].map((place) => place.target);
			const dialog = new frappe.ui.Dialog({
				title: t(LEVELS[level].add),
				fields: [
					{
						fieldname: "target",
						fieldtype: "Autocomplete",
						label: t(level),
						reqd: 1,
						options: data.choices[level].filter((name) => taken.indexOf(name) === -1),
						description: t("Nothing is kept until you change a setting or a day there."),
					},
				],
				primary_action_label: t("Continue"),
				primary_action: function (values) {
					if (data.choices[level].indexOf(values.target) === -1) {
						frappe.msgprint(t("Choose one from the list."));
						return;
					}
					dialog.hide();
					frappe.set_route(PAGE, LEVELS[level].slug, values.target);
				},
			});
			dialog.show();
		}

		el.addEventListener("click", function (event) {
			const at = event.target.closest("[data-go], [data-act]");
			if (!at || !el.contains(at)) return;
			if (event.ctrlKey || event.metaKey || event.shiftKey) return;
			const set = at.dataset;
			if (set.go !== undefined && !set.act) {
				event.preventDefault();
				go(set.go);
				return;
			}
			const here = target();
			if (set.act === "again") view.again();
			else if (set.act === "change") askValue(settingOf(set.key));
			else if (set.act === "follow") write("follow", Object.assign({ setting: set.key }, here));
			else if (set.act === "add-day") askDay();
			else if (set.act === "flip-day") write("keep_day", Object.assign({ day: set.day, what: set.what, description: set.description || "" }, here));
			else if (set.act === "follow-day") write("follow_day", Object.assign({ day: set.day }, here));
			else if (set.act === "add-place") askPlace(set.level);
			else if (set.act === "up" || set.act === "down") write("keep_order", { order: JSON.stringify(moved(data.order, set.level, set.act === "up" ? -1 : 1)) });
			else if (set.act === "record") frappe.set_route("Form", RECORD, set.record);
		});

		el.addEventListener("change", function (event) {
			if (event.target.dataset.pick !== "company") return;
			where = {};
			view = { name: "company" };
			const company = event.target.value;
			frappe.set_route(PAGE);
			load(company).catch(() => failed(() => load(company)));
		});

		el.addEventListener("submit", function (event) {
			event.preventDefault();
			if (!event.target.closest(".cs-case")) return;
			where = {};
			event.target.querySelectorAll("select").forEach(function (select) {
				if (select.value) where[select.name] = select.value;
			});
			busy(true);
			const ticket = ++asked;
			call("check", caseArgs())
				.then(function (answer) {
					if (ticket !== asked) return;
					view.answer = answer;
					render();
				})
				.catch(() => busy(false));
		});

		return { show: show };
	}

	return {
		LEVELS: LEVELS,
		checkHtml: checkHtml,
		companyHtml: companyHtml,
		counted: counted,
		dayFromWords: dayFromWords,
		dayHtml: dayHtml,
		daysOf: daysOf,
		esc: esc,
		fromWords: fromWords,
		levelHtml: levelHtml,
		moved: moved,
		placeHtml: placeHtml,
		placeLine: placeLine,
		settingHtml: settingHtml,
		start: start,
	};
});
