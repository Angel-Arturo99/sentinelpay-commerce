import hashlib
import hmac
import json
import os
import time
from urllib import request

import boto3
from contract import config, https_url, profile, public_payment, table


def enqueue(event, context):
    sqs = boto3.client("sqs")
    for record in event["Records"]:
        change = record.get("dynamodb", {})
        new = change.get("NewImage", {})
        notice = new.get("noticeId", {}).get("S")
        if not notice or notice == change.get("OldImage", {}).get("noticeId", {}).get(
            "S"
        ):
            continue
        keys = {k: v["S"] for k, v in change["Keys"].items()}
        sqs.send_message(
            QueueUrl=os.environ["WOO_SYNC_QUEUE_URL"], MessageBody=json.dumps(keys)
        )


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def deliver(url, raw, headers):
    if not https_url(url):
        raise ValueError("Callback HTTPS required")
    req = request.Request(url, data=raw, headers=headers)
    with request.build_opener(NoRedirect()).open(req, timeout=8) as reply:
        return json.load(reply)


def lambda_handler(event, context):
    cfg = config()
    for record in event["Records"]:
        k = json.loads(record["body"])
        item = table.get_item(Key=k, ConsistentRead=True)["Item"]
        if item["wooSyncStatus"] == "aplicada":
            continue
        destination = profile(cfg, item["merchant_id"])
        event_data = public_payment(item)
        del event_data["checkout_url"]
        raw = json.dumps(
            dict(event_data, event_id=item["noticeId"]), separators=(",", ":")
        ).encode()
        timestamp = str(int(time.time()))
        secret = destination["callback_secret"]
        if len(secret) < 32:
            raise ValueError("Missing callback secret")
        sig = hmac.new(
            secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256
        ).hexdigest()
        result = deliver(
            destination["callback_url"],
            raw,
            {
                "Content-Type": "application/json",
                "X-SP-Time": timestamp,
                "X-SP-Signature": sig,
            },
        )
        if result.get("accepted") is not True:
            raise RuntimeError("Callback not acknowledged")
        table.update_item(
            Key=k,
            UpdateExpression="SET wooSyncStatus=:done",
            ExpressionAttributeValues={":done": "aplicada"},
        )
