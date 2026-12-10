from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.security import validate_telegram_init_data
from app.core.config import settings
from app.models.entities import User, LedgerEntry
from datetime import datetime, timedelta, timezone

def get_current_user(x_telegram_init_data: str = Header(default=""), db: Session = Depends(get_db)) -> User:
    payload = validate_telegram_init_data(x_telegram_init_data)
    telegram_id = int(payload["id"])
    user = db.query(User).filter(User.telegram_id == telegram_id).first()
    if user is None:
        now = datetime.now(timezone.utc)
        user = User(telegram_id=telegram_id, first_name=payload.get("first_name", ""),
                    last_name=payload.get("last_name", ""), username=payload.get("username", ""),
                    language_code=payload.get("language_code", "fa"),
                    balance_usd=settings.trial_credit_usd,
                    trial_started_at=now, trial_ends_at=now + timedelta(days=settings.trial_days),
                    is_admin=(telegram_id == settings.admin_telegram_id))
        db.add(user)
        db.flush()
        db.add(LedgerEntry(user_id=user.id, amount_usd=settings.trial_credit_usd,
                           kind="trial_credit", description=f"{settings.trial_days}-day trial starting credit"))
        db.commit()
        db.refresh(user)
    user.is_admin = telegram_id == settings.admin_telegram_id
    user.first_name = payload.get("first_name", user.first_name)
    user.last_name = payload.get("last_name", user.last_name)
    user.username = payload.get("username", user.username)
    if user.is_blocked:
        raise HTTPException(status_code=403, detail="Your account is blocked")
    db.commit()
    return user

def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin or user.telegram_id != settings.admin_telegram_id:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user
