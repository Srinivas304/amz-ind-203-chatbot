from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    _BASE_DIR = Path(__file__).resolve().parents[2]
    model_config = SettingsConfigDict(
        env_file=str(_BASE_DIR / ".env"),
        case_sensitive=True,
        extra="ignore",
    )

    # App
    APP_NAME: str = "amzur-ai-chat"
    ENVIRONMENT: str = "development"
    SECRET_KEY: str = ""
    JWT_EXPIRE_MINUTES: int = 480

    # Database
    DATABASE_URL: str = ""

    # Amzur LiteLLM Proxy
    LITELLM_PROXY_URL: str = "https://litellm.amzur.com"
    LITELLM_API_KEY: str = ""
    LITELLM_USER_ID: Optional[str] = None
    LLM_MODEL: str = "gemini/gemini-2.5-flash"
    LITELLM_EMBEDDING_MODEL: str = "text-embedding-3-large"
    IMAGE_GEN_MODEL: str = "gemini/imagen-4.0-fast-generate-001"

    # Google OAuth
    GOOGLE_CLIENT_ID: Optional[str] = None
    GOOGLE_CLIENT_SECRET: Optional[str] = None
    GOOGLE_REDIRECT_URI: str = "http://localhost:8000/api/auth/google/callback"

    # ChromaDB
    CHROMA_PERSIST_DIR: str = "./chroma_db"

    # ChromaDB Cloud (optional)
    CHROMA_HOST: Optional[str] = None
    CHROMA_API_KEY: Optional[str] = None
    CHROMA_TENANT_ID: Optional[str] = None
    CHROMA_DATABASE: Optional[str] = None

    # Google Sheets service account (JSON string or path)
    GOOGLE_SERVICE_ACCOUNT_JSON: Optional[str] = None
    GOOGLE_SHEET_ID: Optional[str] = None

    # n8n webhook automation
    N8N_WEBHOOK_URL: Optional[str] = None
    N8N_CLOSED_TICKET_WEBHOOK_URL: Optional[str] = None
    N8N_WEBHOOK_SECRET: Optional[str] = None
    N8N_CREATE_DB_FALLBACK_ENABLED: bool = True

    # SMTP email (for direct ticket notifications)
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    SMTP_FROM_NAME: str = "Amzur AI Support"

    # Development-only auth override
    DEV_AUTH_OVERRIDE_EMAIL: Optional[str] = None
    
    @property
    def get_database_url(self) -> str:
        """Get database URL, with fallback to SQLite for development."""
        if self.DATABASE_URL:
            db_url = self.DATABASE_URL
            if db_url.startswith("postgresql://"):
                return db_url.replace("postgresql://", "postgresql+asyncpg://", 1)
            if db_url.startswith("postgresql+psycopg2://"):
                return db_url.replace("postgresql+psycopg2://", "postgresql+asyncpg://", 1)
            return db_url
        # Fallback to local SQLite for development
        db_path = self._BASE_DIR / "app.db"
        return f"sqlite+aiosqlite:///{db_path}"
    # File uploads
    MAX_UPLOAD_MB: int = 20
    UPLOAD_DIR: str = "./uploads"
    ALLOWED_MIME_TYPES: list[str] = [
        # Images
        "image/jpeg",
        "image/png",
        "image/gif",
        "image/webp",
        "image/svg+xml",
        "image/heic",
        "image/heif",
        # Videos
        "video/mp4",
        "video/webm",
        "video/quicktime",
        "video/x-matroska",
        "video/x-msvideo",
        "video/avi",
        "video/m4v",
        # Documents
        "application/pdf",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        # Tables
        "text/csv",
        # Code / text
        "text/plain",
        "text/x-python",
        "text/javascript",
        "text/typescript",
        "text/x-c",
        "text/x-c++",
        "text/x-java-source",
        "text/x-tex",
        "text/markdown",
        "application/x-python",
        "application/javascript",
    ]


settings = Settings()
