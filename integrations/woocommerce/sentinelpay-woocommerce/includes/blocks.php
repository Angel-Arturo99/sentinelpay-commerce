<?php
namespace SentinelPay;
defined( 'ABSPATH' ) || exit;

final class Blocks extends \Automattic\WooCommerce\Blocks\Payments\Integrations\AbstractPaymentMethodType {
    protected $name = 'sentinelpay';
    public function initialize() {
        $this->settings = get_option( 'woocommerce_sentinelpay_settings', [] );
    }
    private function gateway() {
        return WC()->payment_gateways()->payment_gateways()[ $this->name ] ?? null;
    }
    public function is_active() {
        return $this->gateway() && $this->gateway()->is_available();
    }
    public function get_payment_method_script_handles() {
        wp_register_script( 'sentinelpay-blocks', plugins_url( 'assets/blocks.js', FILE ),
            [ 'wc-blocks-registry', 'wc-settings', 'wp-element' ], '0.1.0', true );
        return [ 'sentinelpay-blocks' ];
    }
    public function get_payment_method_data() {
        $gateway = $this->gateway();
        return [ 'title' => $gateway->title, 'description' => $gateway->description, 'supports' => [ 'products' ] ];
    }
}
