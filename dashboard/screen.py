"""Customer-facing Lambda. A random capability in the QR-page link gates each view."""

import base64
import hashlib
import hmac
import io
import time
from datetime import UTC, datetime
from html import escape

import segno
from contract import config, lookup, pickup


def html(code, content):
    body = (
        """<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>SentinelPay · Pago</title><style>body{margin:3rem auto;max-width:34rem;padding:0 1rem;font:1.15rem/1.55 system-ui;color:#153635}img{display:block;width:min(16rem,100%)}code{overflow-wrap:anywhere}</style><main>"""
        + content
        + "</main></html>"
    )
    return {
        "statusCode": code,
        "headers": {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; frame-ancestors 'none'",
        },
        "body": body,
    }


def lambda_handler(event, context):
    item = lookup((event.get("pathParameters") or {}).get("id"))
    ticket = (event.get("queryStringParameters") or {}).get("t", "")
    if not item or not hmac.compare_digest(
        item["ticketHash"], hashlib.sha256(ticket.encode()).hexdigest()
    ):
        return html(404, "<h1>Enlace de pago no disponible</h1>")
    amount = int(item["amountMinor"])
    brand = (
        "SentinelPay · Sandbox de pruebas"
        if item["mode"] == "sandbox"
        else "SentinelPay · CoDi"
    )
    content = f"<p>{brand}</p><h1>Pedido {escape(item['orderId'])}</h1><p>Total: <strong>${amount // 100}.{amount % 100:02} MXN</strong></p>"
    if item["paymentStatus"] == "pendiente":
        if datetime.now(UTC) >= datetime.fromisoformat(item["expiresAt"]):
            return html(
                200,
                content
                + "<h2>QR vencido</h2><p>Si ya pagaste, actualiza para consultar la confirmación. Para otro intento contacta con la tienda.</p>",
            )
        buffer = io.BytesIO()
        segno.make_qr(item["qrPayload"]).save(buffer, kind="png", scale=6)
        src = base64.b64encode(buffer.getvalue()).decode()
        instruction = (
            "QR de demostración sin valor bancario."
            if item["mode"] == "sandbox"
            else "Escanea el QR desde tu aplicación bancaria y comprueba el importe."
        )
        content += f'<h2>Pendiente de pago</h2><p>{instruction}</p><img alt="Código QR del cobro" src="data:image/png;base64,{src}"><p>Actualiza esta página para consultar el resultado.</p>'
    elif item["paymentStatus"] == "confirmado":
        content += "<h2>Pago confirmado</h2>"
        if item["fulfillmentStatus"] == "canjeada":
            content += "<p>Pedido entregado.</p>"
        elif int(item["tokenExpiresAt"]) >= time.time():
            content += (
                "<p>Presenta este código para recoger tu pedido.</p><code>"
                + pickup(item, config())
                + "</code>"
            )
        else:
            content += "<p>El código de recogida venció. Contacta a la tienda.</p>"
    else:
        content += "<h2>Cobro cerrado sin pago</h2>"
    return html(200, content)
