from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.models.entities import User, Notification
router=APIRouter(prefix="/api/notifications",tags=["notifications"])
@router.get("")
def list_notifications(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=db.query(Notification).filter_by(user_id=user.id).order_by(Notification.created_at.desc()).limit(100).all()
    return [{"id":n.id,"title":n.title,"body":n.body,"kind":n.kind,"read":bool(n.read_at),"created_at":n.created_at.isoformat()} for n in rows]
@router.post("/{notification_id}/read")
def mark_read(notification_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    n=db.query(Notification).filter_by(id=notification_id,user_id=user.id).first()
    if not n: raise HTTPException(404,"Notification not found")
    n.read_at=datetime.now(timezone.utc);db.commit();return {"read":True}
