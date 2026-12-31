<?php
/**
 * What the customer sees: sections on the product's page, each there only when it has something in it.
 *
 * They are given to WooCommerce as its own tabs, so every theme shows them its own way (tabs, or titled
 * blocks one under the other as WoodMart does), and all of it stands in the page as it is served, where
 * search engines read it.
 */

defined( 'ABSPATH' ) || exit;

add_filter( 'woocommerce_product_tabs', 'cetech_pd_tabs', 60 );
add_filter( 'woocommerce_display_product_attributes', 'cetech_pd_without_filler', 5, 2 );
add_action( 'wp_enqueue_scripts', 'cetech_pd_style' );

/** Details that stand in a section of their own; every other one is a specification. */
function cetech_pd_places() {
	return array(
		'compatibility' => array( 'fits', 'works_with', 'works_on', 'made_for', 'cordless_platform', 'uses_cartridge', 'lens_mount', 'bulb_base', 'hob_safe', 'part_kind', 'replaces_numbers' ),
		'box'           => array( 'in_the_box', 'set_contents', 'keys_supplied', 'not_in_the_box' ),
		'use'           => array( 'used_for', 'where_used', 'assembly', 'how_to_use', 'how_to_apply', 'coats_needed', 'touch_dry', 'recoat_after', 'full_cure', 'thin_with', 'can_be_dyed', 'care', 'dishwasher_safe', 'storage' ),
		'safety'        => array( 'safety_words', 'hazards', 'protective_gear', 'small_parts', 'age_limit' ),
		'warranty'      => array( 'warranty', 'warranty_by', 'warranty_covers' ),
	);
}

/**
 * The sections of a product's page that have something in them.
 *
 * @param WC_Product $product The product.
 * @return array[] key => array( title, html )
 */
function cetech_pd_sections( $product ) {
	static $made = array();
	$id = $product->get_id();
	if ( isset( $made[ $id ] ) ) {
		return $made[ $id ];
	}
	$details = cetech_pd_details_of( $id );
	$said    = array_map( 'cetech_pd_same', array_values( wp_list_pluck( $details, 'name' ) ) );
	foreach ( array( 'hazards' => 'none', 'protective_gear' => 'nothing_special', 'standards_mark' => 'none' ) as $code => $nothing ) {
		if ( isset( $details[ $code ] ) && $nothing === $details[ $code ]['value'] ) {
			unset( $details[ $code ] ); // Good for staff to know; "Dangers: None" helps no customer.
		}
	}
	if ( isset( $details['warranty'] ) && ( 'none' === $details['warranty']['value'] || ! isset( $details['warranty_by'] ) ) ) {
		unset( $details['warranty'], $details['warranty_by'], $details['warranty_covers'] ); // "Warranty: None" is for staff. And the rule for all our shops: no promise without somebody who gives it.
	}
	$places = array();
	foreach ( cetech_pd_places() as $place => $codes ) {
		$places[ $place ] = array();
		foreach ( $codes as $code ) {
			if ( isset( $details[ $code ] ) ) {
				$places[ $place ][] = $details[ $code ];
				unset( $details[ $code ] );
			}
		}
	}
	$found    = array();
	$features = cetech_pd_lines( get_post_meta( $id, 'cetech_features', true ) );
	if ( $features ) {
		$found['cetech_features'] = array( __( 'Key features', 'cetech-product-details' ), cetech_pd_html_list( $features, 'cetech-pd-features' ) );
	}
	$found['additional_information'] = array( __( 'Specifications', 'cetech-product-details' ), cetech_pd_html_specifications( $product, $details, $said ) );
	$found['cetech_compatibility']   = array( __( 'Compatibility', 'cetech-product-details' ), cetech_pd_html_rows( $places['compatibility'] ) );
	$found['cetech_box']             = array( __( "What's in the box", 'cetech-product-details' ), cetech_pd_html_box( $places['box'] ) );
	$found['cetech_use']             = array( __( 'Use and care', 'cetech-product-details' ), cetech_pd_html_rows( $places['use'] ) );
	$found['cetech_safety']          = array( __( 'Safety', 'cetech-product-details' ), cetech_pd_html_rows( $places['safety'] ) );
	$support                         = trim( (string) get_option( 'cetech_pd_support', '' ) );
	$found['cetech_warranty']        = array(
		$support ? __( 'Warranty and support', 'cetech-product-details' ) : __( 'Warranty', 'cetech-product-details' ),
		cetech_pd_html_rows( $places['warranty'] ) . ( $support ? '<div class="cetech-pd-support">' . wpautop( wp_kses_post( $support ) ) . '</div>' : '' ),
	);
	$found['cetech_downloads']       = array( __( 'Downloads and manuals', 'cetech-product-details' ), cetech_pd_html_files( cetech_pd_files( $id ) ) );
	$found['cetech_media']           = array( '', cetech_pd_html_media( cetech_pd_videos( $id ), cetech_pd_diagrams( $id ) ) );
	$found['cetech_media'][0]        = cetech_pd_diagrams( $id ) ? ( cetech_pd_videos( $id ) ? __( 'Videos and diagrams', 'cetech-product-details' ) : __( 'Diagrams', 'cetech-product-details' ) ) : __( 'Videos', 'cetech-product-details' );

	/** Lets a shop's own code change the sections of a product's page: key => array( title, html ). */
	$found       = apply_filters( 'cetech_product_details_sections', $found, $product );
	$made[ $id ] = array_filter( $found, static function ( $section ) { return '' !== trim( $section[1] ); } );
	return $made[ $id ];
}

/** Adds the sections after the description, in the order a customer asks. */
function cetech_pd_tabs( $tabs ) {
	global $product;
	if ( ! is_array( $tabs ) || ! $product instanceof WC_Product ) {
		return $tabs;
	}
	// Both are part of our own sections: the sizes and attributes, and the files the store app sends.
	unset( $tabs['additional_information'], $tabs['cetech_documents'] );
	$priority = 11;
	foreach ( cetech_pd_sections( $product ) as $key => $section ) {
		$tabs[ $key ] = array(
			'title'    => $section[0],
			'priority' => $priority++,
			'callback' => 'cetech_pd_show',
		);
	}
	return $tabs;
}

/** One section's content. Tabs of most themes show no title above it, so it brings none that a screen reader would miss. */
function cetech_pd_show( $key ) {
	global $product;
	$sections = $product instanceof WC_Product ? cetech_pd_sections( $product ) : array();
	if ( isset( $sections[ $key ] ) ) {
		echo '<div class="cetech-pd cetech-pd-' . esc_attr( str_replace( array( 'cetech_', '_' ), array( '', '-' ), $key ) ) . '">' . $sections[ $key ][1] . '</div>'; // phpcs:ignore WordPress.Security.EscapeOutput -- escaped where it is made.
	}
}

/**
 * Leaves out a weight of nothing, and the 1 by 1 by 1 centimetre that stands for "nobody measured it": no
 * real goods are that size, and a customer who reads it no longer believes the rest of the table.
 */
function cetech_pd_without_filler( $rows, $product ) {
	$filler = cetech_pd_is_filler( $product );
	if ( $filler || ! array_filter( array_map( 'floatval', array( $product->get_length(), $product->get_width(), $product->get_height() ) ) ) ) {
		unset( $rows['dimensions'] );
	}
	if ( ! (float) $product->get_weight() || ( $filler && 1.0 === (float) $product->get_weight() ) ) {
		unset( $rows['weight'] );
	}
	return $rows;
}

/** Whether a product's size is that 1 by 1 by 1 centimetre. */
function cetech_pd_is_filler( $product ) {
	$sizes = array_map( 'floatval', array( $product->get_length(), $product->get_width(), $product->get_height() ) );
	return array( 1.0, 1.0, 1.0 ) === $sizes && 'cm' === get_option( 'woocommerce_dimension_unit' );
}

/** The rows WooCommerce itself would show (weight, size, visible attributes), with what other plugins add. */
function cetech_pd_shop_rows( $product ) {
	$rows = array();
	$take = static function ( $given ) use ( &$rows ) {
		$rows = $given;
		return array();
	};
	add_filter( 'woocommerce_display_product_attributes', $take, PHP_INT_MAX );
	ob_start();
	wc_display_product_attributes( $product );
	ob_end_clean();
	remove_filter( 'woocommerce_display_product_attributes', $take, PHP_INT_MAX );
	return is_array( $rows ) ? $rows : array();
}

/** A name to compare by: "Net Weight:" and "net weight" are one. */
function cetech_pd_same( $name ) {
	$name = cetech_pd_said( trim( wp_strip_all_tags( (string) $name ), " \t\n:" ), '', 'Decimal' )[0];
	return trim( preg_replace( '/[^\p{L}\p{N}]+/u', ' ', strtolower( $name ) ) );
}

/**
 * The specifications: what the product is first, then each group of details under its name.
 *
 * @param WC_Product $product The product.
 * @param array[]    $details The details that belong here.
 * @param string[]   $said    The names of all its details, those of the other sections too. The store app sends
 *                            each also as an attribute, which would repeat here what another section says.
 */
function cetech_pd_html_specifications( $product, $details, $said = array() ) {
	$id     = $product->get_id();
	$rows   = cetech_pd_shop_rows( $product );
	$names  = array_map( 'cetech_pd_same', wp_list_pluck( $rows, 'label' ) );
	$choice = array();
	foreach ( $product->get_attributes() as $attribute ) {
		if ( $attribute instanceof WC_Product_Attribute && $attribute->get_variation() ) {
			$choice[] = cetech_pd_same( wc_attribute_label( $attribute->get_name() ) );
		}
	}
	$first = array();
	foreach ( $rows as $key => $row ) {
		if ( 'brand' === cetech_pd_same( $row['label'] ) ) {
			$first[ $key ] = array( wp_kses_post( $row['label'] ), wp_kses_post( $row['value'] ) );
		}
	}
	$brand = taxonomy_exists( 'product_brand' ) ? get_the_terms( $id, 'product_brand' ) : false;
	if ( is_array( $brand ) && ! in_array( cetech_pd_same( __( 'Brand', 'woocommerce' ) ), $names, true ) ) { // phpcs:ignore WordPress.WP.I18n.TextDomainMismatch
		$first['brand'] = array( __( 'Brand', 'cetech-product-details' ), esc_html( implode( ', ', wp_list_pluck( $brand, 'name' ) ) ) );
	}
	$model = trim( (string) get_post_meta( $id, 'cetech_model', true ) );
	if ( '' !== $model ) {
		$first['model'] = array( __( 'Model', 'cetech-product-details' ), esc_html( $model ) );
	}
	foreach ( array( 'part_number', 'country_of_origin' ) as $code ) {
		if ( isset( $details[ $code ] ) ) {
			$first[ $code ] = array( esc_html( $details[ $code ]['name'] ), cetech_pd_html_value( $details[ $code ] ) );
			unset( $details[ $code ] );
		}
	}
	$food   = array_intersect_key( $details, array_flip( array( 'ingredients', 'allergens', 'nutrition', 'diet', 'flavour', 'alcohol_percent' ) ) );
	$groups = array();
	$shown  = array_map( static function ( $row ) { return cetech_pd_same( $row[0] ); }, $first );
	foreach ( $details as $code => $detail ) {
		if ( in_array( cetech_pd_same( $detail['name'] ), $choice, true ) ) {
			continue; // The customer chooses it: the attribute names every choice.
		}
		// "Food" over how long a tin of paint keeps would be wrong.
		$group                     = 'food' === $detail['group'] && ! $food ? __( 'How long it keeps', 'cetech-product-details' ) : $detail['group_name'];
		$groups[ $group ][ $code ] = array( esc_html( $detail['name'] ), cetech_pd_html_value( $detail ) );
		$shown[]                                  = cetech_pd_same( $detail['name'] );
	}
	foreach ( cetech_pd_more( $id ) as $at => $row ) {
		if ( ! in_array( cetech_pd_same( $row['name'] ), $shown, true ) ) {
			$groups[ __( 'More details', 'cetech-product-details' ) ][ "more-$at" ] = array( esc_html( $row['name'] ), nl2br( esc_html( $row['value'] ) ) );
			$shown[] = cetech_pd_same( $row['name'] );
		}
	}
	foreach ( $rows as $key => $row ) {
		$name = cetech_pd_same( $row['label'] );
		if ( ! in_array( $name, $shown, true ) && ( in_array( $name, $choice, true ) || ! in_array( $name, $said, true ) ) ) {
			$first[ $key ] = array( wp_kses_post( $row['label'] ), wp_kses_post( $row['value'] ) );
		}
	}
	$groups = array_filter( array( __( 'Product details', 'cetech-product-details' ) => $first ) ) + $groups;
	$html   = '';
	foreach ( $groups as $name => $group ) {
		$html .= '<div class="cetech-pd-group">' . ( count( $groups ) > 1 ? '<h3 class="cetech-pd-heading">' . esc_html( $name ) . '</h3>' : '' ) . cetech_pd_html_table( $group, $name ) . '</div>';
	}
	return $html;
}

/** Rows as WooCommerce's own table, which every theme styles. The rows hold HTML that is escaped already. */
function cetech_pd_html_table( $rows, $label ) {
	if ( ! $rows ) {
		return '';
	}
	$html = '<table class="woocommerce-product-attributes shop_attributes" aria-label="' . esc_attr( $label ) . '"><tbody>';
	foreach ( $rows as $key => $row ) {
		$html .= '<tr class="woocommerce-product-attributes-item woocommerce-product-attributes-item--' . esc_attr( $key ) . '">'
			. '<th class="woocommerce-product-attributes-item__label" scope="row">' . $row[0] . '</th>'
			. '<td class="woocommerce-product-attributes-item__value">' . $row[1] . '</td></tr>';
	}
	return $html . '</tbody></table>';
}

/** Short details as a table, and long ones each under its own name. */
function cetech_pd_html_rows( $details ) {
	$short = array();
	$long  = '';
	foreach ( $details as $detail ) {
		if ( $detail['long'] ) {
			$long .= '<div class="cetech-pd-text"><h3 class="cetech-pd-heading">' . esc_html( $detail['name'] ) . '</h3>' . cetech_pd_html_value( $detail ) . '</div>';
		} else {
			$short[ $detail['code'] ] = array( esc_html( $detail['name'] ), cetech_pd_html_value( $detail ) );
		}
	}
	return cetech_pd_html_table( $short, __( 'Details', 'cetech-product-details' ) ) . $long;
}

/** What is in the box: a plain list when that is all there is. */
function cetech_pd_html_box( $details ) {
	if ( 1 === count( $details ) && $details[0]['long'] ) {
		return cetech_pd_html_list( cetech_pd_lines( $details[0]['text'] ), 'cetech-pd-box-list' );
	}
	return cetech_pd_html_rows( $details );
}

/** A value: one line as it is, several as a list. */
function cetech_pd_html_value( $detail ) {
	$lines = cetech_pd_lines( $detail['text'] );
	return count( $lines ) > 1 ? cetech_pd_html_list( $lines ) : '<p>' . esc_html( implode( '', $lines ) ) . '</p>';
}

/** Lines as a list. A dash or dot that somebody typed in front goes. */
function cetech_pd_html_list( $lines, $class = '' ) {
	$html = '';
	foreach ( $lines as $line ) {
		$html .= '<li>' . esc_html( preg_replace( '/^[-*•–]\s+/u', '', $line ) ) . '</li>';
	}
	return $html ? '<ul class="cetech-pd-list ' . esc_attr( $class ) . '">' . $html . '</ul>' : '';
}

/** Files to open. */
function cetech_pd_html_files( $files ) {
	$html = '';
	foreach ( $files as $file ) {
		$html .= '<li><a href="' . esc_url( $file['url'] ) . '" target="_blank" rel="noopener">' . esc_html( $file['title'] ) . '</a>' . ( $file['note'] ? ' <span class="cetech-pd-note">(' . esc_html( $file['note'] ) . ')</span>' : '' ) . '</li>';
	}
	return $html ? '<ul class="cetech-pd-list cetech-pd-files">' . $html . '</ul>' : '';
}

/** Videos are shown in place, loaded only when they come into view, and diagrams as pictures one can open. */
function cetech_pd_html_media( $videos, $diagrams ) {
	$html = '';
	foreach ( $videos as $url ) {
		$frame = cetech_pd_frame( $url );
		if ( $frame ) {
			$html .= '<div class="cetech-pd-video"><iframe src="' . esc_url( $frame ) . '" loading="lazy" title="' . esc_attr__( 'Product video', 'cetech-product-details' ) . '" allow="fullscreen; picture-in-picture" allowfullscreen referrerpolicy="strict-origin-when-cross-origin"></iframe></div>';
		} elseif ( preg_match( '/\.(mp4|webm)$/i', (string) wp_parse_url( $url, PHP_URL_PATH ) ) ) {
			$html .= '<div class="cetech-pd-video"><video src="' . esc_url( $url ) . '" controls preload="none" playsinline></video></div>';
		} else {
			$html .= '<p><a href="' . esc_url( $url ) . '" target="_blank" rel="noopener">' . esc_html__( 'Watch the video', 'cetech-product-details' ) . '</a></p>';
		}
	}
	foreach ( $diagrams as $id ) {
		$image = wp_get_attachment_image( $id, 'large', false, array( 'loading' => 'lazy' ) );
		if ( $image ) {
			$words = wp_get_attachment_caption( $id );
			$html .= '<figure class="cetech-pd-diagram"><a href="' . esc_url( wp_get_attachment_url( $id ) ) . '" target="_blank" rel="noopener">' . $image . '</a>' . ( $words ? '<figcaption>' . esc_html( $words ) . '</figcaption>' : '' ) . '</figure>';
		}
	}
	return $html ? '<div class="cetech-pd-media">' . $html . '</div>' : '';
}

/** The address that plays a YouTube or Vimeo video in the page, or ''. */
function cetech_pd_frame( $url ) {
	if ( preg_match( '~(?:youtu\.be/|youtube(?:-nocookie)?\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/))([\w-]{11})~', $url, $found ) ) {
		return 'https://www.youtube-nocookie.com/embed/' . $found[1];
	}
	return preg_match( '~vimeo\.com/(?:video/)?(\d+)~', $url, $found ) ? 'https://player.vimeo.com/video/' . $found[1] : '';
}

/** A small style sheet, only on a product's page. */
function cetech_pd_style() {
	if ( is_product() ) {
		wp_enqueue_style( 'cetech-product-details', plugins_url( 'assets/page.css', CETECH_PD_FILE ), array(), CETECH_PD_VERSION );
	}
}
