from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models.entities import Project, User, LedgerEntry, UsageSample, Notification, UserSubscription
from app.services.github import DATA_ROOT

def has_active_access(db: Session, user: User, now=None) -> bool:
    now = now or datetime.now(timezone.utc)
    trial_end=user.trial_ends_at
    if trial_end and trial_end.tzinfo is None: trial_end=trial_end.replace(tzinfo=timezone.utc)
    if trial_end and trial_end > now: return True
    active=db.query(UserSubscription).filter(UserSubscription.user_id==user.id,UserSubscription.status=="active",UserSubscription.expires_at>now).first()
    return active is not None

def active_subscription(db: Session, user_id: int, now=None):
    now=now or datetime.now(timezone.utc)
    return db.query(UserSubscription).filter(UserSubscription.user_id==user_id,UserSubscription.status=="active",UserSubscription.expires_at>now).order_by(UserSubscription.expires_at.desc()).first()

def disk_usage_mb(project_id: int) -> float:
    path=DATA_ROOT/str(project_id)
    total=0
    if path.exists():
        for f in path.rglob('*'):
            try:
                if f.is_file(): total += f.stat().st_size
            except OSError: pass
    return total/1024/1024

def calculate_usage_cost(project: Project, stats: dict, elapsed_seconds: float, previous_tx_bytes: int = 0) -> float:
    """Calculate the metered cost for one usage interval in USD."""
    seconds=max(0.0,float(elapsed_seconds))
    hours=seconds/3600.0
    cpu_percent=max(0.0,float(stats.get("cpu_percent",0)))
    cpu_cores_used=min(max(0.0,project.cpu_limit),cpu_percent/100.0)
    ram_gb_used=min(max(0.0,project.memory_mb/1024.0),max(0.0,float(stats.get("memory_mb",0)))/1024.0)
    disk_gb_reserved=max(0.0,project.disk_mb/1024.0)
    tx_now=max(0,int(stats.get("network_tx_bytes",0)))
    tx_delta=max(0,tx_now-max(0,int(previous_tx_bytes)))
    egress_gb=tx_delta/(1024.0**3)
    cost=(cpu_cores_used*settings.cpu_price_per_core_hour +
          ram_gb_used*settings.ram_price_per_gb_hour +
          disk_gb_reserved*settings.disk_price_per_gb_hour)*hours
    cost += egress_gb*settings.network_egress_price_per_gb
    return round(max(0.0,cost),8)

def bill_project(db: Session, project: Project, elapsed_seconds: float | None = None) -> float:
    from app.services.runner import container_stats, stop_project_container
    now=datetime.now(timezone.utc)
    last=project.last_billed_at
    if last.tzinfo is None: last=last.replace(tzinfo=timezone.utc)
    maximum_interval=max(300,settings.usage_interval_seconds*3)
    elapsed=max(0.0,min(elapsed_seconds if elapsed_seconds is not None else (now-last).total_seconds(),maximum_interval))
    if elapsed <= 0: return 0.0
    user=db.query(User).filter(User.id==project.user_id).with_for_update().first()
    if user is None: return 0.0
    if not has_active_access(db,user,now):
        stop_project_container(project.container_id,project.id);project.container_id="";project.status="suspended_trial_expired";project.last_billed_at=now
        db.add(Notification(user_id=user.id,title="دوره آزمایشی پایان یافت",body="برای ادامه اجرای پروژه، یکی از پلن‌های NexoRun را خریداری کنید.",kind="subscription"));db.commit();return 0.0
    if disk_usage_mb(project.id)>project.disk_mb:
        stop_project_container(project.container_id,project.id);project.container_id="";project.status="suspended_disk_limit";project.last_billed_at=now
        db.add(Notification(user_id=user.id,title="محدودیت فضای دیسک",body=f"پروژه {project.name} از سقف فضای مجاز عبور کرد و متوقف شد.",kind="resource"));db.commit();return 0.0
    stats=container_stats(project.container_id)
    previous=db.query(UsageSample).filter(UsageSample.project_id==project.id).order_by(UsageSample.created_at.desc()).first()
    previous_tx=previous.network_tx_bytes if previous else 0
    cost=calculate_usage_cost(project,stats,elapsed,previous_tx)
    if user.balance_usd+1e-9<cost:
        stop_project_container(project.container_id,project.id);project.container_id="";project.status="suspended_low_balance";project.last_billed_at=now
        db.add(Notification(user_id=user.id,title="اعتبار کافی نیست",body=f"پروژه {project.name} به دلیل اتمام اعتبار متوقف شد.",kind="billing"));db.commit();return 0.0
    user.balance_usd=max(0.0,user.balance_usd-cost);project.last_billed_at=now
    db.add(LedgerEntry(user_id=user.id,amount_usd=-cost,kind="usage",description=f"Resource usage: {project.name}",reference=str(project.id)))
    db.add(UsageSample(project_id=project.id,cpu_percent=stats["cpu_percent"],memory_mb=stats["memory_mb"],network_rx_bytes=stats["network_rx_bytes"],network_tx_bytes=stats["network_tx_bytes"],cost_usd=cost,interval_seconds=int(elapsed)))
    db.commit();return cost
