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
                        "webhook-id": eid,
                        "webhook-signature": sig if valid else "v1,AAAA",
                        "webhook-timestamp": str(int(now.timestamp())),
                    },
                },
                None,
            )["statusCode"]

        self.assertEqual(emit(notice, False), 401)
        for altered in (
            dict(notice, amount=0.02),
            dict(notice, bankAccountId="other"),
            dict(notice, codiQrId="other"),
        ):
            self.assertEqual(emit(altered), 409)
        self.assertEqual(lookup(pid)["paymentStatus"], "pendiente")
        self.assertEqual(emit(notice), 200)
        self.assertEqual(emit(notice), 200)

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
        self.assertEqual(redemptions.lambda_handler(redeem, None)["statusCode"], 200)
        self.assertEqual(redemptions.lambda_handler(redeem, None)["statusCode"], 409)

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
