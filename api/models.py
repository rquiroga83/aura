"""Modelos Pydantic para la API OpenAI-compatible con soporte para tool calling."""

from typing import List, Optional, Union, Literal, Any, Dict
from pydantic import BaseModel, Field


# ============================================
# Modelos de Tool Calling
# ============================================

class FunctionParameters(BaseModel):
    """Parámetros de una función."""
    type: str = Field(default="object", description="Tipo de esquema")
    properties: Dict[str, Any] = Field(default_factory=dict, description="Propiedades")
    required: List[str] = Field(default_factory=list, description="Parámetros requeridos")


class FunctionDefinition(BaseModel):
    """Definición de una función."""
    name: str = Field(description="Nombre de la función")
    description: str = Field(description="Descripción de la función")
    parameters: FunctionParameters = Field(description="Parámetros de la función")


class ToolDefinition(BaseModel):
    """Definición de una herramienta."""
    type: Literal["function"] = Field(default="function", description="Tipo de herramienta")
    function: FunctionDefinition = Field(description="Definición de la función")


class FunctionCall(BaseModel):
    """Llamada a una función."""
    name: str = Field(description="Nombre de la función")
    arguments: str = Field(description="Argumentos en JSON")


class ToolCall(BaseModel):
    """Llamada a una herramienta."""
    id: str = Field(description="ID de la llamada")
    type: Literal["function"] = Field(default="function", description="Tipo de herramienta")
    function: FunctionCall = Field(description="Llamada a la función")
    index: Optional[int] = Field(
        default=None,
        description="Posición de la tool call en streaming (requerido para que los clientes fusionen deltas)"
    )


# ============================================
# Modelos de Request
# ============================================

class ChatMessage(BaseModel):
    """Mensaje de chat."""
    role: Literal["system", "user", "assistant", "tool"] = Field(
        description="Rol del mensaje"
    )
    content: Optional[str] = Field(
        default=None,
        description="Contenido del mensaje"
    )
    tool_calls: Optional[List[ToolCall]] = Field(
        default=None,
        description="Llamadas a herramientas (solo para assistant)"
    )
    tool_call_id: Optional[str] = Field(
        default=None,
        description="ID de la llamada a herramienta (solo para role=tool)"
    )


class ChatCompletionRequest(BaseModel):
    """Request para chat completion (OpenAI-compatible)."""
    model: str = Field(
        default="aura-agent",
        description="Modelo a usar"
    )
    messages: List[ChatMessage] = Field(
        description="Lista de mensajes"
    )
    tools: Optional[List[ToolDefinition]] = Field(
        default=None,
        description="Herramientas disponibles"
    )
    tool_choice: Optional[Union[str, Dict[str, Any]]] = Field(
        default=None,
        description="Control de selección de herramienta"
    )
    temperature: Optional[float] = Field(
        default=None,
        description="Temperatura de generación"
    )
    max_tokens: Optional[int] = Field(
        default=None,
        description="Máximo de tokens"
    )
    stream: Optional[bool] = Field(
        default=False,
        description="Streaming de respuesta"
    )
    top_p: Optional[float] = Field(
        default=None,
        description="Top P sampling"
    )
    frequency_penalty: Optional[float] = Field(
        default=None,
        description="Penalización de frecuencia"
    )
    presence_penalty: Optional[float] = Field(
        default=None,
        description="Penalización de presencia"
    )


# ============================================
# Modelos de Response
# ============================================

class Usage(BaseModel):
    """Uso de tokens."""
    prompt_tokens: int = Field(description="Tokens del prompt")
    completion_tokens: int = Field(description="Tokens de la respuesta")
    total_tokens: int = Field(description="Total de tokens")


class ChatChoice(BaseModel):
    """Opción de respuesta."""
    index: int = Field(default=0, description="Índice de la opción")
    message: ChatMessage = Field(description="Mensaje de respuesta")
    finish_reason: Literal["stop", "length", "tool_calls", "content_filter"] = Field(
        default="stop",
        description="Razón de finalización"
    )


class ChatCompletionResponse(BaseModel):
    """Response para chat completion (OpenAI-compatible)."""
    id: str = Field(description="ID de la respuesta")
    object: Literal["chat.completion"] = Field(
        default="chat.completion",
        description="Tipo de objeto"
    )
    created: int = Field(description="Timestamp de creación")
    model: str = Field(description="Modelo usado")
    choices: List[ChatChoice] = Field(description="Lista de opciones")
    usage: Usage = Field(description="Uso de tokens")


# ============================================
# Modelos de Streaming
# ============================================

class DeltaMessage(BaseModel):
    """Mensaje delta para streaming."""
    role: Optional[Literal["assistant"]] = Field(
        default=None,
        description="Rol del mensaje"
    )
    content: Optional[str] = Field(
        default=None,
        description="Contenido del delta"
    )
    tool_calls: Optional[List[ToolCall]] = Field(
        default=None,
        description="Llamadas a herramientas"
    )


class ChatCompletionChunkChoice(BaseModel):
    """Opción de chunk para streaming."""
    index: int = Field(default=0, description="Índice de la opción")
    delta: DeltaMessage = Field(description="Delta del mensaje")
    finish_reason: Optional[Literal["stop", "length", "tool_calls", "content_filter"]] = Field(
        default=None,
        description="Razón de finalización"
    )


class ChatCompletionChunk(BaseModel):
    """Chunk para streaming (OpenAI-compatible)."""
    id: str = Field(description="ID de la respuesta")
    object: Literal["chat.completion.chunk"] = Field(
        default="chat.completion.chunk",
        description="Tipo de objeto"
    )
    created: int = Field(description="Timestamp de creación")
    model: str = Field(description="Modelo usado")
    choices: List[ChatCompletionChunkChoice] = Field(description="Lista de chunks")


# ============================================
# Modelos de Modelo
# ============================================

class ModelInfo(BaseModel):
    """Información de un modelo."""
    id: str = Field(description="ID del modelo")
    object: Literal["model"] = Field(
        default="model",
        description="Tipo de objeto"
    )
    created: int = Field(description="Timestamp de creación")
    owned_by: str = Field(description="Propietario del modelo")


class ModelList(BaseModel):
    """Lista de modelos disponibles."""
    object: Literal["list"] = Field(
        default="list",
        description="Tipo de objeto"
    )
    data: List[ModelInfo] = Field(description="Lista de modelos")


# ============================================
# Modelos de Error
# ============================================

class ErrorDetail(BaseModel):
    """Detalle de error."""
    message: str = Field(description="Mensaje de error")
    type: str = Field(description="Tipo de error")
    code: Optional[str] = Field(default=None, description="Código de error")


class ErrorResponse(BaseModel):
    """Response de error."""
    error: ErrorDetail = Field(description="Detalle del error")


# ============================================
# Modelos de Health
# ============================================

class HealthResponse(BaseModel):
    """Response de health check."""
    status: Literal["ok", "error"] = Field(description="Estado del servicio")
    version: str = Field(description="Versión del servicio")
    uptime: float = Field(description="Tiempo de actividad en segundos")
    agent_status: dict = Field(description="Estado del agente")
