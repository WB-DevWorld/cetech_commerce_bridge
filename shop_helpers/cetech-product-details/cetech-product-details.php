<?php
/**
 * Plugin Name: CETECH Product Details
 * Description: Fields for everything a customer wants to know about a product, asked by the kind of product, and shown in clear sections on the product's page. The fields are the PIM's own, so what ERPNext sends lands in them.
 * Version: 1.0.4
 * Author: CETECH
 * Requires at least: 6.5
 * Requires PHP: 7.4
 * Requires Plugins: woocommerce
 *
 * The fields need Secure Custom Fields (free, from WordPress.org) or Advanced Custom Fields, one of the
 * two and never both. What is already filled in is shown to customers without either.
 *
 * What it keeps, all on the product itself, each in a field of its own that an import and WooCommerce's
 * API can fill as well:
 *   cetech_<code>        a detail by the PIM's code, such as cetech_power; cetech_<code>_unit beside a measurement
 *   cetech_features      key features, one on each line
 *   cetech_model         the maker's model number
 *   cetech_more          further specifications (name and value)
 *   cetech_files         manuals and other files
 *   cetech_videos        web addresses of videos, one on each line
 *   cetech_diagrams      pictures that explain: drawings, sizes, how it is put together
 *   _cetech_pim_details  what the PIM sent, word for word; those details are not typed at the shop
 *
 * It changes no name, description, price, picture, category, attribute, stock or web address of a product.
 * Taking it out leaves every field where it is; they are only no longer shown.
 *
 * Kept in the CETECH store app's repository, folder shop_helpers/ (docs/PRODUCT_DETAILS.md there).
 */

defined( 'ABSPATH' ) || exit;

define( 'CETECH_PD_VERSION', '1.0.4' );
define( 'CETECH_PD_FILE', __FILE__ );
define( 'CETECH_PD_DIR', __DIR__ );

add_action(
	'before_woocommerce_init',
	static function () {
		if ( class_exists( '\Automattic\WooCommerce\Utilities\FeaturesUtil' ) ) {
			\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'custom_order_tables', __FILE__, true );
			\Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( 'cart_checkout_blocks', __FILE__, true );
		}
	}
);

require_once __DIR__ . '/inc/values.php';
require_once __DIR__ . '/inc/kinds.php';
register_activation_hook( __FILE__, 'cetech_pd_switched_on' );
require_once __DIR__ . '/inc/api.php';
require_once __DIR__ . '/inc/page.php';
require_once __DIR__ . '/inc/schema.php';
require_once __DIR__ . '/inc/fields.php';
if ( is_admin() ) {
	require_once __DIR__ . '/inc/admin.php';
}
