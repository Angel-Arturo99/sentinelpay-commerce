"""Exercise the deployed Lambda entry points with emulated AWS services and no live calls."""

import hashlib
import hmac
import io
import json
import os
import sys
import unittest
import uuid
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations/woocommerce/dev"))
import whole_stack as lab
from standardwebhooks.webhooks import Webhook


class CheckoutContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.update(lab.AWS_ENV)
        cls.cloud, _ = lab.provision()

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def test_full_contract(self):
        from contract import config, key, lookup, pickup
        from handlers import outbox_worker, payments, redemptions, webhooks

        from dashboard import screen

        payload = {
            "order_id": "95",
            "merchant_id": "store_demo",
            "currency": "MXN",
            "amount_cents": 1,
            "mode": "sandbox",
        }
        req = {
            "httpMethod": "POST",
            "headers": {
                "Authorization": "Bearer " + lab.BEARER,
                "Idempotency-Key": str(uuid.uuid4()),
            },
            "body": json.dumps(payload),
        }

        def create():
            return payments.lambda_handler(req, None)

        first = create()
        self.assertEqual(first["statusCode"], 201)
        charge = json.loads(first["body"])
        self.assertEqual(json.loads(create()["body"]), charge)
        req["body"] = json.dumps(dict(payload, amount_cents=2))
        self.assertEqual(create()["statusCode"], 409)
        pid = charge["payment_id"]
        self.assertEqual(
            payments.lambda_handler(
                {"httpMethod": "GET", "pathParameters": {"id": pid}}, None
            )["statusCode"],
            401,
        )
        self.assertEqual(
            screen.lambda_handler({"pathParameters": {"id": pid}}, None)["statusCode"],
            404,
        )
        notice = {
            "type": "codi.qr.payment_received",
            "apiKeyId": "demo-key",
            "bankAccountId": "demo",
            "codiQrId": "mock_" + pid,
            "transactionId": "test_transaction",
            "amount": 0.01,
            "metadata": {"externalMetadata": {"orderId": "95", "paymentId": pid}},
        }

        def emit(data, valid=True):
            raw = json.dumps(data)
            now = datetime.now(UTC)
            eid = "evt1"
            sig = Webhook(lab.WEBHOOK_SECRET).sign(eid, now, raw)
            return webhooks.lambda_handler(
                {
                    "pathParameters": {"binding": "local"},
                    "body": raw,
                    "headers": {
                        "Content-Type": "application/json",
                        "webhook-id": eid,
                        "webhook-signature": sig if valid else "v1,AAAA",
                        "webhook-timestamp": str(int(now.timestamp())),
                    },
                },
                None,
            )["statusCode"]

        self.assertEqual(emit(notice, False), 401)
        self.assertEqual(emit({"type": "demo.payment.expired", "data": {}}), 409)
        for altered in (
            dict(notice, amount=0.02),
            dict(notice, bankAccountId="other"),
            dict(notice, codiQrId="other"),
        ):
            self.assertEqual(emit(altered), 409)
        self.assertEqual(lookup(pid)["paymentStatus"], "pendiente")
        self.assertEqual(emit(notice), 200)
        self.assertEqual(emit(notice), 200)

        from contract import table

        self.assertEqual(emit(dict(notice, transactionId="extra_transaction")), 200)
        k = key("store_demo", "95")
        review = {**k, "SK": "REVIEW#extra_transaction"}
        self.assertEqual(
            table.get_item(Key=review)["Item"]["reason"], "additional_payment"
        )
        self.assertEqual(lookup(pid)["providerTransaction"], "test_transaction")

        def ack(url, raw, headers):
            expected = hmac.new(
                lab.CALLBACK_SECRET.encode(),
                headers["X-SP-Time"].encode() + b"." + raw,
                hashlib.sha256,
            ).hexdigest()
            self.assertEqual(headers["X-SP-Signature"], expected)
            event = json.loads(raw)
            self.assertEqual(event["payment_id"], pid)
            self.assertEqual(event["status"], "paid")
            self.assertEqual(event["amount_cents"], 1)
            return {"accepted": True}

        record = {"Records": [{"body": json.dumps(key("store_demo", "95"))}]}
        with patch.object(outbox_worker, "deliver", side_effect=ack) as delivery:
            outbox_worker.lambda_handler(record, None)
            outbox_worker.lambda_handler(record, None)
            self.assertEqual(delivery.call_count, 1)
        token = pickup(lookup(pid), config())
        redeem = {
            "headers": req["headers"].copy(),
            "body": json.dumps({"payment_id": pid, "token": token}),
        }
        self.assertEqual(redemptions.lambda_handler(redeem, None)["statusCode"], 403)
        redeem["headers"]["X-Staff-Token"] = lab.STAFF
        table.update_item(
            Key=k,
            UpdateExpression="SET tokenExpiresAt=:t",
            ExpressionAttributeValues={":t": 1},
        )
        self.assertEqual(redemptions.lambda_handler(redeem, None)["statusCode"], 410)
        table.update_item(
            Key=k,
            UpdateExpression="SET tokenExpiresAt=:t",
            ExpressionAttributeValues={":t": 9999999999},
        )
        self.assertEqual(redemptions.lambda_handler(redeem, None)["statusCode"], 200)
        self.assertEqual(lookup(pid)["redeemedBy"], "shared_legacy")
        self.assertGreater(lookup(pid)["redeemedAt"], 0)
        self.assertEqual(redemptions.lambda_handler(redeem, None)["statusCode"], 409)

    def create_request(self, order, mode="sandbox"):
        return {
            "httpMethod": "POST",
            "headers": {
                "Authorization": "Bearer " + lab.BEARER,
                "Idempotency-Key": str(uuid.uuid4()),
            },
            "body": json.dumps(
                {
                    "merchant_id": "store_demo",
                    "mode": mode,
                    "order_id": order,
                    "amount_cents": 1,
                    "currency": "MXN",
                }
            ),
        }

    def test_expiry_and_conflicting_reservation(self):
        from contract import key, lookup, table
        from handlers import outbox_worker, payments

        req = self.create_request("96")
        pid = json.loads(payments.lambda_handler(req, None)["body"])["payment_id"]
        rival = self.create_request("96")
        self.assertEqual(payments.lambda_handler(rival, None)["statusCode"], 409)
        k = key("store_demo", "96")
        self.assertNotIn(
            "Item",
            table.get_item(
                Key={**k, "SK": "IDEMP#" + rival["headers"]["Idempotency-Key"]}
            ),
        )
        table.update_item(
            Key=k,
            UpdateExpression="SET expiresAt=:e",
            ExpressionAttributeValues={":e": "2001-01-01T00:00:00+00:00"},
        )
        result = payments.lambda_handler(
            dict(req, httpMethod="GET", pathParameters={"id": pid}), None
        )
        self.assertEqual(json.loads(result["body"])["status"], "expired")
        self.assertEqual(lookup(pid)["fulfillmentStatus"], "bloqueada")
        batch = {
            "Records": [
                {"body": "bad", "messageId": "retry"},
                {"body": json.dumps(k), "messageId": "terminal"},
            ]
        }
        conflict = HTTPError(
            "https://example.invalid",
            409,
            "Conflict",
            {},
            io.BytesIO(b'{"code":"callback_pending"}'),
        )
        with patch.object(outbox_worker, "deliver", side_effect=conflict):
            self.assertEqual(
                outbox_worker.lambda_handler(batch, None),
                {"batchItemFailures": [{"itemIdentifier": "retry"}]},
            )
        self.assertEqual(lookup(pid)["wooSyncStatus"], "revision")

    def test_production_ambiguous_creation(self):
        from contract import config, key, lookup, table
        from handlers import payments, webhooks
        from reconcile_creation import reconcile

        cfg = config()
        cfg["api_keys"][lab.BEARER]["mode"] = "production"
        cfg["bindings"]["local"]["mode"] = "production"
        with (
            patch.dict(os.environ, PEY_MOCK_MODE="false"),
            patch.object(payments, "config", return_value=cfg),
            patch.object(webhooks, "config", return_value=cfg),
            patch.object(
                payments, "create_codi_charge", side_effect=TimeoutError
            ) as provider,
        ):
            for order in ("97", "98", "99"):
                req = self.create_request(order, "production")
                self.assertEqual(payments.lambda_handler(req, None)["statusCode"], 503)
                self.assertEqual(payments.lambda_handler(req, None)["statusCode"], 503)
                k = key("store_demo", order)
                pid = table.get_item(Key=k)["Item"]["paymentId"]
                table.update_item(
                    Key=k,
                    UpdateExpression="SET lease=:t",
                    ExpressionAttributeValues={":t": 0},
                )
                if order != "99":
                    reconcile(
                        {
                            "merchant_id": "store_demo",
                            "order_id": order,
                            "payment_id": pid,
                            "amount_cents": 1,
                            "case_reference": "fixture",
                            "outcome": "verified_qr"
                            if order == "97"
                            else "verified_no_charge",
                            "providerChargeId": "qr",
                            "qrPayload": "fixture",
                            "expiresAt": "2001-01-01T00:00:00+00:00",
                        }
                    )
                    actual = json.loads(payments.lambda_handler(req, None)["body"])
                    self.assertEqual(
                        actual["status"], "expired" if order == "97" else "failed"
                    )
                raw = json.dumps(
                    {
                        "type": "codi.qr.payment_received",
                        "apiKeyId": "demo-key",
                        "bankAccountId": "demo",
                        "codiQrId": "qr",
                        "transactionId": "tx" + order,
                        "amount": "0.01",
                        "metadata": {
                            "externalMetadata": {"orderId": order, "paymentId": pid}
                        },
                    }
                )
                now = datetime.now(UTC)
                event = {
                    "pathParameters": {"binding": "local"},
                    "body": raw,
                    "headers": {
                        "Content-Type": "application/json",
                        "webhook-id": order,
                        "webhook-timestamp": str(int(now.timestamp())),
                        "webhook-signature": Webhook(lab.WEBHOOK_SECRET).sign(
                            order, now, raw
                        ),
                    },
                }
                self.assertEqual(
                    webhooks.lambda_handler(event, None)["statusCode"], 200
                )
                if order == "99":
                    self.assertEqual(lookup(pid)["paymentStatus"], "confirmado")
                else:
                    self.assertEqual(
                        table.get_item(Key={**k, "SK": "REVIEW#tx" + order})["Item"][
                            "reason"
                        ],
                        "late_payment",
                    )
            self.assertEqual(provider.call_count, 3)

    def test_lease_handoff(self):
        from contract import key, table
        from handlers import payments

        charge = payments.create_codi_charge

        def renew(*args):
            table.update_item(
                Key=key("store_demo", "100"),
                UpdateExpression="SET lease=:v",
                ExpressionAttributeValues={":v": 0},
            )
            return charge(*args)

        req = self.create_request("100")
        with patch.object(payments, "create_codi_charge", side_effect=renew):
            self.assertEqual(payments.lambda_handler(req, None)["statusCode"], 503)
        self.assertEqual(payments.lambda_handler(req, None)["statusCode"], 201)

    def test_review_signal_and_staff_identity(self):
        from email.message import Message
        from unittest.mock import Mock

        from contract import operator_id
        from handlers import outbox_worker

        self.assertEqual(
            operator_id(
                {"staff_tokens": {"caja_1": "test-only"}}, "test-only", "production"
            ),
            "caja_1",
        )
        image = {
            k: {"S": v}
            for k, v in {
                "PK": "MERCHANT#shop",
                "SK": "REVIEW#sample",
                "orderId": "42",
                "reason": "late_payment",
            }.items()
        }
        record = {"eventName": "INSERT", "dynamodb": {"NewImage": image}}
        with patch.object(outbox_worker.boto3, "client") as client:
            outbox_worker.enqueue(
                {"Records": [record, dict(record, eventName="MODIFY")]}, None
            )
            client.return_value.publish.assert_called_once()
            self.assertEqual(
                json.loads(client.return_value.publish.call_args.kwargs["Message"])[
                    "orderId"
                ],
                "42",
            )
        with patch.object(outbox_worker.request, "build_opener") as build:
            reply = Mock(status=200, headers=Message())
            reply.headers["Content-Type"] = "text/html"
            build.return_value.open.return_value.__enter__.return_value = reply
            with self.assertRaises(ValueError):
                outbox_worker.deliver("https://example.invalid", b"{}", {})

    def test_pey_adapter_without_network(self):
        from payments.pey_adapter import create_codi_charge

        class Reply(io.BytesIO):
            status = 201

        with (
            patch.dict(os.environ, PEY_MOCK_MODE="false"),
            patch("urllib.request.build_opener") as opener,
        ):
            opener.return_value.open.return_value = Reply(
                b'{"id":"fixture-id","qrString":"fixture-qr"}'
            )
            out = create_codi_charge(
                "21",
                12345,
                "MXN",
                {"bank_account_id": "fixture-account", "api_key": "fixture-key"},
                "pay_fixture",
                "production",
            )
            req = opener.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, "https://api.pey.mx/codi/qr")
            self.assertEqual(json.loads(req.data)["amount"], 123.45)
            self.assertEqual(json.loads(req.data)["metadata"]["orderId"], "21")
            self.assertEqual(out["providerChargeId"], "fixture-id")
            self.assertEqual(out["qrPayload"], "fixture-qr")


if __name__ == "__main__":
    unittest.main(verbosity=2)
