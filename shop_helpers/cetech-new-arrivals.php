<?php
/**
 * Plugin Name: CETECH New Arrivals
 * Description: Lists the products that the CETECH store app has just made here and that nobody has published yet.
 * Version: 1.0.0
 * Requires PHP: 7.4
 *
 * What it does
 *   Where the shop's connection says New Products Arrive As: Pending Review, the store app marks each
 *   product it makes here (_cetech_new_arrival). This file adds "New from ERPNext" with their number
 *   above the shop's own list of products (Products, beside All and Published), so that staff find
 *   them among other pending products. When one of them is published, by a person or by the store
 *   app, its mark is taken off.
 *
 * What it does not do
 *   It publishes nothing and changes no product but for that mark. Customers see nothing of it, and
 *   it sends nothing anywhere.
 *
 * How to remove it
 *   Delete this file from wp-content/mu-plugins/. The products stay as they are.
 *
 * Kept in the CETECH store app's repository, folder shop_helpers/ (see README.md there).
 */

defined( 'ABSPATH' ) || exit;

// If a second copy of this file is already loaded, this one does nothing.
if ( ! function_exists( 'cetech_new_arrivals_view' ) ) {

	add_filter( 'views_edit-product', 'cetech_new_arrivals_view' );
	add_action( 'pre_get_posts', 'cetech_new_arrivals_only' );
	add_action( 'transition_post_status', 'cetech_new_arrivals_seen', 10, 3 );

	/** The marked products that customers do not see yet. */
	function cetech_new_arrivals_count() {
		$found = new WP_Query(
			array(
				'post_type'      => 'product',
				'post_status'    => array( 'draft', 'pending' ),
				'meta_key'       => '_cetech_new_arrival',
				'meta_value'     => '1',
				'fields'         => 'ids',
				'posts_per_page' => 1,
			)
		);
		return (int) $found->found_posts;
	}

	/** True while the list shows only the new ones. */
	function cetech_new_arrivals_chosen() {
		return isset( $_GET['cetech_new'] ) && '1' === $_GET['cetech_new']; // phpcs:ignore WordPress.Security.NonceVerification
	}

	/**
	 * "New from ERPNext (4)" above the list of products.
	 *
	 * @param string[] $views The links that are there.
	 * @return string[]
	 */
	function cetech_new_arrivals_view( $views ) {
		$count = cetech_new_arrivals_count();
		if ( $count || cetech_new_arrivals_chosen() ) {
			$views['cetech_new'] = sprintf(
				'<a href="%s"%s>%s <span class="count">(%s)</span></a>',
				esc_url( admin_url( 'edit.php?post_type=product&cetech_new=1' ) ),
				cetech_new_arrivals_chosen() ? ' class="current" aria-current="page"' : '',
				esc_html__( 'New from ERPNext', 'cetech' ),
				esc_html( number_format_i18n( $count ) )
			);
		}
		return $views;
	}

	/**
	 * The list itself, once that link was pressed.
	 *
	 * @param WP_Query $query The list's own question.
	 */
	function cetech_new_arrivals_only( $query ) {
		if ( ! is_admin() || ! $query->is_main_query() || 'product' !== $query->get( 'post_type' ) || ! cetech_new_arrivals_chosen() ) {
			return;
		}
		$query->set( 'post_status', array( 'draft', 'pending' ) );
		$marks   = (array) $query->get( 'meta_query' );
		$marks[] = array(
			'key'   => '_cetech_new_arrival',
			'value' => '1',
		);
		$query->set( 'meta_query', $marks );
	}

	/**
	 * A published product is not new any more.
	 *
	 * @param string  $to   Its status now.
	 * @param string  $from Its status before.
	 * @param WP_Post $post The product.
	 */
	function cetech_new_arrivals_seen( $to, $from, $post ) {
		if ( 'publish' === $to && 'publish' !== $from && 'product' === $post->post_type ) {
			delete_post_meta( $post->ID, '_cetech_new_arrival' );
		}
	}
}
