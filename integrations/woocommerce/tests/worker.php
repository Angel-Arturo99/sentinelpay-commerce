<?php
// Arguments supplied by tests/race.py. Each WP-CLI process has its own DB session.
if ( wp_get_environment_type() !== 'local' || ! defined( 'SENTINELPAY_SANDBOX' ) ) {
    throw new RuntimeException( 'Local fixture required' );
}
$op = $args[0];
$gateway = WC()->payment_gateways()->payment_gateways()['sentinelpay'];
if ( $op === 'new' ) {
    $order = wc_create_order();
    $order->set_payment_method( $gateway );
    $order->set_currency( 'MXN' );
    $order->set_total( '123.45' );
    $order->save();
    echo 'SP_RESULT=' . $order->get_id() . PHP_EOL;
    return;
}
$id = (int) $args[1];
if ( $op === 'checkout' ) {
    $result = $gateway->process_payment( $id );
    if ( $result['result'] !== 'success' ) { throw new RuntimeException( 'checkout failed' ); }
    echo 'SP_RESULT=' . basename( $result['redirect'] ) . PHP_EOL;
} elseif ( $op === 'notify' ) {
    $order = wc_get_order( $id );
    $attempt = $order->get_meta( '_sentinelpay_attempt' );
    $body = wp_json_encode( $attempt['request'] + [ 'event_id'=>'race_' . $id, 'status'=>'paid', 'payment_id'=>$attempt['id'] ] );
    $request = new WP_REST_Request( 'POST', '/sentinelpay/v1/callback/sandbox' );
    $request->set_body( $body );
    $t = (string) time();
    $request->set_header( 'x-sp-time', $t );
    $request->set_header( 'x-sp-signature', hash_hmac( 'sha256', $t . '.' . $body, SENTINELPAY_SANDBOX['secret'] ) );
    add_action( 'woocommerce_payment_complete', static function( $id ) {
        wc_get_order( $id )->add_order_note( 'SP_RACE_COMPLETION' );
    } );
    echo 'SP_RESULT=' . rest_do_request( $request )->get_status() . PHP_EOL;
} elseif ( $op === 'verify' ) {
    $order = wc_get_order( $id );
    $notes = wc_get_order_notes( [ 'order_id'=>$id ] );
    $count = count( array_filter( $notes, static fn( $n ) => $n->content === 'SP_RACE_COMPLETION' ) );
    if ( $count !== 1 || ! $order->is_paid() || $order->get_transaction_id() !== $args[2] ) {
        throw new RuntimeException( 'Duplicate or missing payment completion' );
    }
    echo 'SP_RESULT=ok' . PHP_EOL;
}
