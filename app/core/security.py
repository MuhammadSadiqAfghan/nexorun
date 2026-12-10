import hashlib, hmac, json, time
from urllib.parse import parse_qsl
from fastapi import HTTPException
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
import base64
from app.core.config import settings

def validate_telegram_init_data(init_data: str, max_age_seconds: int = 43200) -> dict:
    if not settings.telegram_bot_token:
        raise HTTPException(status_code=503, detail="Telegram bot token is not configured")
    if not init_data or len(init_data) > 16_384:
        raise HTTPException(status_code=401, detail="Missing or invalid Telegram initData")
    values = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=False))
    received_hash = values.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=401, detail="Telegram signature is missing")
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
    secret_key = hmac.new(b"WebAppData", settings.telegram_bot_token.encode(), hashlib.sha256).digest()
    calculated = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated, received_hash):
        raise HTTPException(status_code=401, detail="Telegram signature validation failed")
    try:
        auth_date = int(values.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(status_code=401, detail="Invalid Telegram auth date")
    if auth_date <= 0 or time.time() - auth_date > max_age_seconds or auth_date - time.time() > 60:
        raise HTTPException(status_code=401, detail="Telegram session expired; reopen the Mini App")
    try:
        user = json.loads(values["user"])
        if not isinstance(user, dict) or not int(user["id"]):
            raise ValueError
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid Telegram user payload")
    return user

def _fernet() -> Fernet:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b"nexorun-github-token-v1", iterations=390_000)
    key = base64.urlsafe_b64encode(kdf.derive(settings.app_secret.encode()))
    return Fernet(key)

def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()

def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Could not decrypt stored credential; APP_SECRET may have changed") from exc
