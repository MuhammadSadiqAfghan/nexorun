import json
import time
import hmac
import hashlib
from urllib.parse import quote

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.core.config import Settings, settings
from app.core.dependencies import get_current_user
from app.models.entities import User, LedgerEntry
from app.schemas.common import ProjectCreate, TopUpRequest


def make_init_data(user: dict, token: str) -> str:
    values = {
        "auth_date": str(int(time.time())),
        "query_id": "AAE-nexorun-test",
        "user": json.dumps(user, separators=(",", ":")),
    }
    check = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    signature = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return "&".join(f"{key}={quote(value)}" for key, value in values.items()) + "&hash=" + signature


def test_first_login_grants_trial_and_credit_once(monkeypatch, tmp_path):
    token = "nexorun-onboarding-test-token"
    monkeypatch.setattr(settings, "telegram_bot_token", token)
    monkeypatch.setattr(settings, "admin_telegram_id", 6891242026)
    engine = create_engine(f"sqlite:///{tmp_path / 'onboarding.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = Session()
    try:
        init_data = make_init_data({"id": 6891242026, "first_name": "Muhammad", "username": "owner"}, token)
        user = get_current_user(x_telegram_init_data=init_data, db=db)
        assert user.telegram_id == 6891242026
        assert user.is_admin is True
        assert user.balance_usd == pytest.approx(5.0)
        assert (user.trial_ends_at - user.trial_started_at).total_seconds() == pytest.approx(14 * 86400, abs=2)
        assert db.query(LedgerEntry).filter_by(user_id=user.id, kind="trial_credit").count() == 1
        again = get_current_user(x_telegram_init_data=init_data, db=db)
        assert again.id == user.id
        assert db.query(User).filter_by(telegram_id=6891242026).count() == 1
        assert db.query(LedgerEntry).filter_by(user_id=user.id, kind="trial_credit").count() == 1
    finally:
        db.close()
        engine.dispose()


def test_terminal_workspace_runtime_is_allowed():
    project = ProjectCreate(name="Linux workspace", runtime="terminal", start_command="sleep infinity")
    assert project.runtime == "terminal"


def test_unknown_project_runtime_is_rejected():
    with pytest.raises(ValidationError):
        ProjectCreate(name="invalid runtime", runtime="unknown-runtime")


def test_topup_rejects_non_finite_or_out_of_range_amounts():
    with pytest.raises(ValidationError):
        TopUpRequest(amount_usd=float("nan"))
    with pytest.raises(ValidationError):
        TopUpRequest(amount_usd=4.99)
    with pytest.raises(ValidationError):
        TopUpRequest(amount_usd=10, currency="fakecoin")


def test_production_settings_reject_placeholders():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="production",
            app_secret="REPLACE_WITH_A_SECRET_THAT_IS_LONG_ENOUGH_123456",
            db_password="REPLACE_WITH_DB_PASSWORD_1234567890",
            telegram_bot_token="",
            public_base_domain="example.com",
            webapp_url="https://example.com",
        )


def test_production_settings_accept_explicit_secrets():
    cfg = Settings(
        _env_file=None,
        app_env="production",
        app_secret="a-very-long-test-secret-value-that-is-not-a-placeholder",
        db_password="NexoRunTestDatabasePassword123456789",
        telegram_bot_token="123456:valid-test-token-placeholder",
        public_base_domain="nexorun.test.invalid",
        webapp_url="https://nexorun.test.invalid",
    )
    assert cfg.app_env == "production"
