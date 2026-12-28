<?php
/**
 * Filling in from outside: WooCommerce's API, its product import, and the CETECH store app.
 *
 * Three ways lead to the same fields and through the same checks:
 *   - the import's columns "Meta: cetech_power", "Meta: cetech_power_unit" and so on;
 *   - "meta_data" of WooCommerce's API with the same names;
 *   - "cetech_details" of WooCommerce's API (wc/v3/products), which also reads them back in words.
 * A value that cannot be kept is refused with the reason, and nothing of that product is saved.
 */

defined( 'ABSPATH' ) || exit;

add_action( 'rest_api_init', 'cetech_pd_rest_field' );
add_filter( 'woocommerce_rest_pre_insert_product_object', 'cetech_pd_rest_take_in', 20, 2 );
add_filter( 'woocommerce_product_import_pre_insert_product_object', 'cetech_pd_import_take_in', 20 );

/** The name of the field that shows and takes the details at once. */
function cetech_pd_rest_field() {
	register_rest_field(
		'product',
		'cetech_details',
		array(
			'get_callback' => static function ( $row ) {
				return cetech_pd_answer( isset( $row['id'] ) ? (int) $row['id'] : 0 );
			},
			'schema'       => array(
				'description' => __( 'The details of the product: its kind, the details by code, key features, model, further specifications, files, videos and diagrams.', 'cetech-product-details' ),
				'type'        => 'object',
				'context'     => array( 'view', 'edit' ),
			),
		)
	);
}

/** Everything a product has, as the API gives it. */
function cetech_pd_answer( $id ) {
	$details = array();
	foreach ( cetech_pd_details_of( $id ) as $code => $detail ) {
		$details[ $code ] = array(
			'name'  => $detail['name'],
			'value' => $detail['value'],
			'unit'  => $detail['unit'],
			'text'  => $detail['text'],
			'pim'   => $detail['pim'],
		);
	}
	return array(
		'version'     => CETECH_PD_VERSION,
		'kind'        => cetech_pd_chosen_kind( $id ),
		'kind_in_use' => cetech_pd_kind_of( $id ),
		'missing'     => cetech_pd_missing( $id ),
		'details'     => (object) $details,
		'features'    => cetech_pd_lines( get_post_meta( $id, 'cetech_features', true ) ),
		'model'       => (string) get_post_meta( $id, 'cetech_model', true ),
		'more'        => cetech_pd_more( $id ),
		'files'       => cetech_pd_files( $id ),
		'videos'      => cetech_pd_videos( $id ),
		'diagrams'    => cetech_pd_diagrams( $id ),
	);
}

/** WooCommerce's API: checks and takes in before the product is saved, so a refusal leaves it as it was. */
function cetech_pd_rest_take_in( $product, $request ) {
	if ( is_wp_error( $product ) || ! $product instanceof WC_Product || $product->is_type( 'variation' ) ) {
		return $product;
	}
	$given = $request->get_param( 'cetech_details' );
	$wrong = is_array( $request->get_param( 'meta_data' ) ) ? cetech_pd_check_meta( $product, wp_list_pluck( array_filter( $request->get_param( 'meta_data' ), 'is_array' ), 'key' ) ) : null;
	if ( ! $wrong && is_array( $given ) ) {
		$wrong = isset( $given['source'] ) && 'pim' === $given['source'] ? cetech_pd_take_from_pim( $product, $given ) : cetech_pd_take( $product, $given );
	}
	if ( is_wp_error( $wrong ) ) {
		$wrong->add_data( array( 'status' => 400 ) );
		return $wrong;
	}
	return $product;
}

/** WooCommerce's import: a row with a value that cannot be kept fails with the reason, and the rest goes on. */
function cetech_pd_import_take_in( $product ) {
	if ( $product instanceof WC_Product && ! $product->is_type( 'variation' ) ) {
		cetech_pd_keep_where_empty( $product );
		$wrong = cetech_pd_check_meta( $product );
		if ( is_wp_error( $wrong ) ) {
			throw new Exception( $wrong->get_error_message() ); // phpcs:ignore WordPress.Security.EscapeOutput -- the importer escapes it.
		}
	}
	return $product;
}

/**
 * An empty cell of an import says nothing, so what the product has stays; a cell with only a dash takes it away.
 * WooCommerce by itself would empty the field: one sheet with a column for each detail would then wipe out
 * every detail that some rows do not name.
 */
function cetech_pd_keep_where_empty( $product ) {
	$old = $product->get_id() ? get_post_meta( $product->get_id() ) : array();
	foreach ( $product->get_meta_data() as $meta ) {
		if ( 0 !== strpos( (string) $meta->key, 'cetech_' ) || ! is_scalar( $meta->value ) ) {
			continue;
		}
		if ( '-' === trim( (string) $meta->value ) ) {
			$product->update_meta_data( $meta->key, '' );
		} elseif ( '' === trim( (string) $meta->value ) ) {
			if ( isset( $old[ $meta->key ][0] ) ) {
				$product->update_meta_data( $meta->key, maybe_unserialize( $old[ $meta->key ][0] ) );
			} else {
				$product->delete_meta_data( $meta->key );
			}
		}
	}
}

/**
 * Checks the detail fields that were set on a product that is not saved yet, and puts them as they are kept.
 *
 * What the PIM sends is not changed by an import or a plain field: it is put back as it was.
 *
 * @param WC_Product    $product The product.
 * @param string[]|null $names   Only these fields; all that were changed when null.
 * @return WP_Error|null
 */
function cetech_pd_check_meta( $product, $names = null ) {
	$pim = $product->get_id() ? cetech_pd_from_pim( $product->get_id() ) : array( 'rows' => array() );
	foreach ( $product->get_meta_data() as $meta ) {
		$code = cetech_pd_code_of( $meta->key );
		if ( ! $code || ! $meta->get_changes() && $meta->id || ( null !== $names && ! in_array( $meta->key, $names, true ) ) ) {
			continue;
		}
		if ( ! empty( $pim['rows'][ $code ]['kept'] ) ) {
			$product->update_meta_data( $meta->key, $pim['rows'][ $code ]['kept'] );
			continue;
		}
		$clean = cetech_pd_clean( $code, $meta->value, (string) $product->get_meta( "cetech_{$code}_unit" ) );
		if ( is_wp_error( $clean ) ) {
			return $clean;
		}
		cetech_pd_put( $product, $code, $clean );
	}
	return null;
}

/** Puts a checked value on a product that is saved afterwards; an empty one takes the field away. */
function cetech_pd_put( $product, $code, $clean ) {
	$detail = cetech_pd_detail( $code );
	if ( '' === $clean[0] ) {
		$product->delete_meta_data( "cetech_$code" );
		$product->delete_meta_data( "cetech_{$code}_unit" );
		return;
	}
	$product->update_meta_data( "cetech_$code", $clean[0] );
	if ( 'Measurement' === $detail['type'] ) {
		$product->update_meta_data( "cetech_{$code}_unit", $clean[1] );
	}
}

/** What anybody but the PIM gives: only what is named is changed, and never what the PIM keeps. */
function cetech_pd_take( $product, $given ) {
	$pim = $product->get_id() ? cetech_pd_from_pim( $product->get_id() ) : array(
		'rows'     => array(),
		'features' => false,
		'model'    => false,
	);
	foreach ( isset( $given['details'] ) && is_array( $given['details'] ) ? $given['details'] : array() as $code => $value ) {
		if ( isset( $pim['rows'][ $code ] ) ) {
			/* translators: %s: name of a detail */
			return new WP_Error( 'cetech_kept_in_pim', sprintf( __( '%s comes from the PIM and is changed there.', 'cetech-product-details' ), isset( $pim['rows'][ $code ]['name'] ) ? $pim['rows'][ $code ]['name'] : $code ) );
		}
		$clean = cetech_pd_clean( (string) $code, $value );
		if ( is_wp_error( $clean ) ) {
			return $clean;
		}
		cetech_pd_put( $product, (string) $code, $clean );
	}
	if ( isset( $given['kind'] ) ) {
		$term = '' === $given['kind'] ? null : get_term_by( 'slug', (string) $given['kind'], CETECH_PD_KIND );
		if ( '' !== $given['kind'] && ! $term ) {
			/* translators: %s: code of a kind of product */
			return new WP_Error( 'cetech_unknown_kind', sprintf( __( 'There is no kind of product with the code %s.', 'cetech-product-details' ), sanitize_text_field( (string) $given['kind'] ) ) );
		}
		$ids = $term ? array( $term->term_id ) : array();
		cetech_pd_after_save( $product, static function ( $id ) use ( $ids ) { wp_set_object_terms( $id, $ids, CETECH_PD_KIND ); } );
	}
	if ( isset( $given['features'] ) && ! $pim['features'] ) {
		cetech_pd_put_text( $product, 'cetech_features', implode( "\n", cetech_pd_lines( $given['features'] ) ) );
	}
	if ( isset( $given['model'] ) && ! $pim['model'] ) {
		cetech_pd_put_text( $product, 'cetech_model', (string) $given['model'] );
	}
	if ( isset( $given['videos'] ) ) {
		cetech_pd_put_text( $product, 'cetech_videos', implode( "\n", array_map( 'esc_url_raw', cetech_pd_lines( $given['videos'] ) ) ) );
	}
	if ( isset( $given['diagrams'] ) ) {
		cetech_pd_put_text( $product, 'cetech_diagrams', implode( ',', array_filter( array_map( 'absint', cetech_pd_list( $given['diagrams'] ) ) ) ) );
	}
	foreach ( array( 'more' => array( 'name', 'value', ': ' ), 'files' => array( 'title', 'link', ' | ' ) ) as $name => $parts ) {
		if ( isset( $given[ $name ] ) && is_array( $given[ $name ] ) ) {
			$lines = array();
			foreach ( $given[ $name ] as $row ) {
				if ( ! is_array( $row ) || empty( $row[ $parts[0] ] ) || empty( $row[ $parts[1] ] ) ) {
					/* translators: 1: a list of rows, 2 and 3: what each row needs */
					return new WP_Error( 'cetech_bad_row', sprintf( __( 'Each row of "%1$s" needs a %2$s and a %3$s.', 'cetech-product-details' ), $name, $parts[0], $parts[1] ) );
				}
				$lines[] = preg_replace( '/\s+/u', ' ', str_replace( trim( $parts[2] ), ' ', $row[ $parts[0] ] ) . $parts[2] . $row[ $parts[1] ] );
			}
			cetech_pd_put_text( $product, "cetech_$name", implode( "\n", $lines ) );
		}
	}
	return null;
}

/**
 * What the PIM says, as a whole: a detail it no longer names goes, one it cannot say in this shop's choices
 * is kept in its words, and a value typed at the shop is kept aside once before it is replaced.
 */
function cetech_pd_take_from_pim( $product, $given ) {
	$old    = $product->get_id() ? cetech_pd_from_pim( $product->get_id() )['rows'] : array();
	$before = json_decode( (string) $product->get_meta( '_cetech_before_pim' ), true );
	$before = is_array( $before ) ? $before : array();
	$rows   = array();
	$aside  = static function ( $key, $new ) use ( $product, &$before ) {
		$own = $product->get_meta( $key );
		if ( '' !== $own && $own !== $new && ! isset( $before[ $key ] ) ) {
			$before[ $key ] = $own;
		}
	};
	foreach ( isset( $given['details'] ) && is_array( $given['details'] ) ? array_slice( $given['details'], 0, 200 ) : array() as $row ) {
		$code = is_array( $row ) && isset( $row['code'] ) ? sanitize_key( $row['code'] ) : '';
		if ( ! $code || empty( $row['name'] ) ) {
			continue;
		}
		$kept = array(
			'code'  => $code,
			'name'  => sanitize_text_field( (string) $row['name'] ),
			'group' => isset( $row['group'] ) ? sanitize_text_field( (string) $row['group'] ) : '',
			'text'  => isset( $row['text'] ) ? sanitize_textarea_field( (string) $row['text'] ) : '',
		);
		$clean = cetech_pd_detail( $code ) ? cetech_pd_clean( $code, isset( $row['value'] ) ? $row['value'] : '', isset( $row['unit'] ) ? (string) $row['unit'] : '' ) : null;
		if ( is_array( $clean ) && '' !== $clean[0] ) {
			if ( ! isset( $old[ $code ] ) ) {
				$aside( "cetech_$code", $clean[0] );
				$aside( "cetech_{$code}_unit", $clean[1] );
			}
			cetech_pd_put( $product, $code, $clean );
			$kept['kept'] = $clean[0];
		}
		if ( isset( $kept['kept'] ) || '' !== $kept['text'] ) {
			$rows[ $code ] = $kept;
		}
	}
	foreach ( $old as $code => $row ) {
		if ( ! empty( $row['kept'] ) && empty( $rows[ $code ]['kept'] ) ) {
			cetech_pd_put( $product, $code, array( '', '' ) );
		}
	}
	$was   = $product->get_id() ? cetech_pd_from_pim( $product->get_id() ) : array(
		'features' => false,
		'model'    => false,
	);
	$whole = array(
		'language' => isset( $given['language'] ) ? sanitize_text_field( (string) $given['language'] ) : '',
		'details'  => array_values( $rows ),
	);
	foreach ( array( 'features', 'model' ) as $name ) {
		$text = isset( $given[ $name ] ) ? implode( "\n", cetech_pd_lines( $given[ $name ] ) ) : '';
		if ( '' !== $text ) {
			if ( ! $was[ $name ] ) {
				$aside( "cetech_$name", $text );
			}
			$whole[ $name ] = true;
		}
		if ( '' !== $text || $was[ $name ] ) {
			cetech_pd_put_text( $product, "cetech_$name", $text );
		}
	}
	$product->update_meta_data( '_cetech_pim_details', wp_json_encode( $whole, JSON_UNESCAPED_UNICODE ) );
	if ( $before ) {
		$product->update_meta_data( '_cetech_before_pim', wp_json_encode( $before, JSON_UNESCAPED_UNICODE ) );
	}
	return null;
}

/** Text of several lines on a product that is saved afterwards; empty takes the field away. */
function cetech_pd_put_text( $product, $name, $text ) {
	$text = sanitize_textarea_field( $text );
	if ( '' === $text ) {
		$product->delete_meta_data( $name );
	} else {
		$product->update_meta_data( $name, $text );
	}
}

/** Does something once this product has its number and is saved. */
function cetech_pd_after_save( $product, $what ) {
	$then = static function ( $saved ) use ( $product, $what, &$then ) {
		if ( $saved === $product ) {
			remove_action( 'woocommerce_after_product_object_save', $then );
			$what( $product->get_id() );
		}
	};
	add_action( 'woocommerce_after_product_object_save', $then );
}
