<?php
/**
 * Plugin Name: CETECH Local Words
 * Description: Shows a product's approved words for the customer's country, region or city on the product's page.
 * Version: 1.0.0
 * Requires PHP: 7.4
 *
 * What it does
 *   The CETECH store app puts a product's words for places, and for this shop alone, in the
 *   product's own data (_cetech_local_words). On that product's own page this file shows the
 *   customer the ones for where they are: the city first, then the region, the country, the words
 *   for this shop, and otherwise the product's own text. Each box (title, short description,
 *   description, search title, search description) is filled on its own, and only with words in the
 *   language of the page.
 *
 *   Where the customer is, is what WooCommerce holds for them: the delivery address they gave, or
 *   the country WooCommerce worked out (WooCommerce > Settings > General > Default customer
 *   location).
 *
 *   The page of a product with words for places is marked as not to be kept by page caches, so that
 *   one customer is never shown the words for another's town.
 *
 * What it does not do
 *   It changes nothing in the shop: no product, order, setting, table or timed task. Lists, the
 *   cart, orders and emails keep the product's own title. It asks nobody where they are, and sends
 *   nothing anywhere.
 *
 * How to remove it
 *   Delete this file from wp-content/mu-plugins/. Every page shows the product's own text again.
 *
 * Kept in the CETECH store app's repository, folder shop_helpers/ (see README.md there).
 */

defined( 'ABSPATH' ) || exit;

// If a second copy of this file is already loaded, this one does nothing.
if ( ! function_exists( 'cetech_local_words_rows' ) ) {

	add_action( 'template_redirect', 'cetech_local_words_keep_out_of_caches', 1 );
	add_filter( 'the_title', 'cetech_local_words_title', 5, 2 );
	add_filter( 'woocommerce_short_description', 'cetech_local_words_short', 1 );
	add_filter( 'get_the_excerpt', 'cetech_local_words_short', 1 );
	add_filter( 'the_content', 'cetech_local_words_long', 1 );
	add_filter( 'document_title_parts', 'cetech_local_words_page_title' );
	add_filter( 'wpseo_title', 'cetech_local_words_search_title' );
	add_filter( 'rank_math/frontend/title', 'cetech_local_words_search_title' );
	add_filter( 'wpseo_metadesc', 'cetech_local_words_search_description' );
	add_filter( 'rank_math/frontend/description', 'cetech_local_words_search_description' );

	/** The number of the product whose own page this is, or 0. */
	function cetech_local_words_product() {
		if ( is_admin() || ! did_action( 'wp' ) || ! function_exists( 'is_product' ) || ! is_product() ) {
			return 0;
		}
		return (int) get_queried_object_id();
	}

	/**
	 * The product's rows in the language of the page: written for this very language ("fr-TG") first.
	 *
	 * @param int $id The product's number.
	 * @return array[]
	 */
	function cetech_local_words_rows( $id ) {
		$rows = $id ? get_post_meta( $id, '_cetech_local_words', true ) : '';
		$rows = is_string( $rows ) ? json_decode( $rows, true ) : $rows;
		$page = strtolower( str_replace( '_', '-', determine_locale() ) );
		$same = array();
		$near = array();
		foreach ( is_array( $rows ) ? $rows : array() as $row ) {
			if ( ! is_array( $row ) || empty( $row['text'] ) || ! is_array( $row['text'] ) || empty( $row['locale'] ) || empty( $row['kind'] ) ) {
				continue;
			}
			$written = strtolower( str_replace( '_', '-', (string) $row['locale'] ) );
			if ( $written === $page ) {
				$same[] = $row;
			} elseif ( strtok( $written, '-' ) === strtok( $page, '-' ) ) {
				$near[] = $row;
			}
		}
		return array_merge( $same, $near );
	}

	/**
	 * A place's name as it is compared: "Lomé " and "lome" are the same.
	 *
	 * @param mixed $name The name.
	 * @return string
	 */
	function cetech_local_words_plain( $name ) {
		return preg_replace( '/[^a-z0-9]+/', '', strtolower( remove_accents( (string) $name ) ) );
	}

	/** Where WooCommerce says the customer is: country, region and city, each perhaps empty. */
	function cetech_local_words_customer() {
		$customer = function_exists( 'WC' ) ? WC()->customer : null;
		if ( ! $customer ) {
			return array( '', '', '' );
		}
		$country = strtoupper( (string) $customer->get_shipping_country() );
		$region  = (string) $customer->get_shipping_state();
		$names   = $country ? WC()->countries->get_states( $country ) : array();
		if ( is_array( $names ) && isset( $names[ $region ] ) ) {
			$region = $names[ $region ];
		}
		return array( $country, cetech_local_words_plain( $region ), cetech_local_words_plain( $customer->get_shipping_city() ) );
	}

	/**
	 * How near a row is to the customer: 0 for another place, more for nearer.
	 *
	 * @param array    $row      The row.
	 * @param string[] $customer Country, region and city.
	 * @param string   $around   The code of the region the customer's city is in, when a row says so.
	 * @return int
	 */
	function cetech_local_words_nearness( $row, $customer, $around ) {
		list( $country, $region, $city ) = $customer;
		if ( 'everywhere' === $row['kind'] ) {
			return 1;
		}
		if ( ! $country || ! isset( $row['country'] ) || strtoupper( (string) $row['country'] ) !== $country ) {
			return 0;
		}
		$name = cetech_local_words_plain( isset( $row['place_name'] ) ? $row['place_name'] : '' );
		if ( 'country' === $row['kind'] ) {
			return 2;
		}
		if ( 'region' === $row['kind'] ) {
			return ( $region && $name === $region ) || ( $around && isset( $row['place'] ) && $row['place'] === $around ) ? 3 : 0;
		}
		return 'city' === $row['kind'] && $city && $name === $city ? 4 : 0;
	}

	/**
	 * The words for the customer of this page, one box at a time; a box without any is left out.
	 *
	 * @return string[]
	 */
	function cetech_local_words_now() {
		static $kept = array();
		$id = cetech_local_words_product();
		if ( ! $id ) {
			return array();
		}
		if ( isset( $kept[ $id ] ) ) {
			return $kept[ $id ];
		}
		$rows     = cetech_local_words_rows( $id );
		$customer = $rows ? cetech_local_words_customer() : array( '', '', '' );
		$around   = '';
		foreach ( $rows as $row ) {
			if ( 4 === cetech_local_words_nearness( $row, $customer, '' ) && ! empty( $row['inside'] ) ) {
				$around = $row['inside'];
			}
		}
		$words = array();
		$best  = array();
		foreach ( $rows as $row ) {
			$near = 2 * cetech_local_words_nearness( $row, $customer, $around );
			if ( ! $near ) {
				continue;
			}
			// Words for this shop alone come before words for every shop, for the same place.
			$near += empty( $row['only_here'] ) ? 0 : 1;
			foreach ( $row['text'] as $box => $text ) {
				if ( is_string( $text ) && '' !== trim( $text ) && ( ! isset( $best[ $box ] ) || $near > $best[ $box ] ) ) {
					$best[ $box ]  = $near;
					$words[ $box ] = $text;
				}
			}
		}
		$kept[ $id ] = $words;
		return $words;
	}

	/** Keeps the page out of page caches when its words depend on where the customer is. */
	function cetech_local_words_keep_out_of_caches() {
		foreach ( cetech_local_words_rows( cetech_local_words_product() ) as $row ) {
			if ( 'everywhere' !== $row['kind'] ) {
				if ( ! defined( 'DONOTCACHEPAGE' ) ) {
					define( 'DONOTCACHEPAGE', true );
				}
				do_action( 'litespeed_control_set_nocache', 'words for the customer\'s place' );
				nocache_headers();
				return;
			}
		}
	}

	/**
	 * The title, on the product's own page only.
	 *
	 * @param string $title The title.
	 * @param int    $id    What it is the title of.
	 * @return string
	 */
	function cetech_local_words_title( $title, $id = 0 ) {
		$product = cetech_local_words_product();
		if ( ! $product || (int) $id !== $product ) {
			return $title;
		}
		$words = cetech_local_words_now();
		return isset( $words['title'] ) ? esc_html( wp_strip_all_tags( $words['title'] ) ) : $title;
	}

	/**
	 * A text of the product, when what is about to be shown is that text and nothing else. The same
	 * filters are used for other things, such as the description of a choice.
	 *
	 * @param string $shown What is about to be shown.
	 * @param string $field The field of the product it is compared with.
	 * @param string $box   The box that replaces it.
	 * @return string
	 */
	function cetech_local_words_instead( $shown, $field, $box ) {
		$product = cetech_local_words_product();
		$own     = $product ? trim( (string) get_post_field( $field, $product, 'raw' ) ) : '';
		if ( '' === $own || trim( (string) $shown ) !== $own ) {
			return $shown;
		}
		$words = cetech_local_words_now();
		return isset( $words[ $box ] ) ? wp_kses_post( $words[ $box ] ) : $shown;
	}

	/** The short description. */
	function cetech_local_words_short( $shown ) {
		return cetech_local_words_instead( $shown, 'post_excerpt', 'short_description' );
	}

	/** The description. */
	function cetech_local_words_long( $shown ) {
		return cetech_local_words_instead( $shown, 'post_content', 'long_description' );
	}

	/** The title in the browser's tab, on a shop without a search plugin. */
	function cetech_local_words_page_title( $parts ) {
		$parts['title'] = cetech_local_words_search_title( isset( $parts['title'] ) ? $parts['title'] : '' );
		return $parts;
	}

	/** The search title, for Yoast SEO, Rank Math and WordPress itself. */
	function cetech_local_words_search_title( $shown ) {
		$words = cetech_local_words_now();
		return isset( $words['seo_title'] ) ? wp_strip_all_tags( $words['seo_title'] ) : $shown;
	}

	/** The search description, for Yoast SEO and Rank Math. */
	function cetech_local_words_search_description( $shown ) {
		$words = cetech_local_words_now();
		return isset( $words['meta_description'] ) ? wp_strip_all_tags( $words['meta_description'] ) : $shown;
	}
}
