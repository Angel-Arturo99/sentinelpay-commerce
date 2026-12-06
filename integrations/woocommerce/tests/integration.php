<?php
// Local fixtures only. Executed by WP-CLI after setup, against the mock service.
if ( wp_get_environment_type() !== 'local' || ! defined( 'SENTINELPAY_SANDBOX' ) ) {
    throw new RuntimeException( 'Local sandbox required' );
}
function sp_assert( $ok, $msg ) {
    if ( ! $ok ) { throw new RuntimeException( $msg ); }
    echo 'PASS ' . $msg . PHP_EOL;
}
sp_assert( \Automattic\WooCommerce\Utilities\OrderUtil::custom_orders_table_usage_is_enabled(), 'HPOS active' );
$gateway = WC()->payment_gateways()->payment_gateways()['sentinelpay'];
sp_assert( $gateway->is_available(), 'gateway registered and configured' );
$order = wc_create_order();
$order->set_payment_method( $gateway );
$order->set_currency( 'MXN' );
$order->set_total( '123.45' );
$order->save();
$id = $order->get_id();
$first = $gateway->process_payment( $id );
$next = $gateway->process_payment( $id );
sp_assert( $first['result'] === 'success' && $next === $first, 'repeat checkout returns same payment' );
$order = wc_get_order( $id );
$attempt = $order->get_meta( '_sentinelpay_attempt' );
sp_assert( $order->has_status( 'pending' ) && $attempt['id'] !== '', 'redirect leaves order pending' );
$event = $attempt['request'] + [ 'event_id'=>wp_generate_uuid4(), 'payment_id'=>$attempt['id'], 'status'=>'paid' ];
function sp_send( $event, $valid = true ) {
    $r = new WP_REST_Request( 'POST', '/sentinelpay/v1/callback/sandbox' );
    $body = wp_json_encode( $event );
    $t = (string) time();
    $r->set_body( $body );
    $r->set_header( 'x-sp-time', $t );
    $r->set_header( 'x-sp-signature', $valid ? hash_hmac( 'sha256', $t . '.' . $body, SENTINELPAY_SANDBOX['secret'] ) : 'invalid' );
    return rest_do_request( $r )->get_status();
}
sp_assert( sp_send( $event, false ) === 401, 'reject unsigned event' );
sp_assert( sp_send( array_merge( $event, [ 'amount_cents'=>12344 ] ) ) === 409, 'reject amount mismatch' );
sp_assert( sp_send( $event ) === 200 && wc_get_order( $id )->has_status( 'pending' ), 'signed notification cannot override pending backend' );
// Dedicated fixture of A's authoritative paid GET to verify WC effects.
$paid = $attempt['request'] + [ 'payment_id'=>$attempt['id'], 'status'=>'paid' ];
add_filter( 'pre_http_request', static function( $pre, $args, $url ) use ( $paid ) {
    if ( $url === SENTINELPAY_SANDBOX['api'] . '/v1/payments/' . $paid['payment_id'] ) {
        return [ 'response'=>[ 'code'=>200 ], 'body'=>wp_json_encode( $paid ), 'headers'=>[] ];
    }
    return $pre;
}, 20, 3 );
$count = 0;
add_action( 'woocommerce_payment_complete', static function () use ( &$count ) { ++$count; } );
$event['event_id'] = wp_generate_uuid4();
sp_assert( sp_send( $event ) === 200 && sp_send( $event ) === 200, 'callback accepts duplicate' );
$event['event_id'] = wp_generate_uuid4();
sp_assert( sp_send( $event ) === 200 && $count === 1, 'payment_complete fires exactly once' );
$final = wc_get_order( $id );
sp_assert( $final->is_paid() && $final->get_transaction_id() === $attempt['id'], 'transaction persisted via HPOS CRUD' );
