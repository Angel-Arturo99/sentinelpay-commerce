import hashlib
import os
import re
import secrets
import time
import uuid
from datetime import UTC, datetime

from botocore.exceptions import ClientError
from contract import (
    body,
    config,
    headers,
    https_url,
    key,
    lookup,
    merchant,
    profile,
    public_payment,
    response,
    table,
)
from payments.pey_adapter import create_codi_charge


def review_creation(item):
    table.put_item(
        Item={
            "PK": item["PK"],
            "SK": "REVIEW#creation_" + item["paymentId"],
            "orderId": item["orderId"],
            "reason": "ambiguous_creation",
        }
    )


def expire_if_due(item):
    if item["paymentStatus"] != "pendiente" or datetime.fromisoformat(
        item["expiresAt"]
    ) > datetime.now(UTC):
        return item
    k = key(item["merchant_id"], item["orderId"])
    try:
        return table.update_item(
            Key=k,
            ConditionExpression="paymentStatus=:pending AND expiresAt=:expiry",
            UpdateExpression="SET paymentStatus=:expired, noticeId=:notice, wooSyncStatus=:sync",
            ExpressionAttributeValues={
                ":pending": "pendiente",
                ":expiry": item["expiresAt"],
                ":expired": "expirado",
                ":notice": "expiry_" + item["paymentId"],
                ":sync": "pendiente",
            },
            ReturnValues="ALL_NEW",
        )["Attributes"]
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return table.get_item(Key=k, ConsistentRead=True)["Item"]


def lambda_handler(event, context):
    cfg = config()
    account = merchant(event, cfg)
    if not account:
        return response(401, {"error": "unauthorized"})
    mid, mode = account["merchant_id"], account["mode"]
    if mode != (
        "sandbox" if os.environ.get("PEY_MOCK_MODE") == "true" else "production"
    ):
        return response(403, {"error": "environment_mismatch"})
    if event.get("httpMethod") == "GET":
        item = lookup((event.get("pathParameters") or {}).get("id"))
        if not item or (item.get("merchant_id"), item.get("mode")) != (mid, mode):
            return response(404, {"error": "unknown_payment"})
        return response(200, public_payment(expire_if_due(item)))
    if event.get("httpMethod") != "POST":
        return response(405, {"error": "method"})
    try:
        data = body(event)
        idem = str(uuid.UUID(headers(event).get("idempotency-key", "")))
        order, amount = data["order_id"], data["amount_cents"]
        if (
            not isinstance(order, str)
            or not re.fullmatch(r"[1-9][0-9]{0,15}", order)
            or type(amount) is not int
            or not 1 <= amount <= 999999999999
        ):
            raise ValueError()
        if (data["merchant_id"], data["mode"], data["currency"]) != (mid, mode, "MXN"):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        return response(422, {"error": "invalid_request"})
    site = profile(cfg, mid)
    base = site.get("screen_base", "").rstrip("/")
    if not https_url(base):
        return response(503, {"error": "screen_configuration"})
    k = key(mid, order)
    idem_key = {"PK": k["PK"], "SK": "IDEMP#" + idem}
    now = int(time.time())
    pid = "pay_" + uuid.uuid4().hex
    ticket = secrets.token_urlsafe(32)
    item = {
        **k,
        "orderId": order,
        "paymentId": pid,
        "merchant_id": mid,
        "amountMinor": amount,
        "currency": "MXN",
        "mode": mode,
        "idempotency": idem,
        "paymentStatus": "creando",
        "fulfillmentStatus": "bloqueada",
        "wooSyncStatus": "pendiente",
        "lease": now + 30,
        "ticketHash": hashlib.sha256(ticket.encode()).hexdigest(),
        "checkout_url": base + "/" + pid + "?t=" + ticket,
    }
    reservation = {**idem_key, "orderId": order, "amountMinor": amount, "mode": mode}
    try:
        # Matching legacy reservations may be completed in the same atomic write.
        table.meta.client.transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": table.name,
                        "Item": reservation,
                        "ConditionExpression": "attribute_not_exists(PK) OR (orderId=:o AND amountMinor=:a AND #m=:m)",
                        "ExpressionAttributeNames": {"#m": "mode"},
                        "ExpressionAttributeValues": {
                            ":o": order,
                            ":a": amount,
                            ":m": mode,
                        },
                    }
                },
                {
                    "Put": {
                        "TableName": table.name,
                        "Item": item,
                        "ConditionExpression": "attribute_not_exists(PK)",
                    }
                },
            ]
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "TransactionCanceledException":
            raise
        saved = table.get_item(Key=idem_key, ConsistentRead=True).get("Item")
        if saved and any(
            saved.get(name) != reservation[name]
            for name in ("orderId", "amountMinor", "mode")
        ):
            return response(409, {"error": "key_conflict"})
        item = table.get_item(Key=k, ConsistentRead=True).get("Item")
        if not item:
            return response(503, {"error": "creation_pending"})
        if (
            item.get("idempotency") != idem
            or item.get("mode") != mode
            or item.get("amountMinor") != amount
        ):
            return response(409, {"error": "order_conflict"})
        if item["paymentStatus"] != "creando":
            return response(200, public_payment(expire_if_due(item)))
        if mode == "production":
            if item["lease"] > now:
                return response(503, {"error": "creation_pending"})
            review_creation(item)
            # The published Pey QR contract provides no retry key. A lost
            # response must be reconciled before another QR can be issued.
            return response(503, {"error": "provider_reconciliation_required"})
        try:
            table.update_item(
                Key=k,
                UpdateExpression="SET lease = :next",
                ConditionExpression="lease <= :now AND paymentStatus = :creating",
                ExpressionAttributeValues={
                    ":next": now + 30,
                    ":now": now,
                    ":creating": "creando",
                },
            )
        except ClientError as lock:
            if lock.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return response(503, {"error": "creation_pending"})
            raise
    try:
        charge = create_codi_charge(
            order, amount, "MXN", site.get("pey", {}), item["paymentId"], mode
        )
    except (OSError, ValueError, KeyError):
        if mode == "production":
            review_creation(item)
        return response(503, {"error": "provider_reconciliation_required"})
    try:
        result = table.update_item(
            Key=k,
            UpdateExpression="SET paymentStatus=:p, GSI1PK=:g, GSI1SK=:s, providerChargeId=:c, qrPayload=:q, expiresAt=:e",
            ConditionExpression="paymentStatus=:creating AND lease=:lease",
            ExpressionAttributeValues={
                ":p": "pendiente",
                ":creating": "creando",
                ":lease": now + 30,
                ":g": "PAYMENT#" + item["paymentId"],
                ":s": "CHARGE#" + charge["providerChargeId"],
                ":c": charge["providerChargeId"],
                ":q": charge["qrPayload"],
                ":e": charge["expiresAt"],
            },
            ReturnValues="ALL_NEW",
        )
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        current = table.get_item(Key=k, ConsistentRead=True)["Item"]
        if current["paymentStatus"] == "creando":
            return response(503, {"error": "creation_pending"})
        return response(200, public_payment(expire_if_due(current)))
    return response(201, public_payment(result["Attributes"]))
