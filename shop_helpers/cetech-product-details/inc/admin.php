<?php
/**
 * For staff: the kind of product at the side of the form, how complete each product is in the list of
 * products, kinds for many products at once, and the page Products > Product details.
 */

defined( 'ABSPATH' ) || exit;

add_action( 'add_meta_boxes_product', 'cetech_pd_add_kind_box' );
add_action( 'admin_notices', 'cetech_pd_say_what_is_missing' );
add_filter( 'manage_edit-product_columns', 'cetech_pd_column', 20 );
add_action( 'manage_product_posts_custom_column', 'cetech_pd_column_of', 10, 2 );
add_action( 'restrict_manage_posts', 'cetech_pd_list_filter' );
add_action( 'pre_get_posts', 'cetech_pd_list_filtered' );
add_filter( 'bulk_actions-edit-product', 'cetech_pd_bulk_actions' );
add_filter( 'handle_bulk_actions-edit-product', 'cetech_pd_bulk_done', 10, 3 );
add_action( 'admin_menu', 'cetech_pd_menu', 60 );
add_action( 'admin_post_cetech_pd_save', 'cetech_pd_save_settings' );
add_action( 'product_cat_edit_form_fields', 'cetech_pd_category_field', 20 );
add_action( 'edited_product_cat', 'cetech_pd_category_save', 5 );
add_action( 'admin_head-edit.php', 'cetech_pd_column_width' );

/** The kinds by name, for a list to choose from. */
function cetech_pd_kind_names() {
	$names = wp_list_pluck( cetech_pd_ready_kinds(), 'name' );
	natcasesort( $names );
	return $names;
}

/** The kind of product, at the side. */
function cetech_pd_add_kind_box() {
	add_meta_box( 'cetech-kind', __( 'Kind of product', 'cetech-product-details' ), 'cetech_pd_kind_box', 'product', 'side', 'high' );
}

/**
 * The names around the choice are those of a box of categories: the field plugin watches such boxes and
 * brings the right fields as soon as another kind or another category is chosen.
 */
function cetech_pd_kind_box( $post ) {
	$chosen = cetech_pd_chosen_kind( $post->ID );
	$auto   = cetech_pd_kind( cetech_pd_kind_of_categories( wc_get_product_term_ids( $post->ID, 'product_cat' ) ) );
	$terms  = get_terms(
		array(
			'taxonomy'   => CETECH_PD_KIND,
			'hide_empty' => false,
			'orderby'    => 'name',
		)
	);
	echo '<div id="taxonomy-cetech_kind" class="categorydiv"><div id="cetech_kindchecklist" class="categorychecklist">';
	echo '<label class="screen-reader-text" for="cetech-kind-choice">' . esc_html__( 'Kind of product', 'cetech-product-details' ) . '</label>';
	echo '<select id="cetech-kind-choice" name="tax_input[' . esc_attr( CETECH_PD_KIND ) . '][]" style="width:100%">';
	/* translators: %s: name of a kind of product */
	echo '<option value="0">' . esc_html( sprintf( __( 'By its category (saved: %s)', 'cetech-product-details' ), $auto['name'] ) ) . '</option>';
	foreach ( is_array( $terms ) ? $terms : array() as $term ) {
		echo '<option value="' . (int) $term->term_id . '"' . selected( $term->slug, $chosen, false ) . '>' . esc_html( $term->name ) . '</option>';
	}
	echo '</select></div></div>';
	echo '<p class="description">' . esc_html__( 'Decides which details are asked below. Nothing filled in is lost when you change it.', 'cetech-product-details' ) . '</p>';
	$missing = 'auto-draft' === $post->post_status ? array() : cetech_pd_missing( $post->ID );
	if ( $missing ) {
		echo '<p><strong>' . esc_html__( 'Still needed:', 'cetech-product-details' ) . '</strong> ' . esc_html( implode( ', ', array_map( static function ( $code ) { return cetech_pd_detail( $code )['name']; }, $missing ) ) ) . '</p>';
	}
}

/** Says that the field plugin is not there, or that both are, where somebody can put it right. */
function cetech_pd_say_what_is_missing() {
	$screen = get_current_screen();
	if ( ! $screen || ! in_array( $screen->id, array( 'plugins', 'product', 'edit-product', 'product_page_cetech-product-details' ), true ) || ! current_user_can( 'activate_plugins' ) ) {
		return;
	}
	if ( ! cetech_pd_has_fields() ) {
		echo '<div class="notice notice-warning"><p>' . esc_html__( 'CETECH Product Details needs the plugin Secure Custom Fields (free, from WordPress.org) to show its fields here. Customers still see what is filled in.', 'cetech-product-details' ) . '</p></div>';
	}
}

/** The column in the list of products. */
function cetech_pd_column( $columns ) {
	$columns['cetech_details'] = __( 'Details', 'cetech-product-details' );
	return $columns;
}

/** Room for it. */
function cetech_pd_column_width() {
	echo '<style>.post-type-product .wp-list-table .column-cetech_details{width:13%}</style>';
}

/** What stands in it: the kind, how many of the asked details are there, and what is still needed. */
function cetech_pd_column_of( $column, $id ) {
	if ( 'cetech_details' !== $column ) {
		return;
	}
	$kind    = cetech_pd_kind( cetech_pd_kind_of( $id ) );
	$asked   = array_merge( $kind['must'], $kind['good'] );
	$there   = array_intersect( $asked, array_keys( cetech_pd_details_of( $id ) ) );
	$missing = array_diff( $kind['must'], $there );
	echo esc_html( $kind['name'] ) . '<br>';
	/* translators: 1: how many details are filled in, 2: how many are asked */
	echo esc_html( sprintf( __( '%1$d of %2$d', 'cetech-product-details' ), count( $there ), count( $asked ) ) );
	if ( $missing ) {
		/* translators: %d: how many needed details are missing */
		echo '<br><span style="color:#8a4b00">' . esc_html( sprintf( _n( '%d needed is missing', '%d needed are missing', count( $missing ), 'cetech-product-details' ), count( $missing ) ) ) . '</span>';
	}
}

/** The choices over the list of products. */
function cetech_pd_list_filter( $post_type ) {
	if ( 'product' !== $post_type ) {
		return;
	}
	$now = isset( $_GET['cetech_details'] ) ? sanitize_key( $_GET['cetech_details'] ) : ''; // phpcs:ignore WordPress.Security.NonceVerification -- only looks.
	echo '<select name="cetech_details"><option value="">' . esc_html__( 'All product details', 'cetech-product-details' ) . '</option>';
	foreach ( array(
		'missing' => __( 'Needed details missing', 'cetech-product-details' ),
		'none'    => __( 'No kind chosen by hand', 'cetech-product-details' ),
	) as $code => $name ) {
		echo '<option value="' . esc_attr( $code ) . '"' . selected( $now, $code, false ) . '>' . esc_html( $name ) . '</option>';
	}
	echo '</select>';
}

/** Follows that choice. A product nobody has saved since this plugin came has no count yet and is shown as well. */
function cetech_pd_list_filtered( $query ) {
	$now = isset( $_GET['cetech_details'] ) ? sanitize_key( $_GET['cetech_details'] ) : ''; // phpcs:ignore WordPress.Security.NonceVerification -- only looks.
	if ( ! $now || ! $query->is_main_query() || 'product' !== $query->get( 'post_type' ) ) {
		return;
	}
	if ( 'missing' === $now ) {
		$query->set(
			'meta_query',
			array_merge(
				(array) $query->get( 'meta_query' ),
				array(
					array(
						'relation' => 'OR',
						array( 'key' => '_cetech_details_missing', 'value' => 0, 'compare' => '>', 'type' => 'NUMERIC' ),
						array( 'key' => '_cetech_details_missing', 'compare' => 'NOT EXISTS' ),
					),
				)
			)
		);
	} elseif ( 'none' === $now ) {
		$query->set( 'tax_query', array_merge( (array) $query->get( 'tax_query' ), array( array( 'taxonomy' => CETECH_PD_KIND, 'operator' => 'NOT EXISTS' ) ) ) );
	}
}

/** One kind for all ticked products. */
function cetech_pd_bulk_actions( $actions ) {
	$kinds = array( 'cetech_kind_none' => __( 'By their category', 'cetech-product-details' ) );
	foreach ( cetech_pd_kind_names() as $code => $name ) {
		$kinds[ "cetech_kind_$code" ] = $name;
	}
	$actions[ __( 'Kind of product', 'cetech-product-details' ) ] = $kinds;
	return $actions;
}

/** Does it. */
function cetech_pd_bulk_done( $back, $action, $ids ) {
	if ( 0 !== strpos( $action, 'cetech_kind_' ) ) {
		return $back;
	}
	$code = substr( $action, 12 );
	$term = 'none' === $code ? null : get_term_by( 'slug', $code, CETECH_PD_KIND );
	if ( 'none' !== $code && ! $term ) {
		return $back;
	}
	foreach ( $ids as $id ) {
		if ( current_user_can( 'edit_post', $id ) ) {
			wp_set_object_terms( $id, $term ? array( $term->term_id ) : array(), CETECH_PD_KIND );
			cetech_pd_count_number( $id );
		}
	}
	return $back;
}

/** The kind on a category's own page: for its products and those of the categories under it. */
function cetech_pd_category_field( $term ) {
	$own = (string) get_term_meta( $term->term_id, 'cetech_kind', true );
	$map = cetech_pd_category_map();
	$now = cetech_pd_kind( isset( $map[ $term->term_id ] ) ? $map[ $term->term_id ] : 'general' );
	echo '<tr class="form-field"><th scope="row"><label for="cetech_kind">' . esc_html__( 'Kind of product', 'cetech-product-details' ) . '</label></th><td>';
	wp_nonce_field( 'cetech_pd_category', 'cetech_pd_category' );
	/* translators: %s: name of a kind of product */
	echo '<select name="cetech_kind" id="cetech_kind"><option value="">' . esc_html( sprintf( __( 'Worked out from the name (now: %s)', 'cetech-product-details' ), $now['name'] ) ) . '</option>';
	foreach ( cetech_pd_kind_names() as $code => $name ) {
		echo '<option value="' . esc_attr( $code ) . '"' . selected( $own, $code, false ) . '>' . esc_html( $name ) . '</option>';
	}
	echo '</select><p class="description">' . esc_html__( 'Decides which details are asked of the products in this category and in those under it.', 'cetech-product-details' ) . '</p></td></tr>';
}

/** Keeps it. */
function cetech_pd_category_save( $term_id ) {
	if ( ! isset( $_POST['cetech_pd_category'], $_POST['cetech_kind'] ) || ! wp_verify_nonce( sanitize_key( $_POST['cetech_pd_category'] ), 'cetech_pd_category' ) || ! current_user_can( 'edit_term', $term_id ) ) {
		return;
	}
	$kind = sanitize_key( $_POST['cetech_kind'] );
	if ( $kind && cetech_pd_kind( $kind ) ) {
		update_term_meta( $term_id, 'cetech_kind', $kind );
	} else {
		delete_term_meta( $term_id, 'cetech_kind' );
	}
}

/** The page Products > Product details. */
function cetech_pd_menu() {
	add_submenu_page( 'edit.php?post_type=product', __( 'Product details', 'cetech-product-details' ), __( 'Product details', 'cetech-product-details' ), 'manage_woocommerce', 'cetech-product-details', 'cetech_pd_settings_page' );
}

/** Which details a kind asks for, and two settings for all kinds. */
function cetech_pd_settings_page() {
	$kinds = cetech_pd_kind_names();
	$code  = isset( $_GET['kind'] ) ? sanitize_key( $_GET['kind'] ) : ''; // phpcs:ignore WordPress.Security.NonceVerification -- only looks.
	$code  = isset( $kinds[ $code ] ) ? $code : 'general';
	$lists = cetech_pd_dictionary();
	$kind  = cetech_pd_kind( $code );
	$ready = cetech_pd_ready_kinds()[ $code ];
	$link  = admin_url( 'edit.php?post_type=product&page=cetech-product-details' );
	echo '<div class="wrap"><h1>' . esc_html__( 'Product details', 'cetech-product-details' ) . '</h1>';
	if ( isset( $_GET['saved'] ) ) { // phpcs:ignore WordPress.Security.NonceVerification -- only looks.
		echo '<div class="notice notice-success"><p>' . esc_html__( 'Saved.', 'cetech-product-details' ) . '</p></div>';
	}
	/* translators: 1: number of kinds, 2: number of details, 3: an edition */
	echo '<p>' . esc_html( sprintf( __( '%1$d kinds of product and %2$d details, the same as in the PIM (edition %3$s). A product is asked for the details of its kind; customers see only what is filled in.', 'cetech-product-details' ), count( $kinds ), count( $lists['details'] ), $lists['edition'] ) ) . '</p>';
	echo '<form method="get" action="' . esc_url( admin_url( 'edit.php' ) ) . '"><input type="hidden" name="post_type" value="product"><input type="hidden" name="page" value="cetech-product-details">';
	echo '<label for="cetech-kind">' . esc_html__( 'Kind of product', 'cetech-product-details' ) . '</label> <select id="cetech-kind" name="kind">';
	foreach ( $kinds as $one => $name ) {
		echo '<option value="' . esc_attr( $one ) . '"' . selected( $one, $code, false ) . '>' . esc_html( $name ) . '</option>';
	}
	echo '</select> <button class="button">' . esc_html__( 'Show', 'cetech-product-details' ) . '</button></form>';
	echo '<form method="post" action="' . esc_url( admin_url( 'admin-post.php' ) ) . '"><input type="hidden" name="action" value="cetech_pd_save"><input type="hidden" name="kind" value="' . esc_attr( $code ) . '">';
	wp_nonce_field( 'cetech_pd_save' );
	echo '<h2>' . esc_html( $kind['name'] ) . '</h2>';
	if ( $kind['note'] ) {
		echo '<p>' . esc_html( $kind['note'] ) . '</p>';
	}
	$words = array(
		'must' => __( 'Needed', 'cetech-product-details' ),
		'good' => __( 'Asked', 'cetech-product-details' ),
		'no'   => __( 'Not asked', 'cetech-product-details' ),
	);
	$other = array();
	echo '<table class="widefat striped" style="max-width:900px"><thead><tr><th>' . esc_html__( 'Detail', 'cetech-product-details' ) . '</th><th>' . esc_html__( 'Group', 'cetech-product-details' ) . '</th><th>' . esc_html__( 'For this kind', 'cetech-product-details' ) . '</th></tr></thead><tbody>';
	foreach ( $lists['details'] as $one => $detail ) {
		$how = in_array( $one, $kind['must'], true ) ? 'must' : ( in_array( $one, $kind['good'], true ) ? 'good' : 'no' );
		if ( 'no' === $how && ! in_array( $one, array_merge( $ready['must'], $ready['good'] ), true ) ) {
			$other[ $one ] = $detail['name'] . ' (' . $lists['groups'][ $detail['group'] ] . ')';
			continue;
		}
		echo '<tr><td><label for="cetech-how-' . esc_attr( $one ) . '">' . esc_html( $detail['name'] ) . '</label></td><td>' . esc_html( $lists['groups'][ $detail['group'] ] ) . '</td><td><select id="cetech-how-' . esc_attr( $one ) . '" name="how[' . esc_attr( $one ) . ']">';
		foreach ( $words as $value => $name ) {
			echo '<option value="' . esc_attr( $value ) . '"' . selected( $how, $value, false ) . '>' . esc_html( $name ) . '</option>';
		}
		echo '</select></td></tr>';
	}
	asort( $other );
	echo '</tbody></table><p><label for="cetech-add">' . esc_html__( 'Ask for one more detail:', 'cetech-product-details' ) . '</label> <select id="cetech-add" name="add"><option value="">' . esc_html__( 'None', 'cetech-product-details' ) . '</option>';
	foreach ( $other as $one => $name ) {
		echo '<option value="' . esc_attr( $one ) . '">' . esc_html( $name ) . '</option>';
	}
	echo '</select></p><h2>' . esc_html__( 'For all kinds', 'cetech-product-details' ) . '</h2>';
	echo '<p><label><input type="checkbox" name="stop" value="yes"' . checked( get_option( 'cetech_pd_stop', 'no' ), 'yes', false ) . '> ' . esc_html__( 'Do not let a product be saved in this admin while a needed detail is empty', 'cetech-product-details' ) . '</label><br><span class="description">' . esc_html__( 'Without the tick, the list of products and the product say what is missing, and it can be saved all the same.', 'cetech-product-details' ) . '</span></p>';
	echo '<p><label for="cetech-support">' . esc_html__( 'Support text under Warranty on every product (empty: none)', 'cetech-product-details' ) . '</label><br><textarea id="cetech-support" name="support" rows="4" class="large-text" style="max-width:900px">' . esc_textarea( get_option( 'cetech_pd_support', '' ) ) . '</textarea></p>';
	submit_button( __( 'Save', 'cetech-product-details' ) );
	echo '</form>';
	echo '<h2>' . esc_html__( 'Filling in many products', 'cetech-product-details' ) . '</h2><p>' . esc_html__( "WooCommerce's own export and import carry every detail: tick \"Export custom meta\" to get the columns. A detail's column is named Meta: cetech_ and its code, and a measurement has a second column that ends in _unit. An empty cell leaves what the product has, and a cell with only a dash (-) takes it away. A row with a value that cannot be kept is refused with the reason.", 'cetech-product-details' ) . '</p>';
	echo '<details><summary>' . esc_html__( 'The columns for this kind', 'cetech-product-details' ) . '</summary><ul style="list-style:disc;padding-left:20px">';
	foreach ( array_merge( $kind['must'], $kind['good'] ) as $one ) {
		$detail = cetech_pd_detail( $one );
		$way    = $detail['options'] ? implode( '; ', $detail['options'] ) : ( $detail['units'] ? implode( ', ', $detail['units'] ) : '' );
		echo '<li><code>Meta: cetech_' . esc_html( $one ) . '</code> ' . esc_html( $detail['name'] . ( $way ? ": $way" : '' ) ) . '</li>';
	}
	echo '</ul></details><p><a href="' . esc_url( $link ) . '">' . esc_html__( 'Back to the first kind', 'cetech-product-details' ) . '</a></p></div>';
}

/** Keeps the page: for a kind only what differs from the PIM's list, so that a later edition still counts. */
function cetech_pd_save_settings() {
	check_admin_referer( 'cetech_pd_save' );
	if ( ! current_user_can( 'manage_woocommerce' ) ) {
		wp_die( esc_html__( 'You may not change this.', 'cetech-product-details' ) );
	}
	$code  = isset( $_POST['kind'] ) ? sanitize_key( $_POST['kind'] ) : '';
	$ready = cetech_pd_ready_kinds();
	if ( isset( $ready[ $code ] ) ) {
		$how = isset( $_POST['how'] ) && is_array( $_POST['how'] ) ? array_map( 'sanitize_key', wp_unslash( $_POST['how'] ) ) : array();
		if ( ! empty( $_POST['add'] ) ) {
			$how[ sanitize_key( $_POST['add'] ) ] = 'good';
		}
		$own = array();
		foreach ( $how as $detail => $said ) {
			$was = in_array( $detail, $ready[ $code ]['must'], true ) ? 'must' : ( in_array( $detail, $ready[ $code ]['good'], true ) ? 'good' : 'no' );
			if ( cetech_pd_detail( $detail ) && in_array( $said, array( 'must', 'good', 'no' ), true ) && $said !== $was ) {
				$own[ $detail ] = $said;
			}
		}
		$all          = get_option( 'cetech_pd_kinds', array() );
		$all[ $code ] = $own;
		update_option( 'cetech_pd_kinds', array_filter( $all ), false );
	}
	update_option( 'cetech_pd_stop', empty( $_POST['stop'] ) ? 'no' : 'yes' );
	update_option( 'cetech_pd_support', isset( $_POST['support'] ) ? wp_kses_post( wp_unslash( $_POST['support'] ) ) : '' );
	wp_safe_redirect( admin_url( "edit.php?post_type=product&page=cetech-product-details&kind=$code&saved=1" ) );
	exit;
}
