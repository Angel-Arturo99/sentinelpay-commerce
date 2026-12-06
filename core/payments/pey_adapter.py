import json
import os
from datetime import UTC, datetime, timedelta
from urllib import request


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def create_codi_charge(order_id, amount_minor, currency, pey_config, payment_id, mode):
    """POST /codi/qr according to docs.pey.mx/openapi.json. Never follow redirects with a key."""
    expires = (datetime.now(UTC) + timedelta(minutes=15)).isoformat()
    if mode == "sandbox" and os.environ.get("PEY_MOCK_MODE") == "true":
        provider_id = "mock_" + payment_id
        return {
            "providerChargeId": provider_id,
            "qrPayload": "SENTINELPAY-DEMO:" + provider_id,
            "expiresAt": expires,
        }
    if (
        mode != "production"
        or os.environ.get("PEY_MOCK_MODE") != "false"
        or currency != "MXN"
    ):
        raise ValueError("Provider mode mismatch")
    account, token = pey_config["bank_account_id"], pey_config["api_key"]
    if not account or not token:
        raise ValueError("Provider configuration incomplete")
    payload = {
        "amount": amount_minor / 100,
        "concept": "Pedido " + order_id,
        "expiration": 900,
        "bankAccountId": account,
        "metadata": {"orderId": order_id, "paymentId": payment_id},
    }
    req = request.Request(
        "https://api.pey.mx/codi/qr",
        data=json.dumps(payload).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + token,
        },
    )
    with request.build_opener(NoRedirect()).open(req, timeout=8) as result:
        if result.status != 201:
            raise ValueError("Unexpected provider response")
        data = json.loads(result.read(65536))
    if not all(isinstance(data.get(k), str) and data[k] for k in ("id", "qrString")):
        raise ValueError("Incomplete provider response")
    return {
        "providerChargeId": data["id"],
        "qrPayload": data["qrString"],
        "expiresAt": expires,
    }
