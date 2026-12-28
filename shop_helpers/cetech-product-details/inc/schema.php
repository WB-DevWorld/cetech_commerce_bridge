<?php
/**
 * What search engines are told: the details are added to the product the SEO plugin (or WooCommerce)
 * already describes. There is never a second description of the same product.
 */

defined( 'ABSPATH' ) || exit;

add_filter( 'rank_math/snippet/rich_snippet_product_entity', 'cetech_pd_schema_of_page', 90 );
add_filter( 'woocommerce_structured_data_product', 'cetech_pd_schema', 90, 2 );
add_filter( 'wpseo_schema_product', 'cetech_pd_schema_of_page', 90 );

/** For SEO plugins that do not say which product they mean: the page's own. */
function cetech_pd_schema_of_page( $entity ) {
	$product = is_product() ? wc_get_product( get_queried_object_id() ) : null;
	return $product ? cetech_pd_schema( $entity, $product ) : $entity;
}

/**
 * Adds the specifications, model and maker's part number, and takes out a barcode, weight or size that is none.
 *
 * Only what a person or the PIM filled in is said here; nothing is guessed from a description.
 *
 * @param array      $entity  The product as it is described.
 * @param WC_Product $product The product.
 * @return array
 */
function cetech_pd_schema( $entity, $product ) {
	if ( ! is_array( $entity ) || ! $product instanceof WC_Product ) {
		return $entity;
	}
	$entity  = cetech_pd_schema_without_false_codes( $entity );
	if ( cetech_pd_is_filler( $product ) ) {
		unset( $entity['width'], $entity['height'], $entity['depth'] );
	}
	if ( ! (float) $product->get_weight() || ( cetech_pd_is_filler( $product ) && 1.0 === (float) $product->get_weight() ) ) {
		unset( $entity['weight'] );
	}
	$id      = $product->get_id();
	$details = cetech_pd_details_of( $id );
	$model   = trim( (string) get_post_meta( $id, 'cetech_model', true ) );
	if ( $model && empty( $entity['model'] ) ) {
		$entity['model'] = $model;
	}
	if ( isset( $details['part_number'] ) && empty( $entity['mpn'] ) ) {
		$entity['mpn'] = $details['part_number']['text'];
	}
	$rows = isset( $entity['additionalProperty'] ) && is_array( $entity['additionalProperty'] ) ? $entity['additionalProperty'] : array();
	$rows = isset( $rows['@type'] ) ? array( $rows ) : array_values( $rows );
	$new  = array();
	foreach ( $details as $code => $detail ) {
		if ( ! $detail['long'] && 'part_number' !== $code ) {
			$new[ cetech_pd_same( $detail['name'] ) ] = array( $detail['name'], $detail['text'] );
		}
	}
	foreach ( cetech_pd_more( $id ) as $row ) {
		$new += array( cetech_pd_same( $row['name'] ) => array( $row['name'], $row['value'] ) );
	}
	// The same rule as on the page: where an attribute and a detail say the same thing, the detail counts.
	$rows = array_values( array_filter( $rows, static function ( $row ) use ( $new ) { return ! is_array( $row ) || ! isset( $row['name'] ) || ! isset( $new[ cetech_pd_same( $row['name'] ) ] ); } ) );
	foreach ( $new as $row ) {
		$rows[] = array(
			'@type' => 'PropertyValue',
			'name'  => $row[0],
			'value' => $row[1],
		);
	}
	if ( $rows ) {
		$entity['additionalProperty'] = $rows;
	}
	return $entity;
}

/** A shop's own number in the barcode's place is told to nobody as one, the sizes and colours included. */
function cetech_pd_schema_without_false_codes( $entity ) {
	foreach ( $entity as $key => $value ) {
		if ( in_array( $key, array( 'gtin', 'gtin8', 'gtin12', 'gtin13', 'gtin14' ), true ) ) {
			if ( ! is_scalar( $value ) || ! cetech_pd_is_gtin( $value ) ) {
				unset( $entity[ $key ] );
			}
		} elseif ( is_array( $value ) ) {
			$entity[ $key ] = cetech_pd_schema_without_false_codes( $value );
		}
	}
	return $entity;
}
