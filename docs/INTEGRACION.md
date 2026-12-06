# Flujo integrado de SentinelPay

La pasarela conserva el ZIP 0.1.0 y su contrato en centavos MXN. El backend autentica al comercio con Bearer, reserva el intento antes de emitir el QR y comprueba comercio, entorno y pedido. La tienda solo completa el pedido después de consultar el cobro a A. La página de pago de C contiene una capacidad aleatoria por cobro. El personal consulta el estado y canjea el código mediante el panel.

## Repetir con Docker

Desde `integrations/woocommerce`, en Bash con Docker Compose, Python y Node:

```bash
bash dev/setup.sh
docker compose -f compose.yaml -f compose.full.yaml up --build -d --wait
python3 -m venv /tmp/sentinelpay-dev
/tmp/sentinelpay-dev/bin/python -m pip install -r dev/full-stack-requirements.txt
npm install --no-save playwright@1.56.1
npx playwright install chromium
SP_FULL_STACK=/tmp/sentinelpay-dev/bin/python bash dev/browser.sh
```

La tienda Docker está en http://127.0.0.1:18967. El panel local está en http://127.0.0.1:18969/v1/staff. La prueba abre ambos checkouts, comprueba el QR real de la pantalla, simula al proveedor enviando un evento firmado, visualiza el código de recogida y comprueba aceptación y rechazo del doble canje. La clave ficticia del personal es `local-demo-staff`. El proveedor, DynamoDB, Secrets Manager, el stream y SQS están emulados. El proceso de desarrollo mantiene esos servicios en memoria: un reinicio requiere compras nuevas. Las credenciales de la demo son públicas y exclusivas del laboratorio.

## Usar el Studio instalado en Windows

La tienda SentinelPay Sandbox usa WooCommerce y MariaDB. Abre la sección de Studio del manual del módulo para iniciar sus dependencias. Para el modo integrado, con la tienda local seleccionada, conserva el MU-plugin de transporte y copia también `dev/studio-integrated.php` a `wp-content/mu-plugins`. Desde la raíz del repo crea un entorno Python 3.11 o 3.12, instala `integrations/woocommerce/dev/full-stack-requirements.txt` y ejecuta `python integrations/woocommerce/dev/whole_stack.py`. La instalación verificada ya tiene el entorno bajo `%LOCALAPPDATA%\SentinelPayStudio\integration-env`.

1. Añade el producto virtual al carrito y realiza el pedido.
2. La pantalla muestra un QR de demostración y la URL contiene `pay_...`. Trata el enlace completo como privado.
3. Para simular al proveedor, usa el mismo Python con `integrations/woocommerce/dev/whole_stack.py --settle pay_...` desde la raíz. Solo acepta un pago creado en el laboratorio. El navegador del comprador carece de controles para confirmar abonos.
4. Actualiza la pantalla para consultar el pago y obtener el código de recogida. El personal introduce el ID de cobro, su clave y el código en el panel. WooCommerce muestra el ID de transacción del backend.

Retira solo el MU-plugin `studio-integrated.php` si necesitas volver al mock aislado. Ninguno de los dos MU-plugins pertenece al ZIP.

## AWS y Pey

El stack CDK incluye API Gateway, siete Lambda Python, DynamoDB con stream, SQS y Secrets Manager. El stream de la transición de pago alimenta la cola de WooCommerce. Los errores de entrega conservan el mensaje para reintento. El plugin también hace conciliación programada. Por defecto el stack es de desarrollo y la emisión bancaria está desactivada.

En `infrastructure/`, con Python 3.12, instala `requirements.txt` y ejecuta `cdk synth`. Se empaquetan `core/`, `dashboard/`, segno y standardwebhooks. Para una puesta en servicio autorizada, el equipo debe proporcionar un sitio HTTPS accesible, la configuración del comercio y las credenciales de Pey. La opción CDK explícita `-c peyLive=true` separa el stack de producción del de pruebas. Usar identificadores de comercio, claves y secretos distintos por entorno. En la pasarela introducir solo el **origen** de API Gateway, sin la etapa /v1. El secreto tiene esta estructura (nombres ilustrativos):

```json
{
  "api_keys": {"<token WooCommerce>": {"merchant_id":"tienda","mode":"production"}},
  "merchants": {"tienda": {
    "screen_base":"https://api.example.org/v1/pay",
    "callback_url":"https://tienda.example.org/wp-json/sentinelpay/v1/callback/production",
    "callback_secret":"<secreto compartido con WooCommerce, mínimo 32 bytes>",
    "pickup_secret":"<secreto aleatorio privado, mínimo 32 bytes>",
    "staff_token":"<secreto exclusivo del personal>",
    "pey":{"api_key":"<credencial privada>","bank_account_id":"<cuenta de cobro activa>"}
  }},
  "bindings": {"<binding>":{"merchant_id":"tienda","mode":"production","api_key_id":"<ID de la clave>",
    "beneficiary":"<mismo bankAccountId>","webhook_secret":"<secreto Standard Webhooks>"}}
}
```

Configura en Pey la URL HTTPS `/v1/events/pey/{binding}`. El adaptador usa [POST /codi/qr](https://docs.pey.mx/docs/api/create-qr/) y verifica [codi.qr.payment_received](https://docs.pey.mx/docs/webhooks/codi/qr/), importe, cuenta receptora, API key, IDs de cobro y pedido. Un QR admite varios abonos: el segundo transactionId distinto requiere conciliación y no habilita una segunda entrega. Ante una respuesta ambigua al crear un QR productivo, el intento queda para revisión y no vuelve a emitir otro QR automáticamente. Conserva los secretos mientras haya pedidos abiertos. El código de recogida caduca a las 24 horas.

## Verificación antes de producción

Ejecuta `python tests/unit/test_checkout_contract.py` con las dependencias de desarrollo y la prueba de navegador descrita arriba. En staging, valida con autorización la entrega HTTPS desde el proveedor, la política de reintentos y la cola de errores, y confirma la conciliación y el canje con el equipo. Las pruebas locales no acreditan un pago bancario ni un despliegue AWS. Las filas del prototipo anterior que carezcan de comercio, entorno, ticket e identidad de proveedor deben conciliarse antes de migrar datos reales.
