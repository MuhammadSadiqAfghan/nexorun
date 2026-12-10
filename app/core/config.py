from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field, model_validator

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)
    app_env: str = "development"
    app_secret: str = Field(min_length=32)
    db_password: str = ""
    database_url: str = "postgresql+psycopg://nexorun:change-me@localhost:5432/nexorun"
    redis_url: str = "redis://localhost:6379/0"
    telegram_bot_token: str = ""
    bot_username: str = ""
    webapp_url: str = "https://example.com"
    admin_telegram_id: int = 6891242026
    support_username: str = "@sadiq_AFG1"
    provider_name: str = "محمدصادق افغان"
    provider_signature: str = ""
    logo_image_url: str = "/assets/nexorun-icon.png"
    trial_days: int = 14
    trial_credit_usd: float = 5.0
    public_base_domain: str = "example.com"
    acme_email: str = "admin@example.com"
    project_network: str = "nexorun-proxy"
    default_cpu_limit: float = 1.0
    default_memory_mb: int = 512
    default_disk_mb: int = 2048
    max_projects_per_user: int = 5
    max_terminal_sessions: int = 2
    cpu_price_per_core_hour: float = 0.035
    ram_price_per_gb_hour: float = 0.005
    disk_price_per_gb_hour: float = 0.0001
    network_egress_price_per_gb: float = 0.09
    usage_interval_seconds: int = 60
    github_client_id: str = ""
    github_client_secret: str = ""
    github_callback_url: str = ""
    nowpayments_api_key: str = ""
    nowpayments_ipn_secret: str = ""
    nowpayments_api_url: str = "https://api.nowpayments.io/v1"
    nowpayments_success_url: str = ""
    nowpayments_cancel_url: str = ""
    nowpayments_ipn_callback_url: str = ""
    cors_origins: str = ""

    @model_validator(mode="after")
    def validate_production_configuration(self):
        if self.app_env.lower() == "production":
            if self.app_secret.startswith(("REPLACE_", "change-me", "your-")):
                raise ValueError("APP_SECRET must be replaced with a unique random secret")
            if self.db_password.startswith(("REPLACE_", "change-me", "your-")) or len(self.db_password) < 20:
                raise ValueError("DB_PASSWORD must be a unique secret with at least 20 characters")
            if not self.telegram_bot_token:
                raise ValueError("TELEGRAM_BOT_TOKEN is required in production")
            if not self.public_base_domain or self.public_base_domain.endswith("example.com"):
                raise ValueError("PUBLIC_BASE_DOMAIN must be a domain you control")
            if not self.webapp_url.startswith("https://"):
                raise ValueError("WEBAPP_URL must use HTTPS in production")
        return self

    @property
    def origins(self) -> list[str]:
        return [x.strip() for x in self.cors_origins.split(",") if x.strip()]

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
