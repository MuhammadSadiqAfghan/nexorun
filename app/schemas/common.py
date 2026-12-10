from pydantic import BaseModel, Field, HttpUrl
from datetime import datetime

class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    repo_url: str = Field(default="", max_length=500)
    branch: str = Field(default="main", min_length=1, max_length=120)
    runtime: str = Field(default="python", pattern="^(auto|terminal|python|node|bun|php|go|ruby|java|gradle|rust|dotnet|static)$")
    start_command: str = Field(default="python main.py", min_length=1, max_length=500)
    app_port: int = Field(default=8000, ge=1, le=65535)

class TicketCreate(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    message: str = Field(min_length=5, max_length=5000)

class TicketReply(BaseModel):
    message: str = Field(min_length=1, max_length=5000)

class DiscountCreate(BaseModel):
    code: str = Field(min_length=3, max_length=50, pattern="^[A-Za-z0-9_-]+$")
    percent: int = Field(ge=1, le=100)
    max_uses: int = Field(default=0, ge=0)
    expires_at: datetime | None = None

class PlanCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(default="", max_length=400)
    price_usd: float = Field(gt=0)
    duration_days: int = Field(ge=1, le=3650)
    cpu_limit: float = Field(gt=0, le=16)
    memory_mb: int = Field(ge=128, le=65536)
    disk_mb: int = Field(ge=256, le=1048576)
    max_projects: int = Field(ge=1, le=100)

class TopUpRequest(BaseModel):
    amount_usd: float = Field(ge=5, le=5000, allow_inf_nan=False)
    currency: str = Field(default="usdttrc20", pattern="^(usdttrc20|btc|eth|ltc|trx|usdc)$")

class OrderCreate(BaseModel):
    plan_id: int = Field(gt=0)
    discount_code: str = Field(default="", max_length=50)

class PaymentCurrency(BaseModel):
    currency: str = Field(default="usdttrc20", pattern="^(usdttrc20|btc|eth|ltc|trx|usdc)$")
