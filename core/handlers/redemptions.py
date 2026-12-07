import time
import uuid

from botocore.exceptions import ClientError
from contract import (
    body,
    config,
    headers,
    key,
    lookup,
    merchant,
    operator_id,
    profile,
    response,
    table,
)
from trust_engine.validator import verify_token_hash


def lambda_handler(event, context):
    cfg = config()
    account = merchant(event, cfg)
    if not account:
        return response(401, {"error": "unauthorized"})
    mid = account["merchant_id"]
    operator = operator_id(
        profile(cfg, mid), headers(event).get("x-staff-token"), account["mode"]
    )
    if not operator:
        return response(403, {"error": "staff_required"})
    try:
        data = body(event)
        token = data["token"]
        if not isinstance(token, str):
            raise TypeError()
    except (ValueError, KeyError, TypeError):
        return response(400, {"error": "invalid_request"})
    item = lookup(data.get("payment_id"))
    if not item or (item.get("merchant_id"), item.get("mode")) != (
        mid,
        account["mode"],
    ):
        return response(404, {"error": "unknown_payment"})
    if (
        item["fulfillmentStatus"] != "disponible"
        or item["paymentStatus"] != "confirmado"
    ):
        return response(409, {"error": "unavailable"})
    if not verify_token_hash(token, item["redemptionTokenHash"]):
        return response(403, {"error": "invalid_token"})
    now = int(time.time())
    if item["tokenExpiresAt"] < now:
        return response(410, {"error": "token_expired"})
    folio = "CANJE-" + uuid.uuid4().hex[:12].upper()
    try:
        table.update_item(
            Key=key(mid, item["orderId"]),
            UpdateExpression="SET fulfillmentStatus=:done, redemptionFolio=:folio, redeemedAt=:now, redeemedBy=:operator",
            ConditionExpression="fulfillmentStatus=:available AND paymentStatus=:paid AND tokenExpiresAt >= :now",
            ExpressionAttributeValues={
                ":done": "canjeada",
                ":folio": folio,
                ":available": "disponible",
                ":paid": "confirmado",
                ":now": now,
                ":operator": operator,
            },
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return response(409, {"error": "unavailable"})
    return response(200, {"redeemed": True, "folio": folio})
