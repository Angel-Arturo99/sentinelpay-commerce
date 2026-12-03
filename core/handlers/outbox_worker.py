import json
import logging
import os
import boto3
import requests

logger = logging.getLogger()
logger.setLevel(logging.INFO)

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


def lambda_handler(event: dict, context) -> None:
    secrets_data = _get_secrets()
    for record in event.get("Records", []):
        msg = json.loads(record["body"])
        merchant_id = msg["merchantId"]
        order_id = msg["orderId"]
        woo_url = secrets_data.get("woo_callbacks", {}).get(merchant_id)

        if woo_url:
            resp = requests.post(
                woo_url,
                json={
                    "orderId": order_id,
                    "paymentId": msg["paymentId"],
                    "status": "paid",
                    "pickupToken": msg["pickupToken"],
                },
                timeout=8,
            )
            resp.raise_for_status()

        table.update_item(
            Key={"PK": f"MERCHANT#{merchant_id}", "SK": f"ORDER#{order_id}"},
            UpdateExpression="SET wooSyncStatus = :applied",
            ExpressionAttributeValues={":applied": "aplicada"},
        )
        logger.info("Sincronización Woo aplicada | orderId=%s", order_id)
