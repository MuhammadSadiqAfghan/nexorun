from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import get_current_user, require_admin
from app.core.config import settings
from app.models.entities import User, Ticket, TicketMessage, Notification
from app.schemas.common import TicketCreate, TicketReply
router=APIRouter(prefix="/api/support",tags=["support"])
@router.post("/tickets")
def new_ticket(body:TicketCreate,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    t=Ticket(user_id=user.id,subject=body.subject);db.add(t);db.flush();db.add(TicketMessage(ticket_id=t.id,sender_user_id=user.id,is_admin=False,message=body.message));db.commit();db.refresh(t)
    return {"id":t.id,"subject":t.subject,"status":t.status,"support":settings.support_username}
@router.get("/tickets")
def my_tickets(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    return [{"id":t.id,"subject":t.subject,"status":t.status,"created_at":t.created_at.isoformat(),"messages":[{"message":m.message,"is_admin":m.is_admin,"created_at":m.created_at.isoformat()} for m in t.messages]} for t in db.query(Ticket).filter_by(user_id=user.id).order_by(Ticket.created_at.desc()).all()]
@router.post("/tickets/{ticket_id}/reply")
def reply(ticket_id:int,body:TicketReply,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    t=db.query(Ticket).filter_by(id=ticket_id,user_id=user.id).first()
    if not t: raise HTTPException(404,"Ticket not found")
    if t.status=="closed": raise HTTPException(409,"Ticket is closed")
    db.add(TicketMessage(ticket_id=t.id,sender_user_id=user.id,is_admin=False,message=body.message));db.commit();return {"sent":True}
@router.get("/admin/tickets")
def all_tickets(admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    return [{"id":t.id,"user_id":t.user_id,"subject":t.subject,"status":t.status,"created_at":t.created_at.isoformat()} for t in db.query(Ticket).order_by(Ticket.created_at.desc()).limit(300).all()]
@router.post("/admin/tickets/{ticket_id}/reply")
def admin_reply(ticket_id:int,body:TicketReply,admin:User=Depends(require_admin),db:Session=Depends(get_db)):
    t=db.query(Ticket).filter_by(id=ticket_id).first()
    if not t: raise HTTPException(404,"Ticket not found")
    db.add(TicketMessage(ticket_id=t.id,sender_user_id=admin.id,is_admin=True,message=body.message));db.add(Notification(user_id=t.user_id,title="پاسخ پشتیبانی",body=f"برای تیکت #{t.id} پاسخ جدید دارید.",kind="support"));db.commit();return {"sent":True}
