<?php
/**
 * Local-only Studio overlay installed alongside local-transport.php.
 * Routes sandbox requests and the validated shopper URL to the loopback runner.
 */
defined( 'ABSPATH' ) || exit;
if ( wp_get_environment_type() !== 'local' ) { return; }
putenv( 'SP_LOCAL_MOCK=' . ( getenv( 'SP_FULL_API' ) ?: 'http://127.0.0.1:18969' ) );
function sentinelpay_lab_screen( $url ) {
    $prefix = 'https://screen.sentinel.invalid/v1/pay/';
    if ( is_string( $url ) && str_starts_with( $url, $prefix ) ) {
        return 'http://127.0.0.1:18969/v1/pay/' . substr( $url, strlen( $prefix ) );
    }
    return $url;
}
add_filter( 'woocommerce_payment_successful_result', static function ( $result ) {
    if ( isset( $result['redirect'] ) ) { $result['redirect'] = sentinelpay_lab_screen( $result['redirect'] ); }
    return $result;
} );
add_action( 'woocommerce_rest_checkout_process_payment_with_context', static function ( $context, $result ) {
    if ( $context->payment_method === 'sentinelpay' ) {
        $result->set_redirect_url( sentinelpay_lab_screen( $result->redirect_url ) );
    }
}, PHP_INT_MAX, 2 );
