<?php
/**
 * Plugin Name: CETECH Shared Pictures
 * Description: Shows product pictures and manuals from CETECH's shared media store. The shop keeps no copy of them.
 * Version: 1.0.0
 * Requires PHP: 7.4
 *
 * What it does
 *   It adds one address to WooCommerce's own API:
 *     POST /wp-json/wc/v3/cetech/shared-pictures
 *   The CETECH store app gives it a list of pictures by their web addresses in the shared store,
 *   each with its sizes. For each one the shop gets a Media Library entry that holds the
 *   addresses and no file, and the answer gives that entry's number. The store app then names the
 *   numbers on the product, as it does for any picture. The same picture always gets the same
 *   entry, on however many products it is.
 *   A picture the shop already has a copy of can be named by its number ("id"): the entry then
 *   shows the shared addresses. The shop's old file is left where it is.
 *
 *   Wherever the shop shows such an entry, WordPress is given the shared address, with a list of
 *   sizes so that a phone loads a small one.
 *   A product whose store app data names documents (manuals, datasheets) gets a tab with links.
 *
 * What it does not do
 *   It fetches nothing and deletes no file. It adds no setting, table or timed task. Pictures that
 *   did not come from the store app are not touched.
 *
 * Who may use it
 *   Only a key, or a signed-in person, whose user may make products.
 *
 * How to remove it
 *   Delete this file from wp-content/mu-plugins/. Pictures that have no file on the shop then stop
 *   showing until each product is sent again from the store app. Entries that had a copy on the
 *   shop show that copy again.
 *
 * Kept in the CETECH store app's repository, folder shop_helpers/ (see README.md there).
 */

defined( 'ABSPATH' ) || exit;

// If a second copy of this file is already loaded, this one does nothing.
if ( ! function_exists( 'cetech_shared_pictures_add_route' ) ) {

	add_action( 'rest_api_init', 'cetech_shared_pictures_add_route' );
	add_filter( 'wp_get_attachment_url', 'cetech_shared_pictures_url', 99, 2 );
	add_filter( 'image_downsize', 'cetech_shared_pictures_downsize', 99, 3 );
	add_filter( 'wp_calculate_image_srcset', 'cetech_shared_pictures_srcset', 99, 5 );
	add_filter( 'wp_get_attachment_image_attributes', 'cetech_shared_pictures_attributes', 99, 3 );
	add_filter( 'wp_get_attachment_image_src', 'cetech_shared_pictures_before_resize', 9, 2 );
	add_filter( 'woocommerce_resize_images', 'cetech_shared_pictures_may_resize', 99 );
	add_filter( 'wp_get_attachment_image_src', 'cetech_shared_pictures_after_resize', 11 );
	add_filter( 'woocommerce_product_tabs', 'cetech_shared_pictures_document_tab' );

	/** Adds the address. */
	function cetech_shared_pictures_add_route() {
		register_rest_route(
			'wc/v3',
			'/cetech/shared-pictures',
			array(
				'methods'             => 'POST',
				'callback'            => 'cetech_shared_pictures_answer',
				'permission_callback' => 'cetech_shared_pictures_may_write',
			)
		);
	}

	/**
	 * Only a user who may make products: WooCommerce's own check for a new product.
	 *
	 * @return true|WP_Error
	 */
	function cetech_shared_pictures_may_write() {
		if ( function_exists( 'wc_rest_check_post_permissions' ) && wc_rest_check_post_permissions( 'product', 'create' ) ) {
			return true;
		}
		return new WP_Error(
			'woocommerce_rest_cannot_create',
			'This key may not add pictures.',
			array( 'status' => rest_authorization_required_code() )
		);
	}

	/**
	 * Gives each picture its entry. All are checked before any is kept.
	 *
	 * @param WP_REST_Request $request The request.
	 * @return WP_REST_Response|WP_Error
	 */
	function cetech_shared_pictures_answer( $request ) {
		$rows = $request->get_json_params();
		$rows = isset( $rows['pictures'] ) && is_array( $rows['pictures'] ) ? $rows['pictures'] : array();
		if ( ! $rows || count( $rows ) > 50 ) {
			return new WP_Error( 'cetech_no_pictures', 'Give 1 to 50 pictures.', array( 'status' => 400 ) );
		}
		$pictures = array();
		foreach ( $rows as $row ) {
			$picture = cetech_shared_pictures_checked( $row );
			if ( ! $picture ) {
				return new WP_Error( 'cetech_bad_picture', 'A picture has no usable address, width or height.', array( 'status' => 400 ) );
			}
			$pictures[] = $picture;
		}
		$answer = array();
		foreach ( $pictures as $picture ) {
			$id = cetech_shared_pictures_keep( $picture );
			if ( is_wp_error( $id ) ) {
				return $id;
			}
			$answer[] = array(
				'key' => $picture['key'],
				'id'  => $id,
			);
		}
		return rest_ensure_response( array( 'pictures' => $answer ) );
	}

	/**
	 * One size as it is kept, or null.
	 *
	 * @param mixed $row The size as it came.
	 * @return array|null
	 */
	function cetech_shared_pictures_size( $row ) {
		$url    = is_array( $row ) && isset( $row['url'] ) ? esc_url_raw( (string) $row['url'], array( 'https' ) ) : '';
		$width  = is_array( $row ) && isset( $row['width'] ) ? absint( $row['width'] ) : 0;
		$height = is_array( $row ) && isset( $row['height'] ) ? absint( $row['height'] ) : 0;
		if ( ! $url || ! wp_parse_url( $url, PHP_URL_HOST ) || ! $width || ! $height ) {
			return null;
		}
		return array(
			'url'    => $url,
			'width'  => $width,
			'height' => $height,
		);
	}

	/**
	 * One picture as it is kept, or null when it cannot be used.
	 *
	 * @param mixed $row The picture as it came.
	 * @return array|null
	 */
	function cetech_shared_pictures_checked( $row ) {
		$full = cetech_shared_pictures_size( $row );
		$key  = is_array( $row ) && isset( $row['key'] ) ? (string) $row['key'] : '';
		if ( ! $full || ! preg_match( '/^[a-f0-9]{16,64}$/', $key ) ) {
			return null;
		}
		$sizes = array();
		foreach ( isset( $row['sizes'] ) && is_array( $row['sizes'] ) ? array_slice( $row['sizes'], 0, 10 ) : array() as $size ) {
			$size = cetech_shared_pictures_size( $size );
			if ( ! $size ) {
				return null;
			}
			$sizes[] = $size;
		}
		return array(
			'key'   => $key,
			'id'    => isset( $row['id'] ) ? absint( $row['id'] ) : 0,
			'name'  => isset( $row['name'] ) ? sanitize_text_field( $row['name'] ) : '',
			'alt'   => isset( $row['alt'] ) ? sanitize_text_field( $row['alt'] ) : '',
			'full'  => $full,
			'sizes' => $sizes,
		);
	}

	/**
	 * Finds or makes the picture's entry, and keeps its addresses on it.
	 *
	 * @param array $picture The picture.
	 * @return int|WP_Error
	 */
	function cetech_shared_pictures_keep( $picture ) {
		$id = $picture['id'];
		if ( $id && ( 'attachment' !== get_post_type( $id ) || 0 !== strpos( (string) get_post_mime_type( $id ), 'image/' ) ) ) {
			$id = 0;
		}
		if ( ! $id ) {
			$found = get_posts(
				array(
					'post_type'        => 'attachment',
					'post_status'      => 'any',
					'meta_key'         => '_cetech_shared_key', // phpcs:ignore WordPress.DB.SlowDBQuery
					'meta_value'       => $picture['key'], // phpcs:ignore WordPress.DB.SlowDBQuery
					'fields'           => 'ids',
					'numberposts'      => 1,
					'orderby'          => 'ID',
					'order'            => 'ASC',
					'suppress_filters' => true,
				)
			);
			$id    = $found ? (int) $found[0] : 0;
		}
		if ( ! $id ) {
			$type = wp_check_filetype( basename( (string) wp_parse_url( $picture['full']['url'], PHP_URL_PATH ) ) );
			$id   = wp_insert_attachment(
				array(
					'post_mime_type' => $type['type'] && 0 === strpos( $type['type'], 'image/' ) ? $type['type'] : 'image/jpeg',
					'post_title'     => $picture['name'] ? $picture['name'] : $picture['key'],
					'post_status'    => 'inherit',
					'guid'           => $picture['full']['url'],
				),
				// A name, so that WordPress takes the entry for a picture. There is no such file.
				'cetech-shared/' . $picture['key'] . '.jpg',
				0,
				true
			);
			if ( is_wp_error( $id ) ) {
				return $id;
			}
			wp_update_attachment_metadata(
				$id,
				array(
					'width'  => $picture['full']['width'],
					'height' => $picture['full']['height'],
					'file'   => 'cetech-shared/' . $picture['key'] . '.jpg',
					'sizes'  => array(),
				)
			);
		}
		update_post_meta( $id, '_cetech_shared_key', $picture['key'] );
		update_post_meta(
			$id,
			'_cetech_shared_picture',
			array(
				'full'  => $picture['full'],
				'sizes' => $picture['sizes'],
			)
		);
		if ( $picture['alt'] ) {
			update_post_meta( $id, '_wp_attachment_image_alt', $picture['alt'] );
		}
		return (int) $id;
	}

	/**
	 * The shared addresses of an entry, or null for every other picture of the shop.
	 *
	 * @param int $id The entry's number.
	 * @return array|null
	 */
	function cetech_shared_pictures_of( $id ) {
		$shared = $id ? get_post_meta( $id, '_cetech_shared_picture', true ) : null;
		return is_array( $shared ) && ! empty( $shared['full']['url'] ) ? $shared : null;
	}

	/**
	 * The full picture's address.
	 *
	 * @param string $url The address WordPress worked out.
	 * @param int    $id  The entry's number.
	 * @return string
	 */
	function cetech_shared_pictures_url( $url, $id ) {
		$shared = cetech_shared_pictures_of( $id );
		return $shared ? $shared['full']['url'] : $url;
	}

	/**
	 * The smallest shared size that fills the size asked for.
	 *
	 * @param array        $shared The shared addresses.
	 * @param string|int[] $size   A size's name, or its width and height.
	 * @return array
	 */
	function cetech_shared_pictures_best( $shared, $size ) {
		$width  = 0;
		$height = 0;
		if ( is_array( $size ) ) {
			$width  = isset( $size[0] ) ? (int) $size[0] : 0;
			$height = isset( $size[1] ) ? (int) $size[1] : 0;
		} elseif ( 'full' !== $size ) {
			$known = wp_get_registered_image_subsizes();
			if ( isset( $known[ $size ] ) ) {
				$width  = (int) $known[ $size ]['width'];
				$height = (int) $known[ $size ]['height'];
			}
		}
		if ( $width || $height ) {
			foreach ( $shared['sizes'] as $one ) {
				if ( $one['width'] >= $width && ( $height >= 9999 || $one['height'] >= $height ) ) {
					return $one;
				}
			}
		}
		return $shared['full'];
	}

	/**
	 * Gives WordPress the shared address for a size, in place of a file of its own.
	 *
	 * @param bool|array   $found What an earlier filter found.
	 * @param int          $id    The entry's number.
	 * @param string|int[] $size  The size asked for.
	 * @return bool|array
	 */
	function cetech_shared_pictures_downsize( $found, $id, $size ) {
		$shared = cetech_shared_pictures_of( $id );
		if ( ! $shared ) {
			return $found;
		}
		$one = cetech_shared_pictures_best( $shared, $size );
		return array( $one['url'], $one['width'], $one['height'], $one['url'] !== $shared['full']['url'] );
	}

	/**
	 * The sizes a browser may choose from.
	 *
	 * @param array $shared The shared addresses.
	 * @return array[]
	 */
	function cetech_shared_pictures_choices( $shared ) {
		$choices = array();
		foreach ( $shared['sizes'] ? $shared['sizes'] : array( $shared['full'] ) as $one ) {
			$choices[ $one['width'] ] = array(
				'url'        => $one['url'],
				'descriptor' => 'w',
				'value'      => $one['width'],
			);
		}
		return $choices;
	}

	/**
	 * The list of sizes, where WordPress worked one out from the shop's old copy.
	 *
	 * @param array  $sources    The sizes WordPress found.
	 * @param int[]  $size_array The width and height asked for.
	 * @param string $image_src  The picture's address.
	 * @param array  $image_meta The entry's own data.
	 * @param int    $id         The entry's number.
	 * @return array
	 */
	function cetech_shared_pictures_srcset( $sources, $size_array, $image_src, $image_meta, $id ) {
		$shared = cetech_shared_pictures_of( $id );
		return $shared ? cetech_shared_pictures_choices( $shared ) : $sources;
	}

	/**
	 * The list of sizes on a picture the shop shows. WordPress leaves it out for a picture that has
	 * no sizes of its own.
	 *
	 * @param array        $attributes The picture's attributes.
	 * @param WP_Post      $attachment The entry.
	 * @param string|int[] $size       The size asked for.
	 * @return array
	 */
	function cetech_shared_pictures_attributes( $attributes, $attachment, $size ) {
		$shared = cetech_shared_pictures_of( $attachment->ID );
		if ( ! $shared ) {
			return $attributes;
		}
		$list = array();
		foreach ( cetech_shared_pictures_choices( $shared ) as $choice ) {
			$list[] = $choice['url'] . ' ' . $choice['value'] . 'w';
		}
		$attributes['srcset'] = implode( ', ', $list );
		if ( empty( $attributes['sizes'] ) ) {
			$one                 = cetech_shared_pictures_best( $shared, $size );
			$attributes['sizes'] = sprintf( '(max-width: %1$dpx) 100vw, %1$dpx', $one['width'] );
		}
		return $attributes;
	}

	/**
	 * WooCommerce cuts missing sizes from the picture's own file while a page is shown (its filter
	 * runs at 10). For a shared picture it is told not to: there is no file, or only an old copy.
	 *
	 * @param bool|null $set True or false to note it, null to ask.
	 * @return bool
	 */
	function cetech_shared_pictures_in_hand( $set = null ) {
		static $shared = false;
		if ( null !== $set ) {
			$shared = $set;
		}
		return $shared;
	}

	/** Before WooCommerce's filter: notes whether this picture is a shared one. */
	function cetech_shared_pictures_before_resize( $image, $id ) {
		cetech_shared_pictures_in_hand( (bool) cetech_shared_pictures_of( $id ) );
		return $image;
	}

	/** WooCommerce's own question, whether it may cut sizes: not for a shared picture. */
	function cetech_shared_pictures_may_resize( $resize ) {
		return cetech_shared_pictures_in_hand() ? false : $resize;
	}

	/** After WooCommerce's filter: the note is taken back. */
	function cetech_shared_pictures_after_resize( $image ) {
		cetech_shared_pictures_in_hand( false );
		return $image;
	}

	/**
	 * A tab with the product's manuals and datasheets, when the store app named any.
	 *
	 * @param array $tabs The product page's tabs.
	 * @return array
	 */
	function cetech_shared_pictures_document_tab( $tabs ) {
		if ( cetech_shared_pictures_documents() ) {
			$tabs['cetech_documents'] = array(
				'title'    => 'Downloads',
				'priority' => 25,
				'callback' => 'cetech_shared_pictures_show_documents',
			);
		}
		return $tabs;
	}

	/** The documents of the product on the page: each with a title and an https address. */
	function cetech_shared_pictures_documents() {
		global $product;
		$rows  = is_object( $product ) && method_exists( $product, 'get_meta' ) ? $product->get_meta( '_cetech_documents' ) : '';
		$rows  = is_string( $rows ) ? json_decode( $rows, true ) : $rows;
		$found = array();
		foreach ( is_array( $rows ) ? $rows : array() as $row ) {
			$url = is_array( $row ) && isset( $row['url'] ) ? esc_url( (string) $row['url'], array( 'https' ) ) : '';
			if ( $url ) {
				$found[] = array(
					'url'   => $url,
					'title' => isset( $row['title'] ) ? (string) $row['title'] : 'Document',
				);
			}
		}
		return $found;
	}

	/** Shows the tab. */
	function cetech_shared_pictures_show_documents() {
		echo '<ul class="cetech-documents">';
		foreach ( cetech_shared_pictures_documents() as $row ) {
			echo '<li><a href="' . $row['url'] . '" target="_blank" rel="noopener">' . esc_html( $row['title'] ) . '</a></li>'; // phpcs:ignore WordPress.Security.EscapeOutput
		}
		echo '</ul>';
	}
}
