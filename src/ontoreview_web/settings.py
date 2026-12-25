"""Deployment configuration. Secrets are supplied by the environment or a private env file."""

from pathlib import Path
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ONTOWEB_", extra="ignore")

    database_url: SecretStr
    public_origins: list[str] = ["http://127.0.0.1:4199"]
    environment: str = "development"
    session_secret: SecretStr
    openai_api_key: SecretStr = SecretStr("")
    draft_daily_limit: int = 20
    draft_site_limit: int = 500
    session_seconds: int = 3600
    guest_seconds: int = 86400
    max_guest_workspaces: int = 500
    max_guest_active_jobs: int = 4
    max_guest_jobs: int = 12
    issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr = SecretStr("")
    organisation_client_id: str = ""
    organisation_client_secret: SecretStr = SecretStr("")
    s3_endpoint: str = ""
    s3_region: str = ""
    s3_bucket: str = ""
    s3_access_key: SecretStr = SecretStr("")
    s3_secret_key: SecretStr = SecretStr("")
    scratch_dir: Path = Path(".runtime/scratch")
    max_upload_bytes: int = 10 * 1024 * 1024
    max_active_per_workspace: int = 3
    max_queued_jobs: int = 100
    worker_namespace: str = "ontoreview"
    worker_image: str = ""
    image_pull_secret: str = ""
    worker_seconds: int = 300

    @field_validator("public_origins")
    @classmethod
    def validate_origins(cls, values):
        if not values:
            raise ValueError("At least one public origin is required")
        for value in values:
            u = urlsplit(value)
            if u.scheme not in {"http", "https"} or not u.hostname or u.username or u.password:
                raise ValueError("Origins must be absolute HTTP(S) origins")
            if u.path or u.query or u.fragment:
                raise ValueError("Origins cannot contain paths, queries or fragments")
            if u.scheme == "http" and u.hostname not in {"localhost", "127.0.0.1", "[::1]", "::1"}:
                raise ValueError("HTTP is allowed only on loopback")
        if len({urlsplit(value).scheme for value in values}) != 1:
            raise ValueError("Use separate configurations for local HTTP and hosted HTTPS")
        if len({urlsplit(value).netloc.lower() for value in values}) != len(values):
            raise ValueError("Origins must have distinct hosts")
        return values

    @model_validator(mode="after")
    def validate_settings(self):
        if len(self.session_secret.get_secret_value()) < 32:
            raise ValueError("Session secret must contain at least 32 characters")
        if self.environment == "production" and any(
            not v.startswith("https://") for v in self.public_origins
        ):
            raise ValueError("Production origins must use HTTPS")
        if not (0 < self.draft_daily_limit <= 20 and 0 < self.draft_site_limit <= 500):
            raise ValueError("Invalid daily draft limit")
        if self.max_upload_bytes <= 0 or self.max_active_per_workspace <= 0:
            raise ValueError("Resource limits must be positive")
        if (
            min(
                self.guest_seconds,
                self.max_guest_workspaces,
                self.max_guest_active_jobs,
                self.max_guest_jobs,
            )
            <= 0
        ):
            raise ValueError("Guest limits must be positive")
        return self

    @property
    def secure_cookies(self):
        return all(v.startswith("https://") for v in self.public_origins)

    @property
    def login_configured(self):
        return bool(
            self.issuer and self.oidc_client_id and self.oidc_client_secret.get_secret_value()
        )
