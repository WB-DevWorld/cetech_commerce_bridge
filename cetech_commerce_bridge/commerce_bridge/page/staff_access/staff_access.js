// Staff Access: each login with its companies and Role Profiles, changed by picking. Everything is read and
// written through cetech_commerce_bridge/staff_access/page.py; the full form of a login stays one press away.
//
// Addresses: staff-access (everybody), staff-access/<login> (one person).

(function (root, factory) {
	const api = factory(root);
	if (typeof module === "object" && module.exports) module.exports = api;
	if (root.frappe && root.frappe.pages && root.frappe.pages["staff-access"]) {
		root.frappe.pages["staff-access"].on_page_load = function (wrapper) {
			root.frappe.ui.make_app_page({ parent: wrapper, title: root.__("Staff Access"), single_column: true });
			wrapper.access_view = api.start(wrapper, root);
		};
		root.frappe.pages["staff-access"].on_page_show = function (wrapper) {
			if (wrapper.access_view) wrapper.access_view.show(root.frappe.get_route());
		};
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
	const METHOD = "cetech_commerce_bridge.staff_access.page.";
	const PAGE = "staff-access";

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

	function counted(count, one, many) {
		return count === 1 ? t(one) : t(many, [count]);
	}

	function pill(tone, label) {
		return '<span class="sa-pill sa-' + tone + '">' + esc(label) + "</span>";
	}

	// ---- Everybody ---------------------------------------------------------------------------

	function profilesLine(person) {
		if (person.profiles.length) return person.profiles.join(", ");
		return person.by_hand ? counted(person.roles, "1 role given by hand", "{0} roles given by hand") : t("No access yet");
	}

	function companiesLine(person) {
		return person.companies.length ? person.companies.join(", ") : t("Every company");
	}

	function highs(person) {
		return person.risky.filter((found) => found.weight === "high").length;
	}

	function personRow(person) {
		let html = '<a class="sa-row" href="/desk/' + PAGE + "/" + encodeURIComponent(person.login) + '" data-go="' + esc(person.login) + '"><span class="sa-main"><span class="sa-name">' + esc(person.name) + "</span>";
		html += '<span class="sa-muted">' + esc(profilesLine(person)) + "</span>";
		html += '<span class="sa-muted">' + esc(companiesLine(person)) + " · " + esc(person.last_login ? t("last signed in {0}", [person.last_login]) : t("never signed in")) + "</span></span>";
		html += '<span class="sa-end">';
		if (person.administrator) html += pill("blue", t("Administrator"));
		if (highs(person)) html += pill("orange", t("Risky pairs"));
		if (!person.employee) html += pill("gray", t("No employee record"));
		if (person.other_system) html += pill("gray", t("Used by another system"));
		return html + "</span></a>";
	}

	function listHtml(data) {
		let html = "<h1>" + esc(t("Who may do what")) + "</h1>";
		html += '<p class="sa-muted">' + esc(t("Open a person to choose their companies and profiles. You see what changes before you save.")) + "</p>";
		html += '<p class="sa-muted">' + esc(data.administrators.length ? counted(data.administrators.length, "1 person is an administrator.", "{0} people are administrators.") : t("Nobody is an administrator, only the login Administrator.")) + "</p>";
		if (data.ready_made_missing.length) {
			html += '<p class="sa-warn" role="status">' + esc(counted(data.ready_made_missing.length, "1 ready-made profile is not on this site yet, so you cannot choose it.", "{0} ready-made profiles are not on this site yet, so you cannot choose them.")) + "</p>";
		}
		if (!data.people.length) return html + '<p class="sa-empty">' + esc(t("There is no login yet.")) + "</p>";
		return html + '<section class="sa-card">' + data.people.map(personRow).join("") + "</section>" + '<p><a href="/desk/user/new">' + esc(t("Add a login")) + "</a></p>";
	}

	// ---- One person --------------------------------------------------------------------------

	function box(kind, name, ticked, about, extra) {
		return (
			'<label class="sa-box"><input type="checkbox" data-kind="' + kind + '" value="' + esc(name) + '"' + (ticked ? " checked" : "") + '><span class="sa-main"><span class="sa-name">' + esc(name) + "</span>" +
			(about ? '<span class="sa-muted">' + esc(t(about)) + "</span>" : "") +
			(extra || "") +
			"</span></label>"
		);
	}

	function lacksWords(kinds) {
		const shown = kinds.slice(0, 3).join(", ");
		return kinds.length > 3 ? t("{0} and {1} more", [shown, kinds.length - 3]) : shown;
	}

	function personHtml(data, choice) {
		const person = data.person;
		let html = '<a class="sa-back" href="/desk/' + PAGE + '" data-go="">‹ ' + esc(t("Everybody")) + "</a><h1>" + esc(person.name) + "</h1>";
		html += '<p class="sa-muted">' + esc(person.login) + (person.employee ? " · " + esc(person.employee) : " · " + esc(t("No employee record"))) + "</p>";
		html += '<section class="sa-card"><h2>' + esc(t("Companies")) + "</h2>";
		html += '<p class="sa-muted">' + esc(t("The person sees the records of the ticked companies only. With none ticked, they see every company. Customers, suppliers and stock items are seen by all. In the PIM they see the products that a ticked company owns, and those without an owner: whoever prepares products for several companies needs each of them ticked.")) + "</p>";
		html += data.companies.map((name) => box("company", name, choice.companies.indexOf(name) !== -1)).join("") + "</section>";
		html += '<section class="sa-card"><h2>' + esc(t("Profiles")) + "</h2>";
		html += '<p class="sa-muted">' + esc(t("Choose what the person really does. With several profiles they may do everything that any of them allows.")) + "</p>";
		if (!data.profiles.length) html += '<p class="sa-empty">' + esc(t("There is no profile on this site yet.")) + "</p>";
		html += data.profiles
			.map(function (profile) {
				const lacks = profile.lacks.length ? '<span class="sa-note">' + esc(t("Partly empty on this site: {0}", [lacksWords(profile.lacks)])) + "</span>" : "";
				return box("profile", profile.name, choice.profiles.indexOf(profile.name) !== -1, profile.about, lacks);
			})
			.join("");
		html += '</section><div class="sa-foot" data-foot></div><section class="sa-card" data-change aria-live="polite"></section>';
		html += '<p><a href="/desk/user/' + encodeURIComponent(person.login) + '">' + esc(t("The full form of this login")) + "</a>" + (person.employee ? ' · <a href="/desk/employee/' + encodeURIComponent(person.employee) + '">' + esc(t("The employee record")) + "</a>" : "") + "</p>";
		return html;
	}

	function list(title, items) {
		return items.length ? "<h3>" + esc(title) + "</h3><ul>" + items.map((item) => "<li>" + esc(t(item)) + "</li>").join("") + "</ul>" : "";
	}

	// What the choice changes, and the one button. `change` is the server's answer.
	function changeHtml(change, name) {
		let html = "<h2>" + esc(t("What changes")) + "</h2>";
		if (change.refused) return html + '<p class="sa-warn" role="alert">' + esc(change.refused) + "</p>";
		if (change.same) return html + '<p class="sa-muted">' + esc(t("Nothing yet. This is how it stands now.")) + "</p>";
		if (change.becomes_administrator) html += '<p class="sa-warn">' + esc(t("{0} becomes an administrator and can then change everything, also the access of others.", [name])) + "</p>";
		if (change.stops_administrator) html += '<p class="sa-warn">' + esc(change.self ? t("You stop being an administrator, and cannot open this page any more.") : t("{0} stops being an administrator.", [name])) + "</p>";
		if (change.by_hand) html += '<p class="sa-warn">' + esc(t("Until now the access was given by hand. Only what the profiles hold is left afterwards.")) + " " + esc(change.roles_lost.length ? counted(change.roles_lost.length, "1 role goes.", "{0} roles go.") : t("No role goes.")) + "</p>";
		if (change.every_company) html += '<p class="sa-warn">' + esc(t("No company is ticked, so {0} sees every company.", [name])) + "</p>";
		html += list(t("May do from now on"), change.gains) + list(t("May not do any more"), change.loses);
		if (!change.gains.length && !change.loses.length) html += '<p class="sa-muted">' + esc(t("The main kinds of work stay the same.")) + "</p>";
		if (change.risky.length) {
			html += "<h3>" + esc(t("One person should not do both")) + "</h3><ul>";
			change.risky.forEach(function (found) {
				html += "<li>" + esc(t("{0} and {1}: {2}", [t(found.one), t(found.other), t(found.why)])) + (found.weight === "high" ? " " + pill("orange", t("High")) : "") + "</li>";
			});
			html += '</ul><p class="sa-muted">' + esc(t("You can save all the same. Two people are safer.")) + "</p>";
		}
		if (change.lacks.length) html += '<p class="sa-warn">' + esc(t("This site has permission rules of its own, and with them {0} cannot open: {1}. Whoever looks after the system adds the missing rules.", [name, lacksWords(change.lacks)])) + "</p>";
		if (change.roles_gained.length || change.roles_lost.length) {
			html += "<details><summary>" + esc(t("The roles behind it")) + "</summary>" + list(t("Roles that come"), change.roles_gained) + list(t("Roles that go"), change.roles_lost) + "</details>";
		}
		return html + '<div class="sa-buttons"><button class="sa-btn primary" data-act="save">' + esc(t("Save the access of {0}", [name])) + "</button></div>";
	}

	// One line that stays at the foot of the screen while the boxes are ticked: the card is below a long list.
	function footHtml(change) {
		if (change.same) return "";
		const risky = change.risky.filter((found) => found.weight === "high").length;
		const words = change.refused
			? t("This cannot be saved.")
			: [
					counted(change.gains.length, "1 more kind of work", "{0} more kinds of work"),
					t("{0} fewer", [change.loses.length]),
					counted(risky, "1 high risk", "{0} high risks"),
				].join(" · ");
		return "<span>" + esc(words) + '</span><button class="sa-btn" data-act="see">' + esc(t("See what changes")) + "</button>";
	}

	// ---- The page itself ---------------------------------------------------------------------

	function start(wrapper, scope) {
		const frappe = scope.frappe;
		const el = scope.document.createElement("div");
		el.className = "sa-page";
		scope.$(wrapper).find(".layout-main-section").empty().append(el);
		let asked = 0; // one number for every question: a late answer is dropped
		let current = null; // {data, choice}
		let saving = false;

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

		function draw(html) {
			el.innerHTML = html;
			const heading = el.querySelector("h1");
			if (heading) {
				heading.tabIndex = -1;
				heading.focus({ preventScroll: true });
			}
		}

		function failed(route) {
			draw('<div class="sa-empty" role="alert"><p>' + esc(t("This page could not be opened. Go back to everybody, or try again.")) + '</p><a class="sa-btn" href="/desk/' + PAGE + '" data-go="">' + esc(t("Everybody")) + '</a> <button class="sa-btn primary" data-act="again">' + esc(t("Try again")) + "</button></div>");
			el.querySelector('[data-act="again"]').addEventListener("click", () => show(route));
		}

		function show(route) {
			const login = route.slice(1).join("/");
			const ticket = ++asked;
			current = null;
			draw('<p class="sa-empty" role="status">' + esc(t("Opening…")) + "</p>");
			return call(login ? "person" : "overview", login ? { login: login } : {})
				.then(function (data) {
					if (ticket !== asked) return;
					if (!login) return draw(listHtml(data));
					current = { data: data, choice: { companies: data.person.companies.slice(), profiles: data.person.profiles.slice() } };
					draw(personHtml(data, current.choice));
					return look();
				})
				.catch(function () {
					if (ticket === asked) failed(route);
				});
		}

		function args() {
			return { login: current.data.person.login, profiles: JSON.stringify(current.choice.profiles), companies: JSON.stringify(current.choice.companies) };
		}

		// Ask the server what this choice changes. Until it has answered there is no button to press.
		function look() {
			const ticket = ++asked;
			const room = el.querySelector("[data-change]");
			const foot = el.querySelector("[data-foot]");
			foot.innerHTML = "";
			room.innerHTML = '<p class="sa-muted" role="status">' + esc(t("Looking at what changes…")) + "</p>";
			return call("preview", args())
				.then(function (change) {
					if (ticket !== asked) return;
					room.innerHTML = changeHtml(change, current.data.person.name);
					foot.innerHTML = footHtml(change);
				})
				.catch(function () {
					if (ticket === asked) room.innerHTML = '<p class="sa-warn" role="alert">' + esc(t("What changes could not be read, so nothing can be saved yet.")) + '</p><button class="sa-btn" data-act="look">' + esc(t("Try again")) + "</button>";
				});
		}

		function save() {
			if (saving || !current) return;
			saving = true;
			const person = current.data.person;
			el.querySelectorAll("input, button").forEach((control) => (control.disabled = true));
			return call("save", Object.assign(args(), { seen: current.data.seen }), true)
				.then(function () {
					frappe.show_alert({ message: esc(t("Saved. {0} has the new access at the next page they open.", [person.name])), indicator: "green" });
					return show([PAGE, person.login]);
				})
				.catch(function () {
					// Frappe has said why. The choice stays, so that nothing has to be ticked again.
					el.querySelectorAll("input, button").forEach((control) => (control.disabled = false));
				})
				.then(function () {
					saving = false;
				});
		}

		el.addEventListener("change", function (event) {
			const input = event.target;
			if (!current || !input.dataset || !input.dataset.kind) return;
			const names = current.choice[input.dataset.kind === "company" ? "companies" : "profiles"];
			const at = names.indexOf(input.value);
			if (input.checked && at === -1) names.push(input.value);
			if (!input.checked && at !== -1) names.splice(at, 1);
			look();
		});
		el.addEventListener("click", function (event) {
			const link = event.target.closest("[data-go]");
			if (link && !event.ctrlKey && !event.metaKey && !event.shiftKey) {
				event.preventDefault();
				frappe.set_route.apply(frappe, link.dataset.go ? [PAGE, link.dataset.go] : [PAGE]);
				return;
			}
			const button = event.target.closest("[data-act]");
			if (button && button.dataset.act === "save") save();
			if (button && button.dataset.act === "look") look();
			if (button && button.dataset.act === "see") el.querySelector("[data-change]").scrollIntoView({ block: "start" });
		});
		return { show: show, el: el };
	}

	return { start: start, listHtml: listHtml, personHtml: personHtml, changeHtml: changeHtml, footHtml: footHtml };
});
