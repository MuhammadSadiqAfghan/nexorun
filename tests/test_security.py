import os, json, hmac, hashlib, time
os.environ.setdefault("APP_SECRET","test-secret-long-enough-for-tests")
os.environ.setdefault("DATABASE_URL","sqlite:////tmp/nexorun-tests.db")
from fastapi import HTTPException
import pytest
from app.services.github import validate_repo_url
from app.core.security import validate_telegram_init_data, encrypt_secret, decrypt_secret
from app.services.payments import verify_ipn
from app.core.config import settings

def test_github_url_valid():
    assert validate_repo_url("https://github.com/owner/repo")==("owner","repo")
    assert validate_repo_url("https://github.com/owner/repo.git")==("owner","repo")

def test_github_url_rejects_non_github():
    for url in ["https://evil.example/repo","git@github.com:owner/repo.git","https://github.com.evil.invalid/owner/repo"]:
        with pytest.raises(ValueError): validate_repo_url(url)

def test_telegram_init_data_signature(monkeypatch):
    monkeypatch.setattr(settings,"telegram_bot_token","test-bot-token")
    fields={"auth_date":str(int(time.time())),"query_id":"AAE-test","user":json.dumps({"id":123,"first_name":"Test"},separators=(",",":"))}
    check="\n".join(f"{k}={v}" for k,v in sorted(fields.items()))
    secret=hmac.new(b"WebAppData",b"test-bot-token",hashlib.sha256).digest()
    signature=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
    raw="&".join(f"{k}={__import__('urllib.parse').parse.quote(v)}" for k,v in fields.items())+"&hash="+signature
    assert validate_telegram_init_data(raw)["id"]==123
    with pytest.raises(HTTPException): validate_telegram_init_data(raw.replace("Test","Nope"))

def test_secret_encryption_roundtrip():
    value="private-github-token"
    assert decrypt_secret(encrypt_secret(value))==value

def test_nowpayments_signature(monkeypatch):
    monkeypatch.setattr(settings,"nowpayments_ipn_secret","ipn-secret")
    payload={"payment_id":12,"payment_status":"finished","order_id":"NXR-123"}
    canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False)
    signature=hmac.new(b"ipn-secret",canonical.encode(),hashlib.sha512).hexdigest()
    assert verify_ipn(payload,signature)
    assert not verify_ipn(payload,signature+"0")
