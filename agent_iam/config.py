from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="IAM_", env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./agent-iam.db"
    issuer: str = "http://localhost:8080/realms/agent-iam"
    jwks_url: str = "http://localhost:8080/realms/agent-iam/protocol/openid-connect/certs"
    audience: str = "agent-iam"
    opa_url: str = "http://localhost:8181"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    metrics_token: str = ""
    approval_ttl_seconds: int = 300
