"""IAM-only CLI for a provider-verified QR or confirmed absence of a charge."""

import argparse
import json
import time
from datetime import datetime
from pathlib import Path

from contract import key, table


def reconcile(evidence):
    k = key(evidence["merchant_id"], evidence["order_id"])
    item = table.get_item(Key=k, ConsistentRead=True)["Item"]
    expected = {
        "mode": "production",
        "paymentId": evidence["payment_id"],
        "amountMinor": evidence["amount_cents"],
        "currency": "MXN",
    }
    if any(item.get(field) != value for field, value in expected.items()):
        raise ValueError("Payment identity mismatch")
    reference = evidence["case_reference"]
    if not isinstance(reference, str) or not reference.strip():
        raise ValueError("Missing provider case reference")
    fields = {"reconciliationCase": reference, "GSI1PK": "PAYMENT#" + item["paymentId"]}
    if evidence["outcome"] == "verified_qr":
        charge, qr, expiry = (
            evidence[k] for k in ("providerChargeId", "qrPayload", "expiresAt")
        )
        if (
            not all(isinstance(v, str) and v.strip() for v in (charge, qr, expiry))
            or datetime.fromisoformat(expiry).tzinfo is None
        ):
            raise ValueError("Incomplete provider record")
        fields.update(
            paymentStatus="pendiente",
            providerChargeId=charge,
            qrPayload=qr,
            expiresAt=expiry,
            GSI1SK="CHARGE#" + charge,
        )
    elif evidence["outcome"] == "verified_no_charge":
        fields.update(
            paymentStatus="fallido",
            GSI1SK="CLOSED",
            noticeId="closed_" + item["paymentId"],
        )
    else:
        raise ValueError("Unknown reconciliation outcome")
    values = {":" + name: value for name, value in fields.items()}
    table.update_item(
        Key=k,
        ConditionExpression="paymentStatus=:creating AND lease<=:now AND paymentId=:pid",
        UpdateExpression="SET " + ", ".join(f"{name}=:{name}" for name in fields),
        ExpressionAttributeValues={
            **values,
            ":creating": "creando",
            ":now": int(time.time()),
            ":pid": item["paymentId"],
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    reconcile(json.loads(args.evidence.read_text(encoding="utf-8")))
