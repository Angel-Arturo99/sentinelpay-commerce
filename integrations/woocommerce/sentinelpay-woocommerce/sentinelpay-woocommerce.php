<?php
/**
 * Plugin Name: SentinelPay Commerce para WooCommerce
 * Description: Cobros CoDi mediante el backend de SentinelPay.
 * Version: 0.1.0
 * Requires at least: 6.5
 * Requires PHP: 8.1
 * Requires Plugins: woocommerce
 * WC requires at least: 9.0
 * Text Domain: sentinelpay-woocommerce
 * License: GPL-2.0-or-later
 */
namespace SentinelPay;
defined( 'ABSPATH' ) || exit;
const FILE = __FILE__;

add_action( 'before_woocommerce_init', static function () {
    if ( class_exists( \Automattic\WooCommerce\Utilities\FeaturesUtil::class ) ) {
        foreach ( [ 'custom_order_tables', 'cart_checkout_blocks' ] as $feature ) {
            \Automattic\WooCommerce\Utilities\FeaturesUtil::declare_compatibility( $feature, FILE, true );
        }
    }
} );

add_action( 'plugins_loaded', static function () {
    if ( ! class_exists( 'WC_Payment_Gateway' ) ) {
        return;
    }
    require_once __DIR__ . '/includes/protocol.php';
    require_once __DIR__ . '/includes/service.php';
    require_once __DIR__ . '/includes/gateway.php';
    add_filter( 'woocommerce_payment_gateways', static function ( $methods ) {
        $methods[] = Gateway::class;
        return $methods;
    } );
    add_action( 'rest_api_init', __NAMESPACE__ . '\\register_callback' );
    add_action( 'sentinelpay_reconcile', __NAMESPACE__ . '\\poll', 10, 2 );
}, 15 );

add_action( 'woocommerce_blocks_loaded', static function () {
    require_once __DIR__ . '/includes/blocks.php';
    add_action( 'woocommerce_blocks_payment_method_type_registration', static function ( $registry ) {
        $registry->register( new Blocks() );
    } );
} );
