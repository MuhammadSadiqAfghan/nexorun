from fastapi import APIRouter, Depends, HTTPException
from app.core.dependencies import get_current_user
from app.core.config import settings
from app.models.entities import User
from app.core.database import get_db
from sqlalchemy.orm import Session
router=APIRouter(prefix="/api/auth",tags=["auth"])
@router.get("/me")
def whoami(user:User=Depends(get_current_user)):
    return {"id":user.id,"telegram_id":user.telegram_id,"first_name":user.first_name,"last_name":user.last_name,"username":user.username,"bio":user.bio,"language":user.language_code,"is_admin":user.is_admin,"balance_usd":round(user.balance_usd,4),"trial_started_at":user.trial_started_at.isoformat(),"trial_ends_at":user.trial_ends_at.isoformat(),"support":settings.support_username,"provider":settings.provider_name}

@router.patch("/profile")
def update_profile(body:dict,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    bio=str(body.get("bio",user.bio))[:160]
    language=str(body.get("language",user.language_code))
    if language not in {"fa","en"}: raise HTTPException(400,"Unsupported language")
    user.bio=bio;user.language_code=language;db.commit()
    return {"bio":user.bio,"language":user.language_code}
