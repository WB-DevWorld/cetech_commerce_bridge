<?php
/**
 * The fields on the product's page in the admin, made with Secure Custom Fields (or Advanced Custom Fields).
 *
 * Two groups: "Product details" holds what the kind of product asks for, "More about this product" what any
 * product can have. Only the group of the kind in view is made, so that a page does not carry 158 forms. A
 * shop can add groups of its own beside them in the plugin's own screens, also for one kind of product
 * (location rule: Post Taxonomy, Kind of product).
 */

defined( 'ABSPATH' ) || exit;

add_action( 'init', 'cetech_pd_register_fields', 30 );
add_filter( 'acf/prepare_field', 'cetech_pd_prepare_field' );
add_filter( 'acf/load_value', 'cetech_pd_load_value', 20, 3 );
add_filter( 'acf/update_value', 'cetech_pd_update_value', 5, 3 );
add_action( 'acf/save_post', 'cetech_pd_drop_empty', 40 );
add_filter( 'acf/input/meta_box_priority', 'cetech_pd_below_product_data', 10, 2 );
add_filter( 'acf/validate_value', 'cetech_pd_validate_value', 20, 4 );

/** Whether one of the two field plugins is there. */
function cetech_pd_has_fields() {
	return function_exists( 'acf_add_local_field_group' );
}

/**
 * The product and kind that this request of the admin is about: what is chosen on the form counts before
 * what is saved, so that the fields follow the choice at once.
 *
 * @return array array( product number, kind )
 */
function cetech_pd_in_view() {
	// phpcs:disable WordPress.Security.NonceVerification -- only chooses which fields exist; saving is checked by WordPress and the field plugin.
	$id = 0;
	foreach ( array( 'post_ID', 'post_id', 'post' ) as $name ) {
		if ( ! $id && isset( $_REQUEST[ $name ] ) && is_scalar( $_REQUEST[ $name ] ) ) {
			$id = absint( $_REQUEST[ $name ] );
		}
	}
	$chosen = array();
	foreach ( array( 'tax_input', 'post_terms' ) as $name ) {
		if ( isset( $_REQUEST[ $name ] ) && is_array( $_REQUEST[ $name ] ) ) {
			$chosen = wp_unslash( $_REQUEST[ $name ] ); // phpcs:ignore WordPress.Security.ValidatedSanitizedInput -- numbers only, below.
		}
	}
	// phpcs:enable
	$numbers = static function ( $taxonomy ) use ( $chosen ) {
		return isset( $chosen[ $taxonomy ] ) ? array_values( array_filter( array_map( 'absint', array_filter( (array) $chosen[ $taxonomy ], 'is_scalar' ) ) ) ) : null;
	};
	$kind = $numbers( CETECH_PD_KIND );
	if ( null === $kind ) {
		return array( $id, $id ? cetech_pd_kind_of( $id ) : 'general' );
	}
	$term = $kind ? get_term( $kind[0], CETECH_PD_KIND ) : null;
	if ( $term instanceof WP_Term ) {
		return array( $id, $term->slug );
	}
	$categories = $numbers( 'product_cat' );
	return array( $id, cetech_pd_kind_of_categories( null === $categories && $id ? wc_get_product_term_ids( $id, 'product_cat' ) : (array) $categories ) );
}

/** Makes the field groups, only in the admin. */
function cetech_pd_register_fields() {
	if ( ! is_admin() || ! cetech_pd_has_fields() || ! class_exists( 'WooCommerce' ) ) {
		return;
	}
	list( $id, $code ) = cetech_pd_in_view();
	$kind              = cetech_pd_kind( $code ) ? cetech_pd_kind( $code ) : cetech_pd_kind( 'general' );
	$place             = array( array( array( 'param' => 'post_type', 'operator' => '==', 'value' => 'product' ) ) );
	$filled            = $id && 'product' === get_post_type( $id ) ? array_keys( cetech_pd_details_of( $id ) ) : array();
	acf_add_local_field_group(
		array(
			'key'        => "group_cetech_kind_$code",
			/* translators: %s: name of a kind of product */
			'title'      => sprintf( __( 'Product details: %s', 'cetech-product-details' ), $kind['name'] ),
			'fields'     => cetech_pd_kind_fields( $code, $kind, $filled ),
			'location'   => $place,
			'menu_order' => 1,
			'position'   => 'normal',
			'label_placement' => 'top',
		)
	);
	acf_add_local_field_group(
		array(
			'key'        => 'group_cetech_more',
			'title'      => __( 'More about this product', 'cetech-product-details' ),
			'fields'     => cetech_pd_general_fields( $kind ),
			'location'   => $place,
			'menu_order' => 2,
			'position'   => 'normal',
		)
	);
}

/** The fields a kind asks for, under the headings of the dictionary, then what else is filled in already. */
function cetech_pd_kind_fields( $code, $kind, $filled ) {
	$lists  = cetech_pd_dictionary();
	$asked  = array_merge( $kind['must'], $kind['good'] );
	$fields = array(
		array(
			'key'       => "field_cetech_about_$code",
			'name'      => '', // ACF Multilingual reads it of every field.
			'type'      => 'message',
			'label'     => '',
			'message'   => trim(
				__( 'Fill in only what you know from the product, its packing or the maker. What is left empty is not shown to customers. Weight, size for delivery, brand and barcode have their own places under Product data.', 'cetech-product-details' )
				. ' ' . ( 'general' === $code ? __( 'Choose the kind of product at the side to be asked the right details.', 'cetech-product-details' ) : '' )
			),
			'new_lines' => '',
			'esc_html'  => 1,
		),
	);
	$put    = static function ( $codes, $heading, $key ) use ( &$fields, $kind ) {
		if ( ! $codes ) {
			return;
		}
		$fields[] = array(
			'key'          => "field_cetech_heading_$key",
			'name'         => '',
			'type'         => 'accordion',
			'label'        => $heading,
			'open'         => 1,
			'multi_expand' => 1,
		);
		foreach ( $codes as $one ) {
			foreach ( cetech_pd_field( $one, in_array( $one, $kind['must'], true ) ) as $field ) {
				$fields[] = $field;
			}
		}
	};
	foreach ( $lists['groups'] as $group => $name ) {
		$codes = array();
		foreach ( $lists['details'] as $one => $detail ) {
			if ( $detail['group'] === $group && in_array( $one, $asked, true ) ) {
				$codes[] = $one;
			}
		}
		$put( $codes, $name, $group );
	}
	$known = array_filter( $filled, 'cetech_pd_detail' );
	$used  = array_diff( $kind['used'], $asked );
	$put( array_values( array_diff( $used, $known ) ), __( 'Only for goods that are not new', 'cetech-product-details' ), 'used' );
	$put( array_values( array_diff( $known, $asked ) ), __( 'Also filled in', 'cetech-product-details' ), 'also' );
	return $fields;
}

/** One detail as a field, or as two where a unit belongs to it. */
function cetech_pd_field( $code, $must ) {
	$detail = cetech_pd_detail( $code );
	$stop   = $must && 'yes' === get_option( 'cetech_pd_stop', 'no' );
	$field  = array(
		'key'          => "field_cetech_$code",
		'name'         => "cetech_$code",
		'label'        => $detail['name'] . ( $must && ! $stop ? ' ' . __( '(needed)', 'cetech-product-details' ) : '' ),
		'instructions' => $detail['help'],
		'required'     => $stop ? 1 : 0,
		'type'         => 'text',
		'wrapper'      => array( 'width' => '50' ),
	);
	if ( 'warranty' === $code ) {
		$field['instructions'] .= ' ' . __( 'Customers see it once Who gives the warranty is chosen too.', 'cetech-product-details' );
	}
	switch ( $detail['type'] ) {
		case 'Select':
		case 'Boolean':
			$field['type']       = 'select';
			$field['allow_null'] = 1;
			$field['choices']    = $detail['options'] ? $detail['options'] : array(
				'yes' => __( 'Yes', 'cetech-product-details' ),
				'no'  => __( 'No', 'cetech-product-details' ),
			);
			$field['ui']         = count( $field['choices'] ) > 12 ? 1 : 0;
			break;
		case 'Multi Select':
			$field += array(
				'choices'  => $detail['options'],
				'multiple' => 1,
				'ui'       => 1,
			);
			$field['type'] = 'select';
			break;
		case 'Integer':
		case 'Decimal':
			$field['type'] = 'number';
			$field['step'] = 'Integer' === $detail['type'] ? 1 : 'any';
			break;
		case 'Long Text':
			$field['type']    = 'textarea';
			$field['rows']    = 4;
			$field['wrapper'] = array( 'width' => '100' );
			break;
		case 'Measurement':
			$one              = 1 === count( $detail['units'] );
			$field['type']    = 'number';
			$field['step']    = 'any';
			$field['wrapper'] = array( 'width' => '30' );
			$words            = cetech_pd_unit_words();
			$units            = array();
			foreach ( $detail['units'] as $unit ) {
				$units[ $unit ] = isset( $words[ $unit ] ) ? "$unit ({$words[ $unit ][0]})" : $unit;
			}
			return array(
				$field,
				array(
					'key'        => "field_cetech_{$code}_unit",
					'name'       => "cetech_{$code}_unit",
					'label'      => __( 'Unit', 'cetech-product-details' ),
					'type'       => 'select',
					'choices'    => $units,
					'allow_null' => $one ? 0 : 1,
					'wrapper'    => array( 'width' => '20' ),
				),
			);
	}
	return array( $field );
}

/** The fields every product can have. */
function cetech_pd_general_fields( $kind ) {
	$papers = array_filter( array_map( static function ( $paper ) { return is_string( $paper ) ? str_replace( '_', ' ', $paper ) : ''; }, (array) $kind['documents'] ) );
	return array(
		array(
			'key'          => 'field_cetech_features',
			'name'         => 'cetech_features',
			'label'        => __( 'Key features', 'cetech-product-details' ),
			'instructions' => __( 'One short point on each line, the most important first. Five to seven are enough.', 'cetech-product-details' ),
			'type'         => 'textarea',
			'rows'         => 6,
		),
		array(
			'key'          => 'field_cetech_model',
			'name'         => 'cetech_model',
			'label'        => __( 'Model', 'cetech-product-details' ),
			'instructions' => __( "The maker's model name or number, as it stands on the product.", 'cetech-product-details' ),
			'type'         => 'text',
			'wrapper'      => array( 'width' => '50' ),
		),
		array(
			'key'          => 'field_cetech_more',
			'name'         => 'cetech_more',
			'label'        => __( 'Further specifications', 'cetech-product-details' ),
			'instructions' => __( 'For anything the fields above do not ask for.', 'cetech-product-details' ),
			'type'         => 'repeater',
			'layout'       => 'table',
			'button_label' => __( 'Add a specification', 'cetech-product-details' ),
			'sub_fields'   => array(
				array(
					'key'         => 'field_cetech_more_name',
					'name'        => 'name',
					'label'       => __( 'Name', 'cetech-product-details' ),
					'type'        => 'text',
					'required'    => 1,
					'placeholder' => __( 'Blade thickness', 'cetech-product-details' ),
				),
				array(
					'key'         => 'field_cetech_more_value',
					'name'        => 'value',
					'label'       => __( 'Value', 'cetech-product-details' ),
					'type'        => 'text',
					'required'    => 1,
					'placeholder' => __( '1.6 mm', 'cetech-product-details' ),
				),
			),
		),
		array(
			'key'          => 'field_cetech_files',
			'name'         => 'cetech_files',
			'label'        => __( 'Manuals and downloads', 'cetech-product-details' ),
			/* translators: %s: list of papers */
			'instructions' => __( 'A file from the media library, or a web address.', 'cetech-product-details' ) . ( $papers ? ' ' . sprintf( __( 'Useful for this kind: %s.', 'cetech-product-details' ), implode( ', ', $papers ) ) : '' ),
			'type'         => 'repeater',
			'layout'       => 'table',
			'button_label' => __( 'Add a file', 'cetech-product-details' ),
			'sub_fields'   => array(
				array(
					'key'         => 'field_cetech_files_title',
					'name'        => 'title',
					'label'       => __( 'Title', 'cetech-product-details' ),
					'type'        => 'text',
					'required'    => 1,
					'placeholder' => __( 'User manual', 'cetech-product-details' ),
				),
				array(
					'key'           => 'field_cetech_files_file',
					'name'          => 'file',
					'label'         => __( 'File', 'cetech-product-details' ),
					'type'          => 'file',
					'return_format' => 'id',
					'mime_types'    => 'pdf,doc,docx,xls,xlsx,zip,jpg,jpeg,png,webp',
				),
				array(
					'key'   => 'field_cetech_files_link',
					'name'  => 'link',
					'label' => __( 'or web address', 'cetech-product-details' ),
					'type'  => 'url',
				),
			),
		),
		array(
			'key'          => 'field_cetech_videos',
			'name'         => 'cetech_videos',
			'label'        => __( 'Videos', 'cetech-product-details' ),
			'instructions' => __( 'Web addresses from YouTube or Vimeo, or of an mp4 file, one on each line.', 'cetech-product-details' ),
			'type'         => 'textarea',
			'rows'         => 2,
			'wrapper'      => array( 'width' => '50' ),
		),
		array(
			'key'           => 'field_cetech_diagrams',
			'name'          => 'cetech_diagrams',
			'label'         => __( 'Diagrams and drawings', 'cetech-product-details' ),
			'instructions'  => __( 'Pictures that explain, such as sizes or how it is put together. Photos of the product belong in the Product gallery.', 'cetech-product-details' ),
			'type'          => 'gallery',
			'return_format' => 'id',
			'preview_size'  => 'thumbnail',
			'library'       => 'all',
			'wrapper'       => array( 'width' => '50' ),
		),
	);
}

/** What the PIM sent is shown and not typed here: the next sending would replace it. */
function cetech_pd_prepare_field( $field ) {
	if ( ! is_array( $field ) || empty( $field['_name'] ) || 0 !== strpos( $field['_name'], 'cetech_' ) ) {
		return $field;
	}
	global $post;
	$id = $post instanceof WP_Post && 'product' === $post->post_type ? $post->ID : cetech_pd_in_view()[0];
	if ( ! $id ) {
		return $field;
	}
	$pim  = cetech_pd_from_pim( $id );
	$name = $field['_name'];
	$unit = '_unit' === substr( $name, -5 ) ? substr( $name, 7, -5 ) : '';
	if ( $unit && isset( $pim['rows'][ $unit ] ) ) {
		return false;
	}
	$code = cetech_pd_code_of( $name );
	$own  = $code && isset( $pim['rows'][ $code ] ) ? cetech_pd_details_of( $id ) : array();
	if ( isset( $own[ $code ] ) ) {
		$text = $own[ $code ]['text'];
	} elseif ( ( 'cetech_features' === $name && $pim['features'] ) || ( 'cetech_model' === $name && $pim['model'] ) ) {
		$text = get_post_meta( $id, $name, true );
	} else {
		return $field;
	}
	$field['type']         = 'message';
	$field['message']      = $text;
	$field['new_lines']    = 'br';
	$field['esc_html']     = 1;
	$field['required']     = 0;
	$field['label']        = str_replace( ' ' . __( '(needed)', 'cetech-product-details' ), '', $field['label'] );
	$field['instructions'] = __( 'From the PIM. Change it there.', 'cetech-product-details' );
	return $field;
}

/** Shows what an import brought as lines or with commas in the form's own way. */
function cetech_pd_load_value( $value, $post_id, $field ) {
	$name = isset( $field['name'] ) ? $field['name'] : '';
	if ( 0 !== strpos( $name, 'cetech_' ) || ! is_numeric( $post_id ) ) {
		return $value;
	}
	if ( 'cetech_diagrams' === $name ) {
		return cetech_pd_diagrams( $post_id );
	}
	if ( in_array( $name, array( 'cetech_more', 'cetech_files' ), true ) && ! is_numeric( get_post_meta( $post_id, $name, true ) ) ) {
		$rows = array();
		foreach ( 'cetech_more' === $name ? cetech_pd_more( $post_id ) : cetech_pd_rows( $post_id, 'cetech_files', array( 'title', 'link', 'file' ), '|' ) as $row ) {
			$one = array();
			foreach ( $row as $part => $said ) {
				$one[ "field_{$name}_$part" ] = $said;
			}
			$rows[] = $one;
		}
		return $rows ? $rows : $value;
	}
	$detail = cetech_pd_code_of( $name ) ? cetech_pd_detail( cetech_pd_code_of( $name ) ) : null;
	return $detail && 'Multi Select' === $detail['type'] ? cetech_pd_list( implode( ',', (array) maybe_unserialize( $value ) ) ) : $value;
}

/** Keeps a value the same way whoever fills it in: several choices with commas between them. */
function cetech_pd_update_value( $value, $post_id, $field ) {
	$name = isset( $field['name'] ) ? $field['name'] : '';
	if ( 'cetech_diagrams' === $name ) {
		return implode( ',', array_filter( array_map( 'absint', cetech_pd_list( $value ) ) ) );
	}
	$code = cetech_pd_code_of( $name );
	if ( ! $code || ! is_numeric( $post_id ) ) {
		return $value;
	}
	// The unit is on the form beside the number and is checked with it; here only the number is kept.
	$detail = cetech_pd_detail( $code );
	if ( 'Measurement' === $detail['type'] ) {
		return cetech_pd_number( $value );
	}
	$clean = cetech_pd_clean( $code, wp_unslash( $value ) );
	return is_wp_error( $clean ) ? $value : wp_slash( $clean[0] );
}

/** Tells whoever types what is wrong, beside the field. */
function cetech_pd_validate_value( $valid, $value, $field, $input ) {
	if ( true !== $valid || '' === $value || null === $value || array() === $value ) {
		return $valid;
	}
	$name = isset( $field['name'] ) ? $field['name'] : '';
	if ( 'cetech_videos' === $name ) {
		foreach ( cetech_pd_lines( $value ) as $line ) {
			if ( ! cetech_pd_is_video( $line ) ) {
				/* translators: %s: what was typed */
				return sprintf( __( 'This is no address of a video from YouTube, Vimeo or an mp4 file: %s', 'cetech-product-details' ), $line );
			}
		}
		return $valid;
	}
	$code = cetech_pd_code_of( $name );
	if ( ! $code ) {
		return $valid;
	}
	$unit = '';
	if ( 'Measurement' === cetech_pd_detail( $code )['type'] ) {
		$typed = isset( $_POST['acf'][ "field_cetech_{$code}_unit" ] ) ? sanitize_text_field( wp_unslash( $_POST['acf'][ "field_cetech_{$code}_unit" ] ) ) : ''; // phpcs:ignore WordPress.Security.NonceVerification -- checked by the field plugin.
		if ( '' === $typed ) {
			return __( 'Choose the unit too.', 'cetech-product-details' );
		}
		$unit = $typed;
	}
	$clean = cetech_pd_clean( $code, wp_unslash( $value ), $unit );
	return is_wp_error( $clean ) ? $clean->get_error_message() : $valid;
}

/** The field plugin writes two rows for every field left empty. For thousands of products those go again. */
function cetech_pd_drop_empty( $post_id ) {
	if ( ! is_numeric( $post_id ) || 'product' !== get_post_type( $post_id ) ) {
		return;
	}
	foreach ( (array) get_post_meta( $post_id ) as $name => $values ) {
		if ( 0 === strpos( $name, 'cetech_' ) && array( '' ) === $values ) {
			delete_post_meta( $post_id, $name );
			delete_post_meta( $post_id, "_$name" );
		}
	}
}

/** Name, price and stock first, as staff know the page; our groups come after WooCommerce's own box. */
function cetech_pd_below_product_data( $priority, $group ) {
	return isset( $group['key'] ) && 0 === strpos( $group['key'], 'group_cetech_' ) ? 'default' : $priority;
}
