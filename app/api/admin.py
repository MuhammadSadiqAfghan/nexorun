from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import require_admin
from app.core.config import settings
from app.models.entities import User, Project, LedgerEntry, Plan, DiscountCode, Order, Payment, Ticket, Notification, AuditLog, AppSetting
from app.schemas.common import PlanCreate, DiscountCreate
router=APIRouter(prefix="/api/admin",tags=["admin"])
def log(db,admin,action,target="",details=""):
    db.add(AuditLog(actor_user_id=admin.id,action=action,target=target,details=details))
@router.get("/overview")
def overview(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return {"users":db.query(User).count(),"blocked_users":db.query(User).filter_by(is_blocked=True).count(),"projects":db.query(Project).count(),"running_projects":db.query(Project).filter_by(status="running").count(),"orders":db.query(Order).count(),"payments":db.query(Payment).filter_by(status="paid").count(),"tickets_open":db.query(Ticket).filter_by(status="open").count(),"provider":settings.provider_name,"admin_id":admin.telegram_id}
@router.get("/users")
def users(q:str="",admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    query=db.query(User)
    if q.isdigit(): query=query.filter(User.telegram_id==int(q))
    elif q: query=query.filter(User.username.ilike(f"%{q[:80]}%"))
    return [{"id":u.id,"telegram_id":u.telegram_id,"username":u.username,"name":u.first_name,"balance_usd":u.balance_usd,"blocked":u.is_blocked,"created_at":u.created_at.isoformat()} for u in query.order_by(User.created_at.desc()).limit(300).all()]
@router.post("/users/{user_id}/block")
def block_user(user_id:int,body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    u=db.query(User).filter_by(id=user_id).first()
    if not u: raise HTTPException(404,"User not found")
    if u.telegram_id==settings.admin_telegram_id: raise HTTPException(400,"Cannot block the primary administrator")
    u.is_blocked=bool(body.get("blocked",True));log(db,admin,"user_block",str(user_id),str(u.is_blocked));db.commit();return {"blocked":u.is_blocked}
@router.post("/users/{user_id}/credit")
def credit_user(user_id:int,body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    u=db.query(User).filter_by(id=user_id).with_for_update().first()
    if not u: raise HTTPException(404,"User not found")
    amount=float(body.get("amount_usd",0))
    if not -10000<=amount<=10000 or amount==0: raise HTTPException(400,"Invalid credit amount")
    if u.balance_usd+amount<0: raise HTTPException(400,"Balance cannot become negative")
    u.balance_usd+=amount;db.add(LedgerEntry(user_id=u.id,amount_usd=amount,kind="admin_adjustment",description=f"Admin adjustment by {admin.telegram_id}"));log(db,admin,"wallet_adjustment",str(user_id),str(amount));db.commit();return {"balance_usd":u.balance_usd}
@router.get("/projects")
def projects(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"id":p.id,"user_id":p.user_id,"name":p.name,"status":p.status,"url":p.app_url,"runtime":p.runtime} for p in db.query(Project).order_by(Project.created_at.desc()).limit(500).all()]
@router.get("/plans")
def plans(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"id":p.id,"name":p.name,"price_usd":p.price_usd,"duration_days":p.duration_days,"active":p.active} for p in db.query(Plan).all()]
@router.post("/plans")
def create_plan(body:PlanCreate,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    if db.query(Plan).filter_by(name=body.name).first(): raise HTTPException(409,"Plan name already exists")
    p=Plan(**body.model_dump());db.add(p);log(db,admin,"plan_created",body.name);db.commit();db.refresh(p);return {"id":p.id,"name":p.name}
@router.post("/plans/{plan_id}/toggle")
def toggle_plan(plan_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    p=db.query(Plan).filter_by(id=plan_id).first()
    if not p: raise HTTPException(404,"Plan not found")
    p.active=not p.active;log(db,admin,"plan_toggle",str(plan_id),str(p.active));db.commit();return {"active":p.active}
@router.post("/discounts")
def create_discount(body:DiscountCreate,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    code=body.code.upper()
    if db.query(DiscountCode).filter_by(code=code).first(): raise HTTPException(409,"Code already exists")
    d=DiscountCode(code=code,percent=body.percent,max_uses=body.max_uses,expires_at=body.expires_at);db.add(d);db.flush()
    users=db.query(User).filter_by(is_blocked=False).all()
    for u in users: db.add(Notification(user_id=u.id,title="کد تخفیف جدید",body=f"کد {code} با {body.percent}% تخفیف ساخته شد.",kind="discount"))
    log(db,admin,"discount_created",code);db.commit();return {"code":code,"percent":d.percent,"notified_users":len(users)}
@router.get("/discounts")
def discounts(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"id":d.id,"code":d.code,"percent":d.percent,"used":d.used_count,"reserved":d.reserved_count,"max_uses":d.max_uses,"active":d.active,"expires_at":d.expires_at.isoformat() if d.expires_at else None} for d in db.query(DiscountCode).all()]
@router.get("/orders")
def orders(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"id":o.id,"user_id":o.user_id,"plan_id":o.plan_id,"amount_usd":o.amount_usd,"status":o.status} for o in db.query(Order).order_by(Order.created_at.desc()).limit(500).all()]
@router.get("/audit")
def audit(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"actor":a.actor_user_id,"action":a.action,"target":a.target,"details":a.details,"created_at":a.created_at.isoformat()} for a in db.query(AuditLog).order_by(AuditLog.created_at.desc()).limit(500).all()]


@router.post("/projects/{project_id}/stop")
def admin_stop_project(project_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id).first()
    if not p: raise HTTPException(404,"Project not found")
    from app.services.runner import stop_project_container
    stop_project_container(p.container_id,p.id);p.container_id="";p.status="stopped_admin";log(db,admin,"admin_stop_project",str(project_id));db.commit();return {"stopped":True}

@router.delete("/projects/{project_id}")
def admin_delete_project(project_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id).first()
    if not p: raise HTTPException(404,"Project not found")
    from app.services.runner import stop_project_container,remove_project_source
    stop_project_container(p.container_id,p.id);remove_project_source(p.id);db.delete(p);log(db,admin,"admin_delete_project",str(project_id));db.commit();return {"deleted":True}

@router.get("/settings")
def read_settings(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return {x.key:x.value for x in db.query(AppSetting).all()}

@router.put("/settings")
def write_settings(body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    allowed={"brand_name","logo_url","primary_color","background_color","welcome_message","support_username","button_new_project","button_terminal","button_github","button_support"}
    for key,value in body.items():
        if key not in allowed: continue
        val=str(value)[:2000]
        row=db.query(AppSetting).filter_by(key=key).first()
        if row: row.value=val
        else: db.add(AppSetting(key=key,value=val))
    log(db,admin,"settings_updated","app_settings",",".join(k for k in body if k in allowed));db.commit();return {"saved":True}

@router.post("/notifications/broadcast")
def broadcast(body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    title=str(body.get("title",""))[:200];message=str(body.get("body",""))[:1000]
    if not title or not message: raise HTTPException(400,"Title and message are required")
    users=db.query(User).filter_by(is_blocked=False).all()
    for u in users: db.add(Notification(user_id=u.id,title=title,body=message,kind="announcement"))
    log(db,admin,"notification_broadcast",str(len(users)),title);db.commit();return {"sent":len(users)}


@router.post("/discounts/{discount_id}/toggle")
def toggle_discount(discount_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    d=db.query(DiscountCode).filter_by(id=discount_id).first()
    if not d: raise HTTPException(404,"Discount not found")
    d.active=not d.active;log(db,admin,"discount_toggle",d.code,str(d.active));db.commit();return {"active":d.active}

@router.post("/tickets/{ticket_id}/close")
def close_ticket(ticket_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    t=db.query(Ticket).filter_by(id=ticket_id).first()
    if not t: raise HTTPException(404,"Ticket not found")
    t.status="closed";log(db,admin,"ticket_closed",str(ticket_id));db.commit();return {"closed":True}


@router.post("/projects/{project_id}/restart")
def admin_restart_project(project_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id).first()
    if not p: raise HTTPException(404,"Project not found")
    from app.services.runner import stop_project_container,start_project_container
    stop_project_container(p.container_id,p.id);p.container_id=""
    try:
        c=start_project_container(p);p.container_id=c.id;p.status="running";log(db,admin,"admin_restart_project",str(project_id));db.commit()
    except Exception as exc:
        p.status="error";db.commit();raise HTTPException(400,str(exc)[:300])
    return {"restarted":True,"app_url":p.app_url}

@router.patch("/projects/{project_id}/resources")
def admin_resources(project_id:int,body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id).first()
    if not p: raise HTTPException(404,"Project not found")
    cpu=float(body.get("cpu_limit",p.cpu_limit));ram=int(body.get("memory_mb",p.memory_mb));disk=int(body.get("disk_mb",p.disk_mb))
    if not 0.1<=cpu<=16 or not 128<=ram<=65536 or not 256<=disk<=1048576: raise HTTPException(400,"Resource limits out of range")
    p.cpu_limit=cpu;p.memory_mb=ram;p.disk_mb=disk;log(db,admin,"project_resources",str(project_id),f"cpu={cpu},ram={ram},disk={disk}");db.commit()
    return {"updated":True,"cpu_limit":cpu,"memory_mb":ram,"disk_mb":disk}

@router.post("/users/{user_id}/subscription")
def admin_grant_subscription(user_id:int,body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    u=db.query(User).filter_by(id=user_id).first();plan=db.query(Plan).filter_by(id=int(body.get("plan_id",0))).first()
    if not u or not plan: raise HTTPException(404,"User or plan not found")
    days=int(body.get("days",plan.duration_days))
    if not 1<=days<=3650: raise HTTPException(400,"Invalid duration")
    from datetime import timedelta
    from app.models.entities import UserSubscription
    now=datetime.now(timezone.utc)
    sub=UserSubscription(user_id=u.id,plan_id=plan.id,starts_at=now,expires_at=now+timedelta(days=days),status="active")
    db.add(sub);db.add(Notification(user_id=u.id,title="اشتراک شما فعال شد",body=f"اشتراک {plan.name} به مدت {days} روز توسط مدیریت فعال شد.",kind="subscription"));log(db,admin,"subscription_granted",str(user_id),plan.name);db.commit();return {"granted":True,"expires_at":sub.expires_at.isoformat()}


@router.patch("/plans/{plan_id}")
def update_plan(plan_id:int,body:dict,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    plan=db.query(Plan).filter_by(id=plan_id).first()
    if not plan: raise HTTPException(404,"Plan not found")
    allowed={"name","description","price_usd","duration_days","cpu_limit","memory_mb","disk_mb","max_projects","active"}
    for key,value in body.items():
        if key not in allowed: continue
        if key in {"price_usd","cpu_limit"}: value=float(value)
        if key in {"duration_days","memory_mb","disk_mb","max_projects"}: value=int(value)
        if key=="active": value=bool(value)
        if key in {"name","description"}: value=str(value)[:400]
        setattr(plan,key,value)
    log(db,admin,"plan_updated",str(plan_id));db.commit()
    return {"updated":True,"id":plan.id,"name":plan.name,"price_usd":plan.price_usd}

@router.get("/payments")
def all_payments(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"id":p.id,"user_id":p.user_id,"reference":p.reference,"purpose":p.purpose,"amount_usd":p.amount_usd,"currency":p.pay_currency,"status":p.status,"created_at":p.created_at.isoformat()} for p in db.query(Payment).order_by(Payment.created_at.desc()).limit(500).all()]

@router.get("/tickets/{ticket_id}")
def admin_ticket_detail(ticket_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    ticket=db.query(Ticket).filter_by(id=ticket_id).first()
    if not ticket: raise HTTPException(404,"Ticket not found")
    return {"id":ticket.id,"user_id":ticket.user_id,"subject":ticket.subject,"status":ticket.status,"messages":[{"sender_user_id":m.sender_user_id,"is_admin":m.is_admin,"message":m.message,"created_at":m.created_at.isoformat()} for m in ticket.messages]}

@router.post("/users/{user_id}/trial/reset")
def reset_trial(user_id:int,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    u=db.query(User).filter_by(id=user_id).first()
    if not u: raise HTTPException(404,"User not found")
    now=datetime.now(timezone.utc)
    from datetime import timedelta
    u.trial_started_at=now;u.trial_ends_at=now+timedelta(days=settings.trial_days)
    db.add(Notification(user_id=u.id,title="دوره آزمایشی تمدید شد",body=f"دوره آزمایشی شما برای {settings.trial_days} روز تمدید شد.",kind="subscription"))
    log(db,admin,"trial_reset",str(user_id));db.commit()
    return {"trial_ends_at":u.trial_ends_at.isoformat()}


@router.get("/server")
def server_metrics(admin:User=Depends(require_admin)):
    try:
        import psutil, platform
        memory=psutil.virtual_memory();disk=psutil.disk_usage("/");net=psutil.net_io_counters()
        return {"hostname":platform.node(),"platform":platform.platform(),"cpu_percent":psutil.cpu_percent(interval=0.3),"cpu_count":psutil.cpu_count(logical=True),"ram_total_mb":round(memory.total/1024/1024),"ram_used_mb":round(memory.used/1024/1024),"ram_percent":memory.percent,"disk_total_gb":round(disk.total/1024**3,2),"disk_used_gb":round(disk.used/1024**3,2),"disk_percent":disk.percent,"network_rx_bytes":net.bytes_recv,"network_tx_bytes":net.bytes_sent,"load_average":list(__import__("os").getloadavg()) if hasattr(__import__("os"),"getloadavg") else []}
    except ImportError as exc:
        raise HTTPException(503,"Install psutil to enable host metrics") from exc
