app_name = "cetech_commerce_bridge"
app_title = "CETECH Commerce Bridge"
app_publisher = "CETECH Ghana"
app_description = "The link between CETECH PIM and external stores and sales channels: what a store would be given, and later the sending, the store's ids, prices, stock and orders."
app_email = "pim@cetechbpa.com"
app_license = "mit"

# Apps
# ------------------
# CETECH PIM owns products, listings, approval and the sealed publication snapshot.
# This app reads those and owns everything that is about one kind of store.
# The PIM never imports this app.
required_apps = ["cetech_pim"]

# Apps screen. The route is the simple page of what needs this person (simple.py).
app_logo_url = "/assets/cetech_commerce_bridge/images/cetech-commerce-bridge-logo.svg"
app_home = "/desk/store-home"

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": app_logo_url,
		"title": app_title,
		"route": app_home,
		"has_permission": "cetech_commerce_bridge.permissions.has_app_permission",
	}
]

# One sentence over each list, in staff words; the PIM draws it (its pim_every_page.js).
# The way before the product: a request's own page inside store-home (guided/requests.py). Its banner
# on ERPNext's forms is a file of its own under doctype_js: every page of the Desk loads what is here.
app_include_js = ["/assets/cetech_commerce_bridge/js/store_every_page.js"]
app_include_css = ["/assets/cetech_commerce_bridge/css/store_guided.css"]

page_js = {
	# ERPNext's till: a shift is started at the cashier's own till, and yesterday's is closed first.
	# A customer brings goods back: which, and whether they are broken (till_returns.py).
	# Goods with a serial number or a batch (till_numbers.py).
	"point-of-sale": [
		"public/js/store_till.js",
		"public/js/store_till_return.js",
		"public/js/store_till_numbers.js",
	],
	# The way before the product, and the line of an order of a shop, on Orders and Shops. ERPNext's
	# forms load the same files below: no other page carries their weight. Last, the Dispatch Board and
	# a rider's run (dispatch/board.py).
	"store-home": [
		"public/js/store_guided_requests.js",
		"public/js/store_guided_list.js",
		"public/js/store_guided_after_sale.js",
		"public/js/store_guided_orders.js",
		"public/js/store_guided_runs.js",
	],
}

# Names that begin with a line below are no hooks: Frappe leaves them out.
# An order of a shop on ERPNext's own forms: its steps, the next action and the way back
# (guided/orders.py). A document of no shop's order shows nothing. store_guided_lead.js keeps one
# dark button on each form that carries a line of ours.
_ORDER_FORM = [
	"public/js/store_guided_lead.js",
	"public/js/store_guided_requests.js",
	"public/js/store_guided_after_sale.js",
	"public/js/store_guided_orders.js",
	"public/js/store_guided_form.js",
]
# What a form is for when it buys or receives goods, and the way back (guided/requests.py).
_BUYING_FORM = [
	"public/js/store_guided_lead.js",
	"public/js/store_guided_requests.js",
	"public/js/store_guided_list.js",
	"public/js/store_guided_requests_form.js",
]
# The same where goods with a serial number, a batch or an expiry date come in or move (guided/numbers.py).
_NUMBERED_FORM = [*_BUYING_FORM[:-1], "public/js/store_guided_numbers.js", _BUYING_FORM[-1]]
_PRODUCT_DELIVERY = ["public/js/store_guided_lead.js", "public/js/store_back_to_product.js"]

# include js in doctype views
doctype_js = {
	"PIM WooCommerce Publication Profile": "public/js/woocommerce_publication_profile.js",
	"PIM WooCommerce Plan Snapshot": "public/js/woocommerce_plan_snapshot.js",
	# Wholesale and quantity prices on a store's connection (woocommerce/b2bking.py, price_lines.py).
	"Bridge Store Connection": [
		"public/js/store_connection_prices.js",
		# What is on, in plain words, and the ready-made set-ups (D67).
		"public/js/store_connection_set_ups.js",
		# The shop's delivery set-ups, and how many new products wait for one (delivery_setup.py).
		"public/js/store_connection_delivery.js",
	],
	# Erasing a customer's details when the customer asks (erasing.py).
	"Bridge Store Order": "public/js/erase_customer.js",
	"Sales Order": _ORDER_FORM,
	# Also the window for the serial numbers of a parcel (guided/numbers.py).
	"Delivery Note": [*_ORDER_FORM[:-1], "public/js/store_guided_numbers.js", _ORDER_FORM[-1]],
	# Also a supplier's payment (guided/bills.py): one of the two lines answers, never both.
	"Payment Entry": [*_ORDER_FORM, *_BUYING_FORM[-2:]],
	"Sales Invoice": _ORDER_FORM,
	# A courier's Shipment of such an order: what to fill in, and how the delivery ended.
	"Shipment": _ORDER_FORM,
	# ERPNext's record of a rider's run: the way to the run's page (dispatch/board.py).
	"Delivery Trip": "public/js/store_delivery_trip.js",
	# A Warranty Claim made from such an order (guided/after_sale.py).
	"Warranty Claim": _ORDER_FORM,
	# The delivery of a product, opened from its page in the PIM: what the form is for, and the way back.
	"Bridge Product Delivery": _PRODUCT_DELIVERY,
	"Bridge Delivery Set Up": _PRODUCT_DELIVERY,
	# A bulk price that ends, after which the full price comes back (bulk_prices.py).
	"Pricing Rule": "public/js/store_bulk_price.js",
	# Closing a shift at the till: what to count, and the way to the next one.
	"POS Closing Entry": "public/js/store_till.js",
	"Bridge Store Customer": "public/js/erase_customer.js",
	"Bridge Trade Request": "public/js/erase_customer.js",
	# A customer who asked for goods we did not have is erased from their requests too (D75).
	"Bridge Customer Request": ["public/js/erase_customer.js", *_BUYING_FORM],
	"Material Request": _BUYING_FORM,
	"Request for Quotation": _BUYING_FORM,
	"Supplier Quotation": _BUYING_FORM,
	"Purchase Order": _BUYING_FORM,
	"Purchase Receipt": _NUMBERED_FORM,
	"Purchase Invoice": _BUYING_FORM,
	"Stock Entry": _NUMBERED_FORM,
}

# ERPNext's own functions that the till asks, answered here (tills.py, till_returns.py, till_numbers.py).
override_whitelisted_methods = {
	"erpnext.accounts.party.get_party_details": "cetech_commerce_bridge.tills.party_details",
	# A sale is found again after its shift was closed, and after a first piece came back.
	"erpnext.selling.page.point_of_sale.point_of_sale.get_past_order_list": "cetech_commerce_bridge.till_returns.past_sales",
	# Goods with a serial number, sold by a cashier who may not read POS Invoice.
	"erpnext.stock.doctype.serial_no.serial_no.get_pos_reserved_serial_nos": "cetech_commerce_bridge.till_numbers.numbers_already_sold",
	"erpnext.stock.doctype.serial_no.serial_no.auto_fetch_serial_number": "cetech_commerce_bridge.till_numbers.numbers_to_sell",
}

# The list of serial numbers or batches that ERPNext writes for a till sale belongs to that sale.
extend_doctype_class = {
	"Serial and Batch Bundle": ["cetech_commerce_bridge.till_numbers.TillSaleBundle"],
	"Sales Invoice": ["cetech_commerce_bridge.tills.TillSale"],
	"POS Invoice": ["cetech_commerce_bridge.tills.TillSale"],
}

# Kinds of store
# --------------
# The kinds of store this app works with. The PIM offers them as the System Code of a new
# PIM External System (its decision D28), so the Manager chooses one and types no code.
pim_store_systems = {"woocommerce": "WooCommerce", "medusa": "Medusa"}
# The PIM may offer Kept in the Shop for a shop's pictures: where it is chosen, this app sends nothing
# about them and the shop's own stay (picture_store/shop_choice.py).
pim_shops_may_keep_media = 1
# The PIM counts how often this app's pages, reports and buttons are used, without names, and notes
# once a day which switches are on: those of the settings pages and of these record types (its D67).
pim_counts_use_of = ["cetech_commerce_bridge"]
pim_switches_on = ["Bridge Store Connection"]
# Where a product stands at each shop, for the PIM's own page of the product. It reads records only.
# Each shop's line also says how far the product has come there and who puts a failure right
# (guided/product_shops.py; the contract is docs/FOR_THE_PIM.md).
pim_product_in_shops = ["cetech_commerce_bridge.simple.product_in_shops"]
# What one shop offers for delivery and pick-up, the product's own wish there, and whether a new
# listing waits for it: for the step "Prepare a shop and market" of the PIM's page. It reads only.
pim_product_delivery = ["cetech_commerce_bridge.guided.product_shops.delivery"]
# Products that a shop did not take, for My Work of whoever may send them again.
pim_products_not_taken = ["cetech_commerce_bridge.guided.product_shops.stopped"]
# Products that customers asked for and we do not have (new_products.py; customer_requests.py, rule 13):
# what waits for whoever adds products, that a product is waited for, and which product it became.
pim_products_asked_for = ["cetech_commerce_bridge.new_products.waiting"]
pim_product_asked_for = ["cetech_commerce_bridge.new_products.of_product"]
pim_products_goods_here = ["cetech_commerce_bridge.new_products.goods_here"]
pim_product_added_for = ["cetech_commerce_bridge.new_products.added"]

# The send list hands a change for a store of that kind to its sender. Nothing goes to a store
# until its External Instance is Live and its Bridge Store Connection allows sending, with a key
# made for Read and Write (woocommerce/sender.py). The Medusa sender sends stock figures, fulfilments
# and products, under the same locks (medusa/sender.py), each off until the connection asks for it.
commerce_bridge_senders = {
	"woocommerce": "cetech_commerce_bridge.woocommerce.sender.Sender",
	"medusa": "cetech_commerce_bridge.medusa.sender.Sender",
}

# Signed webhooks from a store (the API rules of 14 Dec 2026). The door hands a store's message to
# the receiver of its kind, which checks the signature with the secret typed on the store's
# connection; with no secret typed, every message is turned away (woocommerce/receiver.py).
# A Medusa store's signed order webhooks (18 Dec 2026) are kept under medusa.*; their handler
# reads the order afresh from the store (medusa/receiver.py, medusa/order_messages.py).
commerce_bridge_receivers = {
	"woocommerce": "cetech_commerce_bridge.woocommerce.receiver.Receiver",
	"medusa": "cetech_commerce_bridge.medusa.receiver.Receiver",
}
# The incoming list hands each kept message to the handler of its kind (woocommerce/order_messages.py).
commerce_bridge_handlers = {
	**{
		topic: "cetech_commerce_bridge.woocommerce.order_messages.order_changed"
		for topic in ("order.created", "order.updated", "order.restored")
	},
	**{
		f"medusa.{event}": "cetech_commerce_bridge.medusa.order_messages.order_changed"
		for event in (
			"order.placed",
			"order.canceled",
			"order.completed",
			"order.archived",
			"order.fulfillment_created",
			"order.fulfillment_canceled",
			"payment.captured",
			"payment.refunded",
		)
	},
}

# The short-lived links through which a store fetches a product's pictures (woocommerce/picture_links.py).
page_renderer = [
	"cetech_commerce_bridge.woocommerce.picture_links.PictureLink",
	"cetech_commerce_bridge.signin.pages.SignInPage",
]

# Staff sign in with AccessLobby (signin/__init__.py, docs/SIGN_IN.md): the button on Frappe's own
# sign-in page, and the watch over sessions opened that way. All off until AccessLobby Settings is on.
update_website_context = ["cetech_commerce_bridge.signin.pages.login_button"]
before_request = [
	"cetech_commerce_bridge.signin.sessions.check",
	"cetech_commerce_bridge.signin.pages.keep_the_whole_address",
]
on_logout = ["cetech_commerce_bridge.signin.sessions.on_logout"]
on_login = ["cetech_commerce_bridge.signin.only.on_login"]
default_log_clearing_doctypes = {"AccessLobby Session": 30}

# Installation
# ------------

# When a Manager changes the catalogue's main language, a new profile starts in it too.
doc_events = {
	# A discarded draft lets go of the goods on its lines, as a cancelled record does (discarded.py).
	"*": {"on_discard": "cetech_commerce_bridge.discarded.close_the_lines"},
	"PIM Settings": {"on_update": "cetech_commerce_bridge.install.ensure_locale_default"},
	# A store product's suggested PIM product is only the store app's guess. When that PIM
	# product is deleted, the guess goes with it, so that it never stands in the way.
	"PIM Product Model": {
		"on_trash": [
			"cetech_commerce_bridge.woocommerce.intake.forget_suggestions_of",
			"cetech_commerce_bridge.woocommerce.auto_send.forget",
			"cetech_commerce_bridge.woocommerce.arrivals.forget",
			# Its delivery wishes for a shop go with it too (delivery_setup.py).
			"cetech_commerce_bridge.delivery_setup.forget_wishes_of",
			# A customer's request that waits for it waits for a product again (new_products.py).
			"cetech_commerce_bridge.new_products.forget_product",
		],
		# One the PIM keeps back comes off sale at a WooCommerce shop that asks for it (woocommerce/stops.py).
		# In the same way a Medusa shop's sales channels follow it at once (medusa/stops.py).
		"on_update": [
			"cetech_commerce_bridge.woocommerce.stops.on_product_saved",
			"cetech_commerce_bridge.medusa.stops.on_product_saved",
		],
	},
	# A product customers wait for has its stock item: their requests go on (new_products.py).
	"PIM SKU": {"on_update": "cetech_commerce_bridge.new_products.on_version_saved"},
	# A store order delivered in full is told to its store as completed, when its connection asks
	# for it (woocommerce/order_progress.py). Nothing here can stop a Delivery Note.
	# A draft Delivery Note the store app made can be deleted as usual: its store order forgets it.
	"Delivery Note": {
		# Commerce platform on every order and what follows from it (order_tags.py, Frank 20 Dec 2026).
		"validate": "cetech_commerce_bridge.order_tags.fill_platform",
		# Goods sent in parts keep the price their order agreed (agreed_prices.py).
		"before_validate": [
			"cetech_commerce_bridge.agreed_prices.keep_agreed_prices",
			# ... and carry their part of an online order's taxes and delivery fee (order_parts.py).
			"cetech_commerce_bridge.order_parts.share_fixed_amounts",
		],
		"on_submit": [
			"cetech_commerce_bridge.woocommerce.order_progress.on_delivery_note_submit",
			# A WooCommerce shop's Delivery Engine: the order is being prepared (engine_progress.py).
			"cetech_commerce_bridge.woocommerce.engine_progress.on_delivery_note_submit",
		],
		"on_cancel": "cetech_commerce_bridge.woocommerce.order_progress.on_delivery_note_cancel",
		"on_trash": "cetech_commerce_bridge.woocommerce.delivery.forget_delivery_note",
	},
	# Stock to the store (0.14.1): what moves stock, or sells it before ERPNext books it, notes its
	# Items, and the round of every minute works out their figures. Only a note: nothing here can
	# stop a stock movement, a sale or an order.
	"Stock Ledger Entry": {
		"on_submit": [
			"cetech_commerce_bridge.woocommerce.stock.on_stock_ledger_entry",
			# Goods that come in are noted for the customers who asked for them (customer_requests.py).
			# Only a note too: the round of every minute does the work.
			"cetech_commerce_bridge.customer_requests.on_stock_ledger_entry",
		]
	},
	# A draft Material Request the store app made for customers' requests can be deleted as usual:
	# its requests forget it (customer_requests.py).
	"Material Request": {"on_trash": "cetech_commerce_bridge.customer_requests.forget_material_request"},
	"Sales Order": {
		**{
			event: "cetech_commerce_bridge.woocommerce.stock.on_selling_document"
			for event in ("on_update", "on_cancel", "on_trash")
		},
		# A paid store order's draft Payment Entry, when its store asks for one (payments.py). Nothing
		# here can stop a Sales Order being submitted.
		"on_submit": [
			"cetech_commerce_bridge.woocommerce.stock.on_selling_document",
			"cetech_commerce_bridge.payments.on_sales_order_submit",
			# An online order's goods of a business that supplies the shop per order: a Purchase Order
			# to it and its draft Sales Order (supply_orders.py, Frank 20 Dec 2026). Never stops a submit.
			"cetech_commerce_bridge.supply_orders.on_sales_order_submit",
			# Where each line comes from, as a comment, when Plan Each Paid Order is ticked
			# (dispatch/router.py, ADR-0013). Never stops a submit.
			"cetech_commerce_bridge.dispatch.router.on_sales_order_submit",
		],
		"validate": "cetech_commerce_bridge.order_tags.fill_platform",
		"before_validate": "cetech_commerce_bridge.internal_rounding.exact_between_own_companies",
	},
	# A Medusa store is told when an order ships and when it arrives, when its connection asks for
	# it (medusa/shipping_news.py, fulfilment blueprint). Nothing here can stop a Shipment or a trip.
	# A WooCommerce shop's Delivery Engine is told the same, when its connection asks for it
	# (woocommerce/engine_progress.py).
	"Shipment": {
		"on_submit": [
			"cetech_commerce_bridge.medusa.shipping_news.on_shipment_submit",
			"cetech_commerce_bridge.woocommerce.engine_progress.on_shipment_submit",
		],
		"on_update_after_submit": [
			"cetech_commerce_bridge.medusa.shipping_news.on_shipment_update",
			"cetech_commerce_bridge.woocommerce.engine_progress.on_shipment_update",
		],
	},
	"Delivery Trip": {
		event: [
			"cetech_commerce_bridge.medusa.shipping_news.on_delivery_trip_update",
			"cetech_commerce_bridge.woocommerce.engine_progress.on_delivery_trip_update",
		]
		for event in ("on_submit", "on_update_after_submit")
	},
	# A draft Payment Entry the store app made can be deleted as usual: its store order forgets it.
	"Payment Entry": {
		"on_trash": [
			"cetech_commerce_bridge.payments.forget_payment_entry",
			"cetech_commerce_bridge.guided.withdrawn.forget",
		],
		# Money that went back is set against the payment it had come with (guided/withdrawn.py). Nothing
		# here can stop a payment being booked.
		"on_submit": "cetech_commerce_bridge.guided.withdrawn.tie",
		"validate": "cetech_commerce_bridge.order_tags.fill_platform",
	},
	# In the same way, the draft of what one company owes another (medusa/shared_payments.py).
	"Journal Entry": {"on_trash": "cetech_commerce_bridge.medusa.shared_payments.forget_owed_entry"},
	"POS Invoice": {
		"before_validate": "cetech_commerce_bridge.till_numbers.short_batches_left_open",
		"validate": [
			"cetech_commerce_bridge.order_tags.fill_platform",
			# Every till sale carries its till's Sales Channel (channels.py).
			"cetech_commerce_bridge.channels.tag_till_sale",
			"cetech_commerce_bridge.till_warning.on_till_sale",
		],
		# A cashier sells goods with a batch or a serial number (till_numbers.py).
		"before_submit": "cetech_commerce_bridge.till_numbers.booking_begins",
		"on_submit": [
			"cetech_commerce_bridge.till_numbers.booking_ends",
			"cetech_commerce_bridge.woocommerce.stock.on_selling_document",
		],
		"on_cancel": "cetech_commerce_bridge.woocommerce.stock.on_selling_document",
	},
	"Purchase Receipt": {
		"validate": "cetech_commerce_bridge.order_tags.fill_platform",
		# The count corrected after its batches were written: they are asked for again (guided/numbers.py).
		"before_validate": "cetech_commerce_bridge.guided.numbers.count_changed",
		"on_update": "cetech_commerce_bridge.guided.numbers.drop_left_behind",
	},
	# Exact to the pesewa between own companies (internal_rounding.py, Frank 21 Dec 2026): set before
	# ERPNext works out the totals; till and customer documents keep rounding.
	**{
		doctype: {
			"before_validate": "cetech_commerce_bridge.internal_rounding.exact_between_own_companies",
			"validate": [
				"cetech_commerce_bridge.order_tags.fill_platform",
				"cetech_commerce_bridge.guided.invoices.drop_void_advice",
			],
		}
		for doctype in ("Purchase Order", "Purchase Invoice")
	},
	"Bridge Store Order": {"on_update": "cetech_commerce_bridge.woocommerce.stock.on_store_order"},
	# Cashiers sell at the till only (tills.py, Frank 18 Dec 2026): a desk invoice from someone whose
	# only selling role is the cashier's is refused. Till sales and returns are untouched.
	"Sales Invoice": {
		"before_validate": [
			"cetech_commerce_bridge.internal_rounding.exact_between_own_companies",
			"cetech_commerce_bridge.agreed_prices.keep_agreed_prices",
			"cetech_commerce_bridge.order_parts.share_fixed_amounts",
			"cetech_commerce_bridge.till_numbers.short_batches_left_open",
		],
		"validate": [
			"cetech_commerce_bridge.tills.refuse_desk_invoice_for_cashier",
			# The change of a till sale comes out of its own company's cash (tills.py).
			"cetech_commerce_bridge.tills.change_from_own_cash",
			"cetech_commerce_bridge.order_tags.fill_platform",
			# Every till sale carries its till's Sales Channel (channels.py).
			"cetech_commerce_bridge.channels.tag_till_sale",
			# Goods an order still waits for are named before payment, when Bridge Dispatch Settings
			# asks for it (till_warning.py). It never stops the sale.
			"cetech_commerce_bridge.till_warning.on_till_sale",
			# A window of ERPNext that asks for what it would undo again (guided/invoices.py).
			"cetech_commerce_bridge.guided.invoices.drop_void_advice",
		],
		# A cashier sells goods with a batch or a serial number (till_numbers.py).
		"before_submit": "cetech_commerce_bridge.till_numbers.booking_begins",
		"on_submit": "cetech_commerce_bridge.till_numbers.booking_ends",
	},
	# A sales template saved (a rate changed, VAT switched off or on): a Medusa store that asks for
	# tax lines is told again soon (medusa/tax_lines.py). Only a note: it stops no save.
	"Sales Taxes and Charges Template": {
		"on_update": "cetech_commerce_bridge.medusa.tax_lines.on_template_change"
	},
	# A day's rate entered: a Medusa store that asks for it is told soon. Only a note: it stops no save.
	"Currency Exchange": {"on_update": "cetech_commerce_bridge.medusa.exchange_rate.on_rate_change"},
	# A company's delivery days or times changed, or a holiday list: a Medusa store that is sent them
	# is told soon (medusa/delivery_settings.py). Only a note: it stops no save.
	"Bridge Company Settings": {
		"on_update": "cetech_commerce_bridge.medusa.delivery_settings.on_change",
		"on_trash": "cetech_commerce_bridge.medusa.delivery_settings.on_change",
	},
	"Holiday List": {"on_update": "cetech_commerce_bridge.medusa.delivery_settings.on_change"},
	# A Customer made from a trade request is linked to its store's customer number; one whose group
	# changed is put in its trade group at a Medusa store that asks (medusa/trade_customers.py).
	"Customer": {"on_update": "cetech_commerce_bridge.medusa.trade_customers.on_customer_change"},
}

after_install = "cetech_commerce_bridge.install.after_install"
after_migrate = ["cetech_commerce_bridge.install.after_migrate"]

# Permissions
# -----------

permission_query_conditions = {
	"PIM WooCommerce Plan Snapshot": "cetech_commerce_bridge.woocommerce.plan_snapshots.get_permission_query_conditions",
}

has_permission = {
	"PIM WooCommerce Plan Snapshot": "cetech_commerce_bridge.woocommerce.plan_snapshots.has_permission",
}

# The send list
# -------------
# Every minute the worker looks for changes that are due (cetech_commerce_bridge.sending).
# A change goes to the sender registered for its kind of store under `commerce_bridge_senders`.
# No sender is registered: nothing is sent to any store until the owner names a staging store
# (decision D13). Until then every change on the list waits and says why.
#
# The incoming list works the same way: every message from a store is kept first, then handed
# to the handler for its kind (cetech_commerce_bridge.receiving). No receiver and no handler is
# registered: the door turns every message away, and a kept message waits and says why.
#
# Every hour, PIM Managers are told when a count of what needs a person has gone up
# (cetech_commerce_bridge.monitoring). Every day, each store with Compare Every Day ticked is
# compared with the holding list and the PIM (cetech_commerce_bridge.woocommerce.comparison).
# Every minute, goods that came in are looked at for the customers who asked for them, and once an
# hour every waiting request (cetech_commerce_bridge.customer_requests). Nothing is sent to anyone.
# Customers' details are never cleared by a clock (Frank, 5 Dec 2026): they are erased on a
# person's request (erasing.py), and nothing here may run it by days (docs/PERSONAL_DATA.md).
scheduler_events = {
	"cron": {
		"* * * * *": [
			# Stock to the store (0.14.1): the items noted since the last minute, then every figure.
			"cetech_commerce_bridge.woocommerce.stock.queue_changed_items",
			# Approvals of the last minute, for a shop that is sent approved products by themselves.
			"cetech_commerce_bridge.woocommerce.auto_send.queue_due_stores",
			# The send list and the incoming list. Frappe starts no second round while one is running.
			"cetech_commerce_bridge.sending.worker.process_due",
			"cetech_commerce_bridge.receiving.worker.process_due",
			# Goods that came in since the last minute, for the customers who asked for them.
			"cetech_commerce_bridge.customer_requests.look_at_arrivals",
			# Requests that wait for a product which has its stock item by now (new_products.py).
			"cetech_commerce_bridge.new_products.look_at_all",
		],
		"*/5 * * * *": [
			"cetech_commerce_bridge.woocommerce.stock.queue_due_stores",
			# New products that a shop puts on sale by itself once they are complete there.
			"cetech_commerce_bridge.woocommerce.arrivals.queue_due_stores",
			# Orders every five minutes, for a store whose connection asks for it (plan of 11 Dec, 4.5).
			"cetech_commerce_bridge.woocommerce.orders.read_frequent_stores",
			"cetech_commerce_bridge.medusa.orders.read_frequent_stores",
			# New paid orders looked up at Paystack, under Check Payments with Paystack.
			"cetech_commerce_bridge.paystack.check.queue_due_stores",
			# Approved pictures that wait for their public copies, when the picture store is on.
			"cetech_commerce_bridge.picture_store.copies.queue_waiting",
		],
	},
	"hourly": [
		"cetech_commerce_bridge.monitoring.check",
		"cetech_commerce_bridge.woocommerce.stock.refresh_due_stores",
		"cetech_commerce_bridge.woocommerce.prices.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.stops.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.b2bking.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.quantity_tiers.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.currency_prices.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.orders.read_due_stores",
		# A Medusa store's stock figures and orders, under the same ticks (docs/MEDUSA.md).
		"cetech_commerce_bridge.medusa.stock.queue_due_stores",
		"cetech_commerce_bridge.medusa.orders.read_due_stores",
		# Products from the PIM's approved listings, under Send Products to This Store (18 Dec 2026).
		"cetech_commerce_bridge.medusa.products.queue_due_stores",
		# Each company's tax lines from its ERPNext template, under Send Tax Lines to This Store.
		"cetech_commerce_bridge.medusa.tax_lines.queue_due_stores",
		# The day's exchange rate, under Send the Day's Exchange Rate to This Store.
		"cetech_commerce_bridge.medusa.exchange_rate.queue_due_stores",
		# Each company's delivery days and times, under Send the Company's Delivery Days and Times to
		# This Store: when they changed, and once a day.
		"cetech_commerce_bridge.medusa.delivery_settings.queue_due_stores",
		# Sale prices, under Send Sale Prices to This Store. Before the trade prices, which look at them.
		"cetech_commerce_bridge.medusa.sale_prices.queue_due_stores",
		"cetech_commerce_bridge.medusa.trade_prices.queue_due_stores",
		"cetech_commerce_bridge.medusa.trade_customers.queue_due_stores",
		# Every customer request that waits for goods, in case a note of the minute's round was lost.
		"cetech_commerce_bridge.customer_requests.look_at_all_waiting",
	],
	"daily": [
		# The PIM's main picture on ERPNext Items, where Picture Store asks for it.
		"cetech_commerce_bridge.picture_store.items.queue_items",
		# Copies in the public picture store that nothing uses any more.
		"cetech_commerce_bridge.picture_store.cleaning.queue_clean_up",
		# Old records of stock figures and prices sent, for a store whose connection asks for it.
		"cetech_commerce_bridge.old_send_records.queue_due_stores",
		"cetech_commerce_bridge.woocommerce.comparison.compare_due_stores",
		# And the stock and prices each WooCommerce shop shows, with those it was told.
		"cetech_commerce_bridge.woocommerce.numbers_compared.compare_due_stores",
		"cetech_commerce_bridge.medusa.comparison.compare_due_stores",
	],
}

# CETECH PIM
# ----------
# The PIM keeps a registry of store adapters and fills it from this hook
# (cetech_pim.publication.adapter). One line for each kind of store this app knows.
pim_publication_adapters = {
	"woocommerce": "cetech_commerce_bridge.woocommerce.transform.WooCommerceAdapter",
}

# Orders the customer collects, and paid orders that submit themselves (D79)
# --------------------------------------------------------------------------
# One block, added to the events above so that it stays together (collection.py, paid_orders.py).
# - Delivery Note, on submit, after the hooks above: an order a person made ready to collect and that
#   is now handed over in full is told to its shop as collected. On cancel: that is taken back if it
#   has not gone, else a person is told. Nothing here can stop a Delivery Note.
# - Sales Order, on cancel: an order made ready gets a comment that says what to do at the shop.
#   Nothing is cancelled there, and the cancel is never stopped.
# - Every five minutes: a paid order's draft Sales Order, for a shop with Submit a Paid Order by
#   Itself ticked. With no shop ticked it reads one line and does nothing.


def _also(events, event, method):
	"""Add one more method to an event, whether it holds one method or a list of them."""
	now = events.get(event) or []
	events[event] = [*([now] if isinstance(now, str) else now), method]


# - Delivery Note, before it is kept for the first time: the Instructions of a cash on delivery order's note
#   say what to collect from the customer with its goods (guided/cash.py).
_also(doc_events["Delivery Note"], "before_save", "cetech_commerce_bridge.guided.cash.write_on_delivery_note")
_also(doc_events["Delivery Note"], "on_submit", "cetech_commerce_bridge.collection.on_delivery_note_submit")
_also(doc_events["Delivery Note"], "on_cancel", "cetech_commerce_bridge.collection.on_delivery_note_cancel")
_also(doc_events["Sales Order"], "on_cancel", "cetech_commerce_bridge.collection.on_sales_order_cancel")
# What it lacked goes off the buyer's draft (guided/for_orders.py).
_also(
	doc_events["Sales Order"], "on_cancel", "cetech_commerce_bridge.guided.for_orders.on_sales_order_cancel"
)
_also(scheduler_events["cron"], "*/5 * * * *", "cetech_commerce_bridge.paid_orders.submit_due_stores")
