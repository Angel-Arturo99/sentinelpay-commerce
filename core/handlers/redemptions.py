import json
import os
import time
import uuid
from datetime import datetime, timezone
import boto3
from botocore.exceptions import ClientError
from trust_engine.validator import verify_token_hash

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])


def _res(status: int, body: dict, req_id: str) -> dict:
    body["requestId"] = req_id
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def lambda_handler(event: dict, context) -> dict:
    req_id = getattr(context, "aws_request_id", "local-req")
    order_id = (event.get("pathParameters") or {}).get("id")
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    merchant_id = headers.get("x-merchant-id")
    idem_key = headers.get("idempotency-key")

    body = json.loads(event.get("body") or "{}")
    raw_token = body.get("token", "")

    if not order_id or not merchant_id or not raw_token or not idem_key:
        return _res(400, {"code": "BAD_REQUEST", "message": "Faltan datos requeridos para el canje."}, req_id)

    order_key = {"PK": f"MERCHANT#{merchant_id}", "SK": f"ORDER#{order_id}"}
    order_item = table.get_item(Key=order_key).get("Item")
    if not order_item:
        return _res(404, {"code": "NOT_FOUND", "message": "Pedido no encontrado."}, req_id)

    if order_item.get("fulfillmentStatus") == "canjeada":
        return _res(409, {"code": "ALREADY_REDEEMED", "message": "Este pedido ya fue entregado."}, req_id)

    if order_item.get("paymentStatus") != "confirmado" or order_item.get("fulfillmentStatus") != "disponible":
        return _res(403, {"code": "NOT_ELIGIBLE", "message": "El pago aún no está confirmado para entrega."}, req_id)

    if int(time.time()) > int(order_item.get("tokenExpiresAt", 0)):
        return _res(410, {"code": "TOKEN_EXPIRED", "message": "El token de recogida expiró."}, req_id)

    if not verify_token_hash(raw_token, order_item.get("redemptionTokenHash", "")):
        return _res(403, {"code": "INVALID_TOKEN", "message": "Token de recogida inválido."}, req_id)

    folio = f"CANJE-{uuid.uuid4().hex[:6].upper()}"
    redeemed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Escritura condicional atómica: garantiza que entre 2 operadores concurrentes solo 1 gane
    try:
        table.update_item(
            Key=order_key,
            UpdateExpression="SET fulfillmentStatus = :redeemed, redemptionFolio = :f, redeemedAt = :t",
            ConditionExpression="fulfillmentStatus = :avail AND paymentStatus = :conf",
            ExpressionAttributeValues={
                ":redeemed": "canjeada",
                ":f": folio,
                ":t": redeemed_at,
                ":avail": "disponible",
                ":conf": "confirmado",
            },
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return _res(409, {"code": "ALREADY_REDEEMED", "message": "Canje concurrente rechazado: ya fue entregado."}, req_id)
        return _res(503, {"code": "DB_ERROR", "message": "Error al registrar canje."}, req_id)

    return _res(
        201,
        {
            "redemptionFolio": folio,
            "orderId": order_id,
            "fulfillmentStatus": "canjeada",
            "redeemedAt": redeemed_at,
        },
        req_id,
    )
