"""Application configuration using pydantic-settings."""

from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    SECRET_KEY: str = "change-me"
    DATABASE_URL: str = "postgres://browser_tester:change-me@postgres:5432/browser_tester"
    NATS_URL: str = "nats://nats:4222"

    # Browser testing
    MAX_CLICKS: int = 10
    CLICK_TIMEOUT: int = 5000
    VIDEO_DIR: Path = Path("/app/recordings")

    # Paths
    BASE_DIR: Path = Path(__file__).parent
    TEMPLATES_DIR: Path = BASE_DIR / "templates"

    @property
    def TORTOISE_ORM(self) -> dict:
        return {
            "connections": {"default": self.DATABASE_URL},
            "apps": {
                "models": {
                    "models": ["app.models"],
                    "default_connection": "default",
                }
            },
        }

    class Config:
        env_file = ".env"


settings = Settings()
