"""Shared data contract for API Gateway REST (payload v1)."""

import hashlib
import hmac
import json
import os
import re
from decimal import Decimal
from urllib.parse import urlsplit

import boto3
from boto3.dynamodb.conditions import Key

table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
secrets_client = boto3.client("secretsmanager")


def config():
    return json.loads(
        secrets_client.get_secret_value(SecretId=os.environ["SECRET_ARN"])[
            "SecretString"
        ]
    )


def response(code, data):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(data),
    }


def headers(event):
    return {k.lower(): v for k, v in (event.get("headers") or {}).items()}


def body(event):
    value = json.loads(event.get("body") or "{}")
    if not isinstance(value, dict):
        raise TypeError("object required")
    return value


def merchant(event, cfg):
    auth = headers(event).get("authorization", "")
    return cfg.get("api_keys", {}).get(auth[7:]) if auth.startswith("Bearer ") else None


def key(merchant_id, order_id):
    return {"PK": "MERCHANT#" + merchant_id, "SK": "ORDER#" + order_id}


def lookup(payment_id):
    if not isinstance(payment_id, str) or not re.fullmatch(
        r"pay_[0-9a-f]{32}", payment_id
    ):
        return None
    items = table.query(
        IndexName="GSI1",
        KeyConditionExpression=Key("GSI1PK").eq("PAYMENT#" + payment_id),
        ProjectionExpression="PK, SK",
    ).get("Items", [])
    return (
        table.get_item(Key=items[0], ConsistentRead=True).get("Item")
        if len(items) == 1
        else None
    )


def profile(cfg, merchant_id):
    return cfg.get("merchants", {}).get(merchant_id, {})


def operator_id(site, credential, mode):
    if not isinstance(credential, str) or not credential:
        return None
    candidates = site.get("staff_tokens", {})
    if mode == "sandbox" and not candidates and site.get("staff_token"):
        candidates = {"shared_legacy": site["staff_token"]}
    for operator, token in candidates.items():
        if token and hmac.compare_digest(token.encode(), credential.encode()):
            return operator
    return None


def pickup(item, cfg):
    secret = profile(cfg, item["merchant_id"])["pickup_secret"]
    if len(secret) < 32:
        raise ValueError("missing pickup secret")
    return hmac.new(
        secret.encode(), ("pickup." + item["paymentId"]).encode(), hashlib.sha256
    ).hexdigest()


def public_payment(item):
    state = {
        "pendiente": "pending",
        "confirmado": "paid",
        "fallido": "failed",
        "expirado": "expired",
    }
    return {
        "payment_id": item["paymentId"],
        "merchant_id": item["merchant_id"],
        "order_id": item["orderId"],
        "amount_cents": int(item["amountMinor"]),
        "currency": item["currency"],
        "mode": item["mode"],
        "status": state[item["paymentStatus"]],
        "checkout_url": item["checkout_url"],
    }


def https_url(value):
    url = urlsplit(value)
    return (
        url.scheme == "https"
        and bool(url.hostname)
        and not (url.username or url.password or url.fragment)
    )


def cents(value):
    amount = Decimal(str(value)) * 100
    if (
        not amount.is_finite()
        or amount != amount.to_integral_value()
        or not 0 < amount <= 999999999999
    ):
        raise ValueError("invalid amount")
    return int(amount)
