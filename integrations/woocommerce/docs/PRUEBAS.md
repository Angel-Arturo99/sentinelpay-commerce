# Reporte de pruebas · 2 de diciembre de 2026

**Resultado.** El paquete 0.1.0 pasó la instalación y activación con WP-CLI, los checkouts clásico y Blocks en navegador y la confirmación con HPOS activo en una tienda local. Todas las operaciones financieras utilizaron datos de prueba.

| Componente ejecutado | Versión o alcance |
|---|---|
| WordPress / WooCommerce | 6.9 / 10.4.3 |
| PHP / MariaDB | 8.3.36 x64 / 10.11.16, base independiente en Windows |
| Navegador | Microsoft Edge en modo headless, controlado por Playwright 1.56.1 |
| ZIP final | SHA-256 `30ec622dfc3fc1363528c6954661d669501f4060776e1e3682fe0f408cea7a4f` |

### Evidencia reproducible

| Prueba | Resultado observado | Reproducción |
|---|---|---|
| Paquete | Siete archivos, CRC correcto, contenido idéntico al fuente y mismo SHA-256 en dos empaquetados | `python tools/package.py` |
| Instalación | Instalación inicial en tienda limpia; reinstalación y activación de la compilación final desde ZIP | `bash dev/setup.sh` |
| Checkout clásico | Artículo virtual MXN, datos del comprador, método de pruebas visible, envío del formulario y redirección al pago del mock | `bash dev/browser.sh` |
| Checkout Blocks | Registro PHP/JS, etiqueta visible, formulario de bloques, Store API y redirección al mismo tipo de destino | `bash dev/browser.sh` |
| HPOS | Pedido pendiente tras redirección. Identidad e importe comprobados. Transacción persistida tras confirmación | `tests/integration.php` con WP-CLI |
| Firma y estados | Aviso sin firma rechazado, importe distinto rechazado, callback firmado sin confirmación de A conserva pendiente, notificación repetida sin efecto adicional | `tests/integration.php` |
| Timeout y recuperación | A simulado crea un cobro, la respuesta se pierde y el sondeo recupera exactamente el mismo ID. Confirmados reintento, rechazo de URL ajena, expiración y revisión de pago tardío | `tests/recovery.php` |
| Concurrencia | Dos procesos PHP con conexiones DB distintas recuperan el mismo pago. Dos callbacks concurrentes dejan una sola ejecución de payment_complete, también comprobada desde un tercer proceso | `python tests/race.py` |
| Callback por HTTP local | El servidor de WordPress contestó 401 a firma caducada y al perfil de producción sin credenciales, y 200 a una entrega válida de sandbox | `python tests/race.py` |
| Protocolo | Centavos sin flotantes, valores inválidos, orígenes, firma sobre bytes y vinculación estricta de identidad | `php tests/protocol.php` |
| Servidor mock | Alta concurrente, autenticación, conflicto de idempotencia, consulta y doble canje concurrente con un único éxito | `python tests/mock_contract.py` |
| Formato | Sintaxis PHP y JS comprobada. OpenAPI 3.1 validada con Redocly CLI 2.13.0, reglas spec. Compose 2.39.4 aceptó la configuración y se comprobaron las cuatro etiquetas de imágenes | CI y `docker compose config --quiet` |

Extracto de salida de la ejecución final en la tienda:

```text
PASS two checkout workers, same mock payment; two callbacks, one WooCommerce completion
PASS HPOS active
PASS gateway registered and configured
PASS repeat checkout returns same payment
PASS redirect leaves order pending
PASS reject unsigned event
PASS reject amount mismatch
PASS signed notification cannot override pending backend
PASS callback accepts duplicate
PASS payment_complete fires exactly once
PASS transaction persisted via HPOS CRUD
PASS lost POST response leaves checkout retryable
PASS reconciliation queued before first POST
PASS poll recovers original payment with the saved idempotency key
PASS pending payment schedules next poll
PASS unexpected screen origin refused
PASS authoritative expiry closes unpaid order
PASS late payment goes to manual review
PASS classic browser checkout redirects to sandbox payment screen
PASS blocks browser checkout redirects to sandbox payment screen
PASS HTTP callback, stale rejection and sandbox/production isolation
```

### Incidencias encontradas y corregidas

- El fixture inicial de Blocks solo insertaba el bloque exterior. La prueba de compra detectó la ausencia del formulario. El instalador ahora reutiliza el contenido completo de la página estándar de WooCommerce.
- Dos procesos simultáneos podían competir por la programación de la conciliación con el cron inicial. El plugin pasó a usar Action Scheduler y comprueba los argumentos de pedido y ronda antes de programar.
- El test de concurrencia detectó doble finalización por una copia del pedido leída antes de adquirir el bloqueo. La pasarela ahora descarta la caché de la petición después del bloqueo y vuelve a cargar el pedido. La prueba concurrente pasó en las repeticiones finales.
- El fixture SQLite conservaba un descriptor abierto en Windows al terminar la prueba. Se corrigió el cierre y se repitió la suite del mock.
- PHP local emitió un aviso de configuración por cargar dos veces OpenSSL. Las comprobaciones funcionales terminaron con código 0.

### Alcance pendiente

El motor Docker no está disponible en este equipo. Se validó el archivo Compose pero se ejecutó la tienda con PHP y MariaDB nativos. El flujo de GitHub Actions está preparado y no se lanzó externamente. El transporte del laboratorio redirige el origen ficticio por la red local. Quedan por comprobar la conexión TLS con los dominios reales, la integración AWS/Pey y el QR y canje reales de C. Los casos de recuperación ejecutan el trabajador y verifican el siguiente trabajo en cola; la ventana completa de reintentos no se esperó en tiempo real. La prueba de navegador cubre un artículo virtual y una configuración de tienda. No se ejecutó una matriz de versiones, una auditoría integral de accesibilidad ni una prueba de carga. El formulario reutiliza los controles y etiquetas de WooCommerce.

El contrato, los resultados de sandbox y el manual se entregan para revisión del equipo antes del plazo interno. La validación del bounty por la organización queda pendiente.

### Revisión del 3 de diciembre de 2026

Se repitieron las pruebas de protocolo PHP y del simulador Python, la validación de sintaxis PHP/JS y el empaquetado. Todas pasaron y el ZIP reconstruido coincide con el SHA-256 del 2 de diciembre. Studio devolvió cero sitios locales. Los resultados de checkout y HPOS son los de la ejecución del día 2. Para repetir la compra en Studio hace falta una tienda con WooCommerce y MySQL/MariaDB que admita GET_LOCK. Docker CLI tampoco estuvo disponible en esta revisión.

Con AWS Core se contrastó el requisito de publicar /v1/payments en la raíz del origen HTTPS configurado. Falta probar esa ruta contra el sandbox de A. Con las pautas de webhooks de Shopify App Builder se revisaron la firma sobre bytes originales, la comparación en tiempo constante y la deduplicación por evento. El paquete es de WooCommerce y la revisión no acredita funcionamiento en Shopify ni elegibilidad para su bounty.

### Tienda de WordPress Studio · ejecución posterior del 3 de diciembre

Se creó **SentinelPay Sandbox**, se instalaron WooCommerce 10.4.3 y el ZIP distribuible, y se trasladó la base inicial de SQLite a una instancia MariaDB 10.11.16 exclusiva de esta tienda. Se conservó la copia inicial fuera del sitio. La web y las pruebas se ejecutaron desde Studio con PHP 8.4.

| Prueba sobre localhost:8881 | Resultado |
|---|---|
| Compras con navegador, producto virtual 123.45 MXN | PASS en clásico y Blocks, hasta el destino de C interceptado por el navegador |
| tests/integration.php vía Studio | 10 comprobaciones aprobadas con HPOS activo |
| tests/recovery.php vía Studio | 7 comprobaciones aprobadas, incluida la recuperación del mismo cobro |
| Dos invocaciones concurrentes de checkout y dos de callback | Mismo identificador, dos respuestas 200 y una única finalización comprobada tras la recarga |
| Callback HTTP a la tienda | Firma caducada 401, perfil producción sin configurar 401, aviso válido 200 |
| Protocolo, mock y empaquetado | Aprobados otra vez; misma huella de la distribución |

La tienda quedó abierta en sandbox. El laboratorio simula los cobros y el navegador automatizado intercepta la URL reservada de la pantalla. La navegación manual se detiene en ese destino hasta conectar a C. Docker, la CI remota, la conexión con A/Pey y el pago con dinero real siguen pendientes.

### Integración de la rama feature/parte-b

Desde integrations/woocommerce pasaron el protocolo PHP, el contrato del simulador y la comprobación de sintaxis del plugin. El empaquetador reprodujo el SHA-256 de la entrega probada en Studio. Las compras en navegador corresponden a la ejecución en Studio descrita arriba. El flujo de GitHub Actions usa esta carpeta como directorio de trabajo.

### Integración de A, B y C · 6 de diciembre de 2026

Se ejecutaron los handlers del backend, la pantalla QR y el panel de canje junto con el ZIP instalado en Studio. MariaDB, WooCommerce y ambos navegadores de compra utilizaron sus recorridos normales. Moto proporcionó DynamoDB, stream, SQS y Secrets Manager. El emisor de pruebas firmó un aviso con el formato público de Pey; el backend verificó los datos del pago y envió su propio callback HMAC al sitio.

| Recorrido | Evidencia local |
|---|---|
| Checkout clásico → pantalla QR → aviso → WooCommerce → canje | Pedido 24 en processing, transacción pay_a918de344eed4fdaa8018123f7aeedc9; un canje confirmado y el segundo rechazado |
| Checkout Blocks → pantalla QR → aviso → WooCommerce → canje | Pedido 25 en processing, transacción pay_dd2e77721c4449388dd0edf56cc002cd; un canje confirmado y el segundo rechazado |
| Handler real de A con contrato B | Se comprobó alta, repetición, conflicto de clave, rechazo de firma, comercio/cuenta e importe, aviso firmado, token y canje |
| Conector de producción | Validación local de URL, cuerpo y respuesta del POST de Pey con transporte sustituido; cero cargos reales |
| Infraestructura | CDK generó la plantilla de la pila de desarrollo (siete Lambda, dos fuentes de eventos). Configuración combinada de Compose y contrato OpenAPI válidos |

En la primera prueba de Blocks se detectó un acceso incorrecto al resultado de pago en el puente de desarrollo. Se corrigió y se repitieron los dos recorridos. Las acciones de prueba de WooCommerce con cobros de ejecuciones anteriores pueden mostrar 404 cuando el emulador se reinicia. Para reproducir usa pedidos nuevos. Consulte docs/INTEGRACION.md en la raíz. El despliegue en AWS, la compra bancaria y la configuración de una demo pública requieren autorización y validación separadas.

### Correcciones de auditoría · 6 de diciembre de 2026

Rama local `integration/flujo-sentinelpay`. ZIP verificado en dos empaquetados con SHA-256 `0c1a8af5ed6d901a61ba59a8c102c974d75f679dd0eec1236e2c5542861b350e`. El empaquetador comprobó los siete archivos permitidos, sus bytes y el CRC.

| Comprobación | Resultado de esta revisión |
|---|---|
| SP-01, SP-02 | Ante timeout simulado en producción se llamó al proveedor una vez por intento. Se probaron recuperación por aviso firmado, recuperación del QR original por operador, cierre con evidencia de ausencia de cobro y revisión de abono tras el cierre. GET autenticado devuelve expired al consultar el QR vencido. |
| SP-03 | Protocolo PHP y prueba de capacidades de caché aprobados. Se comprobó rechazo seguro, opción explícita de caché dedicada y preferencia por flush_runtime. Sin prueba con un drop-in comercial Redis/Memcached. |
| SP-04, SP-08 | La sustitución del lease devolvió 503 controlado y un reintento sandbox completó el mismo intento. Un conflicto de pedido dejó sin crear la reserva rival. |
| SP-05, SP-06, SP-09 | Un lote mixto reintentó solo el mensaje fallido. El 409 del plugin pasó a revisión. Un segundo abono conservó la transacción original. Se verificaron la emisión SNS ante INSERT de revisión, el rechazo de una respuesta no JSON y el rechazo del evento demo sin identidad. |
| SP-07 | El bloqueo ya existe en la entrada de checkout. La prueba funcional comprobó la misma respuesta al repetir y una sola llamada a payment_complete al repetir los callbacks. |
| SP-10 | Código vencido válido devuelve 410. Canje válido registra fecha y operador. Se verificaron identidad individual y compatibilidad con la clave compartida en sandbox. |
| WordPress Studio | Instalación desde este ZIP y activación correctas. Checkout clásico y Blocks pasaron en Edge con pantalla QR, pago de prueba y canje único. HPOS, integración y recuperación pasaron por WP-CLI (10 y 7 comprobaciones). Los recorridos de navegador usaron el servicio de demostración que ya estaba en ejecución. La revisión del backend se probó por separado con Moto. |
| Herramientas | Seis pruebas de contrato Python, una del simulador independiente, protocolo PHP, prueba PHP de caché, sintaxis de PHP y JS, Ruff, Redocly y síntesis CDK de desarrollo aprobados. La plantilla incluye ReportBatchItemFailures. |

Compose validó la configuración. El motor Docker no estaba disponible; en esta revisión no se ejecutaron el arranque de contenedores ni el guion de carrera entre dos procesos de ese laboratorio. La CI se actualizó para ejecutar también la prueba de caché. No se ejecutó CI remota para estos cambios locales. El despliegue, la entrega SNS a un suscriptor real y el cobro con Pey siguen pendientes de autorización y pruebas de staging.
