from datetime import datetime, timezone, timedelta
import secrets
from fastapi import APIRouter, Depends, HTTPException, Header, Request
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.config import settings
from app.models.entities import User, LedgerEntry, Plan, Order, Payment, DiscountCode, Notification, UserSubscription
from app.services.payments import create_invoice, verify_ipn
from app.schemas.common import OrderCreate, PaymentCurrency, TopUpRequest
router=APIRouter(prefix="/api/billing",tags=["billing"])

@router.get("/summary")
def summary(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    entries=db.query(LedgerEntry).filter_by(user_id=user.id).order_by(LedgerEntry.created_at.desc()).limit(100).all()
    active=db.query(UserSubscription).filter(UserSubscription.user_id==user.id,UserSubscription.status=="active",UserSubscription.expires_at>datetime.now(timezone.utc)).order_by(UserSubscription.expires_at.desc()).first()
    now=datetime.now(timezone.utc)
    from sqlalchemy import func
    usage_24h=float(db.query(func.coalesce(func.sum(-LedgerEntry.amount_usd),0.0)).filter(LedgerEntry.user_id==user.id,LedgerEntry.kind=="usage",LedgerEntry.created_at>=now-timedelta(hours=24)).scalar() or 0)
    usage_30d=float(db.query(func.coalesce(func.sum(-LedgerEntry.amount_usd),0.0)).filter(LedgerEntry.user_id==user.id,LedgerEntry.kind=="usage",LedgerEntry.created_at>=now-timedelta(days=30)).scalar() or 0)
    return {"balance_usd":round(user.balance_usd,4),"trial_ends_at":user.trial_ends_at.isoformat(),"subscription_expires_at":active.expires_at.isoformat() if active else None,"usage_last_24h_usd":round(usage_24h,4),"usage_last_30d_usd":round(usage_30d,4),"ledger":[{"id":e.id,"amount_usd":e.amount_usd,"kind":e.kind,"description":e.description,"created_at":e.created_at.isoformat()} for e in entries]}

@router.get("/orders")
def my_orders(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=db.query(Order).filter_by(user_id=user.id).order_by(Order.created_at.desc()).limit(100).all()
    return [{"id":o.id,"plan_id":o.plan_id,"amount_usd":o.amount_usd,"discount_code":o.discount_code,"status":o.status,"created_at":o.created_at.isoformat()} for o in rows]

@router.get("/payments")
def my_payments(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=db.query(Payment).filter_by(user_id=user.id).order_by(Payment.created_at.desc()).limit(100).all()
    return [{"id":p.id,"reference":p.reference,"purpose":p.purpose,"amount_usd":p.amount_usd,"currency":p.pay_currency,"status":p.status,"invoice_url":p.invoice_url,"created_at":p.created_at.isoformat()} for p in rows]

@router.get("/plans")
def plans(db:Session=Depends(get_db)):
    rows=db.query(Plan).filter_by(active=True).order_by(Plan.price_usd).all()
    return [{"id":p.id,"name":p.name,"description":p.description,"price_usd":p.price_usd,"duration_days":p.duration_days,"cpu_limit":p.cpu_limit,"memory_mb":p.memory_mb,"disk_mb":p.disk_mb,"max_projects":p.max_projects} for p in rows]

@router.post("/orders")
def create_order(body:OrderCreate,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    plan=db.query(Plan).filter_by(id=body.plan_id,active=True).first()
    if not plan: raise HTTPException(404,"Plan not found")
    amount=plan.price_usd;code=body.discount_code.strip().upper()
    if code:
        d=db.query(DiscountCode).filter_by(code=code,active=True).with_for_update().first()
        now=datetime.now(timezone.utc)
        exp=d.expires_at if d else None
        if exp and exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
        if not d or (exp and exp<now) or (d.max_uses and d.used_count+d.reserved_count>=d.max_uses): raise HTTPException(400,"Discount code is invalid or expired")
        amount=round(amount*(100-d.percent)/100,2)
        d.reserved_count+=1
    now=datetime.now(timezone.utc)
    order=Order(user_id=user.id,plan_id=plan.id,amount_usd=amount,discount_code=code,status="paid" if amount<=0 else "pending",expires_at=now+timedelta(minutes=30))
    db.add(order);db.flush()
    if amount<=0:
        current=db.query(UserSubscription).filter(UserSubscription.user_id==user.id,UserSubscription.status=="active",UserSubscription.expires_at>now).order_by(UserSubscription.expires_at.desc()).first()
        start=current.expires_at if current else now
        db.add(UserSubscription(user_id=user.id,plan_id=plan.id,starts_at=now,expires_at=start+timedelta(days=plan.duration_days),status="active"))
        if code:
            d=db.query(DiscountCode).filter_by(code=code).with_for_update().first()
            if d: d.reserved_count=max(0,d.reserved_count-1);d.used_count+=1
        db.add(Notification(user_id=user.id,title="اشتراک فعال شد",body=f"پلن {plan.name} با کد تخفیف فعال شد.",kind="subscription"))
    db.commit();db.refresh(order)
    return {"order_id":order.id,"amount_usd":amount,"currency":"USD","status":order.status}

@router.post("/orders/{order_id}/pay")
async def pay_order(order_id:int,body:PaymentCurrency,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    order=db.query(Order).filter_by(id=order_id,user_id=user.id,status="pending").first()
    if not order: raise HTTPException(404,"Pending order not found")
    expires=order.expires_at
    if expires and expires.tzinfo is None: expires=expires.replace(tzinfo=timezone.utc)
    if expires and expires < datetime.now(timezone.utc):
        order.status="expired"
        if order.discount_code:
            d=db.query(DiscountCode).filter_by(code=order.discount_code).with_for_update().first()
            if d: d.reserved_count=max(0,d.reserved_count-1)
        db.commit();raise HTTPException(410,"Order expired. Create a new order.")
    existing=db.query(Payment).filter_by(order_id=order.id,status="pending").order_by(Payment.created_at.desc()).first()
    if existing and existing.invoice_url:
        return {"payment_id":existing.id,"invoice_url":existing.invoice_url,"pay_address":existing.pay_address,"pay_amount":existing.pay_amount,"provider_id":existing.provider_payment_id,"reused":True}
    currency=body.currency.lower()
    ref=f"NXR-PLAN-{order.id}-{secrets.token_hex(4)}"
    payment=Payment(order_id=order.id,reference=ref,purpose="plan",user_id=user.id,amount_usd=order.amount_usd,pay_currency=currency)
    db.add(payment);db.commit();db.refresh(payment)
    try:
        invoice=await create_invoice(ref,order.amount_usd,user.id,currency)
    except Exception as exc:
        payment.status="provider_error";db.commit()
        if isinstance(exc,HTTPException): raise
        raise HTTPException(502,"Payment provider is unavailable; please retry") from exc
    payment.provider_payment_id=str(invoice.get("id",invoice.get("invoice_id","")))
    payment.invoice_url=invoice.get("invoice_url",invoice.get("pay_url",""))
    payment.pay_address=str(invoice.get("pay_address",""));payment.pay_amount=str(invoice.get("pay_amount",""));db.commit()
    return {"payment_id":payment.id,"invoice_url":payment.invoice_url,"pay_address":payment.pay_address,"pay_amount":payment.pay_amount,"provider_id":payment.provider_payment_id}

@router.post("/topup")
async def topup(body:TopUpRequest,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    amount=round(float(body.amount_usd),2)
    currency=body.currency.lower()
    ref=f"NXR-TOPUP-{user.id}-{secrets.token_hex(6)}"
    payment=Payment(order_id=None,reference=ref,purpose="topup",user_id=user.id,amount_usd=amount,pay_currency=currency)
    db.add(payment);db.commit();db.refresh(payment)
    try:
        invoice=await create_invoice(ref,amount,user.id,currency)
    except Exception as exc:
        payment.status="provider_error";db.commit()
        if isinstance(exc,HTTPException): raise
        raise HTTPException(502,"Payment provider is unavailable; please retry") from exc
    payment.provider_payment_id=str(invoice.get("id",invoice.get("invoice_id","")));payment.invoice_url=invoice.get("invoice_url",invoice.get("pay_url",""));payment.pay_address=str(invoice.get("pay_address",""));payment.pay_amount=str(invoice.get("pay_amount",""));db.commit()
    return {"payment_id":payment.id,"invoice_url":payment.invoice_url,"pay_address":payment.pay_address,"pay_amount":payment.pay_amount}

@router.post("/nowpayments/ipn")
async def nowpayments_ipn(request:Request,x_nowpayments_sig:str=Header(default=""),db:Session=Depends(get_db)):
    payload=await request.json()
    if not verify_ipn(payload,x_nowpayments_sig): raise HTTPException(401,"Invalid payment webhook signature")
    reference=str(payload.get("order_id",""));provider_id=str(payload.get("payment_id",payload.get("id","")));status=str(payload.get("payment_status",""))
    payment=db.query(Payment).filter(Payment.reference==reference).with_for_update().first()
    if payment is None and provider_id: payment=db.query(Payment).filter(Payment.provider_payment_id==provider_id).with_for_update().first()
    if not payment: return {"ok":True,"ignored":True}
    if payment.status=="paid": return {"ok":True,"duplicate":True}
    paid_amount=payload.get("price_amount")
    if paid_amount is not None and abs(float(paid_amount)-payment.amount_usd)>0.02: raise HTTPException(400,"Payment amount mismatch")
    if payload.get("price_currency") and str(payload["price_currency"]).lower()!="usd": raise HTTPException(400,"Payment price currency mismatch")
    if payload.get("pay_currency") and str(payload["pay_currency"]).lower()!=payment.pay_currency.lower(): raise HTTPException(400,"Payment cryptocurrency mismatch")
    if status in {"finished","confirmed"}:
        payment.status="paid";payment.paid_at=datetime.now(timezone.utc)
        user=db.query(User).filter_by(id=payment.user_id).with_for_update().first()
        if payment.purpose=="topup":
            user.balance_usd+=payment.amount_usd
            db.add(LedgerEntry(user_id=user.id,amount_usd=payment.amount_usd,kind="topup",description="Cryptocurrency wallet top-up",reference=reference))
            db.add(Notification(user_id=user.id,title="شارژ کیف پول موفق",body=f"مبلغ {payment.amount_usd:.2f} دلار به کیف پول شما افزوده شد.",kind="payment"))
        elif payment.purpose=="plan" and payment.order_id:
            order=db.query(Order).filter_by(id=payment.order_id).with_for_update().first()
            if order and order.status=="paid":
                payment.status="duplicate_paid"
                db.add(Notification(user_id=user.id,title="پرداخت تکراری شناسایی شد",body="برای یک سفارش بیش از یک پرداخت موفق ثبت شده است. با پشتیبانی تماس بگیرید.",kind="payment"))
            plan=db.query(Plan).filter_by(id=order.plan_id).first() if order and order.status!="paid" else None
            if order and plan:
                now=datetime.now(timezone.utc)
                current=db.query(UserSubscription).filter(UserSubscription.user_id==user.id,UserSubscription.status=="active",UserSubscription.expires_at>now).order_by(UserSubscription.expires_at.desc()).first()
                start=current.expires_at if current and current.expires_at>now else now
                db.add(UserSubscription(user_id=user.id,plan_id=plan.id,starts_at=now,expires_at=start+timedelta(days=plan.duration_days),status="active"))
                order.status="paid"
                if order.discount_code:
                    discount=db.query(DiscountCode).filter_by(code=order.discount_code).first()
                    if discount:
                        discount.reserved_count=max(0,discount.reserved_count-1)
                        discount.used_count+=1
                db.add(Notification(user_id=user.id,title="اشتراک فعال شد",body=f"پلن {plan.name} برای {plan.duration_days} روز فعال شد.",kind="subscription"))
        db.commit()
    elif status in {"failed","expired","refunded"}:
        payment.status=status
        if payment.order_id:
            order=db.query(Order).filter_by(id=payment.order_id).first()
            if order and order.status=="pending":
                order.status=status
                if order.discount_code:
                    discount=db.query(DiscountCode).filter_by(code=order.discount_code).with_for_update().first()
                    if discount: discount.reserved_count=max(0,discount.reserved_count-1)
        db.commit()
    return {"ok":True}
