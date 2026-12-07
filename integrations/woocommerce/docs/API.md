# Contrato de la integración WooCommerce

El [contrato](../contracts/openapi.json) corresponde al backend SentinelPay de esta rama. Los endpoints de Pey y la configuración del comercio están en la [guía de integración](../../../docs/INTEGRACION.md). Para canjear, el personal presenta el código de recogida en el campo `token` además de `payment_id`. Validar en staging antes de activar producción.

| Emisor → destino | Operación | Resultado |
|---|---|---|
| B → A | POST /v1/payments, Bearer del comercio e Idempotency-Key | A persiste el intento y devuelve el mismo payment_id ante reintentos. |
| B → A | GET /v1/payments/{id}, mismo Bearer | A devuelve identidad completa y estado autoritativo. |
| A → B | POST al callback REST de la tienda y entorno | B verifica firma, asocia pedido y vuelve a consultar a A. |
| Personal autorizado de C → A | POST /v1/fulfillment/redeem | A valida autorización, pertenencia y pago, y consume el canje una vez. B carece de permiso de canje. |

### Crear el cobro

El cuerpo de ejemplo en [create.json](../tests/fixtures/create.json) representa un pedido de 123.45 MXN. Los centavos son un entero JSON, el ID interno del pedido es una cadena decimal y el comercio es fijo por perfil. A debe vincular el token a un único comercio, instalación y entorno. A conserva la clave UUID de idempotencia y el cuerpo en una operación atómica. Un reintento idéntico recupera el cobro original. Una clave reutilizada con otro cuerpo da 409. Conservar el registro al menos durante toda la vida del pedido y su conciliación.

El [ejemplo de respuesta](../tests/fixtures/payment.json) incluye la URL HTTPS de C cuando el cobro está pendiente. A entrega una URL opaca y acotada al pago, sin credenciales del comercio. C sirve el QR y los mensajes de espera y caducidad, y evita redirecciones abiertas. La navegación de vuelta a la tienda es informativa. B no expone una ruta de éxito invocable por el comprador. Un retorno directo a la ficha de un pedido de invitado requerirá acordar con A y C el tratamiento de la clave privada de WooCommerce.

### Firmar y procesar el callback

Usar los bytes exactos del cuerpo. El cuerpo máximo es de 4096 bytes. Cabeceras: `Content-Type: application/json`, `X-SP-Time` con 10 dígitos Unix UTC, y `X-SP-Signature` con el HMAC SHA-256 hexadecimal en minúscula. Ejemplo para A en Python:

```python
timestamp = str(int(time.time()))
raw = json.dumps(event, separators=(",", ":")).encode("utf-8")
signature = hmac.new(secret.encode(), timestamp.encode("ascii") + b"." + raw, hashlib.sha256).hexdigest()
```

Enviar exactamente `raw` con el mismo timestamp. [event.json](../tests/fixtures/event.json) muestra un evento ficticio. Registrar en A la URL real de WordPress, que puede usar `?rest_route=` en instalaciones con enlaces simples. WordPress acepta ±300 segundos. A debe sincronizar relojes y mantener el mismo event_id al reintentar, renovando fecha y firma.

| Resultado B | Tratamiento en A |
|---|---|
| 200 | Acusar recibo, también para una entrega duplicada. |
| 400 / 401 | Revisar forma del evento, reloj, destino y secreto. |
| 409 | Investigar discrepancia o pago tardío sin modificar inventario ni liberar recogida. |
| 503 / timeout | Reintentar con espera creciente. Puede ocurrir si el callback llega antes de persistirse payment_id. |

A publica el estado consultable **antes** del callback. El plugin acepta `pending`, `paid`, `expired` y `failed`. A garantiza que los tres últimos son terminales. La confirmación pagada conserva la semántica de WooCommerce para inventario, avisos y estado processing/completed. El canje y el comprobante de recogida son decisiones de A y C. La cabecera de personal en el mock es una capacidad ficticia que requiere diseño de identidad real antes de desplegar.

### Límites operativos

B configura un API por origen, por lo que A debe servir las rutas desde la raíz o mapear allí su etapa de API Gateway. La Lambda Python de A puede aplicar escrituras condicionales en DynamoDB para idempotencia y canje. La infraestructura y su despliegue mediante AWS CDK siguen a cargo de A. B entrega únicamente el consumidor WooCommerce y el laboratorio local.
