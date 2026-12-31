<?php
/**
 * Checks CETECH Product Details on a practice shop, never on a shop that sells: it makes products and takes them away.
 *
 *   wp eval-file check_product_details.php
 *
 * With Rank Math (or another SEO plugin) switched on, its part of the page is checked as well.
 */

$failed = 0;
$check  = static function ( $what, $is, $wanted = true ) use ( &$failed ) {
	$good    = $is === $wanted;
	$failed += $good ? 0 : 1;
	echo ( $good ? 'ok    ' : 'WRONG ' ) . $what . ( $good ? '' : "\n      is: " . wp_json_encode( $is ) . "\n      wanted: " . wp_json_encode( $wanted ) ) . "\n";
};
wp_set_current_user( get_users( array( 'role' => 'administrator', 'number' => 1 ) )[0]->ID );
$made = array();
$api  = static function ( $method, $path, $body = array() ) {
	$request = new WP_REST_Request( $method, "/wc/v3/products$path" );
	$request->set_header( 'Content-Type', 'application/json' );
	$request->set_body( wp_json_encode( $body ) );
	$answer = rest_do_request( $request );
	return array( $answer->get_status(), rest_get_server()->response_to_data( $answer, false ) );
};
$page = static function ( $id ) {
	$product = wc_get_product( $id );
	$html    = array();
	foreach ( cetech_pd_sections( $product ) as $key => $section ) {
		$html[ $key ] = $section[1];
	}
	return $html;
};
cetech_pd_make_kinds();

// A kind that several pages made at once: one is left, and its products stay of that kind.
$first  = get_term_by( 'slug', 'general', CETECH_PD_KIND );
$second = wp_insert_term( $first->name . ' again', CETECH_PD_KIND, array( 'slug' => 'general-2' ) );
$twice  = wp_insert_post( array( 'post_type' => 'product', 'post_title' => 'Kind stored twice', 'post_status' => 'draft' ) );
$made[] = $twice;
wp_set_object_terms( $twice, array( (int) $second['term_id'] ), CETECH_PD_KIND );
delete_option( 'cetech_pd_kinds_made' );
cetech_pd_make_kinds();
$check( 'a kind stored twice is one again', (int) wp_count_terms( array( 'taxonomy' => CETECH_PD_KIND, 'hide_empty' => false ) ), count( cetech_pd_ready_kinds() ) );
$check( 'its product went to the first', cetech_pd_chosen_kind( $twice ), 'general' );

// How values are kept.
$check( 'a size with its unit', cetech_pd_clean( 'length', '1,200.50 mm' ), array( '1200.5', 'Millimeter' ) );
$check( 'a size without a unit is refused', is_wp_error( cetech_pd_clean( 'length', '12' ) ) );
$check( 'the words of a choice', cetech_pd_clean( 'warranty', '1 Year' ), array( '1_year', '' ) );
$check( 'a choice that is none is refused', is_wp_error( cetech_pd_clean( 'warranty', 'for ever' ) ) );
$check( 'several choices', cetech_pd_clean( 'works_on', 'Wood, metal' ), array( 'wood,metal', '' ) );
$check( 'no is not empty', cetech_pd_clean( 'food_safe', false ), array( 'no', '' ) );
$check( 'nothing is empty', cetech_pd_clean( 'food_safe', null ), array( '', '' ) );
$check( 'a number with letters is refused', is_wp_error( cetech_pd_clean( 'torque', '50 Nm' ) ) );
$check( 'a true barcode', cetech_pd_is_gtin( '4006381333931' ) );
$check( 'a product number is no barcode', cetech_pd_is_gtin( '54950' ), false );
$check( 'thirteen figures with a wrong last one', cetech_pd_is_gtin( '4006381333932' ), false );
$bad = array();
foreach ( cetech_pd_dictionary()['details'] as $code => $detail ) {
	foreach ( $detail['units'] as $unit ) {
		$bad = array_merge( $bad, array( "$unit" ) !== array( cetech_pd_unit( cetech_pd_unit_words()[ $unit ][0] ?? $unit, $detail['units'] ) ) ? array( "$code $unit" ) : array() );
	}
	foreach ( $detail['options'] as $option => $label ) {
		$is  = cetech_pd_clean( $code, $label );
		$bad = array_merge( $bad, array( (string) $option, '' ) !== $is ? array( "$code $label" ) : array() );
	}
}
$check( 'every unit and every choice of the dictionary is understood in words', $bad, array() );

// WooCommerce's API.
$own = array(
	'name'              => 'Check drill',
	'type'              => 'simple',
	'sku'               => 'CHECK-PD-1',
	'regular_price'     => '10',
	'description'       => 'Its own description.',
	'short_description' => 'Short.',
	'weight'            => '1.6',
	'dimensions'        => array( 'length' => '24', 'width' => '8', 'height' => '22' ),
	'meta_data'         => array( array( 'key' => 'another_plugin', 'value' => 'stays' ), array( 'key' => 'rank_math_title', 'value' => 'SEO stays' ) ),
	'attributes'        => array( array( 'name' => 'Brand', 'options' => array( 'Check' ), 'visible' => true ), array( 'name' => 'Torque', 'options' => array( '48 Nm' ), 'visible' => true ) ),
);
list( $status, $before ) = $api( 'POST', '', $own );
$id     = $before['id'];
$made[] = $id;
$check( 'a product without details is made', $status, 201 );
$check( 'and has only what the shop knew', array_keys( $page( $id ) ), array( 'additional_information' ) );
list( $status, $answer ) = $api( 'PUT', "/$id", array( 'cetech_details' => array( 'kind' => 'power_tools_cordless', 'model' => 'PX "20" \\D', 'features' => array( 'Light', 'Strong' ), 'details' => array( 'torque' => 50, 'chuck_or_disc' => '13 mm', 'warranty' => '1 year', 'in_the_box' => "1 drill\n1 case", 'works_with' => '<b>20 V</b> series' ), 'more' => array( array( 'name' => 'Gear: box', 'value' => 'metal: all of it' ) ), 'files' => array( array( 'title' => 'Manual', 'link' => 'https://example.com/m.pdf' ), array( 'title' => 'Bad', 'link' => 'javascript:alert(1)' ) ), 'videos' => array( 'https://youtu.be/aqz-KE-bpKQ' ) ) ) );
$check( 'details are taken in', $status, 200 );
$check( 'and read back in words', $answer['cetech_details']['details']->torque['text'] . ' / ' . $answer['cetech_details']['details']->chuck_or_disc['text'], '50 Nm / 13 mm' );
$check( 'no warranty is shown while nobody is named who gives it', isset( $page( $id )['cetech_warranty'] ), false );
$check( 'the kind too', $answer['cetech_details']['kind_in_use'], 'power_tools_cordless' );
$check( 'quotes and backslashes stay', $answer['cetech_details']['model'], 'PX "20" \\D' );
$check( 'a further specification keeps its colon in the value', $answer['cetech_details']['more'], array( array( 'name' => 'Gear box', 'value' => 'metal: all of it' ) ) );
foreach ( array( 'name', 'slug', 'permalink', 'sku', 'regular_price', 'description', 'short_description', 'weight', 'dimensions', 'attributes', 'categories', 'images' ) as $field ) {
	$check( "$field is as it was", wp_json_encode( $answer[ $field ] ), wp_json_encode( $before[ $field ] ) );
}
$check( 'other plugins\' fields are as they were', array( get_post_meta( $id, 'another_plugin', true ), get_post_meta( $id, 'rank_math_title', true ) ), array( 'stays', 'SEO stays' ) );
list( $status, $answer ) = $api( 'PUT', "/$id", array( 'name' => 'Not this', 'cetech_details' => array( 'details' => array( 'warranty' => 'for ever' ) ) ) );
$check( 'a wrong value is refused', $status, 400 );
$check( 'and the product stays as it was', array( get_the_title( $id ), get_post_meta( $id, 'cetech_warranty', true ) ), array( 'Check drill', '1_year' ) );
list( $status ) = $api( 'PUT', "/$id", array( 'regular_price' => '11' ) );
$check( 'a price change leaves the details', get_post_meta( $id, 'cetech_torque', true ), '50' );
list( $status ) = $api( 'PUT', "/$id", array( 'meta_data' => array( array( 'key' => 'cetech_length', 'value' => '24 cm' ), array( 'key' => 'cetech_warranty', 'value' => '2 years' ) ) ) );
$check( 'plain fields go through the same checks', array( get_post_meta( $id, 'cetech_length', true ), get_post_meta( $id, 'cetech_length_unit', true ), get_post_meta( $id, 'cetech_warranty', true ) ), array( '24', 'Centimeter', '2_years' ) );
list( $status ) = $api( 'PUT', "/$id", array( 'meta_data' => array( array( 'key' => 'cetech_length', 'value' => 'long' ) ) ) );
$check( 'and are refused the same way', $status, 400 );

// What the store app sends.
list( , $second ) = $api( 'POST', '', array( 'name' => 'Check paint', 'type' => 'simple', 'cetech_details' => array( 'details' => array( 'coverage' => 'typed here', 'storage' => 'Cool and dry' ), 'model' => 'typed' ) ) );
$pim    = $second['id'];
$made[] = $pim;
$rows   = array(
	array( 'code' => 'coverage', 'name' => 'Ergiebigkeit', 'group' => 'Leistung', 'value' => '10 m² je Liter', 'text' => '10 m² je Liter' ),
	array( 'code' => 'net_volume', 'name' => 'Inhalt', 'group' => 'Lieferumfang', 'value' => '4', 'unit' => 'Litre', 'text' => '4 l' ),
	array( 'code' => 'own_detail', 'name' => 'Only in the PIM', 'group' => 'Andere', 'value' => 'x', 'text' => 'Said by the PIM' ),
	array( 'code' => 'warranty', 'name' => 'Garantie', 'value' => 'a_new_choice', 'text' => 'Bis Ostern' ),
);
list( $status, $answer ) = $api( 'PUT', "/$pim", array( 'cetech_details' => array( 'source' => 'pim', 'language' => 'de', 'details' => $rows, 'features' => array( 'Deckt gut' ) ) ) );
$details                 = $answer['cetech_details']['details'];
$check( 'the PIM\'s details are taken in', $status, 200 );
$check( 'in the PIM\'s words', array( $details->net_volume['name'], $details->net_volume['text'] ), array( 'Inhalt', '4 l' ) );
$check( 'also one that this shop does not know', $details->own_detail['text'], 'Said by the PIM' );
$check( 'and a choice that this shop does not know', $details->warranty['text'], 'Bis Ostern' );
$check( 'what was typed at the shop is kept aside', json_decode( get_post_meta( $pim, '_cetech_before_pim', true ), true ), array( 'cetech_coverage' => 'typed here' ) );
$check( 'what the PIM does not say stays the shop\'s', array( $details->storage['text'], $answer['cetech_details']['model'] ), array( 'Cool and dry', 'typed' ) );
list( $status, $answer ) = $api( 'PUT', "/$pim", array( 'cetech_details' => array( 'details' => array( 'net_volume' => '5 l' ) ) ) );
$check( 'nobody else changes what the PIM keeps', $status, 400 );
$api( 'PUT', "/$pim", array( 'meta_data' => array( array( 'key' => 'cetech_net_volume', 'value' => '5' ) ) ) );
$check( 'nor a plain field', get_post_meta( $pim, 'cetech_net_volume', true ), '4' );
list( , $answer ) = $api( 'PUT', "/$pim", array( 'cetech_details' => array( 'source' => 'pim', 'details' => array( $rows[0], array( 'code' => 'warranty', 'name' => 'Warranty', 'value' => '6_months', 'text' => '6_months' ), array( 'code' => 'works_on', 'name' => 'Works on', 'value' => 'wood, metal', 'text' => 'wood, metal' ) ) ) ) );
$details          = $answer['cetech_details']['details'];
$check( 'a code of a list never reaches the customer', array( $details->warranty['text'], $details->works_on['text'] ), array( '6 months', 'Wood, Metal' ) );
$api( 'PUT', "/$pim", array( 'cetech_details' => array( 'source' => 'pim', 'details' => array( $rows[0], array( 'code' => 'warranty', 'name' => 'Warranty', 'value' => 'none', 'text' => 'None' ), array( 'code' => 'warranty_by', 'name' => 'Who gives it', 'value' => 'seller', 'text' => 'We, the seller' ) ) ) ) );
$check( 'no warranty is no line for customers', get_post_meta( $pim, 'cetech_warranty', true ) . ( isset( $page( $pim )['cetech_warranty'] ) ? ' shown' : '' ), 'none' );
list( , $answer ) = $api( 'PUT', "/$pim", array( 'cetech_details' => array( 'source' => 'pim', 'details' => array( $rows[0] ) ) ) );
$check( 'what the PIM no longer says goes', array_keys( (array) $answer['cetech_details']['details'] ), array( 'coverage', 'storage' ) );
$check( 'its features too', $answer['cetech_details']['features'], array() );

// WooCommerce's own export and import.
require_once WC_ABSPATH . 'includes/export/class-wc-product-csv-exporter.php';
require_once WC_ABSPATH . 'includes/import/class-wc-product-csv-importer.php';
$file = wp_tempnam( 'check' ) . '.csv';
$csv  = static function ( $rows ) use ( $file ) {
	$out = fopen( $file, 'w' );
	foreach ( $rows as $row ) {
		fputcsv( $out, $row, ',', '"', '' );
	}
	fclose( $out );
	$map = array( 'ID' => 'id', 'Name' => 'name' );
	foreach ( $rows[0] as $name ) {
		$map[ $name ] = isset( $map[ $name ] ) ? $map[ $name ] : 'meta:' . substr( $name, 6 );
	}
	return ( new WC_Product_CSV_Importer( $file, array( 'parse' => true, 'update_existing' => true, 'mapping' => $map ) ) )->import();
};
$head   = array( 'ID', 'Name', 'Meta: cetech_net_weight_each', 'Meta: cetech_material', 'Meta: cetech_features', 'Meta: cetech_more' );
$result = $csv( array( $head, array( $id, 'Check drill', '1.4 kg', 'Steel, plastic', "One\nTwo", "Handle: soft\nCase: hard" ) ) );
wp_cache_flush();
$check( 'the import takes details', array( count( $result['updated'] ), get_post_meta( $id, 'cetech_net_weight_each', true ), get_post_meta( $id, 'cetech_net_weight_each_unit', true ), get_post_meta( $id, 'cetech_material', true ), cetech_pd_more( $id )[1] ), array( 1, '1.4', 'Kg', 'steel,plastic', array( 'name' => 'Case', 'value' => 'hard' ) ) );
$check( 'and leaves the others', get_post_meta( $id, 'cetech_torque', true ), '50' );
$csv( array( $head, array( $id, 'Check drill', '', '-', '', '' ) ) );
wp_cache_flush();
$check( 'an empty cell leaves a detail, a dash takes it away', array( get_post_meta( $id, 'cetech_net_weight_each', true ), get_post_meta( $id, 'cetech_material', true ), get_post_meta( $id, 'cetech_features', true ), count( cetech_pd_more( $id ) ) ), array( '1.4', '', "One\nTwo", 2 ) );
$result = $csv( array( $head, array( $id, 'Check drill', 'heavy', '', '', '' ) ) );
wp_cache_flush();
$check( 'a row with a wrong value is refused with the reason', $result['failed'] ? 0 === strpos( $result['failed'][0]->get_error_message(), 'Weight of the product' ) : false );
$check( 'and changes nothing', get_post_meta( $id, 'cetech_net_weight_each', true ), '1.4' );
unlink( $file );

// Kinds from categories, by Google's names.
$term = static function ( $name, $parent = 0 ) {
	$term = wp_insert_term( $name, 'product_cat', array( 'parent' => $parent ) );
	return is_wp_error( $term ) ? array( (int) $term->get_error_data(), false ) : array( $term['term_id'], true );
};
$hardware = $term( 'Hardware' );
$tools    = $term( 'Tools', $hardware[0] );
$ladders  = $term( 'Ladders & Scaffolding', $tools[0] );
$own_name = $term( 'Our best ladders', $ladders[0] );
$check( 'a category stands for a kind by its name', cetech_pd_kind_of_categories( array( $ladders[0] ) ), 'ladders_lifting' );
$check( 'a category of the shop\'s own under it too', cetech_pd_kind_of_categories( array( $own_name[0], $hardware[0] ) ), 'ladders_lifting' );
update_term_meta( $own_name[0], 'cetech_kind', 'furniture' );
cetech_pd_forget_categories();
$check( 'unless a person says otherwise', cetech_pd_kind_of_categories( array( $own_name[0] ) ), 'furniture' );
foreach ( array( $own_name, $ladders, $tools, $hardware ) as $one ) {
	if ( $one[1] ) {
		wp_delete_term( $one[0], 'product_cat' );
	}
}

// The store app sends every detail as an attribute too: what another section says is not said again here.
$twice = new WC_Product_Simple();
$rows  = array();
foreach ( array( 'Works on' => 'Wood', 'Touch dry after, in minutes' => '60', 'Our own line' => 'Stays' ) as $name => $value ) {
	$row = new WC_Product_Attribute();
	$row->set_name( $name );
	$row->set_options( array( $value ) );
	$row->set_visible( true );
	$rows[] = $row;
}
$twice->set_attributes( $rows );
$html = cetech_pd_html_specifications( $twice, array(), array( 'works on', cetech_pd_same( 'Touch dry after' ) ) );
$check( 'an attribute that another section says already is not repeated', array( strpos( $html, 'Works on' ), strpos( $html, 'Touch dry' ), false !== strpos( $html, 'Our own line' ) ), array( false, false, true ) );

// What search engines read, from pages asked for as a visitor.
foreach ( $made as $one ) {
	$answer = wp_remote_get( get_permalink( $one ), array( 'sslverify' => false, 'timeout' => 30 ) );
	$body   = is_wp_error( $answer ) ? $answer->get_error_message() : wp_remote_retrieve_body( $answer );
	preg_match_all( '~<script[^>]*ld\+json[^>]*>(.*?)</script>~s', $body, $found );
	$products = array();
	foreach ( $found[1] as $json ) {
		$json = json_decode( $json, true );
		foreach ( isset( $json['@graph'] ) ? $json['@graph'] : array( $json ) as $entity ) {
			if ( in_array( 'Product', (array) ( $entity['@type'] ?? '' ), true ) ) {
				$products[] = $entity;
			}
		}
	}
	$check( "page of $one: at most one product is described", count( $products ) < 2 );
	if ( $one === $id ) {
		$text = wp_strip_all_tags( $body );
		foreach ( array( 'Key features', 'Specifications', 'Compatibility', "What's in the box", 'Downloads and manuals' ) as $title ) {
			$check( "the page has: $title", false !== strpos( html_entity_decode( $body, ENT_QUOTES ), $title ) );
		}
		$check( 'the shop\'s older torque gives way to the checked one', array( substr_count( $text, '50 Nm' ) > 0, substr_count( $text, '48 Nm' ) ), array( true, 0 ) );
		$check( 'no script address and no tags of a value on the page', array( strpos( $body, 'javascript:alert' ), strpos( $body, '<b>20 V' ) ), array( false, false ) );
		$check( 'the empty sections are not there', strpos( $body, 'Safety' ), false );
		if ( $products ) {
			$check( 'search engines get the specifications', in_array( '50 Nm', wp_list_pluck( $products[0]['additionalProperty'] ?? array(), 'value' ), true ) );
			$check( 'and the model', $products[0]['model'] ?? '', 'PX "20" \\D' );
		}
	}
}

foreach ( $made as $one ) {
	wp_delete_post( $one, true );
}
echo $failed ? "$failed WRONG\n" : "All good.\n";
