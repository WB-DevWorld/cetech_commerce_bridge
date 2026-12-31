<?php
/**
 * Kinds of product: which details each is asked for, and which kind a product is.
 *
 * A product's kind is the one a person chose, or else the one its category stands for. A category's kind is
 * the one a person chose on the category, or else worked out from its name: the shop's categories are
 * Google's, and the PIM's kinds say which of Google's categories they cover. The kind only decides which
 * fields are asked in the admin. Customers see whatever is filled in.
 */

defined( 'ABSPATH' ) || exit;

const CETECH_PD_KIND = 'cetech_kind';

add_action( 'init', 'cetech_pd_register_kinds', 5 );
add_action( 'init', 'cetech_pd_make_kinds', 20 );
foreach ( array( 'created_product_cat', 'edited_product_cat', 'delete_product_cat' ) as $cetech_pd_when ) {
	add_action( $cetech_pd_when, 'cetech_pd_forget_categories' );
}
unset( $cetech_pd_when );
add_action( 'woocommerce_after_product_object_save', 'cetech_pd_count' );
add_action( 'acf/save_post', 'cetech_pd_count_number', 50 );

/** Not public: no page, no filter and no link of the shop shows a kind. */
function cetech_pd_register_kinds() {
	register_taxonomy(
		CETECH_PD_KIND,
		array( 'product' ),
		array(
			'labels'            => array(
				'name'          => __( 'Kinds of product', 'cetech-product-details' ),
				'singular_name' => __( 'Kind of product', 'cetech-product-details' ),
			),
			'public'            => false,
			'hierarchical'      => true,
			'show_ui'           => false,
			'show_in_rest'      => false,
			'show_admin_column' => false,
			'query_var'         => false,
			'rewrite'           => false,
			'meta_box_cb'       => false,
			'capabilities'      => array(
				'manage_terms' => 'manage_product_terms',
				'edit_terms'   => 'manage_product_terms',
				'delete_terms' => 'manage_product_terms',
				'assign_terms' => 'edit_products',
			),
		)
	);
}

/**
 * One term for each kind, made again when a new version brings more.
 *
 * Several pages can open in the same second after the plugin is switched on or replaced. Only one of them
 * makes the list, or every kind of that second would be there twice; the others go on without waiting.
 */
function cetech_pd_make_kinds() {
	global $wpdb;
	// Asked on every page, so it only looks at the files' age and opens none of them.
	$stamp = CETECH_PD_VERSION . ' ' . filemtime( CETECH_PD_DIR . '/data/kinds.php' );
	if ( get_option( 'cetech_pd_kinds_made' ) === $stamp ) {
		return;
	}
	// The database's own lock: it opens by itself when a page breaks off. Its name holds for the whole server.
	$lock = 'cetech_pd_' . md5( DB_NAME . $wpdb->prefix );
	if ( '1' !== (string) $wpdb->get_var( $wpdb->prepare( 'SELECT GET_LOCK(%s, 0)', $lock ) ) ) {
		return;
	}
	// Read from the database itself: this page may have read its options before another one finished.
	if ( $wpdb->get_var( "SELECT option_value FROM $wpdb->options WHERE option_name = 'cetech_pd_kinds_made'" ) !== $stamp ) {
		$there = cetech_pd_one_of_each_kind();
		foreach ( cetech_pd_ready_kinds() as $code => $kind ) {
			if ( ! isset( $there[ $code ] ) ) {
				wp_insert_term( $kind['name'], CETECH_PD_KIND, array( 'slug' => $code ) );
			} elseif ( $there[ $code ]->name !== $kind['name'] ) {
				wp_update_term( $there[ $code ]->term_id, CETECH_PD_KIND, array( 'name' => $kind['name'] ) );
			}
		}
		cetech_pd_forget_categories();
		update_option( 'cetech_pd_kinds_made', $stamp, true );
	}
	$wpdb->query( $wpdb->prepare( 'SELECT RELEASE_LOCK(%s)', $lock ) );
}

/**
 * The kinds that are there, by code. One that stands there twice is made one again: its products go to the
 * first, and the second is taken away.
 *
 * @return WP_Term[]
 */
function cetech_pd_one_of_each_kind() {
	$there = array();
	$twice = array();
	$ready = cetech_pd_ready_kinds();
	$terms = get_terms(
		array(
			'taxonomy'   => CETECH_PD_KIND,
			'hide_empty' => false,
			'orderby'    => 'term_id',
		)
	);
	foreach ( is_array( $terms ) ? $terms : array() as $term ) {
		// WordPress gives a second one the same code or puts a number behind it.
		$code = isset( $ready[ $term->slug ] ) ? $term->slug : preg_replace( '/-\d+$/', '', $term->slug );
		if ( ! isset( $ready[ $code ] ) ) {
			continue;
		}
		if ( $term->slug === $code && ! isset( $there[ $code ] ) ) {
			$there[ $code ] = $term;
		} else {
			$twice[] = array( $code, $term );
		}
	}
	foreach ( $twice as list( $code, $term ) ) {
		if ( ! isset( $there[ $code ] ) ) {
			continue;
		}
		$products = get_objects_in_term( $term->term_id, CETECH_PD_KIND );
		foreach ( is_array( $products ) ? $products : array() as $id ) {
			wp_set_object_terms( (int) $id, array( $there[ $code ]->term_id ), CETECH_PD_KIND );
		}
		wp_delete_term( $term->term_id, CETECH_PD_KIND );
	}
	return $there;
}

/** When the plugin is switched on: the list is made before any other page knows the plugin. */
function cetech_pd_switched_on() {
	cetech_pd_register_kinds();
	cetech_pd_make_kinds();
}

/** The PIM's kinds as they come with this plugin. */
function cetech_pd_ready_kinds() {
	static $kinds = null;
	if ( null === $kinds ) {
		$kinds = require CETECH_PD_DIR . '/data/kinds.php';
	}
	return $kinds;
}

/**
 * A kind as this shop asks for it: the PIM's lists with what the shop changed under Products > Product details.
 *
 * @param string $code The kind.
 * @return array|null array( name, must, good, used, documents, note )
 */
function cetech_pd_kind( $code ) {
	$kinds = cetech_pd_ready_kinds();
	if ( ! isset( $kinds[ $code ] ) ) {
		return null;
	}
	$kind = $kinds[ $code ];
	$own  = get_option( 'cetech_pd_kinds', array() );
	foreach ( isset( $own[ $code ] ) && is_array( $own[ $code ] ) ? $own[ $code ] : array() as $detail => $how ) {
		$kind['must'] = array_values( array_diff( $kind['must'], array( $detail ) ) );
		if ( 'good' !== $how || ! in_array( $detail, $kind['good'], true ) ) {
			$kind['good'] = array_values( array_diff( $kind['good'], array( $detail ) ) );
		}
		if ( cetech_pd_detail( $detail ) && in_array( $how, array( 'must', 'good' ), true ) && ! in_array( $detail, $kind[ $how ], true ) ) {
			$kind[ $how ][] = $detail;
		}
	}
	return $kind;
}

/** The kind a person chose for the product, or ''. */
function cetech_pd_chosen_kind( $product_id ) {
	$terms = get_the_terms( $product_id, CETECH_PD_KIND );
	return is_array( $terms ) && $terms ? $terms[0]->slug : '';
}

/** The product's kind: chosen, or its category's, or 'general'. */
function cetech_pd_kind_of( $product_id ) {
	$chosen = cetech_pd_chosen_kind( $product_id );
	return $chosen ? $chosen : cetech_pd_kind_of_categories( wc_get_product_term_ids( $product_id, 'product_cat' ) );
}

/** The kind that these categories stand for: the deepest one that has a kind decides. */
function cetech_pd_kind_of_categories( $term_ids ) {
	$map   = cetech_pd_category_map();
	$best  = 'general';
	$depth = -1;
	foreach ( array_map( 'absint', (array) $term_ids ) as $id ) {
		$above = count( get_ancestors( $id, 'product_cat', 'taxonomy' ) );
		if ( isset( $map[ $id ] ) && $above > $depth ) {
			$best  = $map[ $id ];
			$depth = $above;
		}
	}
	return $best;
}

/** Forgets which category stands for which kind; it is worked out again when it is next asked. */
function cetech_pd_forget_categories() {
	delete_option( 'cetech_pd_category_kinds' );
}

/** array( category number => kind ), only for categories that have one. */
function cetech_pd_category_map() {
	$map = get_option( 'cetech_pd_category_kinds' );
	if ( is_array( $map ) ) {
		return $map;
	}
	$map   = array();
	$terms = get_terms(
		array(
			'taxonomy'   => 'product_cat',
			'hide_empty' => false,
		)
	);
	$terms = is_array( $terms ) ? array_column( $terms, null, 'term_id' ) : array();
	$guess = cetech_pd_guesser();
	foreach ( $terms as $id => $term ) {
		$path = array();
		$said = '';
		for ( $at = $term, $steps = 0; $at && $steps < 12; $steps++ ) {
			array_unshift( $path, html_entity_decode( $at->name, ENT_QUOTES, 'UTF-8' ) );
			$own  = $said ? '' : (string) get_term_meta( $at->term_id, 'cetech_kind', true );
			$said = $own && cetech_pd_kind( $own ) ? $own : $said;
			$at   = $at->parent && isset( $terms[ $at->parent ] ) ? $terms[ $at->parent ] : null;
		}
		$kind = $said ? $said : $guess( $path );
		if ( $kind ) {
			$map[ $id ] = $kind;
		}
	}
	update_option( 'cetech_pd_category_kinds', $map, false );
	return $map;
}

/** A function that gives the kind for a category's path of names, or ''. */
function cetech_pd_guesser() {
	$google = require CETECH_PD_DIR . '/data/categories.php';
	$known  = array();
	$ends   = array();
	foreach ( $google as $path ) {
		$known[ strtolower( $path ) ] = true;
		$ends[ strtolower( substr( strrchr( ' > ' . $path, '>' ), 2 ) ) ][] = strtolower( $path );
	}
	$starts = array();
	foreach ( cetech_pd_ready_kinds() as $code => $kind ) {
		foreach ( $kind['google'] as $number ) {
			if ( isset( $google[ $number ] ) ) {
				$starts[ strtolower( $google[ $number ] ) ] = $code;
			}
		}
	}
	$covered = static function ( $path ) use ( $starts ) {
		while ( $path ) {
			if ( isset( $starts[ $path ] ) ) {
				return $starts[ $path ];
			}
			$cut  = strrpos( $path, ' > ' );
			$path = false === $cut ? '' : substr( $path, 0, $cut );
		}
		return '';
	};
	return static function ( $names ) use ( $known, $ends, $covered ) {
		$names = array_map( static function ( $name ) { return strtolower( trim( $name ) ); }, $names );
		while ( $names ) {
			$path = implode( ' > ', $names );
			if ( isset( $known[ $path ] ) ) {
				return $covered( $path );
			}
			// The shop's own place for one of Google's categories: its name, when all that bear it are of one kind.
			$last  = end( $names );
			$kinds = array_unique( array_filter( array_map( $covered, isset( $ends[ $last ] ) ? $ends[ $last ] : array() ) ) );
			if ( 1 === count( $kinds ) ) {
				return reset( $kinds );
			}
			array_pop( $names );
		}
		return '';
	};
}

/** The must-have details a product lacks, by code. What the customer chooses is not missing. */
function cetech_pd_missing( $product_id ) {
	$kind = cetech_pd_kind( cetech_pd_kind_of( $product_id ) );
	$lack = array_values( array_diff( $kind['must'], array_keys( cetech_pd_details_of( $product_id ) ) ) );
	return $lack ? array_values( array_diff( $lack, cetech_pd_chosen_by_customer( $product_id ) ) ) : array();
}

/** The details that a product's choices stand for: "Colour" and "Size" differ with each version, so the product has none of its own. */
function cetech_pd_chosen_by_customer( $product_id ) {
	$product = wc_get_product( $product_id );
	$found   = array();
	foreach ( $product && $product->is_type( 'variable' ) ? $product->get_attributes() : array() as $attribute ) {
		if ( ! $attribute instanceof WC_Product_Attribute || ! $attribute->get_variation() ) {
			continue;
		}
		$name = cetech_pd_same( wc_attribute_label( $attribute->get_name() ) );
		if ( preg_match( '/\b(colou?rs?|shades?)\b/', $name ) ) {
			$found[] = 'colour';
		}
		if ( preg_match( '/\b(sizes?|volume|capacity|weight|length|quantity)\b/', $name ) ) {
			array_push( $found, 'size_label', 'model_size', 'net_volume', 'net_weight', 'net_amount', 'length', 'pieces_in_pack' );
		}
		foreach ( cetech_pd_dictionary()['details'] as $code => $detail ) {
			if ( cetech_pd_same( $detail['name'] ) === $name ) {
				$found[] = $code;
			}
		}
	}
	return array_unique( $found );
}

/** How many needed details a product lacks: kept with it, so that the list can be sorted out by it. */
function cetech_pd_count( $product ) {
	if ( $product instanceof WC_Product && ! $product->is_type( 'variation' ) ) {
		cetech_pd_count_number( $product->get_id() );
	}
}

/** The same for a product's number. */
function cetech_pd_count_number( $id ) {
	if ( is_numeric( $id ) && 'product' === get_post_type( $id ) ) {
		update_post_meta( $id, '_cetech_details_missing', count( cetech_pd_missing( $id ) ) );
	}
}
