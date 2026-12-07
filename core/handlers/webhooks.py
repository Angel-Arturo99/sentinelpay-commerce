import base64
import hashlib
import os
import time
from decimal import InvalidOperation

from botocore.exceptions import ClientError
from contract import cents, config, headers, key, pickup, response, table
from trust_engine.validator import validate_payment_match, verify_pey_webhook


def acknowledge_existing(item, state, notice):
    if item["paymentStatus"] != state:
        return response(409, {"status": item["paymentStatus"]})
    if (
        state == "confirmado"
        and item.get("providerTransaction") != notice["transactionId"]
    ):
        table.put_item(
            Item={
                "PK": item["PK"],
                "SK": "REVIEW#" + notice["transactionId"],
                "reason": "additional_payment",
                "orderId": item["orderId"],
            }
        )
    return response(200, {"accepted": True})


def lambda_handler(event, context):
    cfg = config()
    bind = cfg.get("bindings", {}).get(
        (event.get("pathParameters") or {}).get("binding")
    )
    if not bind:
        return response(401, {"error": "binding"})
    h = headers(event)
    try:
        raw = event.get("body") or ""
        raw = base64.b64decode(raw) if event.get("isBase64Encoded") else raw.encode()
        notice = verify_pey_webhook(raw, h, bind["webhook_secret"])
    except (ValueError, TypeError, UnicodeError):
        return response(401, {"error": "signature"})
    states = {
        "codi.qr.payment_received": "confirmado",
        "demo.payment.expired": "expirado",
        "demo.payment.failed": "fallido",
    }
    if not isinstance(notice, dict) or notice.get("type") not in states:
        return response(422, {"error": "unsupported_event"})
    mid = bind["merchant_id"]
    mode = "sandbox" if os.environ.get("PEY_MOCK_MODE") == "true" else "production"
    if bind.get("mode") != mode or (
        mode == "production" and notice["type"].startswith("demo.")
    ):
        return response(409, {"error": "environment_mismatch"})
    if notice["type"] == "codi.qr.payment_received":
        meta = notice.get("metadata") or {}
        ext = meta.get("externalMetadata", {}) if isinstance(meta, dict) else {}
        if (
            not isinstance(ext, dict)
            or not isinstance(notice.get("transactionId"), str)
            or not notice["transactionId"]
            or notice.get("apiKeyId") != bind.get("api_key_id")
            or not bind.get("api_key_id")
        ):
            return response(409, {"error": "provider_identity"})
        data = {
            "reference": ext.get("orderId"),
            "payment_id": ext.get("paymentId"),
            "currency": "MXN",
            "amount": notice.get("amount"),
            "beneficiary": notice.get("bankAccountId"),
            "charge_id": notice.get("codiQrId"),
        }
    else:
        if not bind.get("api_key_id") or notice.get("apiKeyId") != bind["api_key_id"]:
            return response(409, {"error": "provider_identity"})
        data = notice.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("reference"), str):
        return response(400, {"error": "invalid_reference"})
    k = key(mid, data["reference"])
    item = table.get_item(Key=k, ConsistentRead=True).get("Item")
    if not item:
        return response(503, {"error": "order_not_ready"})
    if item.get("mode") != mode or data.get("payment_id") != item.get("paymentId"):
        return response(409, {"error": "environment_mismatch"})
    try:
        ok, _ = validate_payment_match(
            int(item["amountMinor"]),
            cents(data.get("amount")),
            data.get("currency"),
            bind["beneficiary"],
            data.get("beneficiary"),
        )
    except (InvalidOperation, ValueError, TypeError):
        ok = False
    recovering = (
        item["paymentStatus"] == "creando"
        and notice["type"] == "codi.qr.payment_received"
    )
    closed_without_charge = (
        item["paymentStatus"] == "fallido" and item.get("GSI1SK") == "CLOSED"
    )
    if (
        not ok
        or not bind.get("beneficiary")
        or not isinstance(data.get("charge_id"), str)
        or not data["charge_id"]
        or (
            not recovering
            and not closed_without_charge
            and data["charge_id"] != item.get("providerChargeId")
        )
    ):
        return response(409, {"error": "charge_mismatch"})
    state = states[notice["type"]]
    if state == "confirmado" and item["paymentStatus"] in ("fallido", "expirado"):
        table.put_item(
            Item={
                "PK": item["PK"],
                "SK": "REVIEW#" + notice["transactionId"],
                "reason": "late_payment",
                "orderId": item["orderId"],
            }
        )
        return response(200, {"accepted": True})
    if not recovering and item["paymentStatus"] != "pendiente":
        return acknowledge_existing(item, state, notice)
    fields = {
        "paymentStatus": state,
        "noticeId": hashlib.sha256(h["webhook-id"].encode()).hexdigest(),
    }
    if recovering:
        fields.update(
            providerChargeId=data["charge_id"],
            GSI1PK="PAYMENT#" + item["paymentId"],
            GSI1SK="CHARGE#" + data["charge_id"],
        )
    if state == "confirmado":
        fields.update(
            fulfillmentStatus="disponible",
            providerTransaction=notice["transactionId"],
            tokenExpiresAt=int(time.time()) + 86400,
            redemptionTokenHash=hashlib.sha256(pickup(item, cfg).encode()).hexdigest(),
        )
    values = {":" + name: value for name, value in fields.items()}
    values[":pending"] = item["paymentStatus"]
    try:
        table.update_item(
            Key=k,
            UpdateExpression="SET " + ", ".join(f"{name}=:{name}" for name in fields),
            ConditionExpression="paymentStatus=:pending",
            ExpressionAttributeValues=values,
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        current = table.get_item(Key=k, ConsistentRead=True)["Item"]
        if current["paymentStatus"] != item["paymentStatus"]:
            return response(503, {"error": "retry_transition"})
        return acknowledge_existing(current, state, notice)
    # The DynamoDB stream persists this state transition alongside the update.
    return response(200, {"accepted": True})
