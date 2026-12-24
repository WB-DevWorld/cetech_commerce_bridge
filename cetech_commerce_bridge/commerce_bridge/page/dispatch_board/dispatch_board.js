// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt
// The Dispatch Board (dispatch/board.py, CETECH-ERPNext ADR-0013): packed orders into riders' runs.

frappe.pages["dispatch-board"].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Dispatch Board"), single_column: true });
	const body = $('<div class="dispatch-board"></div>').appendTo(page.main);
	const driver = page.add_field({ fieldname: "driver", label: __("Rider"), fieldtype: "Link", options: "Driver" });
	const courier = page.add_field({ fieldname: "courier", label: __("Courier"), fieldtype: "Select", options: [""] });
	page.set_primary_action(__("Make a Run"), () => make_run());
	page.add_inner_button(__("Send by Courier"), () => send_by_courier());
	page.set_secondary_action(__("Refresh"), () => load());

	function load() {
		frappe.call("cetech_commerce_bridge.dispatch.board.ready").then((r) => {
			const data = r.message || { orders: [] };
			body.empty();
			courier.df.options = [""].concat(data.couriers || []);
			courier.refresh();
			if (data.packing_team) $("<p>").text(__("Packed by: {0}", [data.packing_team])).appendTo(body);
			if (!data.orders.length) {
				$("<p>").text(__("No packed order is waiting for a rider.")).appendTo(body);
				return;
			}
			$("<p>").text(__("Tick the orders for one rider, choose the rider above, then Make a Run.")).appendTo(body);
			const table = $('<table class="table table-bordered"><thead><tr><th></th><th></th><th></th><th></th><th></th></tr></thead><tbody></tbody></table>').appendTo(body);
			table.find("th").each((i, th) => $(th).text(["", __("Order"), __("Customer"), __("Address"), __("To Collect")][i]));
			data.orders.forEach((row) => {
				const tr = $("<tr>").appendTo(table.find("tbody"));
				$("<td>").append($('<input type="checkbox">').attr("data-note", row.delivery_note)).appendTo(tr);
				$("<td>").append($("<a>").attr("href", `/app/delivery-note/${encodeURIComponent(row.delivery_note)}`).text(row.delivery_note)).appendTo(tr);
				$("<td>").text(row.customer || "").appendTo(tr);
				$("<td>").text(row.address || "").appendTo(tr);
				$("<td>").text(format_currency(row.to_collect)).appendTo(tr);
			});
		});
	}

	function make_run() {
		const notes = body.find("input[data-note]:checked").map((i, el) => $(el).attr("data-note")).get();
		if (!notes.length || !driver.get_value()) {
			frappe.msgprint(__("Tick at least one order and choose the rider."));
			return;
		}
		frappe
			.call("cetech_commerce_bridge.dispatch.board.make_run", { delivery_notes: notes, driver: driver.get_value() })
			.then((r) => {
				const run = r.message;
				const shown = $("<div>");
				$("<p>").text(__("Draft Delivery Trip {0} is made. Check it and submit it; then send the rider this link (it works until {1}):", [run.delivery_trip, run.link_expires_on])).appendTo(shown);
				$("<p>").append($("<code>").text(run.link)).appendTo(shown);
				const codes = Object.entries(run.codes || {});
				if (codes.length) {
					$("<p>").text(__("Give each customer their delivery code:")).appendTo(shown);
					const ul = $("<ul>").appendTo(shown);
					codes.forEach(([note, code]) => $("<li>").text(`${note}: ${code}`).appendTo(ul));
				}
				frappe.msgprint({ title: __("Run made"), message: shown.html() });
				load();
			});
	}

	function send_by_courier() {
		const notes = body.find("input[data-note]:checked").map((i, el) => $(el).attr("data-note")).get();
		if (!notes.length || !courier.get_value()) {
			frappe.msgprint(__("Tick at least one order and choose the courier."));
			return;
		}
		frappe
			.call("cetech_commerce_bridge.dispatch.board.send_by_courier", { delivery_notes: notes, courier: courier.get_value() })
			.then((r) => {
				const shown = $("<div>");
				$("<p>").text(__("Draft Shipments are made. Book the courier, type its tracking number and link on each, and submit it:")).appendTo(shown);
				const ul = $("<ul>").appendTo(shown);
				Object.entries((r.message || {}).shipments || {}).forEach(([note, shipment]) =>
					$("<li>").append($("<a>").attr("href", `/app/shipment/${encodeURIComponent(shipment)}`).text(shipment)).append(document.createTextNode(` (${note})`)).appendTo(ul)
				);
				frappe.msgprint({ title: __("Sent by courier"), message: shown.html() });
				load();
			});
	}

	load();
};
