from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.core.config import settings
from app.core.database import Base, engine
from app.core.rate_limit import RedisRateLimitMiddleware
from app.models import entities  # noqa: F401
from app.api import auth, projects, terminal, github, billing, support, admin, notifications, web, settings as settings_api
from app.models.entities import Plan

@asynccontextmanager
async def lifespan(app:FastAPI):
    Base.metadata.create_all(bind=engine)
    from app.core.database import SessionLocal
    db=SessionLocal()
    try:
        if db.query(Plan).count()==0:
            db.add_all([
                Plan(name="Starter",description="برای پروژه‌های کوچک",price_usd=4.99,duration_days=30,cpu_limit=1,memory_mb=512,disk_mb=2048,max_projects=2),
                Plan(name="Pro",description="برای توسعه‌دهندگان فعال",price_usd=12.99,duration_days=30,cpu_limit=2,memory_mb=2048,disk_mb=10240,max_projects=5),
                Plan(name="Business",description="برای چند سرویس هم‌زمان",price_usd=29.99,duration_days=30,cpu_limit=4,memory_mb=4096,disk_mb=25600,max_projects=10),
            ])
            db.commit()
    finally: db.close()
    yield

app=FastAPI(title="NexoRun Cloud Runner API",version="2.0.0",description="Python-first Telegram Mini App Cloud Runner",lifespan=lifespan,docs_url="/docs" if settings.app_env!="production" else None,redoc_url=None,openapi_url="/openapi.json" if settings.app_env!="production" else None)
app.add_middleware(RedisRateLimitMiddleware,requests_per_minute=120)
app.add_middleware(CORSMiddleware,allow_origins=settings.origins or (["http://localhost:8000","http://127.0.0.1:8000"] if settings.app_env!="production" else []),allow_credentials=False,allow_methods=["GET","POST","PUT","PATCH","DELETE","OPTIONS"],allow_headers=["Content-Type","X-Telegram-Init-Data","X-Nowpayments-Sig"])
for r in [auth.router,projects.router,terminal.router,github.router,billing.router,support.router,admin.router,notifications.router,settings_api.router,web.router]: app.include_router(r)
@app.get("/health")
def health(): return {"ok":True,"service":"nexorun","version":"2.0.0"}
@app.exception_handler(Exception)
async def unexpected_error(request,exc):
    # Avoid exposing stack traces, tokens, SQL or host paths to clients.
    return JSONResponse(status_code=500,content={"detail":"Internal server error"})
