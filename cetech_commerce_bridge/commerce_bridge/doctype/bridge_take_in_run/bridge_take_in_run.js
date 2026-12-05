// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

// The page of one run of Take in as imported: where it stands, its numbers, a way to stop it or
// take it further, and the ways to what it made and what it listed. `describe` decides the line
// and the buttons and touches no screen. While the run works, the page loads itself again. The
// numbers stay as the run left them; when batches of it were undone since, the line says so.
(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechBridgeTakeInRun = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("Bridge Take-In Run", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const BASE = "cetech_commerce_bridge.woocommerce.take_in_imported.";
	const STOP = BASE + "stop_take_in";
	const GO_ON = BASE + "go_on";
	const RELOAD_SECONDS = 15;

	const TEXT = {
		Waiting: "This run starts in a moment. The page loads itself again while it works.",
		Running:
			"Taking the store's products into the PIM now, a batch at a time. The numbers below grow as it goes, and the page loads itself again. Nothing is changed at the store.",
		Finished:
			"Every product of the holding list was looked at. What could not be read into the PIM is listed in Intake Exceptions, with the reason. Each batch can be undone on its own page.",
		Stopped:
			"This run was stopped. What it took in stays in the PIM. Go on takes it further from the product after the last one it looked at.",
		Failed:
			"This run stopped because something went wrong; Error says what. What it took in before stays. Go on tries again from where it stood.",
	};

	const COLOUR = { Waiting: "blue", Running: "blue", Finished: "green", Stopped: "gray", Failed: "red" };

	// What undos took back since the run, from the server (`onload`): [text, values].
	const UNDONE = {
		oneBatch: "Since this run, 1 of its intake batches was undone.",
		batches: "Since this run, {0} of its intake batches were undone.",
		oneProduct:
			"1 product this run took in is no longer in the PIM: it is back in the holding list, and a later run can take it in again.",
		products:
			"{0} products this run took in are no longer in the PIM: they are back in the holding list, and a later run can take them in again.",
		numbers: "The numbers below are as the run left them.",
	};

	function undoneLines(undone) {
		const batches = (undone && undone.batches) || 0;
		const products = (undone && undone.products) || 0;
		if (!batches) {
			return [];
		}
		const lines = [batches === 1 ? [UNDONE.oneBatch, []] : [UNDONE.batches, [batches]]];
		if (products) {
			lines.push(products === 1 ? [UNDONE.oneProduct, []] : [UNDONE.products, [products]]);
		}
		lines.push([UNDONE.numbers, []]);
		return lines;
	}

	function describe(doc, canAct, undone) {
		const status = (doc && doc.status) || "Waiting";
		const buttons = [];
		if (canAct && (status === "Waiting" || status === "Running") && !(doc && doc.stop_requested)) {
			buttons.push("stop");
		}
		if (canAct && (status === "Stopped" || status === "Failed")) {
			buttons.push("go_on");
		}
		buttons.push("exceptions", "batches");
		return {
			text: TEXT[status] || "",
			undone: undoneLines(undone),
			colour: COLOUR[status] || "gray",
			buttons: buttons,
			reload: status === "Waiting" || status === "Running",
		};
	}

	function canAct(frappe) {
		return (
			frappe.session.user === "Administrator" ||
			frappe.user.has_role("PIM Manager") ||
			frappe.user.has_role("System Manager")
		);
	}

	function mount(frm) {
		const frappe = globalThis.frappe;
		const undone = (frm.doc.__onload && frm.doc.__onload.undone) || null;
		const view = describe(frm.doc, canAct(frappe), undone);
		const undoneText = view.undone.map((line) => translate(line[0], line[1])).join(" ");
		frm.set_intro(translate(view.text) + (undoneText ? "<br><br>" + undoneText : ""), view.colour);
		if (view.buttons.includes("stop")) {
			frm.add_custom_button(translate("Stop after this batch"), function () {
				frappe.call({ method: STOP, args: { run: frm.doc.name }, callback: () => frm.reload_doc() });
			});
		}
		if (view.buttons.includes("go_on")) {
			frm.add_custom_button(translate("Go on"), function () {
				frappe.call({ method: GO_ON, args: { run: frm.doc.name }, freeze: true, callback: () => frm.reload_doc() });
			});
		}
		frm.add_custom_button(translate("Intake Exceptions"), function () {
			frappe.set_route("List", "Bridge Intake Exception", { take_in_run: frm.doc.name });
		});
		frm.add_custom_button(translate("Intake batches"), function () {
			frappe.set_route("List", "Bridge Intake Batch", { take_in_run: frm.doc.name });
		});
		if (view.reload) {
			const name = frm.doc.name;
			setTimeout(function () {
				if (frm.doc && frm.doc.name === name && !frm.is_dirty()) {
					frm.reload_doc();
				}
			}, RELOAD_SECONDS * 1000);
		}
	}

	function translate(text, values) {
		if (typeof globalThis.__ === "function") {
			return globalThis.__(text, values);
		}
		return fill(text, values);
	}

	function fill(text, values) {
		return String(text).replace(/\{(\d+)\}/g, (whole, index) =>
			values && values[index] !== undefined ? String(values[index]) : whole
		);
	}

	return {
		STOP: STOP,
		GO_ON: GO_ON,
		TEXT: TEXT,
		COLOUR: COLOUR,
		UNDONE: UNDONE,
		describe: describe,
		fill: fill,
		mount: mount,
	};
});
