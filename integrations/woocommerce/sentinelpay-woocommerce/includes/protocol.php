<?php
namespace SentinelPay;
defined( 'ABSPATH' ) || exit;

final class Fault extends \RuntimeException {}

function identifier( $value ): bool {
    return is_string( $value ) && preg_match( '/^[A-Za-z0-9_-]{1,100}$/D', $value ) === 1;
}

function cents( string $total ): int {
    if ( ! preg_match( '/^(\d{1,10})(?:\.(\d{1,2})0*)?$/D', $total, $m ) ) {
        throw new Fault( 'invalid_total' );
    }
    $amount = (int) $m[1] * 100 + (int) str_pad( $m[2] ?? '', 2, '0' );
    if ( $amount < 1 ) {
        throw new Fault( 'zero_total' );
    }
    return $amount;
}

// Restrict both API and shopper destinations to HTTPS DNS origins on port 443.
function origin( $url ): string {
    if ( ! is_string( $url ) || ! filter_var( $url, FILTER_VALIDATE_URL ) || preg_match( '/[\\\\\x00-\x20\x7f]/', $url ) ) {
        throw new Fault( 'invalid_url' );
    }
    $parts = parse_url( $url );
    if ( ($parts['scheme'] ?? '') !== 'https' || isset( $parts['user'] ) || isset( $parts['pass'] )
        || isset( $parts['fragment'] ) || ($parts['port'] ?? 443) !== 443
        || ! preg_match( '/^[a-z0-9.-]+$/iD', $parts['host'] ?? '' ) ) {
        throw new Fault( 'invalid_origin' );
    }
    return 'https://' . strtolower( $parts['host'] );
}

function profile( string $mode ): array {
    if ( ! in_array( $mode, [ 'sandbox', 'production' ], true ) ) {
        throw new Fault( 'invalid_mode' );
    }
    $key = 'SENTINELPAY_' . strtoupper( $mode );
    $p = defined( $key ) ? constant( $key ) : [];
    foreach ( [ 'merchant_id', 'api', 'screen', 'token', 'secret' ] as $field ) {
        if ( ! is_string( $p[$field] ?? null ) || $p[$field] === '' ) {
            throw new Fault( 'missing_configuration' );
        }
    }
    if ( ! identifier( $p['merchant_id'] ) || strlen( $p['secret'] ) < 32
        || preg_match( '/[\x00-\x20\x7f]/', $p['token'] )
        || origin( $p['api'] ) !== $p['api'] || origin( $p['screen'] ) !== $p['screen'] ) {
        throw new Fault( 'invalid_configuration' );
    }
    return $p;
}

function matches_payment( array $p, array $expected, string $id = '' ): void {
    foreach ( $expected as $key => $value ) {
        if ( ($p[$key] ?? null) !== $value ) {
            throw new Fault( 'payment_mismatch' );
        }
    }
    if ( ! identifier( $p['payment_id'] ?? null ) || ( $id !== '' && $p['payment_id'] !== $id )
        || ! in_array( $p['status'] ?? null, [ 'pending', 'paid', 'failed', 'expired' ], true ) ) {
        throw new Fault( 'invalid_payment' );
    }
}

function signed( string $body, string $time, string $signature, string $secret, int $now ): bool {
    return strlen( $body ) <= 4096 && preg_match( '/^[0-9]{10}$/D', $time )
        && abs( $now - (int) $time ) <= 300
        && hash_equals( hash_hmac( 'sha256', $time . '.' . $body, $secret ), $signature );
}
