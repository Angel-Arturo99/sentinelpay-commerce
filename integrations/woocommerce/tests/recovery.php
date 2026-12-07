<?php
if ( wp_get_environment_type() !== 'local' || ! defined( 'SENTINELPAY_SANDBOX' ) ) {
    throw new RuntimeException( 'Local fixture required' );
}
function recover_check( $ok, $label ) {
    if ( ! $ok ) { throw new RuntimeException( $label ); }
    echo 'PASS ' . $label . PHP_EOL;
}
$gateway = WC()->payment_gateways()->payment_gateways()['sentinelpay'];
$order = wc_create_order();
$order->set_payment_method( $gateway );
$order->set_currency( 'MXN' );
$order->set_total( '5.01' );
$order->save();
$id = $order->get_id();
$created = '';
// The local bridge (priority 10) has already sent and committed the request.
$drop = static function ( $pre, $args, $url ) use ( &$created ) {
    if ( $url === SENTINELPAY_SANDBOX['api'] . '/v1/payments' ) {
        $created = json_decode( wp_remote_retrieve_body( $pre ), true )['payment_id'];
        return new WP_Error( 'fixture_timeout' );
    }
    return $pre;
};
add_filter( 'pre_http_request', $drop, 20, 3 );
recover_check( $gateway->process_payment( $id )['result'] === 'failure' && $created !== '', 'lost POST response leaves checkout retryable' );
remove_filter( 'pre_http_request', $drop, 20 );
recover_check( as_has_scheduled_action( 'sentinelpay_reconcile', [ $id, 0 ], 'sentinelpay' ), 'reconciliation queued before first POST' );
do_action( 'sentinelpay_reconcile', $id, 0 );
$attempt = wc_get_order( $id )->get_meta( '_sentinelpay_attempt' );
recover_check( $attempt['id'] === $created, 'poll recovers original payment with the saved idempotency key' );
recover_check( as_has_scheduled_action( 'sentinelpay_reconcile', [ $id, 1 ], 'sentinelpay' ), 'pending payment schedules next poll' );
$state = 'pending';
$filter = static function ( $pre, $args, $url ) use ( &$state, $attempt ) {
    if ( $url === SENTINELPAY_SANDBOX['api'] . '/v1/payments/' . $attempt['id'] ) {
        $pre['body'] = wp_json_encode( $attempt['request'] + [ 'payment_id'=>$attempt['id'], 'status'=>$state, 'checkout_url'=>'https://different.invalid/pay' ] );
    }
    return $pre;
};
add_filter( 'pre_http_request', $filter, 20, 3 );
recover_check( $gateway->process_payment( $id )['result'] === 'failure', 'unexpected screen origin refused' );
$state = 'expired';
do_action( 'sentinelpay_reconcile', $id, 1 );
recover_check( wc_get_order( $id )->has_status( 'failed' ), 'authoritative expiry closes unpaid order' );
$state = 'paid';
do_action( 'sentinelpay_reconcile', $id, 2 );
recover_check( wc_get_order( $id )->has_status( 'failed' ), 'late payment goes to manual review' );
remove_filter( 'pre_http_request', $filter, 20 );
