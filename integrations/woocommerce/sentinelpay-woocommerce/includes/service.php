<?php
namespace SentinelPay;
defined( 'ABSPATH' ) || exit;

function log_fault( Fault $error, $id ): void {
    wc_get_logger()->warning( $error->getMessage(), [ 'source' => 'sentinelpay', 'order_id' => (int) $id ] );
}

function dedicated_cache_fallback(): bool {
    return defined( 'SENTINELPAY_DEDICATED_CACHE_FLUSH' ) && SENTINELPAY_DEDICATED_CACHE_FLUSH === true;
}

function locked( $id, callable $operation ) {
    global $wpdb;
    // Named locks are connection-scoped and shared by PHP workers on the primary.
    $name = 'sp_' . substr( hash( 'sha256', DB_NAME . ':' . $wpdb->prefix . ':' . $id ), 0, 58 );
    if ( (string) $wpdb->get_var( $wpdb->prepare( 'SELECT GET_LOCK(%s, 3)', $name ) ) !== '1' ) {
        throw new Fault( 'order_busy' );
    }
    try {
        // WooCommerce or another hook may already have loaded this order before
        // our worker obtained the lock. Drop this request's stale cache first.
        $fresh = wp_cache_supports( 'flush_runtime' ) ? wp_cache_flush_runtime() : ( dedicated_cache_fallback() && wp_cache_flush() );
        if ( ! $fresh ) {
            throw new Fault( 'runtime_cache_unavailable' );
        }
        $order = wc_get_order( $id );
        if ( ! $order || $order->get_payment_method() !== 'sentinelpay' ) {
            throw new Fault( 'unknown_order' );
        }
        return $operation( $order );
    } finally {
        $wpdb->get_var( $wpdb->prepare( 'SELECT RELEASE_LOCK(%s)', $name ) );
    }
}

function request_api( array $cfg, string $path, ?array $body = null, string $key = '' ): array {
    $args = [ 'method' => 'GET', 'timeout' => 8, 'redirection' => 0, 'limit_response_size' => 32768,
        'headers' => [ 'Authorization' => 'Bearer ' . $cfg['token'], 'Accept' => 'application/json' ] ];
    if ( $body !== null ) {
        $args['method'] = 'POST';
        $args['headers']['Content-Type'] = 'application/json';
        $args['headers']['Idempotency-Key'] = $key;
        $args['body'] = wp_json_encode( $body );
    }
    $response = wp_safe_remote_request( $cfg['api'] . $path, $args );
    if ( is_wp_error( $response ) ) {
        throw new Fault( 'backend_unreachable' );
    }
    $status = wp_remote_retrieve_response_code( $response );
    if ( ! in_array( $status, [ 200, 201 ], true ) ) {
        throw new Fault( 'backend_http_' . (int) $status );
    }
    $result = json_decode( wp_remote_retrieve_body( $response ), true );
    if ( ! is_array( $result ) ) {
        throw new Fault( 'invalid_json' );
    }
    return $result;
}

function identity( $order, array $cfg, string $mode ): array {
    if ( $order->get_currency() !== 'MXN' ) {
        throw new Fault( 'invalid_currency' );
    }
    return [ 'merchant_id' => $cfg['merchant_id'], 'order_id' => (string) $order->get_id(),
        'mode' => $mode, 'currency' => 'MXN', 'amount_cents' => cents( $order->get_total( 'edit' ) ) ];
}

function bound( $order, array $attempt ): array {
    $cfg = profile( $attempt['request']['mode'] );
    if ( identity( $order, $cfg, $attempt['request']['mode'] ) !== $attempt['request'] || $cfg['api'] !== $attempt['api'] ) {
        throw new Fault( 'order_changed' );
    }
    return $cfg;
}

function fetch_payment( $order, array $attempt ): array {
    $cfg = bound( $order, $attempt );
    $id = $attempt['id'];
    $remote = $id === '' ? request_api( $cfg, '/v1/payments', $attempt['request'], $attempt['key'] )
        : request_api( $cfg, '/v1/payments/' . rawurlencode( $id ) );
    matches_payment( $remote, $attempt['request'], $id );
    if ( $id === '' ) {
        $attempt['id'] = $remote['payment_id'];
        $order->update_meta_data( '_sentinelpay_attempt', $attempt );
        $order->save();
    }
    return $remote;
}

function checkout( $order, string $mode ): string {
    $cfg = profile( $mode );
    if ( ! $order->has_status( 'pending' ) ) {
        throw new Fault( 'order_not_pending' );
    }
    $attempt = $order->get_meta( '_sentinelpay_attempt' );
    if ( ! $attempt ) {
        $attempt = [ 'request' => identity( $order, $cfg, $mode ), 'api' => $cfg['api'],
            'key' => wp_generate_uuid4(), 'id' => '' ];
        $order->update_meta_data( '_sentinelpay_attempt', $attempt );
        $order->save();
    }
    if ( $attempt['request']['mode'] !== $mode ) {
        throw new Fault( 'mode_changed' );
    }
    $args = [ $order->get_id(), 0 ];
    if ( ! schedule_poll( $args, 60 ) ) {
        throw new Fault( 'schedule_failed' );
    }
    $remote = fetch_payment( $order, $attempt );
    if ( $remote['status'] === 'paid' ) {
        // Confirm through GET even when an idempotent POST returns an already paid intent.
        if ( reconcile( $order ) === 'paid' ) {
            return $order->get_checkout_order_received_url();
        }
        throw new Fault( 'unconfirmed' );
    }
    if ( $remote['status'] !== 'pending' || origin( $remote['checkout_url'] ?? null ) !== $cfg['screen'] ) {
        throw new Fault( 'unavailable_screen' );
    }
    return $remote['checkout_url'];
}

function reconcile( $order ): string {
    $attempt = $order->get_meta( '_sentinelpay_attempt' );
    if ( ! $attempt ) {
        throw new Fault( 'missing_attempt' );
    }
    $cfg = bound( $order, $attempt );
    if ( $attempt['id'] === '' ) {
        if ( ! $order->has_status( 'pending' ) ) {
            throw new Fault( 'closed_unbound_attempt' );
        }
        fetch_payment( $order, $attempt );
        $attempt = $order->get_meta( '_sentinelpay_attempt' );
    }
    $remote = request_api( $cfg, '/v1/payments/' . rawurlencode( $attempt['id'] ) );
    matches_payment( $remote, $attempt['request'], $attempt['id'] );
    if ( $order->is_paid() ) {
        if ( $order->get_transaction_id() !== $attempt['id'] ) {
            throw new Fault( 'transaction_conflict' );
        }
        return 'paid';
    }
    if ( ! $order->has_status( 'pending' ) ) {
        if ( $remote['status'] === 'paid' ) {
            throw new Fault( 'late_payment_manual_review' );
        }
        return 'closed';
    }
    if ( $remote['status'] === 'paid' ) {
        if ( ! $order->payment_complete( $attempt['id'] ) || ! $order->is_paid() ) {
            throw new Fault( 'completion_failed' );
        }
    } elseif ( in_array( $remote['status'], [ 'expired', 'failed' ], true ) ) {
        $order->update_status( 'failed', __( 'SentinelPay confirmó que el cobro terminó sin pago.', 'sentinelpay-woocommerce' ) );
    }
    return $remote['status'];
}

function schedule_poll( array $args, int $delay ): bool {
    // Match the exact order and round. Scheduler-wide uniqueness can also
    // exclude other orders sharing this hook and group on some WC versions.
    return as_has_scheduled_action( 'sentinelpay_reconcile', $args, 'sentinelpay' )
        || as_schedule_single_action( time() + $delay, 'sentinelpay_reconcile', $args, 'sentinelpay' );
}

function poll( $id, $round ): void {
    try {
        $status = locked( $id, __NAMESPACE__ . '\\reconcile' );
        if ( $status !== 'pending' ) {
            return;
        }
    } catch ( Fault $e ) {
        log_fault( $e, $id );
    }
    if ( $round < 54 ) {
        if ( ! schedule_poll( [ $id, $round + 1 ], min( 3600, 60 * ( 2 ** min( 6, $round ) ) ) ) ) {
            log_fault( new Fault( 'schedule_failed' ), $id );
        }
    } else {
        log_fault( new Fault( 'reconciliation_window_ended' ), $id );
    }
}

function register_callback(): void {
    register_rest_route( 'sentinelpay/v1', '/callback/(?P<mode>sandbox|production)', [
        'methods' => 'POST',
        'permission_callback' => static function ( $r ) {
            try {
                $cfg = profile( $r->get_url_params()['mode'] );
                if ( signed( $r->get_body(), (string) $r->get_header( 'x-sp-time' ), (string) $r->get_header( 'x-sp-signature' ), $cfg['secret'], time() ) ) {
                    return true;
                }
            } catch ( Fault $e ) {}
            return new \WP_Error( 'unauthorized', 'Unauthorized', [ 'status' => 401 ] );
        },
        'callback' => static function ( $r ) {
            $event = json_decode( $r->get_body(), true );
            $mode = $r->get_url_params()['mode'];
            if ( ! is_array( $event ) || ! identifier( $event['event_id'] ?? null )
                || ! is_string( $event['order_id'] ?? null ) || ! preg_match( '/^[1-9][0-9]{0,15}$/D', $event['order_id'] ) ) {
                return new \WP_Error( 'invalid_event', 'Invalid event', [ 'status' => 400 ] );
            }
            try {
                locked( $event['order_id'], static function ( $order ) use ( $event, $mode ) {
                    $attempt = $order->get_meta( '_sentinelpay_attempt' );
                    if ( ! $attempt || $attempt['id'] === '' ) {
                        throw new Fault( 'binding_pending' );
                    }
                    if ( $attempt['request']['mode'] !== $mode ) {
                        throw new Fault( 'payment_mismatch' );
                    }
                    matches_payment( $event, $attempt['request'], $attempt['id'] );
                    bound( $order, $attempt );
                    // Keep only recent authenticated event IDs. Older replays expire by timestamp.
                    $seen = (array) ( $order->get_meta( '_sentinelpay_events' ) ?: [] );
                    if ( isset( $seen[ $event['event_id'] ] ) ) {
                        return;
                    }
                    reconcile( $order );
                    $seen = array_filter( $seen, static fn( $expires ) => $expires >= time() );
                    $seen[ $event['event_id'] ] = time() + 605;
                    $order->update_meta_data( '_sentinelpay_events', $seen );
                    $order->save();
                } );
                return new \WP_REST_Response( [ 'accepted' => true ], 200 );
            } catch ( Fault $e ) {
                log_fault( $e, $event['order_id'] );
                $conflict = in_array( $e->getMessage(), [ 'unknown_order', 'payment_mismatch', 'invalid_payment', 'order_changed', 'late_payment_manual_review' ], true );
                return new \WP_Error( 'callback_pending', 'Event not applied', [ 'status' => $conflict ? 409 : 503 ] );
            }
        },
    ] );
}
