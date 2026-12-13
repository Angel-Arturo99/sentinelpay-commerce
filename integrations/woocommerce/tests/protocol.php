<?php
define( 'ABSPATH', __DIR__ );
require __DIR__ . '/../sentinelpay-woocommerce/includes/protocol.php';
function check( $ok ) {
    if ( ! $ok ) { throw new RuntimeException( 'Failed at ' . debug_backtrace()[0]['line'] ); }
}
function rejects( $fn ) {
    try { $fn(); } catch ( SentinelPay\Fault $e ) { return true; }
    return false;
}
check( SentinelPay\cents( '123.4500' ) === 12345 );
check( SentinelPay\cents( '0.01' ) === 1 );
foreach ( [ '0', '-1', '1.001', '2e1', '1,2', '12345678901' ] as $v ) {
    check( rejects( fn() => SentinelPay\cents( $v ) ) );
}
check( SentinelPay\origin( 'https://screen.example/pay/abc?t=x' ) === 'https://screen.example' );
foreach ( [ 'http://example.com', '//example.com', 'https://a@example.com', 'https://example.com:444/', "https://example.com/\rX", 'https://example.com\\@other.test' ] as $v ) {
    check( rejects( fn() => SentinelPay\origin( $v ) ) );
}
$body = '{"event_id":"evt1"}';
$t = '1796200000';
$signature = hash_hmac( 'sha256', $t . '.' . $body, 'test' );
check( SentinelPay\signed( $body, $t, $signature, 'test', (int) $t ) );
check( ! SentinelPay\signed( $body, $t, $signature, 'test', (int) $t + 301 ) );
check( ! SentinelPay\signed( $body . ' ', $t, $signature, 'test', (int) $t ) );
$identity = [ 'merchant_id'=>'m', 'order_id'=>'21', 'amount_cents'=>12345, 'currency'=>'MXN', 'mode'=>'sandbox' ];
$payment = $identity + [ 'payment_id'=>'p', 'status'=>'pending' ];
SentinelPay\matches_payment( $payment, $identity, 'p' );
foreach ( [ 'amount_cents'=>'12345', 'currency'=>'USD', 'order_id'=>'22', 'merchant_id'=>'q', 'mode'=>'production', 'payment_id'=>'p2', 'status'=>'unknown' ] as $k=>$v ) {
    check( rejects( fn() => SentinelPay\matches_payment( array_merge( $payment, [ $k=>$v ] ), $identity, 'p' ) ) );
}
echo "PASS exact MXN, origins, signed bytes, expiry, strict payment binding\n";
