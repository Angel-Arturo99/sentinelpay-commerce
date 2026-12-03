import hashlib
import hmac
import secrets
import time
from standardwebhooks.webhooks import Webhook, WebhookVerificationError


def verify_pey_webhook(raw_body: bytes, headers: dict, webhook_secret: str) -> dict:
    """Verifica firma Standard Webhooks sobre bytes crudos y ventana temporal."""
    wh = Webhook(webhook_secret)
    try:
        return wh.verify(raw_body, headers)
    except WebhookVerificationError as exc:
        raise ValueError(f"Firma o timestamp inválido: {exc}") from exc


def validate_payment_match(
    expected_minor: int,
    received_minor: int,
    currency: str,
    expected_beneficiary: str,
    received_beneficiary: str,
) -> tuple[bool, str]:
    """Compara importe en centavos enteros, moneda MXN y cuenta beneficiaria."""
    if currency != "MXN":
        return False, f"Moneda inválida: {currency}"
    if expected_minor != received_minor:
        return False, f"Discrepancia de importe: esperado {expected_minor}, recibido {received_minor}"
    if expected_beneficiary and received_beneficiary != expected_beneficiary:
        return False, "Beneficiario no coincide con el comercio"
    return True, "OK"


def generate_redemption_token(ttl_seconds: int = 86400) -> dict:
    """Genera token opaco de corta vigencia y su hash SHA-256 (nunca guardar el token plano en BD)."""
    raw_token = f"sp_pick_{secrets.token_urlsafe(24)}"
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    expires_at = int(time.time()) + ttl_seconds
    return {
        "raw_token": raw_token,
        "token_hash": token_hash,
        "expires_at": expires_at,
    }


def verify_token_hash(raw_token: str, stored_hash: str) -> bool:
    candidate = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    return hmac.compare_digest(candidate, stored_hash)
