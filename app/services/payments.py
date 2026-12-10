import hashlib, hmac, json
import httpx
from fastapi import HTTPException
from app.core.config import settings

def configured() -> bool:
    return bool(settings.nowpayments_api_key and settings.nowpayments_ipn_secret)

async def create_invoice(reference: str, amount_usd: float, user_id: int, pay_currency: str="usdttrc20") -> dict:
    if not configured(): raise HTTPException(503,"Cryptocurrency payment gateway is not configured")
    payload={"price_amount":round(amount_usd,2),"price_currency":"usd","pay_currency":pay_currency,
      "order_id":str(reference),"order_description":f"NexoRun {reference} user {user_id}",
      "success_url":settings.nowpayments_success_url,"cancel_url":settings.nowpayments_cancel_url,"ipn_callback_url":settings.nowpayments_ipn_callback_url}
    async with httpx.AsyncClient(timeout=25) as client:
        response=await client.post(settings.nowpayments_api_url.rstrip("/")+"/invoice",json=payload,
          headers={"x-api-key":settings.nowpayments_api_key,"Content-Type":"application/json"})
    if response.status_code>=400: raise HTTPException(502,"Payment provider rejected the invoice")
    return response.json()

def verify_ipn(payload: dict, signature: str) -> bool:
    if not settings.nowpayments_ipn_secret or not signature: return False
    canonical=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False)
    expected=hmac.new(settings.nowpayments_ipn_secret.encode(),canonical.encode(),hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected,signature)
