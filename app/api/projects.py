from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query
from fastapi.responses import FileResponse
from pathlib import Path
import json, re
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.entities import User, Project, LedgerEntry, GitHubConnection
from app.schemas.common import ProjectCreate
from app.services.github import clone_repo, validate_repo_url, connection_token, analyze_repository
from app.services.runner import RUNTIMES, slugify, start_project_container, stop_project_container, remove_project_source, project_logs
from app.services.billing import has_active_access, active_subscription, disk_usage_mb, bill_project
from app.core.config import settings
from app.core.security import encrypt_secret, decrypt_secret
from app.services.github import DATA_ROOT
router=APIRouter(prefix="/api/projects",tags=["projects"])

def serialize(p): return {"id":p.id,"name":p.name,"slug":p.slug,"repo_url":p.repo_url,"branch":p.branch,"runtime":p.runtime,"start_command":p.start_command,"app_port":p.app_port,"status":p.status,"app_url":p.app_url,"cpu_limit":p.cpu_limit,"memory_mb":p.memory_mb,"disk_mb":p.disk_mb,"created_at":p.created_at.isoformat()}

@router.get("")
def list_projects(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    return [serialize(p) for p in db.query(Project).filter_by(user_id=user.id).order_by(Project.created_at.desc()).all()]

@router.post("")
def create_project(body:ProjectCreate,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    if not has_active_access(db,user): raise HTTPException(403,"Your trial expired. Purchase a plan to create projects.")
    subscription=active_subscription(db,user.id)
    max_projects=subscription.plan.max_projects if subscription and subscription.plan else (2 if user.trial_ends_at else 1)
    count=db.query(Project).filter_by(user_id=user.id).count()
    if count>=min(settings.max_projects_per_user,max_projects): raise HTTPException(409,"Project quota reached. Upgrade your plan.")
    if user.balance_usd<=0: raise HTTPException(402,"You need available credit to create a project")
    if body.runtime not in RUNTIMES and body.runtime!="auto": raise HTTPException(400,"Runtime not supported")
    if body.runtime=="auto" and not body.repo_url: raise HTTPException(400,"Auto-detect requires a GitHub repository")
    if body.repo_url:
        try: validate_repo_url(body.repo_url)
        except ValueError as e: raise HTTPException(400,str(e))
    import secrets
    slug=f"{slugify(body.name)}-{secrets.token_hex(3)}"
    p=Project(user_id=user.id,name=body.name,slug=slug,repo_url=body.repo_url,branch=body.branch,runtime=body.runtime,start_command=body.start_command,app_port=body.app_port,cpu_limit=settings.default_cpu_limit,memory_mb=settings.default_memory_mb,disk_mb=settings.default_disk_mb)
    db.add(p);db.commit();db.refresh(p)
    if body.repo_url:
        token=connection_token(db,user.id)
        try: clone_repo(p.id,body.repo_url,body.branch,token)
        except Exception as e:
            p.status="import_error";db.commit();raise HTTPException(400,f"GitHub import failed: {str(e)[:500]}")
        if disk_usage_mb(p.id)>p.disk_mb:
            remove_project_source(p.id);p.status="import_error";db.commit();raise HTTPException(413,"Repository exceeds your project disk quota")
        if body.runtime=="auto":
            try:
                detected=analyze_repository(p.id)
                p.runtime=detected["runtime"];p.start_command=detected["start_command"];p.app_port=detected["port"]
            except Exception: p.status="needs_configuration"
        p.status="ready" if p.status!="needs_configuration" else p.status;db.commit()
    else:
        if body.runtime=="terminal":
            DATA_ROOT.mkdir(parents=True,exist_ok=True)
            (DATA_ROOT/str(p.id)).mkdir(parents=True,exist_ok=True)
            p.status="ready"
            p.start_command="sleep infinity"
        else:
            p.status="needs_source"
        db.commit()
    return serialize(p)

@router.post("/{project_id}/import")
def import_source(project_id:int,body:dict,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if not has_active_access(db,user): raise HTTPException(403,"Trial expired. Purchase a plan to import projects.")
    url=str(body.get("repo_url",p.repo_url));branch=str(body.get("branch",p.branch))
    try:
        validate_repo_url(url);clone_repo(p.id,url,branch,connection_token(db,user.id))
        if disk_usage_mb(p.id)>p.disk_mb:
            remove_project_source(p.id)
            raise HTTPException(413,"Repository exceeds your project's disk quota")
        if p.runtime=="auto":
            detected=analyze_repository(p.id)
            if detected.get("confidence")=="high":
                p.runtime=detected["runtime"];p.start_command=detected["start_command"];p.app_port=detected["port"]
            else: p.status="needs_configuration"
    except HTTPException: raise
    except Exception as e: raise HTTPException(400,str(e)[:500])
    p.repo_url=url;p.branch=branch
    if p.status!="needs_configuration": p.status="ready"
    db.commit()
    return serialize(p)

@router.patch("/{project_id}/configuration")
def update_project_configuration(project_id:int,body:dict,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    name=str(body.get("name",p.name)).strip()
    runtime=str(body.get("runtime",p.runtime))
    command=str(body.get("start_command",p.start_command)).strip()
    port=int(body.get("app_port",p.app_port))
    branch=str(body.get("branch",p.branch)).strip()
    if not 2<=len(name)<=120: raise HTTPException(400,"Project name must contain 2 to 120 characters")
    if runtime not in RUNTIMES: raise HTTPException(400,"Unsupported runtime")
    if not command or len(command)>500: raise HTTPException(400,"Invalid start command")
    if not 1<=port<=65535: raise HTTPException(400,"Invalid application port")
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}",branch) or branch.startswith("-") or ".." in branch: raise HTTPException(400,"Invalid branch")
    p.name=name;p.runtime=runtime;p.start_command=command;p.app_port=port;p.branch=branch
    db.commit()
    return serialize(p)

@router.post("/{project_id}/start")
def start_project(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if not has_active_access(db,user): raise HTTPException(403,"Trial expired. Purchase a plan to continue running projects.")
    sub=active_subscription(db,user.id)
    if sub and sub.plan:
        p.cpu_limit=sub.plan.cpu_limit;p.memory_mb=sub.plan.memory_mb;p.disk_mb=sub.plan.disk_mb
    if user.balance_usd<=0: raise HTTPException(402,"Insufficient balance")
    if p.status=="running" and p.container_id:
        from app.services.runner import is_container_running
        if is_container_running(p.container_id): return serialize(p)
        p.status="failed";p.container_id="";db.commit()
    try:
        c=start_project_container(p);p.container_id=c.id;p.status="running";p.last_billed_at=datetime.now(timezone.utc);p.app_url="" if p.runtime=="terminal" else f"https://{p.slug}.{settings.public_base_domain}";db.commit()
    except Exception as e: p.status="error";db.commit();raise HTTPException(400,f"Runner error: {str(e)[:500]}")
    return serialize(p)

@router.post("/{project_id}/stop")
def stop_project(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if p.status=="running" and p.container_id:
        try: bill_project(db,p)
        except Exception: db.rollback()
    stop_project_container(p.container_id,p.id);p.container_id="";p.status="stopped";db.commit();return serialize(p)

@router.post("/{project_id}/restart")
def restart_project(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if not has_active_access(db,user): raise HTTPException(403,"Trial expired. Purchase a plan to continue running projects.")
    sub=active_subscription(db,user.id)
    if sub and sub.plan:
        p.cpu_limit=sub.plan.cpu_limit;p.memory_mb=sub.plan.memory_mb;p.disk_mb=sub.plan.disk_mb
    if p.status=="running" and p.container_id:
        try: bill_project(db,p)
        except Exception: db.rollback()
    if user.balance_usd<=0: raise HTTPException(402,"Insufficient balance after final usage settlement")
    stop_project_container(p.container_id,p.id);p.container_id=""
    try: c=start_project_container(p);p.container_id=c.id;p.status="running";p.last_billed_at=datetime.now(timezone.utc);db.commit()
    except Exception as e: p.status="error";db.commit();raise HTTPException(400,str(e)[:500])
    return serialize(p)

@router.delete("/{project_id}")
def delete_project(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if p.status=="running" and p.container_id:
        try: bill_project(db,p)
        except Exception: db.rollback()
    stop_project_container(p.container_id,p.id);remove_project_source(p.id);db.delete(p);db.commit();return {"deleted":True}

@router.get("/{project_id}/logs")
def logs(project_id:int,tail:int=200,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    return {"logs":project_logs(p.container_id,tail)}




@router.get("/{project_id}/analysis")
def analyze_project(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    try: return analyze_repository(p.id)
    except FileNotFoundError as exc: raise HTTPException(409,str(exc))

@router.post("/{project_id}/deploy")
def deploy_project(project_id:int,body:dict|None=None,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if not has_active_access(db,user): raise HTTPException(403,"Trial expired. Purchase a plan to continue running projects.")
    url=str((body or {}).get("repo_url") or p.repo_url)
    branch=str((body or {}).get("branch") or p.branch)
    if not url: raise HTTPException(400,"A GitHub repository is required")
    try:
        validate_repo_url(url)
        clone_repo(p.id,url,branch,connection_token(db,user.id))
        if disk_usage_mb(p.id)>p.disk_mb:
            remove_project_source(p.id)
            raise HTTPException(413,"Repository exceeds your project disk quota")
        analysis=analyze_repository(p.id)
        requested_runtime=(body or {}).get("runtime")
        if requested_runtime:
            if requested_runtime not in RUNTIMES: raise HTTPException(400,"Unsupported runtime")
            p.runtime=requested_runtime
        elif analysis.get("confidence")=="high":
            p.runtime=analysis["runtime"]
            p.start_command=analysis["start_command"]
            p.app_port=int(analysis["port"])
        p.repo_url=url;p.branch=branch
        stop_project_container(p.container_id,p.id);p.container_id="";p.status="ready";db.commit()
        subscription=active_subscription(db,user.id)
        if subscription and subscription.plan:
            p.cpu_limit=subscription.plan.cpu_limit;p.memory_mb=subscription.plan.memory_mb;p.disk_mb=subscription.plan.disk_mb
        container=start_project_container(p)
        p.container_id=container.id;p.status="running";p.last_billed_at=datetime.now(timezone.utc)
        p.app_url=f"https://{p.slug}.{settings.public_base_domain}";db.commit()
        return {**serialize(p),"analysis":analysis}
    except HTTPException: raise
    except Exception as exc:
        p.status="error";db.commit()
        raise HTTPException(400,f"Deployment failed: {str(exc)[:400]}")

@router.get("/{project_id}/usage")
def project_usage(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    from app.models.entities import UsageSample
    samples=db.query(UsageSample).filter_by(project_id=p.id).order_by(UsageSample.created_at.desc()).limit(240).all()
    return {"project_id":p.id,"samples":[{"cpu_percent":x.cpu_percent,"memory_mb":x.memory_mb,"network_rx_bytes":x.network_rx_bytes,"network_tx_bytes":x.network_tx_bytes,"cost_usd":x.cost_usd,"interval_seconds":x.interval_seconds,"created_at":x.created_at.isoformat()} for x in reversed(samples)],"total_cost_usd":round(sum(x.cost_usd for x in samples),6)}


@router.get("/{project_id}/stats")
def project_stats(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    if not p.container_id: return {"status":p.status,"cpu_percent":0,"memory_mb":0,"disk_mb":0,"network_rx_bytes":0,"network_tx_bytes":0}
    from app.services.runner import container_stats
    from app.services.billing import disk_usage_mb
    try: stats=container_stats(p.container_id)
    except Exception: stats={"cpu_percent":0,"memory_mb":0,"network_rx_bytes":0,"network_tx_bytes":0}
    stats.update({"status":p.status,"disk_mb":round(disk_usage_mb(p.id),2),"app_url":p.app_url})
    return stats

@router.get("/{project_id}/files")
def list_files(project_id:int,path:str=Query(default=""),user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    root=(DATA_ROOT/str(p.id)).resolve()
    target=(root/path).resolve()
    if root not in target.parents and target!=root: raise HTTPException(400,"Invalid file path")
    if not target.exists(): raise HTTPException(404,"Path not found")
    if not target.is_dir(): raise HTTPException(400,"Path is not a directory")
    items=[]
    for x in sorted(target.iterdir(),key=lambda z:(not z.is_dir(),z.name.lower()))[:500]:
        try:
            resolved=x.resolve()
            if root not in resolved.parents and resolved!=root: continue
            items.append({"name":x.name,"path":str(x.relative_to(root)),"directory":x.is_dir(),"size":x.stat().st_size if x.is_file() else 0})
        except OSError: continue
    return {"path":path,"items":items}

@router.post("/{project_id}/files")
async def upload_file(project_id:int,path:str=Query(default=""),file:UploadFile=File(...),user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    root=(DATA_ROOT/str(p.id)).resolve();directory=(root/path).resolve()
    if root not in directory.parents and directory!=root: raise HTTPException(400,"Invalid destination")
    directory.mkdir(parents=True,exist_ok=True)
    filename=Path(file.filename or "upload.bin").name
    if filename in {".",".."} or len(filename)>180: raise HTTPException(400,"Invalid filename")
    destination=(directory/filename).resolve()
    if root not in destination.parents: raise HTTPException(400,"Invalid file destination")
    data=await file.read(10*1024*1024+1)
    if len(data)>10*1024*1024: raise HTTPException(413,"Maximum upload size is 10 MB")
    destination.write_bytes(data)
    if disk_usage_mb(p.id)>p.disk_mb:
        destination.unlink(missing_ok=True)
        raise HTTPException(413,"Upload exceeds your project disk quota")
    return {"uploaded":True,"path":str(destination.relative_to(root)),"size":len(data)}

@router.get("/{project_id}/files/download")
def download_file(project_id:int,path:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    root=(DATA_ROOT/str(p.id)).resolve();target=(root/path).resolve()
    if root not in target.parents or not target.is_file(): raise HTTPException(404,"File not found")
    return FileResponse(target,filename=target.name)

@router.delete("/{project_id}/files")
def delete_file(project_id:int,path:str,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    root=(DATA_ROOT/str(p.id)).resolve();target=(root/path).resolve()
    if root not in target.parents or not target.is_file(): raise HTTPException(404,"File not found")
    target.unlink();return {"deleted":True}

@router.get("/{project_id}/environment")
def get_environment(project_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    values=json.loads(decrypt_secret(p.encrypted_env)) if p.encrypted_env else {}
    return {"keys":[{"key":k,"configured":bool(v)} for k,v in values.items()]}

@router.put("/{project_id}/environment")
def set_environment(project_id:int,body:dict,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    values=body.get("variables",{})
    if not isinstance(values,dict) or len(values)>100: raise HTTPException(400,"Invalid environment variables")
    clean={}
    for key,value in values.items():
        if not re.fullmatch(r"[A-Z_][A-Z0-9_]{0,63}",str(key)): raise HTTPException(400,f"Invalid variable name: {key}")
        val=str(value)
        if len(val)>4000: raise HTTPException(400,"Environment value too long")
        clean[str(key)]=val
    p.encrypted_env=encrypt_secret(json.dumps(clean));db.commit()
    return {"saved":True,"keys":list(clean.keys()),"note":"Restart the project to apply environment changes."}


@router.put("/{project_id}/files/content")
def write_file_content(project_id:int,body:dict,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    p=db.query(Project).filter_by(id=project_id,user_id=user.id).first()
    if not p: raise HTTPException(404,"Project not found")
    root=(DATA_ROOT/str(p.id)).resolve();relative=str(body.get("path",""));content=str(body.get("content",""))
    if not relative or len(content)>1_000_000: raise HTTPException(400,"Invalid file or content too large")
    target=(root/relative).resolve()
    if root not in target.parents: raise HTTPException(400,"Invalid file path")
    target.parent.mkdir(parents=True,exist_ok=True);target.write_text(content,encoding="utf-8")
    return {"saved":True,"path":relative,"bytes":len(content.encode())}
