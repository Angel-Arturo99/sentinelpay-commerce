=== SentinelPay Commerce para WooCommerce ===
Requires at least: 6.5
Requires PHP: 8.1
Stable tag: 0.1.0
License: GPLv2 or later

Pasarela CoDi para checkout clásico y Blocks, con almacenamiento HPOS.
El contrato del backend SentinelPay es provisional.

== Instalación ==
Instala WooCommerce antes de activar el ZIP. Configura en wp-config.php
SENTINELPAY_SANDBOX o SENTINELPAY_PRODUCTION como un array con merchant_id,
api, screen, token y secret. api y screen son orígenes HTTPS sin barra final.
Genera un secreto de callback distinto del token, de al menos 32 bytes.
Activa la pasarela en WooCommerce > Ajustes > Pagos, elige el entorno y MXN.
El comercio requiere una instancia del backend y una pantalla QR del equipo.
Consulta el manual del proyecto para la tienda de demostración y las pruebas.
