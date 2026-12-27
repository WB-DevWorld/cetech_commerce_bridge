// Copyright (c) 2026, CETECH Ghana
// License: MIT. See license.txt
// The Dispatch Board is a page of Orders and Shops (public/js/store_guided_runs.js). This address stays for
// the links that name it, and leads there without a step of its own in the browser's history.

frappe.pages["dispatch-board"].on_page_show = function () {
	frappe.set_re_route("store-home", "runs");
};
