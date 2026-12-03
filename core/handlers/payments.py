import json
import os
import uuid
from datetime import datetime, timezone
import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError
from payments.pey_adapter import create_codi_charge

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])
secrets_client = boto3.client("secretsmanager")
_SECRET_CACHE = None


def _get_secrets() -> dict:
    global _SECRET_CACHE
    if _SECRET_CACHE is None:
        raw = secrets_client.get_secret_value(SecretId=os.environ["SECRET_ARN"])["SecretString"]
        _SECRET_CACHE = json.loads(raw) if raw else {}
    return _SECRET_CACHE


def _res(status: int, body: dict, req_id: str) -> dict:
    body["requestId"] = req_id
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def lambda_handler(event: dict, context) -> dict:
    req_id = getattr(context, "aws_request_id", "local-req")
    method = event.get("httpMethod", "")
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}

    if method == "GET":
        payment_id = (event.get("pathParameters") or {}).get("id")
        resp = table.query(
            IndexName="GSI1",
            KeyConditionExpression=Key("GSI1PK").eq(f"PAYMENT#{payment_id}"),
        )
        items = resp.get("Items", [])
        if not items:
            return _res(404, {"code": "NOT_FOUND", "message": "Cobro no encontrado."}, req_id)
        item = items[0]
        out = {
            "paymentId": item["paymentId"],
            "orderId": item["orderId"],
            "amountMinor": int(item["amountMinor"]),
            "currency": item["currency"],
            "paymentStatus": item["paymentStatus"],
            "wooSyncStatus": item["wooSyncStatus"],
            "fulfillmentStatus": item["fulfillmentStatus"],
            "qrPayload": item.get("qrPayload", ""),
            "expiresAt": item["expiresAt"],
        }
        return _res(200, out, req_id)

    if method == "POST":
        api_key = headers.get("x-store-api-key")
        idem_key = headers.get("idempotency-key")
        if not api_key or not idem_key:
            return _res(400, {"code": "BAD_REQUEST", "message": "Falta X-Store-Api-Key o Idempotency-Key."}, req_id)

        secrets_data = _get_secrets()
        merchant = secrets_data.get("api_keys", {}).get(api_key)
        if not merchant:
            return _res(403, {"code": "FORBIDDEN", "message": "API Key de tienda inválida."}, req_id)

        body = json.loads(event.get("body") or "{}")
        order_id = body.get("orderId")
        amount_minor = body.get("amountMinor")
        currency = body.get("currency", "MXN")

        if not order_id or not isinstance(amount_minor, int) or amount_minor < 100 or currency != "MXN":
            return _res(400, {"code": "INVALID_INPUT", "message": "orderId, amountMinor (>=100) o currency inválidos."}, req_id)

        merchant_id = merchant["merchant_id"]
        # Verificar idempotencia
        existing_idem = table.get_item(Key={"PK": f"MERCHANT#{merchant_id}", "SK": f"IDEMP#{idem_key}"}).get("Item")
        if existing_idem:
            if existing_idem["orderId"] != order_id or int(existing_idem["amountMinor"]) != amount_minor:
                return _res(409, {"code": "IDEMPOTENCY_CONFLICT", "message": "Idempotency-Key usada con datos distintos."}, req_id)
            return _res(201, existing_idem["responseSnapshot"], req_id)

        charge = create_codi_charge(order_id, amount_minor, currency, merchant.get("pey", {}))
        payment_id = f"pay_{uuid.uuid4().hex[:20]}"
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        snapshot = {
            "paymentId": payment_id,
            "orderId": order_id,
            "amountMinor": amount_minor,
            "currency": currency,
            "paymentStatus": "pendiente",
            "wooSyncStatus": "pendiente",
            "fulfillmentStatus": "bloqueada",
            "qrPayload": charge["qrPayload"],
            "expiresAt": charge["expiresAt"],
        }

        try:
            table.put_item(
                Item={
                    "PK": f"MERCHANT#{merchant_id}",
                    "SK": f"ORDER#{order_id}",
                    "GSI1PK": f"PAYMENT#{payment_id}",
                    "GSI1SK": f"CHARGE#{charge['providerChargeId']}",
                    "providerChargeId": charge["providerChargeId"],
                    "createdAt": now_iso,
                    **snapshot,
                }
            )
            table.put_item(
                Item={
                    "PK": f"MERCHANT#{merchant_id}",
                    "SK": f"IDEMP#{idem_key}",
                    "orderId": order_id,
                    "amountMinor": amount_minor,
                    "responseSnapshot": snapshot,
                },
                ConditionExpression="attribute_not_exists(PK)",
            )
        except ClientError:
            return _res(409, {"code": "CONFLICT", "message": "Conflicto concurrente al crear intención."}, req_id)

        return _res(201, snapshot, req_id)

    return _res(405, {"code": "METHOD_NOT_ALLOWED", "message": "Método no permitido."}, req_id)
