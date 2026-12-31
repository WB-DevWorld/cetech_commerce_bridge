<?php
/**
 * Plugin Name: CETECH Store Connector
 * Description: Connects this shop to the CETECH store app: product pictures and manuals from the shared media store with no copy kept here, a product's words for the customer's place, WoodMart's quantity discounts readable by the store app, and each Paystack payment handled once, and new products from ERPNext listed for staff.
 * Version: 1.3.0
 * Author: CETECH
 * Requires at least: 6.5
 * Requires PHP: 7.4
 * Requires Plugins: woocommerce
 *
 * One plugin for every WooCommerce shop connected to the store app. It holds no shop's address, key
 * or setting: the store app reaches it with the WooCommerce key the shop's connection already uses.
 * Each file in parts/ says at its top what it does and what it does not do.
 *
 * A shop that already has one of the parts in wp-content/mu-plugins/ keeps using that copy; the
 * plugin's own copy then does nothing.
 *
 * Built by shop_helpers/build_connector.py in the CETECH store app's repository.
 */

defined( 'ABSPATH' ) || exit;

// WooCommerce warns about a plugin that does not say that it works with its order tables and its
// block cart. This one touches neither.
add_action(
	'before_woocommerce_init',
	static function () {
		if ( class_exists( '\Automattic\WooCommerce\Utilities\FeaturesUtil' ) ) {
			\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'custom_order_tables', __FILE__, true );
			\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'cart_checkout_blocks', __FILE__, true );
		}
	}
);

require_once __DIR__ . '/parts/cetech-shared-pictures.php';
require_once __DIR__ . '/parts/cetech-quantity-discounts-read.php';
require_once __DIR__ . '/parts/cetech-local-words.php';
require_once __DIR__ . '/parts/cetech-one-payment-at-a-time.php';
require_once __DIR__ . '/parts/cetech-new-arrivals.php';
