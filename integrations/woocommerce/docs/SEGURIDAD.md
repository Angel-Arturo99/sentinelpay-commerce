# Seguridad y recuperación

**Límite de confianza.** El navegador elige el método de pago. Solo una lectura autenticada a A puede completar el pedido. Antes de actuar se comprueban entorno, comercio, moneda, pedido, importe exacto y payment_id. Las notificaciones tienen firma sobre el cuerpo original y un límite de tiempo. Los IDs recientes de evento se guardan con el pedido. Un evento nuevo o antiguo refirmado también pasa por la comprobación del estado persistido.

**Concurrencia.** La pasarela, el callback y el trabajador de conciliación usan un bloqueo por tienda y pedido en la conexión MySQL/MariaDB. Tras adquirirlo se descarta la caché local de esa petición. El pedido se vuelve a leer mediante CRUD. Se requiere una conexión con afinidad a la misma base primaria, soporte de GET_LOCK y una estrategia de invalidación de caché compatible. Verificar estos requisitos en alojamientos con proxies SQL o cachés personalizadas. La garantía cubre escritores de SentinelPay. Ediciones manuales, fallos del servidor en mitad de hooks de terceros y efectos externos de extensiones requieren conciliación.

**Red y secretos.** Activar HTTPS tanto en la tienda como en A y C. El cliente utiliza la API HTTP segura de WordPress, verificación de certificados, sin saltos HTTP, con límite de tiempo de ocho segundos y tamaño de respuesta limitado. El navegador solo recibe la URL del origen exacto de C. Mantener separado el secreto de firma del token Bearer, con valores aleatorios distintos en cada entorno. Configurar en A el callback de la tienda administrativamente. Mantener privados los registros de proxy y excluir Authorization, claves, cuerpos y URLs de pago de las herramientas de diagnóstico. El logger del plugin registra códigos de fallo e ID local de pedido.

**Operación.** Consultar WooCommerce → Estado → Registros, fuente `sentinelpay`, y las acciones programadas del grupo `sentinelpay`. El primer sondeo se agenda a un minuto. Los siguientes aumentan hasta una hora y finalizan tras la ronda 54. En tiendas de bajo tráfico usar un cron del servidor que ejecute los trabajos de WordPress. Configurar con A el vencimiento del cobro y ajustar la reserva de inventario de WooCommerce para que cubra esa ventana.

| Situación | Acción |
|---|---|
| Timeout de creación | Reintentar el mismo pedido. El intento conserva su UUID y los datos originales. |
| Backend no disponible o binding_pending | El comprador puede reintentar. A puede repetir el callback y el sondeo recupera la consulta. |
| order_changed, transaction_conflict o discrepancia | Revisar pedido e identidad en A. Mantener el pedido detenido. |
| late_payment_manual_review | Conciliar el abono con A y comprobar existencias antes de una decisión manual. |
| reconciliation_window_ended o schedule_failed | Revisar acciones y conectividad. Con credenciales vigentes, solicitar reenvío firmado de A. |
| Cobro expirado o fallido | Confirmar estado terminal en A. Generar un pedido nuevo para otro intento. |
| Rotación de credenciales | Coordinar en A el cambio por entorno y reenviar avisos con el secreto nuevo. Conservar el perfil del entorno de pedidos abiertos. |

El sandbox puede completar pedidos de prueba y ejecutar los hooks habituales de WooCommerce. Usar una tienda aislada con correos y logística de demostración. El laboratorio publica únicamente el puerto local de la tienda. El simulador y su puente pertenecen al entorno de desarrollo. No distribuirlos con el plugin.

**Caché de pedidos.** El plugin utiliza flush_runtime bajo el bloqueo. Si el proveedor de caché carece de esa capacidad, oculta el método en ambos checkouts y explica la causa en los ajustes. En una instalación con caché exclusivamente dedicada a esa tienda puede configurarse `define( 'SENTINELPAY_DEDICATED_CACHE_FLUSH', true );` en wp-config.php. En ese caso vacía la caché completa bajo el bloqueo, con coste de rendimiento. Mantén esa opción desactivada en cachés compartidas. Comprueba el resultado con dos trabajadores y el drop-in elegido antes de activar cobros.
