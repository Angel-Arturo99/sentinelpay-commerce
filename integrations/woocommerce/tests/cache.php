<?php
// Isolate the cache capabilities reported by a WordPress drop-in.
define( 'ABSPATH', __DIR__ );
define( 'DB_NAME', 'cache_fixture' );
require __DIR__ . '/../sentinelpay-woocommerce/includes/protocol.php';
require __DIR__ . '/../sentinelpay-woocommerce/includes/service.php';

function wp_cache_supports( $feature ) { return $GLOBALS['runtime']; }
function wp_cache_flush_runtime() { $GLOBALS['calls'][] = 'runtime'; return true; }
function wp_cache_flush() { $GLOBALS['calls'][] = 'dedicated'; return true; }
function wc_get_order( $id ) {
    return new class {
        public function get_payment_method() { return 'sentinelpay'; }
    };
}
$wpdb = new class {
    public $prefix = 'wp_';
    public function prepare( $query, $name ) { return $query; }
    public function get_var( $query ) { return '1'; }
};
$runtime = false;
$calls = [];
try {
    SentinelPay\locked( 1, static fn( $order ) => true );
    throw new RuntimeException( 'Unsupported cache accepted' );
} catch ( SentinelPay\Fault $error ) {
    if ( $error->getMessage() !== 'runtime_cache_unavailable' ) { throw $error; }
}
define( 'SENTINELPAY_DEDICATED_CACHE_FLUSH', true );
SentinelPay\locked( 1, static fn( $order ) => true );
$runtime = true;
SentinelPay\locked( 1, static fn( $order ) => true );
if ( $calls !== [ 'dedicated', 'runtime' ] ) { throw new RuntimeException( 'Wrong cache strategy' ); }
echo "PASS cache capability, explicit dedicated cache and runtime preference\n";
