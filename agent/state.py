"""Estado del agente LangGraph."""

from typing import TypedDict, Annotated, Sequence, Literal
from pydantic import BaseModel, Field
from langchain_core.messages import BaseMessage
import operator


class Classification(BaseModel):
    """Resultado de la clasificación de una tarea."""
    complexity: Literal["simple", "complex"] = Field(
        description="Complejidad de la tarea"
    )
    category: str = Field(
        description="Categoría: print, scan, file, status, network, install, debug, security, config"
    )
    reason: str = Field(
        description="Razón de la clasificación"
    )


class ToolExecution(BaseModel):
    """Resultado de la ejecución de una herramienta."""
    tool: str = Field(description="Nombre de la herramienta ejecutada")
    command: str = Field(description="Comando ejecutado")
    output: str = Field(description="Salida del comando")
    success: bool = Field(description="Si la ejecución fue exitosa")


class AgentState(TypedDict):
    """Estado del agente LangGraph."""

    # Mensajes de la conversación
    messages: Annotated[Sequence[BaseMessage], operator.add]

    # Mensaje actual del usuario
    user_input: str

    # Clasificación de la tarea actual
    classification: Classification

    # Respuesta generada
    response: str

    # Contexto de memoria
    memory_context: str
