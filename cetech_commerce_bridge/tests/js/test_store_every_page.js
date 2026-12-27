const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const APP = path.resolve(__dirname, "..", "..");
const DOCTYPES = path.join(APP, "commerce_bridge", "doctype");
const pages = require(path.join(APP, "public", "js", "store_every_page.js"));
const folder = (name) => name.toLowerCase().replace(/[ -]/g, "_");
const read = (name, ending) => fs.readFileSync(path.join(DOCTYPES, folder(name), folder(name) + ending), "utf8");
const sidebar = JSON.parse(fs.readFileSync(path.join(APP, "commerce_bridge", "sidebar", "commerce_bridge", "commerce_bridge.json"), "utf8"));

test("every list of the menu says in one sentence what it is for, under the menu's own name", () => {
	for (const row of sidebar.items.filter((item) => item.type === "Link" && item.link_type === "DocType")) {
		const words = pages[row.link_to];
		assert.ok(words, row.link_to);
		if (JSON.parse(read(row.link_to, ".json")).issingle) continue;
		assert.equal(words.title, row.label);
		assert.ok(words.about && words.about.length <= 120, row.link_to);
		assert.ok(words.empty && words.none, row.link_to);
	}
});

test("the fields and the buttons named are there", () => {
	for (const [name, words] of Object.entries(pages)) {
		// A page has neither, and says whose it is for whoever is turned away: by its roles, or by the
		// kinds of staff where nearly everybody has one of them.
		const page = path.join(APP, "commerce_bridge", "page", folder(name), folder(name) + ".json");
		if (fs.existsSync(page)) {
			const roles = JSON.parse(fs.readFileSync(page, "utf8")).roles.map((row) => row.role);
			assert.ok(words.title && words.who, name);
			// Whoever runs the site opens everything: a person who is turned away is not sent there.
			for (const role of roles.length > 3 ? [] : roles.filter((one) => one !== "System Manager")) assert.ok(words.who.includes(role), name + ": " + role);
			continue;
		}
		// Nor has a report.
		if (!fs.existsSync(path.join(DOCTYPES, folder(name)))) {
			assert.ok(fs.existsSync(path.join(APP, "commerce_bridge", "report", folder(name))), name);
			continue;
		}
		const fields = JSON.parse(read(name, ".json")).fields.map((field) => field.fieldname);
		for (const field of words.keep || []) assert.ok(fields.includes(field), name + ": " + field);
		for (const label of words.first || []) assert.ok(read(name, ".js").includes(`"${label}"`), name + ": " + label);
	}
});

test("a switch that starts sending or booking keeps its whole help", () => {
	const kept = pages["Bridge Store Connection"].keep;
	const fields = JSON.parse(read("Bridge Store Connection", ".json")).fields;
	for (const field of fields) {
		if (field.fieldtype === "Check" && /^(send_|sending_|make_|tell_)/.test(field.fieldname)) {
			assert.ok(kept.includes(field.fieldname), field.fieldname);
		}
	}
});

test("a form with tabs starts with one, so that every field is on a tab with a name", () => {
	for (const name of fs.readdirSync(DOCTYPES)) {
		const file = path.join(DOCTYPES, name, name + ".json");
		if (!fs.existsSync(file)) continue;
		const fields = JSON.parse(fs.readFileSync(file, "utf8")).fields;
		if (fields.some((field) => field.fieldtype === "Tab Break")) assert.equal(fields[0].fieldtype, "Tab Break", name);
	}
});
