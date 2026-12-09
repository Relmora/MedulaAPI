from typing import Literal

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    cors_allowed_origins: list[AnyHttpUrl] = [AnyHttpUrl("http://localhost:5173")]

    log_level: Literal[
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    ] = "INFO"

    auth_signing_key: SecretStr = SecretStr("")
    auth_cookie_secure: bool = True
    auth_allowed_origins: list[AnyHttpUrl] = [
        AnyHttpUrl("http://localhost:5173"),
        AnyHttpUrl("http://localhost:8000"),
        AnyHttpUrl("http://127.0.0.1:8000"),
    ]

    registration_enabled: bool = False

    storage_provider: Literal["gcs"] = "gcs"
    storage_bucket: str = ""
    gcp_project_id: str | None = None

    retrieval_statement_timeout_ms: int = Field(default=5000, ge=1, le=120000)

    embedding_provider: Literal["vertex_ai"] = "vertex_ai"
    embedding_model: str = "gemini-embedding-001"
    embedding_dimensions: Literal[768] = 768
    embedding_batch_size: int = Field(default=1, gt=0, le=250)
    embedding_location: str = "global"
    embedding_timeout_seconds: float = Field(default=30.0, gt=0, le=300)

    relation_extraction_provider: Literal["vertex_ai"] = "vertex_ai"
    relation_extraction_model: str = "gemini-2.5-flash"
    relation_extraction_location: str = "global"
    relation_extraction_timeout_seconds: float = Field(default=60.0, gt=0, le=600)

    db_host: str = "::1"
    db_port: int = 5432
    db_name: str = "MedullaAPI"
    db_user: str = "medula_app"
    db_password: SecretStr = SecretStr("")

    rabbitmq_host: str = "127.0.0.1"
    rabbitmq_port: int = 5672
    rabbitmq_username: str = "medula_app"
    rabbitmq_password: SecretStr = SecretStr("")
    rabbitmq_vhost: str = "medula"
    rabbitmq_tls: bool = False

    rabbitmq_exchange: str = "medulla.events"
    rabbitmq_ingestion_queue: str = "document.ingestion"
    rabbitmq_ingestion_routing_key: str = "document.ingestion.requested"

    ingestion_worker_prefetch_count: int = Field(default=1, gt=0, le=100)
    ingestion_worker_lease_seconds: int = Field(default=60, gt=0, le=3600)
    ingestion_recovery_poll_seconds: float = Field(default=5.0, gt=0, le=300)
    ingestion_recovery_batch_size: int = Field(default=50, gt=0, le=1000)
    ingestion_recovery_error_backoff_seconds: float = Field(default=1.0, gt=0, le=60)
    ingestion_recovery_max_error_backoff_seconds: float = Field(
        default=30.0, gt=0, le=300
    )

    outbox_publisher_poll_seconds: float = Field(default=1.0, gt=0, le=60)
    outbox_publisher_batch_size: int = Field(default=50, gt=0, le=1000)
    outbox_publisher_claim_seconds: int = Field(default=30, gt=0, le=3600)
    outbox_publisher_error_backoff_seconds: float = Field(default=1.0, gt=0, le=60)
    outbox_publisher_max_error_backoff_seconds: float = Field(
        default=30.0, gt=0, le=300
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="forbid",
    )
