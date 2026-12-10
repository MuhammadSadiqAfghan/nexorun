import secrets, httpx
from urllib.parse import urlencode
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.security import encrypt_secret, decrypt_secret
from app.models.entities import User, GitHubConnection, OAuthState
router=APIRouter(prefix="/api/github",tags=["github"])

@router.get("/status")
def status(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    c=db.query(GitHubConnection).filter_by(user_id=user.id).first()
    return {"connected":bool(c),"login":c.login if c else None,"avatar_url":c.avatar_url if c else None}

@router.post("/connect-url")
def connect_url(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    if not settings.github_client_id or not settings.github_callback_url: raise HTTPException(503,"GitHub OAuth is not configured")
    state=secrets.token_urlsafe(32)
    db.add(OAuthState(state=state,user_id=user.id,expires_at=datetime.now(timezone.utc)+timedelta(minutes=10)));db.commit()
    url="https://github.com/login/oauth/authorize?"+urlencode({"client_id":settings.github_client_id,"redirect_uri":settings.github_callback_url,"scope":"read:user repo","state":state})
    return {"url":url}

@router.get("/callback")
async def callback(code:str=Query(...),state:str=Query(...),db:Session=Depends(get_db)):
    row=db.query(OAuthState).filter_by(state=state).first()
    if not row or row.expires_at<datetime.now(timezone.utc): raise HTTPException(400,"OAuth state invalid or expired")
    db.delete(row);db.flush()
    async with httpx.AsyncClient(timeout=20) as client:
        token_resp=await client.post("https://github.com/login/oauth/access_token",json={"client_id":settings.github_client_id,"client_secret":settings.github_client_secret,"code":code,"redirect_uri":settings.github_callback_url},headers={"Accept":"application/json"})
        token_resp.raise_for_status();token_data=token_resp.json()
        token=token_data.get("access_token")
        if not token: raise HTTPException(400,"GitHub did not return an access token")
        user_resp=await client.get("https://api.github.com/user",headers={"Authorization":f"Bearer {token}","Accept":"application/vnd.github+json"})
        user_resp.raise_for_status();gh=user_resp.json()
    c=db.query(GitHubConnection).filter_by(user_id=row.user_id).first()
    if not c: c=GitHubConnection(user_id=row.user_id,github_id=gh["id"],login=gh["login"],encrypted_token=encrypt_secret(token));db.add(c)
    else: c.github_id=gh["id"];c.login=gh["login"];c.encrypted_token=encrypt_secret(token)
    c.avatar_url=gh.get("avatar_url","");db.commit()
    return RedirectResponse(url="/?github=connected",status_code=303)

@router.get("/repositories")
async def repositories(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    c=db.query(GitHubConnection).filter_by(user_id=user.id).first()
    if not c: raise HTTPException(409,"Connect your GitHub account first")
    token=decrypt_secret(c.encrypted_token)
    async with httpx.AsyncClient(timeout=20) as client:
        r=await client.get("https://api.github.com/user/repos?per_page=100&sort=updated",headers={"Authorization":f"Bearer {token}","Accept":"application/vnd.github+json"})
    if r.status_code>=400: raise HTTPException(502,"Could not load GitHub repositories")
    return [{"name":x["full_name"],"url":x["html_url"],"private":x["private"],"default_branch":x["default_branch"],"language":x.get("language"),"updated_at":x["updated_at"]} for x in r.json()]

@router.delete("/disconnect")
def disconnect(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    db.query(GitHubConnection).filter_by(user_id=user.id).delete();db.commit();return {"disconnected":True}
