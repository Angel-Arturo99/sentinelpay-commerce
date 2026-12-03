import base64
import json
import logging
import os
import boto3
from botocore.exceptions import ClientError
from trust_engine.validator import (
    generate_redemption_token,
    validate_payment_match,
    verify_pey_webhook,
)

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(os.environ["TABLE_NAME"])
sqs = boto3.client("sqs")
secrets_client = boto3.client("secretsmanager")
_SECRET_CACHE = None


def _get_secrets() -> dict:
    global _SECRET_CACHE
    if _SECRET_CACHE is None:
        raw = secrets_client.get_secret_value(SecretId=os.environ["SECRET_ARN"])["SecretString"]
        _SECRET_CACHE = json.loads(raw) if raw else {}
    return _SECRET_CACHE


def _extract_raw_body(event: dict) -> bytes:
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(body)
    return body.encode("utf-8")


def _res(status: int, body: dict, req_id: str) -> dict:
    body["requestId"] = req_id
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def lambda_handler(event: dict, context) -> dict:
    req_id = getattr(context, "aws_request_id", "local-req")
    binding = (event.get("pathParameters") or {}).get("binding")
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    raw_bytes = _extract_raw_body(event)

    webhook_id = headers.get("webhook-id")
    if not binding or not webhook_id:
        return _res(400, {"code": "BAD_REQUEST", "message": "Faltan parámetros o cabeceras firmadas."}, req_id)

    binding_cfg = _get_secrets().get("bindings", {}).get(binding)
    if not binding_cfg:
        return _res(401, {"code": "INVALID_BINDING", "message": "Vínculo desconocido."}, req_id)

    try:
        payload = verify_pey_webhook(raw_bytes, headers, binding_cfg["webhook_secret"])
    except ValueError:
        logger.warning("Firma inválida rechazada | binding=%s requestId=%s", binding, req_id)
        return _res(401, {"code": "INVALID_SIGNATURE", "message": "Firma o ventana temporal inválida."}, req_id)

    merchant_id = binding_cfg["merchant_id"]
    order_id = payload.get("data", {}).get("reference")
    received_minor = int(round(float(payload.get("data", {}).get("amount", 0)) * 100))
    currency = payload.get("data", {}).get("currency", "MXN")
    beneficiary = payload.get("data", {}).get("beneficiary", "")

    order_key = {"PK": f"MERCHANT#{merchant_id}", "SK": f"ORDER#{order_id}"}
    order_item = table.get_item(Key=order_key).get("Item")
    if not order_item:
        return _res(200, {"status": "orphan_event_logged"}, req_id)

    ok, reason = validate_payment_match(
        int(order_item["amountMinor"]),
        received_minor,
        currency,
        binding_cfg.get("beneficiary", ""),
        beneficiary,
    )

    # 1. Registrar evento idempotente
    try:
        table.put_item(
            Item={
                "PK": f"BINDING#{binding}",
                "SK": f"WEBHOOK#{webhook_id}",
                "orderId": order_id,
                "requestId": req_id,
            },
            ConditionExpression="attribute_not_exists(PK)",
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return _res(200, {"status": "duplicate_acknowledged"}, req_id)
        return _res(503, {"code": "DB_ERROR", "message": "Error transitorio de persistencia."}, req_id)

    if not ok:
        table.update_item(
            Key=order_key,
            UpdateExpression="SET paymentStatus = :ps, discrepancyReason = :r",
            ExpressionAttributeValues={":ps": "en_revision", ":r": reason},
        )
        return _res(200, {"status": "flagged_for_review"}, req_id)

    # 2. Confirmar pago y generar token de canje único (guardar solo el hash)
    token_data = generate_redemption_token()
    table.update_item(
        Key=order_key,
        UpdateExpression=(
            "SET paymentStatus = :ps, fulfillmentStatus = :fs, "
            "redemptionTokenHash = :th, tokenExpiresAt = :te"
        ),
        ConditionExpression="paymentStatus <> :ps",
        ExpressionAttributeValues={
            ":ps": "confirmado",
            ":fs": "disponible",
            ":th": token_data["token_hash"],
            ":te": token_data["expires_at"],
        },
    )

    # 3. Encolar sincronización hacia WooCommerce
    sqs.send_message(
        QueueUrl=os.environ["WOO_SYNC_QUEUE_URL"],
        MessageBody=json.dumps(
            {
                "merchantId": merchant_id,
                "orderId": order_id,
                "paymentId": order_item["paymentId"],
                "webhookId": webhook_id,
                "pickupToken": token_data["raw_token"],
            }
        ),
    )

    logger.info("Pago confirmado y encolado | orderId=%s requestId=%s", order_id, req_id)
    return _res(200, {"status": "confirmed"}, req_id)
