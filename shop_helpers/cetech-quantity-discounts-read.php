<?php
/**
 * Plugin Name: CETECH Quantity Discounts (read only)
 * Description: Lets the CETECH store app read WoodMart's quantity discounts with the shop's own WooCommerce key. It only reads.
 * Version: 1.0.0
 * Requires PHP: 7.4
 *
 * What it does
 *   It adds one address to WooCommerce's own API:
 *     GET /wp-json/wc/v3/cetech/quantity-discounts
 *   The answer says whether WoodMart's "Dynamic discounts" setting is on, and lists every
 *   WoodMart quantity discount rule (published, draft, or any other state except the Trash)
 *   with its number, title, state and its five settings exactly as WoodMart keeps them.
 *   Up to 100 rules a page, oldest first; ask for more with ?page=2 and so on.
 *
 * It only reads
 *   It writes nothing, sends nothing, and adds no setting, table or timed task. It does not
 *   change WoodMart, WooCommerce or any other plugin, and it never changes a rule.
 *   It does nothing at all on a shop that does not have WoodMart.
 *
 * Who may read
 *   Only a key, or a signed-in person, whose user may read products that are not published:
 *   the shop's managers and administrators. WooCommerce checks the key, as for its own lists.
 *
 * How to remove it
 *   Delete this file from wp-content/mu-plugins/. Nothing else is left behind.
 *
 * Kept in the CETECH store app's repository, folder shop_helpers/ (see README.md there).
 */

defined( 'ABSPATH' ) || exit;

// If a second copy of this file is already loaded, this one does nothing.
if ( ! function_exists( 'cetech_quantity_discounts_add_route' ) ) {

	add_action( 'rest_api_init', 'cetech_quantity_discounts_add_route' );

	/**
	 * WoodMart's five settings of a rule, as its own settings boxes save them
	 * (WoodMart 8.6: inc/integrations/woocommerce/modules/dynamic-discounts/class-admin.php).
	 *
	 * @return string[]
	 */
	function cetech_quantity_discounts_fields() {
		return array(
			'_woodmart_rule_type',
			'discount_rules',
			'discount_condition',
			'woodmart_discount_priority',
			'discount_quantities',
		);
	}

	/**
	 * Adds the address, only when WoodMart is on this shop.
	 *
	 * WoodMart keeps each rule as a post of the kind wd_woo_discounts, and registers that kind
	 * only while its "Dynamic discounts" setting is on. So WoodMart's own settings reader is
	 * looked for too: with the setting off, the answer says so instead of not being there.
	 */
	function cetech_quantity_discounts_add_route() {
		if ( ! post_type_exists( 'wd_woo_discounts' ) && ! function_exists( 'woodmart_get_opt' ) ) {
			return;
		}
		register_rest_route(
			'wc/v3',
			'/cetech/quantity-discounts',
			array(
				'methods'             => 'GET',
				'callback'            => 'cetech_quantity_discounts_answer',
				'permission_callback' => 'cetech_quantity_discounts_may_read',
				'args'                => array(
					'page'     => array(
						'type'    => 'integer',
						'default' => 1,
						'minimum' => 1,
					),
					'per_page' => array(
						'type'    => 'integer',
						'default' => 100,
						'minimum' => 1,
						'maximum' => 100,
					),
				),
			)
		);
	}

	/**
	 * Only a user who may read products that are not published. This is WooCommerce's own check
	 * for reading its product lists (in WooCommerce 11.3 it asks for read_private_products).
	 *
	 * @return true|WP_Error
	 */
	function cetech_quantity_discounts_may_read() {
		if ( function_exists( 'wc_rest_check_post_permissions' ) ) {
			$may_read = wc_rest_check_post_permissions( 'product', 'read' );
		} else {
			$may_read = current_user_can( 'read_private_products' );
		}
		if ( $may_read ) {
			return true;
		}
		return new WP_Error(
			'woocommerce_rest_cannot_view',
			'This key may not read the shop\'s quantity discounts.',
			array( 'status' => rest_authorization_required_code() )
		);
	}

	/**
	 * The answer: whether WoodMart's discounts are on, and one page of rules, oldest first.
	 *
	 * @param WP_REST_Request $request The request.
	 * @return WP_REST_Response
	 */
	function cetech_quantity_discounts_answer( $request ) {
		$per_page = (int) $request['per_page'];
		if ( $per_page < 1 || $per_page > 100 ) {
			$per_page = 100;
		}
		$page       = max( 1, (int) $request['page'] );
		$query_args = array(
			'post_type'              => 'wd_woo_discounts',
			// Every state except the Trash and WordPress's empty placeholders (auto-draft).
			'post_status'            => array( 'publish', 'future', 'draft', 'pending', 'private' ),
			'orderby'                => 'ID',
			'order'                  => 'ASC',
			'posts_per_page'         => $per_page,
			'paged'                  => $page,
			// As WoodMart reads its rules: no other plugin narrows the list.
			'suppress_filters'       => true,
			'ignore_sticky_posts'    => true,
			'update_post_term_cache' => false,
		);
		$query      = new WP_Query( $query_args );
		$total      = (int) $query->found_posts;
		if ( ! $query->posts && $page > 1 ) {
			// Past the last page: count the rules all the same.
			$query_args['paged']          = 1;
			$query_args['posts_per_page'] = 1;
			$count                        = new WP_Query( $query_args );
			$total                        = (int) $count->found_posts;
		}

		$rules = array();
		foreach ( $query->posts as $post ) {
			$rule = array(
				'id'     => (int) $post->ID,
				'title'  => $post->post_title,
				'status' => $post->post_status,
			);
			foreach ( cetech_quantity_discounts_fields() as $field ) {
				$rule[ $field ] = get_post_meta( $post->ID, $field, true );
			}
			$rules[] = $rule;
		}

		$answer   = array(
			'enabled' => function_exists( 'woodmart_get_opt' ) && (bool) woodmart_get_opt( 'discounts_enabled' ),
			'rules'   => $rules,
		);
		$response = new WP_REST_Response( $answer, 200 );
		$response->header( 'X-WP-Total', (string) $total );
		$response->header( 'X-WP-TotalPages', (string) (int) ceil( $total / $per_page ) );
		return $response;
	}
}
