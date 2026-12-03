import os
import uuid
from datetime import datetime, timedelta, timezone
import requests


def create_codi_charge(
    order_id: str,
    amount_minor: int,
    currency: str,
    pey_config: dict,
) -> dict:
    """
    Convierte centavos enteros a pesos MXN únicamente en la frontera con Pey.
    Si PEY_MOCK_MODE=true o no hay credenciales productivas aún, devuelve un fixture válido
    para no bloquear el desarrollo mientras Pey habilita el acceso.
    """
    amount_mxn = round(amount_minor / 100, 2)
    expires_dt = datetime.now(timezone.utc) + timedelta(minutes=15)
    expires_iso = expires_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    if os.environ.get("PEY_MOCK_MODE", "true").lower() == "true":
        mock_charge_id = f"pey_chg_{uuid.uuid4().hex[:16]}"
        return {
            "providerChargeId": mock_charge_id,
            "qrPayload": f"CODI://PAY?ref={mock_charge_id}&amount={amount_mxn:.2f}&order={order_id}",
            "expiresAt": expires_iso,
        }

    # Llamada real a la API de Pey (ajustar ruta/campos exactos según su referencia oficial)
    base_url = pey_config["base_url"].rstrip("/")
    resp = requests.post(
        f"{base_url}/v1/codi/charges",
        headers={
            "Authorization": f"Bearer {pey_config['api_key']}",
            "Content-Type": "application/json",
            "Idempotency-Key": f"{order_id}-{amount_minor}",
        },
        json={
            "amount": amount_mxn,
            "currency": currency,
            "reference": order_id,
            "expires_in_seconds": 900,
        },
        timeout=8,
    )
    resp.raise_for_status()
    data = resp.json()
    return {
        "providerChargeId": data["id"],
        "qrPayload": data["qr_payload"],
        "expiresAt": data.get("expires_at", expires_iso),
    }
