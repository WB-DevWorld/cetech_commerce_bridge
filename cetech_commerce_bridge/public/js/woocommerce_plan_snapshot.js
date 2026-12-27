;(function (root, factory) {
	const api = factory();
	if (typeof module === "object" && module.exports) {
		module.exports = api;
	}
	root.cetechPimPlanSnapshotReview = api;
	if (root.frappe && root.frappe.ui && root.frappe.ui.form) {
		root.frappe.ui.form.on("PIM WooCommerce Plan Snapshot", {
			refresh(frm) {
				api.mount(frm);
			},
		});
	}
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
	const CURRENTNESS_METHOD =
		"cetech_commerce_bridge.woocommerce.plan_snapshots.evaluate_woocommerce_plan_currentness";
	const PROFILE_DOCTYPE = "PIM WooCommerce Publication Profile";
	const BANNER = "Captured for review — publication not approved.";
	const STATUS = {
		not_checked: "Not checked",
		checking: "Checking",
		matches: "Matches current inputs",
		needs_capture: "Needs a new capture",
		unable: "Unable to check",
	};
	const REASON_TEXT = {
		missing_capture: "The capture record could not be read, so currentness was not checked.",
		dependency_missing: "A required dependency is missing.",
		source_unreadable: "A required record could not be read, so currentness was not checked.",
		secret_rejected: "The stored target address is not usable.",
		family_missing: "The product family is missing.",
		family_disabled: "The product family is disabled.",
		attribute_disabled: "A variant attribute is disabled.",
		target_missing: "The publication target is missing.",
		target_disabled: "The publication target is disabled.",
		snapshot_missing: "A source snapshot is missing.",
		snapshot_ineligible: "A source snapshot is no longer eligible.",
		plan_changed: "The store plan would now be different from this capture.",
		material_input_changed: "What the plan is made from has changed since this capture.",
		locale_changed: "The locale no longer matches this capture.",
		topology_changed: "Simple or Variable was changed after this capture.",
		listing_participation_changed: "The participating listings no longer match this capture.",
		profile_changed: "The product on the profile no longer matches this capture.",
		snapshot_changed: "A source snapshot changed after capture.",
		attribute_changed: "A variant attribute changed after capture.",
		dimension_changed: "The variant dimensions changed after capture.",
		mapping_deleted: "A recorded mapping is no longer present.",
		mapping_fallback_changed: "A mapping fallback changed after capture.",
		mapping_changed: "A mapping changed after capture.",
		target_url_changed: "The target address changed after capture.",
		target_environment_changed: "The target environment changed after capture.",
		target_mode_changed: "The target outbound mode changed after capture.",
		target_audience_changed: "The target audience changed after capture.",
		target_uom_gate_changed: "The sales surface's rule about ERPNext units changed after capture.",
		target_transactional_changed: "Whether sales can be made on the sales surface changed after capture.",
		profile_not_transformable: "A store plan can no longer be made from this profile.",
	};

	function mount(frm, services) {
		services = services || deskServices(frm);
		const owner = ownerFor(frm);
		if (owner.active) {
			owner.active.invalidate();
		}
		owner.generation += 1;
		const view = createReview(frm.doc || {}, services, owner, owner.generation);
		owner.active = view;
		if (services.addSection) {
			services.addSection(view.element);
		}
		if (services.addButton) {
			services.addButton("Check currentness", "Review", function () {
				view.check();
			});
			if (view.profileName) {
				services.addButton("Open profile", "Review", function () {
					view.openProfile();
				});
			}
		}
		return view;
	}

	function deskServices(frm) {
		const frappe = globalThis.frappe;
		return {
			document: globalThis.document,
			call(options) {
				return frappe.call(options);
			},
			setRoute() {
				return frappe.set_route.apply(frappe, arguments);
			},
			addSection(element) {
				frm.dashboard.add_section(element, translate("Plan review"));
			},
			addButton(label, group, handler) {
				frm.add_custom_button(translate(label), handler, translate(group));
			},
			// The name Frappe already loaded with this form for a linked record, if it loaded
			// one. It is only what the person may see: Frappe sends no name for a record the
			// person cannot read. Asks the server nothing.
			linkTitle(doctype, name) {
				const utils = frappe && frappe.utils;
				if (!utils || typeof utils.get_link_title !== "function") {
					return "";
				}
				return utils.get_link_title(doctype, name) || "";
			},
		};
	}

	function ownerFor(frm) {
		if (!frm._cetechPlanReviewState) {
			frm._cetechPlanReviewState = { generation: 0, active: null };
		}
		return frm._cetechPlanReviewState;
	}

	function createReview(doc, services, owner, generation) {
		const documentRef = services.document;
		const parsedPlan = parseStoredObject(doc.provider_plan);
		const parsedManifest = parseStoredObject(doc.material_manifest);
		const facts = recordedFacts(doc, parsedPlan, parsedManifest, services.linkTitle);
		const element = renderSection(documentRef, facts);
		const statusNode = element.querySelector('[data-plan-review="status"]');
		const reasonNode = element.querySelector('[data-plan-review="reasons"]');
		const view = {
			docname: typeof doc.name === "string" ? doc.name : "",
			profileName: facts.profileName,
			element: element,
			serial: 0,
			pending: false,
			invalid: false,
			check: check,
			openProfile: openProfile,
			invalidate: function () {
				view.invalid = true;
			},
		};
		const checkButton = element.querySelector('[data-plan-review="check"]');
		if (checkButton) {
			checkButton.addEventListener("click", function () {
				check();
			});
		}

		function stillCurrent(serial) {
			return !view.invalid && owner.active === view && owner.generation === generation && view.serial === serial;
		}

		function check() {
			if (view.invalid || view.pending) {
				return;
			}
			view.serial += 1;
			const serial = view.serial;
			setStatus(STATUS.checking, []);
			if (!view.docname) {
				setStatus(STATUS.unable, ["This capture has no name, so currentness was not checked."]);
				return;
			}
			view.pending = true;
			services.call({
				method: CURRENTNESS_METHOD,
				args: { capture_name: view.docname },
				callback(response) {
					if (!stillCurrent(serial)) {
						return;
					}
					view.pending = false;
					applyResult(response);
				},
				error() {
					if (!stillCurrent(serial)) {
						return;
					}
					view.pending = false;
					setStatus(STATUS.unable, ["The currentness check could not be completed."]);
				},
			});
		}

		function applyResult(response) {
			if (!response || response.exc || response.exception || response.exc_type) {
				setStatus(STATUS.unable, ["The currentness check could not be completed."]);
				return;
			}
			const message = response.message;
			if (!message || typeof message !== "object" || Array.isArray(message)) {
				setStatus(STATUS.unable, ["The currentness check did not return a usable result."]);
				return;
			}
			const reasons = message.reasons;
			if (reasons != null && !Array.isArray(reasons)) {
				setStatus(STATUS.unable, ["The currentness check did not return a usable result."]);
				return;
			}
			const reasonList = Array.isArray(reasons) ? reasons : [];
			if (message.current === true && reasonList.length === 0) {
				setStatus(STATUS.matches, [
					"The stored inputs still match this capture. This is not approval, publication, or confirmation that anything was received.",
				]);
				return;
			}
			if (message.current === false && reasonList.length === 0) {
				setStatus(STATUS.unable, ["The currentness check did not return a usable result."]);
				return;
			}
			const accessReasons = reasonList.filter(function (code) {
				return Object.prototype.hasOwnProperty.call(ACCESS_REASONS, code);
			});
			if (accessReasons.length) {
				setStatus(STATUS.unable, accessReasons.map(function (code) {
					return REASON_TEXT[code];
				}));
				return;
			}
			if (message.current === false || reasonList.length > 0) {
				setStatus(STATUS.needs_capture, reasonList.map(plainReason));
				return;
			}
			setStatus(STATUS.unable, ["The currentness check did not return a usable result."]);
		}

		function setStatus(status, reasons) {
			if (view.invalid) {
				return;
			}
			statusNode.textContent = status;
			replaceChildren(reasonNode, reasons.map(function (text) {
				return el(documentRef, "li", { text: text });
			}));
		}

		function openProfile() {
			if (!view.profileName || !services.setRoute) {
				return;
			}
			services.setRoute("Form", PROFILE_DOCTYPE, view.profileName);
		}

		return view;
	}

	function recordedFacts(doc, parsedPlan, parsedManifest, linkTitle) {
		const plan = parsedPlan.ok ? parsedPlan.value : null;
		const manifest = parsedManifest.ok ? parsedManifest.value : null;
		const profile = manifest && isPlainObject(manifest.profile) ? manifest.profile : null;
		const target = manifest && isPlainObject(manifest.target) ? manifest.target : null;
		const instance = target && isPlainObject(target.instance) ? target.instance : null;
		const surface = target && isPlainObject(target.surface) ? target.surface : null;
		const planTarget = plan && isPlainObject(plan.target) ? plan.target : null;
		return {
			profileName: safeDocname(doc.woocommerce_profile),
			rows: [
				fact("Profile", named(linkTitle, PROFILE_DOCTYPE, recordedText(doc.woocommerce_profile))),
				fact("Product", named(linkTitle, "PIM Product Model", recordedText(doc.product_model))),
				fact("Locale", named(linkTitle, "Language", recordedText(doc.locale))),
				fact(
					"Instance",
					named(
						linkTitle,
						"PIM External Instance",
						recordedText(doc.external_instance || (instance && instance.name))
					)
				),
				fact(
					"Environment",
					recordedText((instance && instance.environment) || (planTarget && planTarget.environment))
				),
				fact(
					"Surface",
					named(linkTitle, "PIM Sales Surface", recordedText(doc.sales_surface || (surface && surface.name)))
				),
				fact("Topology", recordedText(doc.topology)),
				fact(
					"Participating listings",
					namedList(linkTitle, "PIM Listing", recordedList(profile && profile.participating_listings))
				),
				fact("Variation count", recordedCount(plan && plan.variations)),
				...variationRows(plan),
				fact("Captured by", recordedText(doc.captured_by)),
				fact("Captured on", recordedText(doc.captured_on)),
			],
			planUnavailable: !parsedPlan.ok,
			manifestUnavailable: !parsedManifest.ok,
			planMissing: parsedPlan.missing,
			manifestMissing: parsedManifest.missing,
			blockers: recordedItems(plan, "blocking_dependencies"),
			unresolved: recordedItems(plan, "unresolved_dependencies"),
			warnings: recordedItems(plan, "warnings"),
			remoteVerified: recordedFlag(plan, "remote_verified"),
			transportable: recordedFlag(plan, "transportable"),
		};
	}

	function renderSection(documentRef, facts) {
		const section = el(documentRef, "section", {
			attrs: { role: "region", "aria-label": "Captured WooCommerce plan" },
		});
		section.appendChild(el(documentRef, "p", { text: BANNER }));
		const list = el(documentRef, "dl");
		facts.rows.forEach(function (row) {
			list.appendChild(el(documentRef, "dt", { text: row.label }));
			const value = el(documentRef, "dd");
			if (Array.isArray(row.value)) {
				if (!row.value.length) {
					value.textContent = "None recorded";
				} else {
					row.value.forEach(function (item) {
						value.appendChild(el(documentRef, "div", { text: item }));
					});
				}
			} else {
				value.textContent = row.value;
			}
			list.appendChild(value);
		});
		section.appendChild(list);
		section.appendChild(note(documentRef, facts));
		section.appendChild(itemBlock(documentRef, "Recorded blockers", facts.blockers));
		section.appendChild(itemBlock(documentRef, "Recorded unresolved dependencies", facts.unresolved));
		section.appendChild(itemBlock(documentRef, "Recorded warnings", facts.warnings));
		section.appendChild(
			el(documentRef, "p", {
				text:
					"Remote and blocker flags above were stored with this capture. They are not a live WooCommerce check.",
			})
		);
		section.appendChild(
			el(documentRef, "p", {
				text: "The exact stored details remain under Technical capture.",
			})
		);
		const status = el(documentRef, "p", {
			attrs: { role: "status", "aria-live": "polite", "data-plan-review": "status" },
			text: STATUS.not_checked,
		});
		section.appendChild(status);
		section.appendChild(el(documentRef, "ul", { attrs: { "data-plan-review": "reasons" } }));
		const check = el(documentRef, "button", {
			attrs: { type: "button", "data-plan-review": "check" },
			text: "Check currentness",
		});
		section.appendChild(check);
		return section;
	}

	function note(documentRef, facts) {
		const parts = [];
		if (facts.planMissing) {
			parts.push("Stored plan details are not recorded.");
		} else if (facts.planUnavailable) {
			parts.push("Stored plan details are unavailable.");
		}
		if (facts.manifestMissing) {
			parts.push("Stored manifest details are not recorded.");
		} else if (facts.manifestUnavailable) {
			parts.push("Stored manifest details are unavailable.");
		}
		parts.push("Recorded remote verified: " + facts.remoteVerified + ".");
		parts.push(
			"Recorded transportable flag: " +
				facts.transportable +
				". This does not mean approved, ready to publish, or received."
		);
		return el(documentRef, "p", { text: parts.join(" ") });
	}

	function itemBlock(documentRef, title, items) {
		const block = el(documentRef, "div");
		block.appendChild(el(documentRef, "h3", { text: title }));
		if (items === null) {
			block.appendChild(el(documentRef, "p", { text: "Not recorded" }));
			return block;
		}
		if (items === false) {
			block.appendChild(el(documentRef, "p", { text: "Unavailable" }));
			return block;
		}
		const list = el(documentRef, "ul");
		if (!items.length) {
			list.appendChild(el(documentRef, "li", { text: "None recorded" }));
		} else {
			items.forEach(function (item) {
				list.appendChild(el(documentRef, "li", { text: item }));
			});
		}
		block.appendChild(list);
		return block;
	}

	function fact(label, value) {
		return { label: label, value: value };
	}

	// A record's name first, with its code after it, where the form already holds the name.
	// The code is what was recorded and always stays on the line.
	function named(linkTitle, doctype, code) {
		if (typeof linkTitle !== "function" || code === "Not recorded" || code === "Unavailable") {
			return code;
		}
		let title = "";
		try {
			title = linkTitle(doctype, code);
		} catch (error) {
			title = "";
		}
		title = typeof title === "string" ? title.trim() : "";
		return title && title !== code ? title + " (" + code + ")" : code;
	}

	function namedList(linkTitle, doctype, codes) {
		if (!Array.isArray(codes)) {
			return codes;
		}
		return codes.map(function (code) { return named(linkTitle, doctype, code); });
	}

	function recordedText(value) {
		if (typeof value !== "string" && typeof value !== "number") {
			return "Not recorded";
		}
		const text = String(value).trim();
		return text ? text : "Not recorded";
	}

	// One line per variation: what the customer would choose, and the item behind it.
	function variationLines(plan) {
		if (!plan || !Array.isArray(plan.variations) || !plan.variations.length) {
			return null;
		}
		return plan.variations.map(function (variation) {
			const body = variation && isPlainObject(variation.document) ? variation.document : {};
			const choices = Array.isArray(body.attributes)
				? body.attributes
						.filter(function (row) { return row && typeof row.name === "string"; })
						.map(function (row) {
							const option = typeof row.option === "string" && row.option.trim() ? row.option.trim() : "no value";
							return row.name.trim() + ": " + option;
						})
						.join(", ")
				: "";
			const item = typeof body.sku === "string" && body.sku.trim() ? " (" + body.sku.trim() + ")" : "";
			return (choices || "no choices recorded") + item;
		});
	}

	function variationRows(plan) {
		const lines = variationLines(plan);
		return lines ? [fact("Variations", recordedList(lines))] : [];
	}

	function recordedList(value) {
		if (value == null) {
			return "Not recorded";
		}
		if (!Array.isArray(value) || value.some(function (item) { return typeof item !== "string" || !item.trim(); })) {
			return "Unavailable";
		}
		return value.map(function (item) { return item.trim(); });
	}

	function recordedCount(value) {
		if (value == null) {
			return "Not recorded";
		}
		if (!Array.isArray(value)) {
			return "Unavailable";
		}
		return String(value.length);
	}

	function recordedItems(plan, key) {
		if (!plan) {
			return null;
		}
		if (!Object.prototype.hasOwnProperty.call(plan, key)) {
			return null;
		}
		const value = plan[key];
		if (!Array.isArray(value)) {
			return false;
		}
		return value.map(itemText);
	}

	function itemText(item) {
		if (typeof item === "string" && item.trim()) {
			return item.trim();
		}
		if (!isPlainObject(item)) {
			return "Unavailable";
		}
		if (typeof item.message === "string" && item.message.trim()) {
			return item.message.trim();
		}
		const bits = ["dependency_type", "code"]
			.map(function (key) { return item[key]; })
			.filter(function (value) { return typeof value === "string" && value.trim(); });
		return bits.length ? bits.join(": ") : "Unavailable";
	}

	function recordedFlag(plan, key) {
		if (!plan || !Object.prototype.hasOwnProperty.call(plan, key) || typeof plan[key] !== "boolean") {
			return "Not recorded";
		}
		return plan[key] ? "Yes" : "No";
	}

	const ACCESS_REASONS = {
		missing_capture: true,
		source_unreadable: true,
	};

	function plainReason(code) {
		if (typeof code === "string" && Object.prototype.hasOwnProperty.call(REASON_TEXT, code)) {
			return REASON_TEXT[code];
		}
		return "Another difference was reported.";
	}

	function parseStoredObject(value) {
		if (value == null || value === "") {
			return { ok: false, missing: true, value: null };
		}
		if (isPlainObject(value)) {
			return { ok: true, missing: false, value: value };
		}
		if (typeof value !== "string") {
			return { ok: false, missing: false, value: null };
		}
		try {
			const parsed = JSON.parse(value);
			if (!isPlainObject(parsed)) {
				return { ok: false, missing: false, value: null };
			}
			return { ok: true, missing: false, value: parsed };
		} catch (error) {
			return { ok: false, missing: false, value: null };
		}
	}

	function safeDocname(value) {
		if (typeof value !== "string") {
			return "";
		}
		const text = value.trim();
		if (!text || text.length > 140 || /[\u0000-\u001f<>]/.test(text) || /^[a-z][a-z0-9+.-]*:/i.test(text)) {
			return "";
		}
		return text;
	}

	function isPlainObject(value) {
		return !!value && typeof value === "object" && !Array.isArray(value);
	}

	function el(documentRef, tag, options) {
		const node = documentRef.createElement(tag);
		const attrs = (options && options.attrs) || {};
		Object.keys(attrs).forEach(function (key) {
			if (key.indexOf("on") === 0 || key === "href" || key === "src") {
				return;
			}
			node.setAttribute(key, attrs[key]);
		});
		if (options && options.text != null) {
			node.textContent = options.text;
		}
		return node;
	}

	function replaceChildren(node, children) {
		while (node.firstChild) {
			node.removeChild(node.firstChild);
		}
		children.forEach(function (child) {
			node.appendChild(child);
		});
	}

	// Frappe's words for `text`, with {0}, {1} ... filled from `args` in order.
	function translate(text, args) {
		const words = typeof globalThis.__ === "function" ? globalThis.__(text) : text;
		return String(words).replace(/\{(\d+)\}/g, (whole, index) => (args && index in args ? String(args[index]) : whole));
	}

	return {
		BANNER: BANNER,
		CURRENTNESS_METHOD: CURRENTNESS_METHOD,
		STATUS: STATUS,
		mount: mount,
		createReview: createReview,
	};
});
