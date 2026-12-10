import os
os.environ.setdefault("APP_SECRET","test-secret-long-enough-for-tests")
os.environ.setdefault("DATABASE_URL","sqlite:////tmp/nexorun-billing-tests.db")
from types import SimpleNamespace
from app.services.billing import calculate_usage_cost
from app.core.config import settings

def test_usage_cost_is_nonnegative_and_metered(monkeypatch):
    monkeypatch.setattr(settings,"cpu_price_per_core_hour",0.10)
    monkeypatch.setattr(settings,"ram_price_per_gb_hour",0.02)
    monkeypatch.setattr(settings,"disk_price_per_gb_hour",0.01)
    monkeypatch.setattr(settings,"network_egress_price_per_gb",0.50)
    project=SimpleNamespace(cpu_limit=2.0,memory_mb=2048,disk_mb=1024)
    stats={"cpu_percent":100,"memory_mb":1024,"network_tx_bytes":1024**3}
    cost=calculate_usage_cost(project,stats,3600,0)
    assert round(cost,4)==0.63

def test_usage_cost_clamps_to_plan_limits(monkeypatch):
    monkeypatch.setattr(settings,"cpu_price_per_core_hour",0.10)
    monkeypatch.setattr(settings,"ram_price_per_gb_hour",0.02)
    monkeypatch.setattr(settings,"disk_price_per_gb_hour",0.01)
    monkeypatch.setattr(settings,"network_egress_price_per_gb",0.50)
    project=SimpleNamespace(cpu_limit=1.0,memory_mb=512,disk_mb=512)
    stats={"cpu_percent":500,"memory_mb":8000,"network_tx_bytes":1024**3}
    cost=calculate_usage_cost(project,stats,3600,1024**3)
    assert round(cost,4)==0.115
