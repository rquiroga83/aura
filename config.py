"""Configuración de Aura Agent."""

import os
from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field
from dotenv import load_dotenv

# Cargar variables de entorno
env_path = Path(__file__).parent / ".env"
if env_path.exists():
    load_dotenv(env_path)


class OllamaConfig(BaseModel):
    """Configuración de Ollama."""
    base_url: str = Field(default="http://localhost:11434")
    model: str = Field(default="qwen3:4b-instruct")
    temperature: float = Field(default=0.3)
    max_tokens: int = Field(default=2048)
    # Ollama usa 4096 tokens de contexto por defecto sin importar lo que soporte
    # el modelo. OpenCode envía system prompt + ~11 tool definitions que ya
    # ocupan ~9000 tokens en la primera llamada, así que hay que pedirlo explícito.
    context_length: int = Field(default=16384)


class CloudConfig(BaseModel):
    """Configuración de modelos en la nube."""
    provider: str = Field(default="openrouter")  # openrouter, anthropic, openai, deepseek, gemini, mimo
    model: str = Field(default="anthropic/claude-sonnet-4")
    api_key: Optional[str] = Field(default=None)
    max_tokens: int = Field(default=4096)
    temperature: float = Field(default=0.5)


class ServerConfig(BaseModel):
    """Configuración del servidor FastAPI."""
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8000)
    reload: bool = Field(default=False)


class MemoryConfig(BaseModel):
    """Configuración de memoria."""
    enabled: bool = Field(default=True)
    path: str = Field(default=str(Path.home() / ".aura" / "memory.json"))
    max_interactions: int = Field(default=100)
    max_learnings: int = Field(default=50)
    embedding_model: str = Field(default="nomic-embed-text")


class AuraConfig(BaseModel):
    """Configuración principal de Aura."""
    ollama: OllamaConfig = Field(default_factory=OllamaConfig)
    cloud: CloudConfig = Field(default_factory=CloudConfig)
    server: ServerConfig = Field(default_factory=ServerConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)

    @classmethod
    def from_env(cls) -> "AuraConfig":
        """Crea configuración desde variables de entorno."""
        config = cls()

        # Ollama
        config.ollama.base_url = os.getenv("OLLAMA_BASE_URL", config.ollama.base_url)
        config.ollama.model = os.getenv("OLLAMA_MODEL", config.ollama.model)
        config.ollama.context_length = int(os.getenv("OLLAMA_CONTEXT_LENGTH", str(config.ollama.context_length)))

        # Cloud
        config.cloud.provider = os.getenv("CLOUD_PROVIDER", config.cloud.provider)
        config.cloud.model = os.getenv("CLOUD_MODEL", config.cloud.model)
        
        # Obtener API key según el proveedor
        provider_api_keys = {
            "openrouter": "OPENROUTER_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "openai": "OPENAI_API_KEY",
            "deepseek": "DEEPSEEK_API_KEY",
            "gemini": "GEMINI_API_KEY",
            "mimo": "MIMO_API_KEY",
        }
        
        api_key_env = provider_api_keys.get(config.cloud.provider, "OPENROUTER_API_KEY")
        config.cloud.api_key = os.getenv(api_key_env, os.getenv("OPENROUTER_API_KEY"))

        # Server
        config.server.host = os.getenv("AURA_HOST", config.server.host)
        config.server.port = int(os.getenv("AURA_PORT", str(config.server.port)))

        # Memory
        config.memory.path = os.getenv("AURA_MEMORY_PATH", config.memory.path)
        config.memory.embedding_model = os.getenv("AURA_MEMORY_EMBEDDING_MODEL", config.memory.embedding_model)

        return config


# Instancia global de configuración
config = AuraConfig.from_env()
