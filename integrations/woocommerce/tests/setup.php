<?php
// wp eval-file tests/setup.php on a disposable local site.
if ( wp_get_environment_type() !== 'local' || ! defined( 'SENTINELPAY_SANDBOX' ) ) {
    throw new RuntimeException( 'Local sandbox required' );
}
update_option( 'woocommerce_currency', 'MXN' );
update_option( 'woocommerce_default_country', 'MX:DF' );
update_option( 'woocommerce_allowed_countries', 'all' );
update_option( 'woocommerce_coming_soon', 'no' );
update_option( 'woocommerce_enable_guest_checkout', 'yes' );
update_option( 'woocommerce_custom_orders_table_enabled', 'yes' );
update_option( 'woocommerce_sentinelpay_settings', [ 'enabled' => 'yes', 'mode' => 'sandbox' ] );
$product = new WC_Product_Simple();
$product->set_name( 'Artículo virtual de prueba' );
$product->set_status( 'publish' );
$product->set_virtual( true );
$product->set_regular_price( '123.45' );
$product->save();
$blocks = get_page_by_path( 'checkout' );
if ( ! $blocks || ! has_block( 'woocommerce/checkout', $blocks ) ) {
    throw new RuntimeException( 'Install the default WooCommerce checkout page first' );
}
foreach ( [ 'classic' => '[woocommerce_checkout]', 'blocks' => $blocks->post_content ] as $type => $content ) {
    $page = wp_insert_post( [ 'post_type' => 'page', 'post_title' => 'Checkout ' . $type, 'post_content' => $content, 'post_status' => 'publish' ] );
    update_option( 'sp_test_' . $type, $page );
}
update_option( 'sp_test_product', $product->get_id() );
update_option( 'woocommerce_checkout_page_id', get_option( 'sp_test_blocks' ) );
echo 'Product ' . $product->get_id() . ' | classic ' . get_option( 'sp_test_classic' ) . ' | blocks ' . get_option( 'sp_test_blocks' ) . PHP_EOL;
