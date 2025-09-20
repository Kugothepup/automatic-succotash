from pydantic_settings import BaseSettings
from typing import Optional, Literal
import os

class Settings(BaseSettings):
    # Database Configuration
    database_url: str = "postgresql+asyncpg://username:password@localhost:5432/dnd_dm"
    database_pool_size: int = 10
    database_max_overflow: int = 20

    # Redis Configuration
    redis_url: str = "redis://localhost:6379/0"
    redis_pool_size: int = 10

    # LLM Provider Selection
    llm_provider: Literal["openai", "anthropic", "together", "ollama"] = "openai"

    # OpenAI Configuration
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4-turbo-preview"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_max_tokens: int = 2048
    openai_temperature: float = 0.8

    # Anthropic Configuration
    anthropic_api_key: Optional[str] = None
    anthropic_model: str = "claude-3-sonnet-20240229"
    anthropic_max_tokens: int = 2048

    # Together AI Configuration
    together_api_key: Optional[str] = None
    together_base_url: str = "https://api.together.xyz/v1"
    together_model: str = "meta-llama/Llama-2-70b-chat-hf"

    # Ollama Configuration
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama2:13b"

    # Embedding Configuration
    embedding_model: str = "all-MiniLM-L6-v2"
    embedding_dimension: int = 384

    # Performance Settings
    response_timeout: float = 2.0
    cache_ttl: int = 300
    prediction_cache_ttl: int = 120
    max_concurrent_agents: int = 4

    # Security
    secret_key: str = "your-secret-key-change-this-in-production"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # Application Settings
    app_name: str = "DnD Multi-Agent DM"
    app_version: str = "1.0.0"
    debug: bool = False
    log_level: str = "INFO"

    # Session Settings
    session_timeout_hours: int = 24
    max_player_actions_history: int = 100

    # Agent Configuration
    enable_predictive_processing: bool = True
    enable_performance_monitoring: bool = True
    enable_session_continuity: bool = True

    # Circuit Breaker Settings
    agent_failure_threshold: int = 3
    agent_recovery_timeout: int = 30

    # Background Processing
    enable_background_precompute: bool = True
    precompute_top_n_predictions: int = 3

    class Config:
        env_file = ".env"
        case_sensitive = False

    def get_llm_config(self) -> dict:
        """Get configuration for the selected LLM provider"""
        if self.llm_provider == "openai":
            return {
                "provider": "openai",
                "api_key": self.openai_api_key,
                "model": self.openai_model,
                "base_url": self.openai_base_url,
                "max_tokens": self.openai_max_tokens,
                "temperature": self.openai_temperature
            }
        elif self.llm_provider == "anthropic":
            return {
                "provider": "anthropic",
                "api_key": self.anthropic_api_key,
                "model": self.anthropic_model,
                "max_tokens": self.anthropic_max_tokens,
                "temperature": self.openai_temperature  # Use same temperature setting
            }
        elif self.llm_provider == "together":
            return {
                "provider": "together",
                "api_key": self.together_api_key,
                "model": self.together_model,
                "base_url": self.together_base_url,
                "max_tokens": self.openai_max_tokens,
                "temperature": self.openai_temperature
            }
        elif self.llm_provider == "ollama":
            return {
                "provider": "ollama",
                "model": self.ollama_model,
                "base_url": self.ollama_base_url,
                "max_tokens": self.openai_max_tokens,
                "temperature": self.openai_temperature
            }
        else:
            raise ValueError(f"Unsupported LLM provider: {self.llm_provider}")

settings = Settings()