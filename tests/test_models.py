import os
os.environ.setdefault("APP_SECRET","test-secret-long-enough-for-tests")
os.environ.setdefault("DATABASE_URL","sqlite:////tmp/nexorun-model-tests.db")
from sqlalchemy.orm import configure_mappers
from app.core.database import Base, engine
from app.models.entities import User, Project, Plan, UserSubscription, Payment

def test_all_database_models_map():
    configure_mappers()
    Base.metadata.create_all(engine)
    assert "users" in Base.metadata.tables
    assert "projects" in Base.metadata.tables
    assert "user_subscriptions" in Base.metadata.tables
    assert "payments" in Base.metadata.tables
