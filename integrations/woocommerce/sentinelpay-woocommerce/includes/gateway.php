<?php
namespace SentinelPay;
defined( 'ABSPATH' ) || exit;

final class Gateway extends \WC_Payment_Gateway {
    public function __construct() {
        $this->id = 'sentinelpay';
        $this->method_title = 'SentinelPay Commerce';
        $this->method_description = __( 'Configura el perfil del comercio en wp-config.php y selecciona el entorno correspondiente.', 'sentinelpay-woocommerce' );
        if ( ! wp_cache_supports( 'flush_runtime' ) && ! dedicated_cache_fallback() ) {
            $this->method_description .= ' ' . __( 'SentinelPay requiere una caché compatible con flush_runtime para sincronizar pedidos. El método está deshabilitado.', 'sentinelpay-woocommerce' );
        }
        $this->supports = [ 'products' ];
        $this->form_fields = [
            'enabled' => [ 'title' => __( 'Activar SentinelPay', 'sentinelpay-woocommerce' ), 'type' => 'checkbox', 'default' => 'no' ],
            'mode' => [ 'title' => __( 'Entorno', 'sentinelpay-woocommerce' ), 'type' => 'select', 'default' => 'sandbox',
                'options' => [ 'sandbox' => __( 'Pruebas', 'sentinelpay-woocommerce' ), 'production' => __( 'Producción', 'sentinelpay-woocommerce' ) ] ],
        ];
        $this->init_settings();
        $this->enabled = $this->get_option( 'enabled', 'no' );
        $this->title = $this->get_option( 'mode', 'sandbox' ) === 'sandbox'
            ? __( 'CoDi con SentinelPay (pruebas)', 'sentinelpay-woocommerce' ) : __( 'CoDi con SentinelPay', 'sentinelpay-woocommerce' );
        $this->description = __( 'Al confirmar el pedido se abrirá la pantalla de pago con el código QR.', 'sentinelpay-woocommerce' );
        add_action( 'woocommerce_update_options_payment_gateways_' . $this->id, [ $this, 'process_admin_options' ] );
    }
    public function is_available() {
        try {
            profile( $this->get_option( 'mode', 'sandbox' ) );
            return ( wp_cache_supports( 'flush_runtime' ) || dedicated_cache_fallback() ) && parent::is_available() && get_woocommerce_currency() === 'MXN';
        } catch ( Fault $e ) {
            return false;
        }
    }
    public function process_payment( $order_id ) {
        try {
            if ( ! $this->is_available() ) {
                throw new Fault( 'gateway_unavailable' );
            }
            $url = locked( $order_id, function ( $order ) {
                return checkout( $order, $this->get_option( 'mode', 'sandbox' ) );
            } );
            return [ 'result' => 'success', 'redirect' => $url ];
        } catch ( Fault $e ) {
            log_fault( $e, $order_id );
            wc_add_notice( __( 'No se pudo abrir el pago. Reintenta desde tu pedido o contacta a la tienda.', 'sentinelpay-woocommerce' ), 'error' );
            return [ 'result' => 'failure' ];
        }
    }
}
