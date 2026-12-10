from fastapi import APIRouter,Depends
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.config import settings
from app.models.entities import AppSetting
router=APIRouter(prefix="/api/settings",tags=["settings"])
@router.get("/public")
def public_settings(db:Session=Depends(get_db)):
    values={x.key:x.value for x in db.query(AppSetting).all()}
    return {"brand_name":values.get("brand_name","NexoRun"),"logo_url":values.get("logo_url",settings.logo_image_url),"primary_color":values.get("primary_color","#ef343e"),"background_color":values.get("background_color","#08090e"),"welcome_message":values.get("welcome_message","Build · Deploy · Run"),"support_username":values.get("support_username",settings.support_username),"button_new_project":values.get("button_new_project","پروژه جدید"),"button_terminal":values.get("button_terminal","ترمینال لینوکس"),"button_github":values.get("button_github","اتصال GitHub"),"button_support":values.get("button_support","پشتیبانی"),"provider_name":settings.provider_name,"provider_signature":settings.provider_signature,"trial_days":settings.trial_days,"trial_credit_usd":settings.trial_credit_usd}
