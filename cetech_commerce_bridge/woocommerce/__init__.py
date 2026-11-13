# Copyright (c) 2026, CETECH Ghana
# License: MIT. See license.txt

"""WooCommerce adapter contract.

This version describes a desired catalogue document. It is not the PIM
publication contract, and it is not a transport client.
"""

ADAPTER_PROVIDER = "woocommerce"
# 1.1 (app 0.9.0): store text keeps units and option labels; a variable product gets one
# selector for every variant dimension that differs between its items, not only the first.
# 1.3 (app 0.13.0): a measurement in a choice or a specification writes its unit out in full,
# "4 Litre" and not "4 L". A pack is told apart by its quantity and pack unit, read from the
# snapshot, and no longer by letters in a code.
ADAPTER_CONTRACT = "1.3"
CAPTURE_CONTRACT = "1.0"
WOO_API = "wc/v3"
SAFE_STATUS = "draft"
SAFE_VISIBILITY = "hidden"
DEFERRED_EXTENSIONS = ("b2bking", "cetech_plugin_meta", "rank_math", "woodmart", "wp" + "ml")
PRICE_STOCK_KEYS = frozenset(
	{
		"regular_price",
		"sale_price",
		"price",
		"stock_quantity",
		"stock_status",
		"manage_stock",
		"backorders",
	}
)
