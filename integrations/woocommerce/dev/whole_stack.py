"""Loopback-only API Gateway/Lambda runner. AWS services are emulated in memory."""

import argparse
import base64
import json
import os
import re
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import request
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "core"), str(ROOT)]
PORT = 18969
BASE = f"http://127.0.0.1:{PORT}"
BEARER = "local-sandbox-only"
STAFF = "local-demo-staff"
CALLBACK_SECRET = "local-fixture-only-not-for-any-merchant"
WEBHOOK_SECRET = base64.b64encode(b"local-sandbox-only-provider-fixture").decode()
AWS_ENV = {
    "AWS_ACCESS_KEY_ID": "testing",
    "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing",
    "AWS_DEFAULT_REGION": "us-east-1",
    "AWS_EC2_METADATA_DISABLED": "true",
    "PEY_MOCK_MODE": "true",
}


def provision():
    import boto3
    from moto import mock_aws

    cloud = mock_aws()
    cloud.start()
    db = boto3.resource("dynamodb")

    def columns(*names):
        return [
            {"AttributeName": n, "KeyType": kind}
            for n, kind in zip(names, ("HASH", "RANGE"))
        ]

    table = db.create_table(
        TableName="sentinel-lab",
        BillingMode="PAY_PER_REQUEST",
        KeySchema=columns("PK", "SK"),
        AttributeDefinitions=[
            {"AttributeName": n, "AttributeType": "S"}
            for n in ("PK", "SK", "GSI1PK", "GSI1SK")
        ],
        StreamSpecification={
            "StreamEnabled": True,
            "StreamViewType": "NEW_AND_OLD_IMAGES",
        },
        GlobalSecondaryIndexes=[
            {
                "IndexName": "GSI1",
                "Projection": {"ProjectionType": "ALL"},
                "KeySchema": columns("GSI1PK", "GSI1SK"),
            }
        ],
    )
    queue = boto3.client("sqs").create_queue(QueueName="woo-sync")["QueueUrl"]
    config = {
        "api_keys": {BEARER: {"merchant_id": "store_demo", "mode": "sandbox"}},
        "bindings": {
            "local": {
                "merchant_id": "store_demo",
                "mode": "sandbox",
                "api_key_id": "demo-key",
                "webhook_secret": WEBHOOK_SECRET,
                "beneficiary": "demo",
            }
        },
        "merchants": {
            "store_demo": {
                "screen_base": "https://screen.sentinel.invalid/v1/pay",
                "callback_url": "https://woo.sentinel.invalid/callback",
                "callback_secret": CALLBACK_SECRET,
                "pickup_secret": "local-test-only-pickup-signing-secret",
                "staff_token": STAFF,
            }
        },
    }
    arn = boto3.client("secretsmanager").create_secret(
        Name="demo", SecretString=json.dumps(config)
    )["ARN"]
    os.environ.update(TABLE_NAME=table.name, SECRET_ARN=arn, WOO_SYNC_QUEUE_URL=queue)
    os.environ["REVIEW_TOPIC_ARN"] = boto3.client("sns").create_topic(
        Name="demo-reviews"
    )["TopicArn"]
    return cloud, table.latest_stream_arn


def deliveries(arn):
    import boto3
    from handlers import outbox_worker

    streams = boto3.client(
        "dynamodbstreams",
        endpoint_url="https://streams.dynamodb.us-east-1.amazonaws.com",
    )
    sqs = boto3.client("sqs")
    shard = streams.describe_stream(StreamArn=arn)["StreamDescription"]["Shards"][0][
        "ShardId"
    ]
    cursor = streams.get_shard_iterator(
        StreamArn=arn, ShardId=shard, ShardIteratorType="TRIM_HORIZON"
    )["ShardIterator"]
    while True:
        try:
            batch = streams.get_records(ShardIterator=cursor)
            outbox_worker.enqueue(batch, None)
            cursor = batch["NextShardIterator"]
            queue = os.environ["WOO_SYNC_QUEUE_URL"]
            for message in sqs.receive_message(QueueUrl=queue, VisibilityTimeout=3).get(
                "Messages", []
            ):
                result = outbox_worker.lambda_handler(
                    {
                        "Records": [
                            {"messageId": message["MessageId"], "body": message["Body"]}
                        ]
                    },
                    None,
                )
                if result["batchItemFailures"]:
                    continue
                sqs.delete_message(
                    QueueUrl=queue, ReceiptHandle=message["ReceiptHandle"]
                )
        except Exception as exc:  # noqa: BLE001 - isolate fixture requests and retry deliveries
            print("Sandbox delivery:", type(exc).__name__, file=sys.stderr, flush=True)
        time.sleep(0.5)


def serve(woo, container=False):
    from handlers import outbox_worker, payments, redemptions, webhooks

    from dashboard import screen, staff

    def local_delivery(url, raw, headers):
        if url != "https://woo.sentinel.invalid/callback":
            raise ValueError("unexpected lab destination")
        with request.build_opener(outbox_worker.NoRedirect()).open(
            request.Request(
                woo + "/?rest_route=/sentinelpay/v1/callback/sandbox", raw, headers
            ),
            timeout=8,
        ) as reply:
            return json.load(reply)

    outbox_worker.deliver = local_delivery
    routes = [
        ("POST", r"/v1/payments", payments),
        ("GET", r"/v1/payments/(?P<id>pay_[a-f0-9]{32})", payments),
        ("GET", r"/v1/pay/(?P<id>pay_[a-f0-9]{32})", screen),
        ("GET|POST", r"/v1/staff", staff),
        ("POST", r"/v1/fulfillment/redeem", redemptions),
        ("POST", r"/v1/events/pey/(?P<binding>local)", webhooks),
    ]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Links and forms contain capabilities.

        def handle_route(self):
            url = urlsplit(self.path)
            for methods, pattern, module in routes:
                match = re.fullmatch(pattern, url.path)
                if match and self.command in methods.split("|"):
                    break
            else:
                return self.send_error(404)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 <= size <= 32768:
                    return self.send_error(413)
                event = {
                    "httpMethod": self.command,
                    "pathParameters": match.groupdict(),
                    "headers": dict(self.headers),
                    "queryStringParameters": {
                        k: v[0] for k, v in parse_qs(url.query).items()
                    },
                    "body": self.rfile.read(size).decode(),
                }
                reply = module.lambda_handler(event, None)
                self.send_response(reply["statusCode"])
                for k, v in reply["headers"].items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(reply["body"].encode())
            except Exception as exc:  # noqa: BLE001 - isolate fixture requests and retry deliveries
                print("Sandbox route:", type(exc).__name__, file=sys.stderr, flush=True)
                self.send_error(500)

        do_GET = do_POST = handle_route

    return ThreadingHTTPServer(("0.0.0.0" if container else "127.0.0.1", PORT), Handler)


def settle(pid):
    from standardwebhooks.webhooks import Webhook

    fetch = request.Request(
        BASE + "/v1/payments/" + pid, headers={"Authorization": "Bearer " + BEARER}
    )
    with request.urlopen(fetch, timeout=8) as r:
        payment = json.load(r)
    raw = json.dumps(
        {
            "type": "codi.qr.payment_received",
            "transactionId": "local_" + pid,
            "apiKeyId": "demo-key",
            "bankAccountId": "demo",
            "codiQrId": "mock_" + pid,
            "metadata": {
                "externalMetadata": {"orderId": payment["order_id"], "paymentId": pid}
            },
            "amount": f"{payment['amount_cents'] // 100}.{payment['amount_cents'] % 100:02}",
        }
    )
    now = datetime.now(UTC)
    eid = "demo_" + pid
    signature = Webhook(WEBHOOK_SECRET).sign(eid, now, raw)
    req = request.Request(
        BASE + "/v1/events/pey/local",
        raw.encode(),
        headers={
            "Content-Type": "application/json",
            "webhook-id": eid,
            "webhook-timestamp": str(int(now.timestamp())),
            "webhook-signature": signature,
        },
    )
    with request.urlopen(req, timeout=8) as reply:
        print(reply.status, reply.read().decode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settle", metavar="PAYMENT_ID")
    parser.add_argument("--woo", default="http://localhost:8881")
    parser.add_argument(
        "--compose",
        action="store_true",
        help="Use the dedicated Docker development network",
    )
    args = parser.parse_args()
    if args.settle:
        settle(args.settle)
    else:
        if not re.fullmatch(r"http://(localhost|127\.0\.0\.1):[0-9]{1,5}", args.woo):
            parser.error("WooCommerce must run on loopback")
        os.environ.update(AWS_ENV)
        os.environ["AWS_ACCOUNT_ID_ENDPOINT_MODE"] = "disabled"
        cloud, arn = provision()
        server = serve("http://wordpress" if args.compose else args.woo, args.compose)
        threading.Thread(target=deliveries, args=(arn,), daemon=True).start()
        print("SentinelPay demo ready on " + BASE, flush=True)
        server.serve_forever()
