<?php
/**
 * MU plugin exclusively for a local disposable WP. Bridges the fictitious
 * HTTPS origin to the contract double, without exceptions to production TLS.
 */
defined( 'ABSPATH' ) || exit;
if ( wp_get_environment_type() !== 'local' ) {
    return;
}
define( 'SENTINELPAY_SANDBOX', [
    'api' => 'https://api.sentinel.invalid', 'screen' => 'https://screen.sentinel.invalid',
    'merchant_id' => 'store_demo', 'token' => 'local-sandbox-only',
    'secret' => 'local-fixture-only-not-for-any-merchant',
] );
add_filter( 'pre_http_request', static function ( $pre, $args, $url ) {
    $prefix = 'https://api.sentinel.invalid/v1/';
    if ( ! str_starts_with( $url, $prefix ) ) {
        return $pre;
    }
    $args['reject_unsafe_urls'] = false;
    return wp_remote_request( ( getenv( 'SP_LOCAL_MOCK' ) ?: 'http://127.0.0.1:18968' ) . substr( $url, strlen( 'https://api.sentinel.invalid' ) ), $args );
}, 10, 3 );
