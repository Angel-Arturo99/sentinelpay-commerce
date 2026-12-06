import base64
import hmac
import json
from html import escape
from urllib.parse import parse_qs

from contract import config, lookup, profile
from handlers import redemptions

from dashboard.screen import html

FORM = """<h1>Recogidas</h1><p>Panel de tienda · SentinelPay</p>
<form method="post"><p><label>Identificador del cobro <input required name="payment_id"></label></p>
<p><label>Clave del personal <input required type="password" name="staff" autocomplete="off"></label></p>
<p><label>Código presentado por el cliente <input name="token" autocomplete="off"></label></p>
<button name="action" value="consult">Consultar</button> <button name="action" value="redeem">Confirmar entrega</button></form>"""


def page(code, message=""):
    result = html(code, FORM + "<p role='status'>" + escape(message) + "</p>")
    result["headers"]["Content-Security-Policy"] += "; form-action 'self'"
    return result


def lambda_handler(event, context):
    if event.get("httpMethod") == "GET":
        return page(200)
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    form = {k: v[0] for k, v in parse_qs(raw).items()}
    cfg = config()
    for bearer, account in cfg.get("api_keys", {}).items():
        staff = profile(cfg, account["merchant_id"]).get("staff_token", "")
        if staff and hmac.compare_digest(staff, form.get("staff", "")):
            break
    else:
        return page(403, "Clave del personal incorrecta.")
    pid = form.get("payment_id", "")
    item = lookup(pid)
    if (
        not item
        or item.get("merchant_id") != account["merchant_id"]
        or item.get("mode") != account["mode"]
    ):
        return page(404, "Cobro no encontrado.")
    if form.get("action") == "consult":
        return page(
            200,
            f"Pedido {item['orderId']} · Pago {item['paymentStatus']} · Recogida {item['fulfillmentStatus']}",
        )
    event = {
        "body": json.dumps({"payment_id": pid, "token": form.get("token", "")}),
        "headers": {"Authorization": "Bearer " + bearer, "X-Staff-Token": staff},
    }
    reply = redemptions.lambda_handler(event, context)
    data = json.loads(reply["body"])
    return page(
        reply["statusCode"],
        "Entrega registrada: " + data["folio"]
        if data.get("redeemed")
        else "Entrega rechazada. Comprueba el código y el estado.",
    )
