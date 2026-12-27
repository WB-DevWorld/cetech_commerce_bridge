// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// One dark button on an ERPNext form that carries a line of ours (store_guided_orders.js over an order's
// documents, store_guided_requests_form.js over buying and receiving). ERPNext draws its own main button
// at the top, Submit, Save or Create, and our line names the next action in staff words: two dark buttons
// that do the same thing, or that send a person two ways.
//
// Which one is dark:
//   something on the form was changed      ERPNext's own Save or Update. Our button turns light
//   our line has an action for this person ours. ERPNext's button turns light, and works as before
//   the document is submitted, and our
//   line says it waits for somebody else   neither: "Create" is not a task
//   anything else                          ERPNext's own, as without our line
//
// Only colours change (store_guided.css). No button is taken away, and no right is read or given.
;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) module.exports = api;
	root.storeGuidedLead = root.storeGuidedLead || api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	"use strict";

	const LINE = ".sg-holder, .cb-guide";
	const MAIN = ".sg-btn.primary, .cb-guide .btn-primary";
	const OURS = "cb-lead-line";
	const THEIRS = "cb-lead-form";

	function leads(at) {
		if (!at.line) return "";
		if (at.changed && !at.fresh) return THEIRS;
		return at.main || at.submitted ? OURS : "";
	}

	// Read afresh from the form as it stands, so it is right after every draw of the line.
	function settle(frm) {
		const form = frm && frm.wrapper;
		if (!form || !form.querySelector || !form.classList) return;
		const which = leads({
			line: Boolean(form.querySelector(LINE)),
			main: Boolean(form.querySelector(MAIN)),
			fresh: Boolean(frm.is_new()),
			changed: Boolean(frm.is_dirty()),
			submitted: frm.doc.docstatus === 1,
		});
		form.classList.toggle(OURS, which === OURS);
		form.classList.toggle(THEIRS, which === THEIRS);
	}

	// Once for each form: Frappe says so on the form's own element at the first change after a save.
	function watch(frm, $) {
		if (!$ || !frm.wrapper || frm.cetech_lead) return;
		frm.cetech_lead = true;
		$(frm.wrapper).on("dirty", () => settle(frm));
	}

	// Called when the line was drawn, and also when there is none for this document.
	function drawn(frm, $) {
		watch(frm, $);
		settle(frm);
	}

	return { drawn: drawn, leads: leads, settle: settle };
});
