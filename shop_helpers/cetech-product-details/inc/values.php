<?php
/**
 * The details of a product: which there are, how a value is checked and kept, and how it reads.
 */

defined( 'ABSPATH' ) || exit;

/** The PIM's dictionary: groups and details by code. */
function cetech_pd_dictionary() {
	static $lists = null;
	if ( null === $lists ) {
		$lists = require CETECH_PD_DIR . '/data/dictionary.php';
	}
	return $lists;
}

/** One detail of the dictionary, or null. */
function cetech_pd_detail( $code ) {
	$lists = cetech_pd_dictionary();
	return isset( $lists['details'][ $code ] ) ? $lists['details'][ $code ] : null;
}

/** The detail's code of a field's name, or '' for any other field. */
function cetech_pd_code_of( $name ) {
	$code = 0 === strpos( (string) $name, 'cetech_' ) ? substr( $name, 7 ) : '';
	return $code && cetech_pd_detail( $code ) ? $code : '';
}

/** How people write a unit, by the PIM's name for it. The first is how a customer reads it. */
function cetech_pd_unit_words() {
	return array(
		'Millimeter'          => array( 'mm', 'millimeters', 'millimetre', 'millimetres' ),
		'Centimeter'          => array( 'cm', 'centimeters', 'centimetre', 'centimetres' ),
		'Meter'               => array( 'm', 'meters', 'metre', 'metres' ),
		'Micrometer'          => array( 'µm', 'μm', 'um', 'micron', 'microns' ),
		'Kilometer'           => array( 'km', 'kilometers', 'kilometre', 'kilometres' ),
		'Kilometer/Hour'      => array( 'km/h', 'kmh', 'kph' ),
		'Mile'                => array( 'miles', 'mi' ),
		'Inch'                => array( 'inches', 'in', '"', '″', '”' ),
		'Foot'                => array( 'ft', 'feet' ),
		'Yard'                => array( 'yards', 'yd' ),
		'Gram'                => array( 'g', 'grams' ),
		'Milligram'           => array( 'mg', 'milligrams' ),
		'Kg'                  => array( 'kg', 'kgs', 'kilo', 'kilogram', 'kilograms' ),
		'Tonne'               => array( 'tonnes', 't', 'ton', 'tons' ),
		'Pound'               => array( 'lb', 'lbs', 'pounds' ),
		'Ounce'               => array( 'oz', 'ounces' ),
		'Millilitre'          => array( 'ml', 'milliliter', 'milliliters', 'millilitres' ),
		'Centilitre'          => array( 'cl', 'centiliter', 'centilitres' ),
		'Litre'               => array( 'litres', 'l', 'liter', 'liters', 'ltr', 'ltrs' ),
		'Gallon Liquid (US)'  => array( 'US gallons', 'gallon', 'gallons', 'gal' ),
		'Cubic Foot'          => array( 'cubic feet', 'cu ft' ),
		'Watt'                => array( 'W', 'watts' ),
		'Kilowatt'            => array( 'kW', 'kilowatts' ),
		'Horsepower'          => array( 'HP', 'horse power' ),
		'Volt-Ampere'         => array( 'VA', 'volt ampere' ),
		'Watt-Hour'           => array( 'Wh', 'watt hours' ),
		'Kilowatt-Hour'       => array( 'kWh', 'kilowatt hours' ),
		'Joule'               => array( 'J', 'joules' ),
		'Bar'                 => array( 'bar', 'bars' ),
		'Kilopascal'          => array( 'kPa', 'kilopascals' ),
	);
}

/** The PIM's name for a unit somebody wrote, among those the detail allows, or ''. */
function cetech_pd_unit( $said, $allowed ) {
	$said  = strtolower( trim( (string) $said, " \t." ) );
	$words = cetech_pd_unit_words();
	foreach ( $allowed as $unit ) {
		$known = array_map( 'strtolower', array_merge( array( $unit ), isset( $words[ $unit ] ) ? $words[ $unit ] : array() ) );
		if ( in_array( $said, $known, true ) ) {
			return $unit;
		}
	}
	return '';
}

/** A list somebody gave as a list, or as text with commas or upright strokes. */
function cetech_pd_list( $value ) {
	$value = is_array( $value ) ? $value : preg_split( '/[,|]/', (string) $value );
	return array_values( array_filter( array_map( static function ( $one ) { return is_scalar( $one ) ? trim( (string) $one ) : ''; }, $value ), 'strlen' ) );
}

/** Text as lines, without empty ones. */
function cetech_pd_lines( $text ) {
	$text = is_array( $text ) ? implode( "\n", array_filter( $text, 'is_scalar' ) ) : (string) $text;
	return array_values( array_filter( array_map( 'trim', preg_split( '/\r\n|\r|\n/', $text ) ), 'strlen' ) );
}

/**
 * Checks what somebody gave for a detail, and gives it as it is kept.
 *
 * @param string $code  The detail's code.
 * @param mixed  $value A code or the words of a choice, a number, "120 cm", array( value, unit ), or text. Empty takes it away.
 * @param string $unit  The unit, where it comes apart from the number.
 * @return array|WP_Error array( value, unit ), both text; the value is '' when there is none.
 */
function cetech_pd_clean( $code, $value, $unit = '' ) {
	$detail = cetech_pd_detail( $code );
	if ( ! $detail ) {
		/* translators: %s: code of a detail */
		return new WP_Error( 'cetech_unknown_detail', sprintf( __( 'There is no product detail with the code %s.', 'cetech-product-details' ), $code ) );
	}
	if ( is_array( $value ) && array_key_exists( 'value', $value ) ) {
		$unit  = isset( $value['unit'] ) && is_scalar( $value['unit'] ) ? (string) $value['unit'] : $unit;
		$value = $value['value'];
	}
	if ( is_bool( $value ) ) {
		$value = $value ? 'yes' : 'no';
	}
	if ( null === $value || array() === $value || ( is_scalar( $value ) && '' === trim( (string) $value ) ) ) {
		return array( '', '' );
	}
	$wrong = static function ( $why ) use ( $detail, $value ) {
		$said = is_scalar( $value ) ? (string) $value : wp_json_encode( $value );
		/* translators: 1: name of a detail, 2: what was given, 3: what is wrong with it */
		return new WP_Error( 'cetech_bad_detail', sprintf( __( '%1$s: "%2$s" cannot be kept. %3$s', 'cetech-product-details' ), $detail['name'], $said, $why ) );
	};
	switch ( $detail['type'] ) {
		case 'Select':
		case 'Multi Select':
			$given = 'Select' === $detail['type'] ? ( is_array( $value ) ? $value : array( $value ) ) : null;
			if ( null === $given ) {
				// The words of a choice may hold a comma themselves, so the whole is looked for first.
				$given = is_scalar( $value ) && cetech_pd_option( $detail, $value ) ? array( $value ) : cetech_pd_list( $value );
			}
			$found = array();
			foreach ( $given as $one ) {
				$option = is_scalar( $one ) ? cetech_pd_option( $detail, $one ) : '';
				if ( '' === $option ) {
					/* translators: %s: the choices there are */
					return $wrong( sprintf( __( 'Choose from: %s.', 'cetech-product-details' ), implode( '; ', $detail['options'] ) ) );
				}
				$found[] = $option;
			}
			if ( 'Select' === $detail['type'] && count( $found ) > 1 ) {
				return $wrong( __( 'Only one choice is possible.', 'cetech-product-details' ) );
			}
			return array( implode( ',', array_unique( $found ) ), '' );
		case 'Boolean':
			$said = is_scalar( $value ) ? strtolower( trim( (string) $value ) ) : '';
			if ( in_array( $said, array( 'yes', 'true', '1' ), true ) ) {
				return array( 'yes', '' );
			}
			if ( in_array( $said, array( 'no', 'false', '0' ), true ) ) {
				return array( 'no', '' );
			}
			return $wrong( __( 'Write yes or no.', 'cetech-product-details' ) );
		case 'Integer':
		case 'Decimal':
			$number = cetech_pd_number( $value );
			if ( '' === $number || ( 'Integer' === $detail['type'] && false !== strpos( $number, '.' ) ) ) {
				return $wrong( 'Integer' === $detail['type'] ? __( 'Write a whole number without a unit.', 'cetech-product-details' ) : __( 'Write a number without a unit.', 'cetech-product-details' ) );
			}
			return array( $number, '' );
		case 'Measurement':
			$said   = is_scalar( $value ) ? trim( (string) $value ) : '';
			$number = $said;
			if ( preg_match( '/^([0-9][0-9.,]*)\s*([^\d\s.,].*)$/u', $said, $parts ) ) {
				$number = $parts[1];
				$unit   = $parts[2];
			}
			$number = cetech_pd_number( $number );
			$known  = '' === trim( (string) $unit ) && 1 === count( $detail['units'] ) ? $detail['units'][0] : cetech_pd_unit( $unit, $detail['units'] );
			if ( '' === $number || '' === $known ) {
				/* translators: %s: the units there are */
				return $wrong( sprintf( __( 'Write a number and one of these units: %s.', 'cetech-product-details' ), implode( ', ', $detail['units'] ) ) );
			}
			return array( $number, $known );
		case 'Long Text':
			return is_scalar( $value ) || is_array( $value ) ? array( sanitize_textarea_field( implode( "\n", cetech_pd_lines( $value ) ) ), '' ) : $wrong( '' );
		default:
			return is_scalar( $value ) ? array( sanitize_text_field( (string) $value ), '' ) : $wrong( __( 'Write one line of text.', 'cetech-product-details' ) );
	}
}

/** The code of a choice given by its code or its words, or ''. */
function cetech_pd_option( $detail, $said ) {
	$said = strtolower( trim( (string) $said ) );
	foreach ( $detail['options'] as $code => $label ) {
		if ( strtolower( (string) $code ) === $said || strtolower( $label ) === $said ) {
			return (string) $code;
		}
	}
	return '';
}

/** A number as it is kept, "1,500" as 1500 and "2.50" as 2.5; '' for what is none. A minus is allowed. */
function cetech_pd_number( $value ) {
	$text = is_scalar( $value ) ? trim( (string) $value ) : '';
	if ( preg_match( '/^-?\d{1,3}(,\d{3})+(\.\d+)?$/', $text ) ) {
		$text = str_replace( ',', '', $text );
	}
	if ( ! preg_match( '/^-?\d{1,12}(\.\d{1,6})?$/', $text ) ) {
		return '';
	}
	return false === strpos( $text, '.' ) ? $text : rtrim( rtrim( $text, '0' ), '.' );
}

/**
 * A detail for the customer: "Torque in Nm" and 50 read as "Torque" and "50 Nm". The PIM's names tell staff
 * what to type; a specification reads better with the unit at the number.
 */
function cetech_pd_said( $name, $text, $type ) {
	if ( ! in_array( $type, array( 'Integer', 'Decimal' ), true ) || ! preg_match( '/^(.+?),? in (volts|amps|watts|lumens|litres a minute|turns a minute|BTU an hour|degrees Celsius|percent|minutes|months|hours|kA|Ah|mAh|Nm|cc|dB|mm²|g\/m²)$/u', $name, $parts ) ) {
		return array( $name, $text );
	}
	$short = array(
		'volts'           => ' V',
		'amps'            => ' A',
		'watts'           => ' W',
		'lumens'          => ' lm',
		'turns a minute'  => ' rpm',
		'BTU an hour'     => ' BTU/h',
		'litres a minute' => ' L/min',
		'degrees Celsius' => ' °C',
		'percent'         => '%',
	);
	return array( $parts[1], $text . ( isset( $short[ $parts[2] ] ) ? $short[ $parts[2] ] : ' ' . $parts[2] ) );
}

/** A kept value as a customer reads it. */
function cetech_pd_text( $code, $value, $unit = '' ) {
	$detail = cetech_pd_detail( $code );
	$value  = is_array( $value ) ? implode( ',', $value ) : trim( (string) $value );
	if ( ! $detail || '' === $value ) {
		return $value;
	}
	if ( $detail['options'] ) {
		$words = array();
		foreach ( cetech_pd_list( $value ) as $one ) {
			$words[] = isset( $detail['options'][ $one ] ) ? $detail['options'][ $one ] : $one;
		}
		return implode( ', ', $words );
	}
	if ( 'Boolean' === $detail['type'] ) {
		return in_array( $value, array( 'yes', '1' ), true ) ? __( 'Yes', 'cetech-product-details' ) : __( 'No', 'cetech-product-details' );
	}
	if ( 'Measurement' === $detail['type'] ) {
		$words = cetech_pd_unit_words();
		return trim( $value . ' ' . ( isset( $words[ $unit ] ) ? $words[ $unit ][0] : $unit ) );
	}
	return $value;
}

/** What the PIM sent for a product: array( language, rows by code ), empty when nothing. */
function cetech_pd_from_pim( $product_id ) {
	$sent = json_decode( (string) get_post_meta( $product_id, '_cetech_pim_details', true ), true );
	$rows = array();
	foreach ( is_array( $sent ) && isset( $sent['details'] ) && is_array( $sent['details'] ) ? $sent['details'] : array() as $row ) {
		if ( is_array( $row ) && ! empty( $row['code'] ) ) {
			$rows[ (string) $row['code'] ] = $row;
		}
	}
	return array(
		'language' => is_array( $sent ) && isset( $sent['language'] ) ? (string) $sent['language'] : '',
		'features' => is_array( $sent ) && ! empty( $sent['features'] ),
		'model'    => is_array( $sent ) && ! empty( $sent['model'] ),
		'rows'     => $rows,
	);
}

/**
 * Every detail a product has, in the dictionary's order.
 *
 * @param int $product_id The product.
 * @return array[] code => array( code, name, text, group, group_name, long, value, unit, pim )
 */
function cetech_pd_details_of( $product_id ) {
	$lists = cetech_pd_dictionary();
	$meta  = get_post_meta( $product_id );
	$pim   = cetech_pd_from_pim( $product_id );
	$found = array();
	foreach ( is_array( $meta ) ? $lists['details'] : array() as $code => $detail ) {
		$value = isset( $meta[ "cetech_$code" ][0] ) ? maybe_unserialize( $meta[ "cetech_$code" ][0] ) : '';
		$value = is_array( $value ) ? implode( ',', $value ) : trim( (string) $value );
		if ( '' === $value ) {
			continue;
		}
		$unit           = isset( $meta[ "cetech_{$code}_unit" ][0] ) ? (string) $meta[ "cetech_{$code}_unit" ][0] : '';
		$row            = isset( $pim['rows'][ $code ] ) ? $pim['rows'][ $code ] : null;
		$as_sent        = $row && isset( $row['kept'] ) && $row['kept'] === $value;
		$text           = $as_sent && isset( $row['text'] ) ? (string) $row['text'] : '';
		if ( '' === $text || ( $detail['options'] && str_replace( ' ', '', $text ) === $value ) ) {
			$text = cetech_pd_text( $code, $value, $unit ); // Where the PIM keeps a list's code as plain text, it sends "6_months".
		}
		$said           = cetech_pd_said(
			$as_sent && ! empty( $row['name'] ) ? (string) $row['name'] : $detail['name'],
			$text,
			$detail['type']
		);
		$found[ $code ] = array(
			'code'       => $code,
			// In the words the PIM sent, which may be in another language than the dictionary's.
			'name'       => $said[0],
			'text'       => $said[1],
			'group'      => $detail['group'],
			'group_name' => $as_sent && ! empty( $row['group'] ) ? (string) $row['group'] : $lists['groups'][ $detail['group'] ],
			'long'       => 'Long Text' === $detail['type'],
			'value'      => $value,
			'unit'       => $unit,
			'pim'        => (bool) $row,
		);
	}
	// A detail the PIM has beyond the dictionary, made there for one family, or says in other words than ours.
	foreach ( $pim['rows'] as $code => $row ) {
		if ( empty( $row['kept'] ) && ! empty( $row['name'] ) && isset( $row['text'] ) && '' !== (string) $row['text'] ) {
			$found[ $code ] = array(
				'code'       => $code,
				'name'       => (string) $row['name'],
				'text'       => (string) $row['text'],
				'group'      => 'other',
				'group_name' => empty( $row['group'] ) ? __( 'More details', 'cetech-product-details' ) : (string) $row['group'],
				'long'       => false !== strpos( (string) $row['text'], "\n" ),
				'value'      => (string) $row['text'],
				'unit'       => '',
				'pim'        => true,
			);
		}
	}
	return $found;
}

/**
 * The rows of a repeated field, whether a person filled them in or an import brought them as lines.
 *
 * @param int      $product_id The product.
 * @param string   $name       The field.
 * @param string[] $parts      Its parts, in the order of a line.
 * @param string   $between    What stands between the parts of a line.
 * @return array[]
 */
function cetech_pd_rows( $product_id, $name, $parts, $between ) {
	$kept = get_post_meta( $product_id, $name, true );
	$rows = array();
	if ( is_numeric( $kept ) ) {
		for ( $i = 0; $i < min( 100, (int) $kept ); $i++ ) {
			$row = array();
			foreach ( $parts as $part ) {
				$row[ $part ] = trim( (string) get_post_meta( $product_id, "{$name}_{$i}_{$part}", true ) );
			}
			$rows[] = $row;
		}
	} else {
		foreach ( cetech_pd_lines( $kept ) as $line ) {
			$said   = array_pad( array_map( 'trim', explode( $between, $line, count( $parts ) ) ), count( $parts ), '' );
			$rows[] = array_combine( $parts, $said );
		}
	}
	return array_values( array_filter( $rows, static function ( $row ) { return '' !== implode( '', $row ); } ) );
}

/** Further specifications: array( name, value ) each. */
function cetech_pd_more( $product_id ) {
	return array_values(
		array_filter(
			cetech_pd_rows( $product_id, 'cetech_more', array( 'name', 'value' ), ':' ),
			static function ( $row ) { return '' !== $row['name'] && '' !== $row['value']; }
		)
	);
}

/** Files a customer can open: array( title, url, note ) each, the shop's own first, then the PIM's. */
function cetech_pd_files( $product_id ) {
	$found = array();
	foreach ( cetech_pd_rows( $product_id, 'cetech_files', array( 'title', 'link', 'file' ), '|' ) as $row ) {
		$url  = $row['file'] ? wp_get_attachment_url( (int) $row['file'] ) : $row['link'];
		$note = '';
		if ( $row['file'] && $url ) {
			$path = get_attached_file( (int) $row['file'] );
			$note = strtoupper( pathinfo( (string) wp_parse_url( $url, PHP_URL_PATH ), PATHINFO_EXTENSION ) );
			$note = $path && file_exists( $path ) ? $note . ', ' . size_format( filesize( $path ) ) : $note;
		}
		$url = esc_url_raw( (string) $url, array( 'https', 'http' ) );
		if ( $url ) {
			$found[ $url ] = array(
				'title' => $row['title'] ? $row['title'] : ( $row['file'] ? get_the_title( (int) $row['file'] ) : __( 'Document', 'cetech-product-details' ) ),
				'url'   => $url,
				'note'  => $note,
			);
		}
	}
	foreach ( cetech_pd_pim_files( $product_id ) as $row ) {
		if ( ! cetech_pd_is_video( $row['url'] ) ) {
			$found += array( $row['url'] => $row );
		}
	}
	return array_values( $found );
}

/** The documents and videos the store app sends beside the details (cetech-shared-pictures.php). */
function cetech_pd_pim_files( $product_id ) {
	$rows  = get_post_meta( $product_id, '_cetech_documents', true );
	$rows  = is_string( $rows ) ? json_decode( $rows, true ) : $rows;
	$found = array();
	foreach ( is_array( $rows ) ? $rows : array() as $row ) {
		$url = is_array( $row ) && isset( $row['url'] ) ? esc_url_raw( (string) $row['url'], array( 'https' ) ) : '';
		if ( $url ) {
			$found[] = array(
				'title' => empty( $row['title'] ) ? __( 'Document', 'cetech-product-details' ) : (string) $row['title'],
				'url'   => $url,
				'note'  => strtoupper( pathinfo( (string) wp_parse_url( $url, PHP_URL_PATH ), PATHINFO_EXTENSION ) ),
			);
		}
	}
	return $found;
}

/** Whether an address is a video's. */
function cetech_pd_is_video( $url ) {
	$host = preg_replace( '/^(www|m)\./', '', strtolower( (string) wp_parse_url( $url, PHP_URL_HOST ) ) );
	return in_array( $host, array( 'youtube.com', 'youtu.be', 'vimeo.com', 'player.vimeo.com', 'youtube-nocookie.com' ), true )
		|| (bool) preg_match( '/\.(mp4|webm)$/i', (string) wp_parse_url( $url, PHP_URL_PATH ) );
}

/** Videos: web addresses, without doubles. */
function cetech_pd_videos( $product_id ) {
	$found = cetech_pd_lines( get_post_meta( $product_id, 'cetech_videos', true ) );
	foreach ( cetech_pd_pim_files( $product_id ) as $row ) {
		$found[] = $row['url'];
	}
	return array_values( array_unique( array_filter( $found, 'cetech_pd_is_video' ) ) );
}

/** The numbers of the pictures that explain. */
function cetech_pd_diagrams( $product_id ) {
	return array_values( array_filter( array_map( 'absint', cetech_pd_list( maybe_unserialize( get_post_meta( $product_id, 'cetech_diagrams', true ) ) ) ) ) );
}

/** Whether a barcode is one: 8, 12, 13 or 14 figures with the right last one. */
function cetech_pd_is_gtin( $code ) {
	$code = preg_replace( '/[\s-]/', '', (string) $code );
	if ( ! preg_match( '/^(\d{8}|\d{12,14})$/', $code ) || ! trim( $code, '0' ) ) {
		return false;
	}
	$sum = 0;
	foreach ( array_reverse( str_split( substr( $code, 0, -1 ) ) ) as $at => $figure ) {
		$sum += (int) $figure * ( $at % 2 ? 1 : 3 );
	}
	return ( 10 - $sum % 10 ) % 10 === (int) substr( $code, -1 );
}
