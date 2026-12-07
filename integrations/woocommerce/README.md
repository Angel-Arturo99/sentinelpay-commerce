# SentinelPay Commerce para WooCommerce

**Módulo B · MVP 0.1.0 · entrega interna del 6 de diciembre de 2026.** El plugin ofrece CoDi en el checkout clásico y en Checkout Blocks. A crea y verifica el cobro. C muestra el QR. WooCommerce conserva el pedido pendiente hasta que la consulta autenticada a A confirma el pago.

## Instalar el ZIP

1. En una tienda con WordPress, PHP 8.1+ y WooCommerce activo, abre **Plugins → Añadir plugin → Subir plugin**. Selecciona [dist/sentinelpay-woocommerce.zip](dist/sentinelpay-woocommerce.zip), instala y activa. La combinación probada figura en [el reporte](docs/PRUEBAS.md).
2. En `wp-config.php`, antes de cargar `wp-settings.php`, configura el perfil. Inyecta los valores privados desde el entorno del servidor. Cada instalación y entorno debe tener su propio comercio o identificador de comercio exclusivo en A.

```php
define( 'SENTINELPAY_SANDBOX', [
    'merchant_id' => getenv( 'SP_TEST_MERCHANT_ID' ),
    'api'         => getenv( 'SP_TEST_API_ORIGIN' ),
    'screen'      => getenv( 'SP_TEST_SCREEN_ORIGIN' ),
    'token'       => getenv( 'SP_TEST_API_TOKEN' ),
    'secret'      => getenv( 'SP_TEST_CALLBACK_SECRET' ),
] );
```

3. Introduce los orígenes HTTPS exactos, en minúsculas y sin barra final. Usa DNS público con certificado válido y puerto 443. Configura una moneda base **MXN**. Se recomienda PHP de 64 bits para todo el rango de centavos del contrato.
4. En **WooCommerce → Ajustes → Pagos → SentinelPay Commerce**, activa la pasarela, elige **Pruebas** y guarda. Confirma que el comprador ve la etiqueta de pruebas. Una configuración incompleta oculta el método.
5. Selecciona la página de finalizar compra en **WooCommerce → Ajustes → Avanzado**. Admite la página estándar de bloques y una página con `[woocommerce_checkout]`. HPOS puede habilitarse en **Ajustes → Avanzado → Características** según el estado de migración de la tienda.
6. Entrega a A la URL REST que devuelve `rest_url('sentinelpay/v1/callback/sandbox')`. Configura allí el secreto de esa instalación y el destino fijo. Comprueba que el sitio recibe POST por HTTPS y que se ejecutan las acciones programadas de WooCommerce.
7. Para producción crea `SENTINELPAY_PRODUCTION` con cinco valores propios y selecciona **Producción**. Conserva el perfil anterior mientras existan cobros pendientes. A y C deben validar sus orígenes y el contrato antes de usar dinero real.

## Levantar la tienda local

Requisitos del laboratorio: Docker Compose v2, Bash, curl y Python 3. El primer arranque descarga imágenes oficiales y WooCommerce 10.4.3. Desde `integrations/woocommerce/`:

```bash
bash dev/setup.sh
docker compose run --rm -T cli eval-file /project/tests/integration.php
docker compose run --rm -T cli eval-file /project/tests/recovery.php
python3 tests/race.py
```

La tienda escucha en `http://127.0.0.1:18967`. La cuenta de la tienda desechable es `demo` con contraseña `local-lab-only`. El instalador crea un artículo virtual MXN y dos páginas de compra. Cada nueva ejecución de setup añade fixtures. Para detener el laboratorio conservando pedidos, usa `docker compose down`.

El simulador usa una base SQLite propia y datos ficticios. La tienda local utiliza un MU-plugin de desarrollo para conectar el origen reservado al simulador de Docker. El ZIP de distribución contiene únicamente la pasarela. El destino de C es un dominio reservado que el navegador de pruebas intercepta para mostrar una pantalla de demostración. Una visita manual a ese dominio requiere la pantalla real de C o la prueba de navegador.

## Repetir la verificación

```bash
php tests/protocol.php
php tests/cache.php
python3 tests/mock_contract.py
npm install --no-save playwright@1.56.1
npx playwright install chromium
bash dev/browser.sh
python3 tools/package.py
```

Las pruebas de navegador recorren carritos y pedidos nuevos con ambas páginas, seleccionando la página correspondiente en WooCommerce. Para usar un Chromium instalado, define `CHROMIUM_PATH`. El empaquetador comprueba CRC, lista de contenidos y equivalencia byte a byte con el código fuente. Guarda la suma SHA-256 junto al ZIP. En Windows se puede consultar con `Get-FileHash dist/sentinelpay-woocommerce.zip`.

## Archivos de entrega

- [Contrato OpenAPI](contracts/openapi.json), [ejemplos JSON](tests/fixtures/) y [acuerdo pendiente con A y C](docs/API.md).
- [Controles de seguridad y operación](docs/SEGURIDAD.md).
- [Resultados y limitaciones de las pruebas](docs/PRUEBAS.md).
- [Checklist del bounty](docs/ENTREGA.md) y [flujo de CI](../../.github/workflows/woocommerce.yml).

## Referencias de implementación

- WooCommerce documenta el contrato de `WC_Payment_Gateway` y el tratamiento de la confirmación del pago. [Payment Gateway API](https://developer.woocommerce.com/docs/features/payments/payment-gateway-api/)
- El método de Blocks se registra en PHP y JavaScript y delega el procesamiento a la pasarela. [Payment method integration](https://developer.woocommerce.com/docs/block-development/extensible-blocks/cart-and-checkout-blocks/checkout-payment-methods/payment-method-integration/)
- La extensión declara HPOS y utiliza objetos de pedido y metadatos CRUD. [HPOS extension recipe book](https://developer.woocommerce.com/docs/features/orders/high-performance-order-storage/recipe-book/)
- El cliente usa la validación de destinos HTTP de WordPress. [wp_safe_remote_request](https://developer.wordpress.org/reference/functions/wp_safe_remote_request/)

## Tienda instalada en WordPress Studio para este equipo

Abre [SentinelPay Sandbox](http://localhost:8881) o [la administración](http://localhost:8881/wp-admin/) desde Studio. Para revisar el ejemplo, [añade el artículo de 123.45 MXN al carrito](http://localhost:8881/?add-to-cart=12) y [abre el checkout de bloques](http://localhost:8881/?page_id=14). El destino reservado de C solo se visualiza en la prueba automatizada. Los pedidos y sus transacciones se pueden consultar desde WooCommerce.

Después de reiniciar Windows, ejecuta desde PowerShell en la carpeta del proyecto:

```powershell
.\dev\start-studio-services.ps1
```

Después inicia **SentinelPay Sandbox** desde Studio. El script recupera los servicios de MariaDB y del simulador de esta instalación. Se usan los puertos de loopback 33968 y 18968. Los datos y el respaldo de SQLite están fuera del directorio público, en la carpeta SentinelPayStudio de los datos locales de tu usuario. Mantén esos archivos fuera de cualquier distribución o repositorio.

Para integrar a A y C, usa una tienda de staging HTTPS con una base propia, instala solo el ZIP y configura el perfil sandbox con los orígenes y secretos del equipo según este manual. El MU-plugin local-transport.php es exclusivo del laboratorio. El callback de localhost solo es alcanzable desde este equipo. Comprueba una compra completa con el QR de C y la confirmación de A antes de solicitar autorización para activar producción.
