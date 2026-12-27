<?php
/**
 * Plugin Name: CETECH One Payment at a Time
 * Description: Lets the shop handle Paystack's message and the customer's return for the same order one after the other, so that the goods are taken off the stock once.
 * Version: 1.0.0
 * Requires PHP: 7.4
 *
 * Why
 *   After a payment two things reach the shop: Paystack's own message, and the customer's browser
 *   that comes back. Often they arrive in the same second. "Paystack WooCommerce Payment Gateway"
 *   (read at 5.9.0) looks at the order first and leaves it alone when it is paid already, but two
 *   requests that look in the same moment both find it unpaid. Then both mark it paid: the goods
 *   leave the stock twice and the notes stand twice on the order. The money is taken once and the
 *   order is right.
 *
 * What it does
 *   Before the plugin looks at the order, this file takes a lock with the order's number in the
 *   shop's database. The second request waits until the first is through, then finds the order paid,
 *   and the plugin leaves it alone.
 *
 * What it does not do
 *   It decides nothing about a payment, checks no signature and refuses nobody: the plugin does all
 *   of that as before. Orders do not wait for each other. When the lock cannot be had within half a
 *   minute, or the database does not know such locks, the shop goes on as it did without this file.
 *   It adds no setting, table or timed task, and changes no order.
 *
 * How to remove it
 *   Delete this file from wp-content/mu-plugins/.
 *
 * Kept in the CETECH store app's repository, folder shop_helpers/ (see README.md there).
 */

defined( 'ABSPATH' ) || exit;

// If a second copy of this file is already loaded, this one does nothing.
if ( ! function_exists( 'cetech_one_payment_at_a_time' ) ) {

	// WooCommerce says this before it hands a request to a payment plugin. Hooking the plugin's own two
	// addresses instead would make the shop answer Paystack "taken" also while the plugin is switched off.
	add_action( 'woocommerce_api_request', 'cetech_one_payment_at_a_time' );

	/**
	 * Wait until nobody else is handling a payment for the same order.
	 *
	 * @param string $door The address asked for, in small letters: the customer's return or Paystack's message.
	 */
	function cetech_one_payment_at_a_time( $door ) {
		global $wpdb;
		$order = cetech_payment_is_for( $door );
		if ( ! $order ) {
			return;
		}
		$lock = 'cetech_paid_' . substr( md5( DB_NAME . $wpdb->prefix ), 0, 12 ) . '_' . $order;
		if ( '1' !== (string) $wpdb->get_var( $wpdb->prepare( 'SELECT GET_LOCK(%s, 30)', $lock ) ) ) {
			return;
		}
		// What this request already read of the order may be from before the wait.
		if ( function_exists( 'wp_cache_supports' ) && wp_cache_supports( 'flush_runtime' ) ) {
			wp_cache_flush_runtime();
		}
		// The database lets the lock go by itself when the request ends, also when it ends badly.
		add_action(
			'shutdown',
			static function () use ( $lock ) {
				global $wpdb;
				$wpdb->get_var( $wpdb->prepare( 'SELECT RELEASE_LOCK(%s)', $lock ) );
			},
			PHP_INT_MAX
		);
	}

	/**
	 * The number of the order a request to one of Paystack's two addresses is about, or 0.
	 *
	 * The plugin names its payments "<order>_<time>". The name is used for the lock and nothing else:
	 * whether the request is genuine is for the plugin to find out.
	 *
	 * @param string $door The address asked for.
	 * @return int
	 */
	function cetech_payment_is_for( $door ) {
		$name = '';
		// phpcs:disable WordPress.Security.NonceVerification.Recommended -- Paystack sends no nonce.
		if ( 'wc_gateway_paystack' === $door ) {
			foreach ( array( 'reference', 'paystack_txnref' ) as $box ) {
				$name = isset( $_REQUEST[ $box ] ) && is_string( $_REQUEST[ $box ] ) ? sanitize_text_field( wp_unslash( $_REQUEST[ $box ] ) ) : $name;
			}
		}
		// phpcs:enable WordPress.Security.NonceVerification.Recommended
		if ( 'tbz_wc_paystack_webhook' === $door ) {
			$told = json_decode( (string) file_get_contents( 'php://input' ), true );
			$name = is_array( $told ) && isset( $told['data']['reference'] ) && is_string( $told['data']['reference'] ) ? $told['data']['reference'] : '';
		}
		return preg_match( '/^(\d{1,18})_/', $name, $found ) ? (int) $found[1] : 0;
	}
}
