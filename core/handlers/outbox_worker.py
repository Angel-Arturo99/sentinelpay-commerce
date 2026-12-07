import hashlib
import hmac
import json
import os
import time
from urllib import request
from urllib.error import HTTPError

import boto3
from contract import config, https_url, profile, public_payment, table


def enqueue(event, context):
    sqs = boto3.client("sqs")
    sns = boto3.client("sns")
    entries = []
    for record in event["Records"]:
        change = record.get("dynamodb", {})
        new = change.get("NewImage", {})
        if record.get("eventName") == "INSERT" and new.get("SK", {}).get(
            "S", ""
        ).startswith("REVIEW#"):
            sns.publish(
                TopicArn=os.environ["REVIEW_TOPIC_ARN"],
                Subject="SentinelPay: revision de pedido",
                Message=json.dumps(
                    {field: new[field]["S"] for field in ("PK", "orderId", "reason")}
                ),
            )
        notice = new.get("noticeId", {}).get("S")
        if not notice or notice == change.get("OldImage", {}).get("noticeId", {}).get(
            "S"
        ):
            continue
        keys = {k: v["S"] for k, v in change["Keys"].items()}
        entries.append({"Id": str(len(entries)), "MessageBody": json.dumps(keys)})
    for start in range(0, len(entries), 10):
        result = sqs.send_message_batch(
            QueueUrl=os.environ["WOO_SYNC_QUEUE_URL"],
            Entries=entries[start : start + 10],
        )
        if result.get("Failed"):
            raise RuntimeError("Incomplete queue delivery")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def deliver(url, raw, headers):
    if not https_url(url):
        raise ValueError("Callback HTTPS required")
    req = request.Request(url, data=raw, headers=headers)
    with request.build_opener(NoRedirect()).open(req, timeout=8) as reply:
        if (
            reply.status != 200
            or reply.headers.get_content_type() != "application/json"
        ):
            raise ValueError("Invalid callback response")
        return json.load(reply)


def lambda_handler(event, context):
    cfg = config()
    failures = []
    for record in event["Records"]:
        try:
            deliver_record(record, cfg)
        except Exception:  # noqa: BLE001 - SQS must retry this record even for unexpected errors.
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}


def deliver_record(record, cfg):
    k = json.loads(record["body"])
    item = table.get_item(Key=k, ConsistentRead=True)["Item"]
    if item["wooSyncStatus"] in ("aplicada", "revision"):
        return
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
    try:
        result = deliver(
            destination["callback_url"],
            raw,
            {
                "Content-Type": "application/json",
                "X-SP-Time": timestamp,
                "X-SP-Signature": sig,
            },
        )
    except HTTPError as exc:
        if exc.code != 409:
            raise
        try:
            conflict = json.loads(exc.read(4096))
        finally:
            exc.close()
        if conflict.get("code") != "callback_pending":
            raise
        table.put_item(
            Item={
                **k,
                "SK": "REVIEW#callback_" + item["noticeId"],
                "orderId": item["orderId"],
                "reason": "callback_conflict",
            }
        )
        mark_sync(k, item, "revision")
        return
    if result.get("accepted") is not True:
        raise RuntimeError("Callback not acknowledged")
    mark_sync(k, item, "aplicada")


def mark_sync(k, item, state):
    table.update_item(
        Key=k,
        ConditionExpression="noticeId=:notice",
        UpdateExpression="SET wooSyncStatus=:done",
        ExpressionAttributeValues={":done": state, ":notice": item["noticeId"]},
    )
