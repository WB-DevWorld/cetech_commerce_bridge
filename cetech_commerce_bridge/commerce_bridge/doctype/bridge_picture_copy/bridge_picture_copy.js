// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt

function delete_copy(frm, also_ordered) {
	frappe.call({
		method: "cetech_commerce_bridge.picture_store.cleaning.delete_now",
		args: { name: frm.doc.name, also_ordered: also_ordered },
		freeze: true,
		callback: (answer) => {
			const orders = (answer && answer.message && answer.message.orders) || [];
			if (!orders.length) return frappe.set_route("List", "Bridge Picture Copy");
			frappe.confirm(
				__(
					"Customers still see this picture in past orders, such as {0}. Delete it all the same? Those orders then show no picture.",
					[frappe.utils.escape_html(orders.join(", "))]
				),
				() => delete_copy(frm, 1)
			);
		},
	});
}

function link_to(doctype, name, title) {
	return `<a href="${frappe.utils.get_form_link(doctype, name)}">${frappe.utils.escape_html(title || name)}</a>`;
}

function what_is_left(told) {
	const text = frappe.utils.escape_html;
	const part = (title, rows) =>
		rows.length ? `<p><b>${title}</b></p><ul>${rows.map((row) => `<li>${row}</li>`).join("")}</ul>` : "";
	return [
		told.problem
			? `<p><b>${__("It is held back, but its files are not deleted yet.")}</b> ${text(told.problem)} ${__(
					"Put that right, then press Delete its files again."
				)}</p>`
			: `<p>${__("Its files are deleted from the picture store, and it is not copied again.")}</p>`,
		part(
			__("Take it off these products, then have them approved again"),
			told.products.map((row) => link_to("PIM Product Model", row.name, row.title))
		),
		part(
			__("Give these Items another picture"),
			told.items.map((name) => link_to("Item", name))
		),
		part(
			__("These shops still name it. Send the products again. A shop that made a copy of its own keeps that until somebody deletes it there"),
			told.shops.map(text)
		),
		part(
			__("Clear these addresses in Cloudflare: Caching > Configuration > Custom Purge > URL"),
			told.addresses.map(text)
		),
		part(__("It can still be opened here, outside the picture store"), told.still_open.map(text)),
	].join("");
}

function take_down(frm) {
	frappe.call({
		method: "cetech_commerce_bridge.picture_store.take_down.take_down",
		args: { name: frm.doc.name },
		freeze: true,
		callback: (answer) => {
			frm.reload_doc();
			frappe.msgprint({
				title: answer.message.problem ? __("Not deleted yet") : __("Taken down"),
				indicator: answer.message.problem ? "red" : "orange",
				message: what_is_left(answer.message),
				wide: true,
			});
		},
	});
}

frappe.ui.form.on("Bridge Picture Copy", {
	refresh(frm) {
		if (!["PIM Manager", "System Manager"].some((role) => frappe.user.has_role(role))) return;
		if (frm.doc.state === "Taken Down") {
			frm.set_intro(__("Taken down: no shop is given this file, and it is not copied again."), "orange");
			frm.add_custom_button(__("Delete its files again"), () => take_down(frm));
			frm.add_custom_button(__("Allow it again"), () => {
				frappe.confirm(
					__("Copy this file to the public picture store again? Anyone can then open it."),
					() =>
						frappe.call({
							method: "cetech_commerce_bridge.picture_store.take_down.allow_again",
							args: { name: frm.doc.name },
							freeze: true,
							callback: () => frm.reload_doc(),
						})
				);
			});
			return;
		}
		frm.add_custom_button(__("Take down now"), () => {
			frappe.confirm(
				__(
					"For a file that should never have been public. It is deleted at once, whatever still uses it: products, shops and past orders then show a gap. You are told what to repair. Go on?"
				),
				() => take_down(frm)
			);
		});
		frm.add_custom_button(__("Delete now"), () => {
			frappe.confirm(
				__("Delete this copy from the public picture store? It is refused while a product, an Item or a shop still uses it."),
				() => delete_copy(frm, 0)
			);
		});
		if (frm.doc.state !== "Failed") return;
		frm.add_custom_button(__("Try again"), () => {
			frappe.call({
				method: "cetech_commerce_bridge.picture_store.copies.try_again",
				args: { name: frm.doc.name },
				freeze: true,
				callback: () => frm.reload_doc(),
			});
		});
	},
});
