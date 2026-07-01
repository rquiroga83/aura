"""Nodos del grafo LangGraph - Versión simplificada."""

import json
import re
from typing import Dict, Any
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from agent.state import AgentState, Classification
from config import config

# Distintos modelos formatean la respuesta JSON del clasificador de forma
# distinta: qwen3:4b-instruct devuelve JSON crudo, gemma4:e2b lo envuelve en
# fences de markdown (```json ... ```). json.loads() falla con el segundo
# formato, y classify() caía siempre a "simple" por el except - sin importar
# la clasificación real. Se extrae el JSON tolerando ambos formatos.
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _extract_json(text: str) -> dict:
    """Parsea JSON tolerando que venga envuelto en fences de markdown."""
    match = _JSON_FENCE_RE.search(text)
    candidate = match.group(1) if match else text
    return json.loads(candidate)


def get_ollama_llm() -> ChatOllama:
    """Obtiene instancia del LLM de Ollama."""
    return ChatOllama(
        model=config.ollama.model,
        base_url=config.ollama.base_url,
        temperature=config.ollama.temperature,
        num_predict=config.ollama.max_tokens,
        num_ctx=config.ollama.context_length,
    )


# System prompt para clasificación.
#
# Basado en pruebas empíricas (no en teoría): el LLM local (qwen3:4b-instruct)
# con el toolset completo de OpenCode (~12 tools) es 100% confiable para
# acciones únicas y directas (list/read/write/glob, o bash con comando
# explícito), pero falla de forma consistente en pedidos compuestos
# (~15-20% de fallo), pedidos ambiguos/indirectos sin verbo de acción claro
# (0% de éxito - nunca llama ninguna tool) y búsqueda de contenido
# (siempre confunde grep con glob). El corte no es "simple vs. complejo" en
# el sentido de dificultad de razonamiento, sino "una sola acción directa
# mapeable a una tool" vs. todo lo demás.
CLASSIFIER_PROMPT = """Eres un clasificador de tareas para un agente con acceso a herramientas \
(bash, list, read, write, glob, grep, edit, etc.).

Clasifica la pregunta como SIMPLE solo si es una ACCIÓN ÚNICA Y DIRECTA que mapea claramente \
a una sola herramienta:
- Listar, leer o escribir un archivo/directorio (list, read, write)
- Buscar archivos por nombre o patrón (glob)
- Ejecutar un comando de bash EXPLÍCITO (el usuario ya especifica qué comando correr, sin pasos \
adicionales encadenados)

Clasifica como COMPLEJA cualquiera de estos casos (el LLM local falla de forma consistente en ellos):
- PEDIDO COMPUESTO: dos o más acciones encadenadas (ej. "escanea esto Y guardalo en...", \
"buscá el archivo Y mostrame el contenido")
- PEDIDO AMBIGUO O INDIRECTO: no hay un verbo de acción claro que mapee a una herramienta \
(ej. "necesito una copia digital de esto" en vez de "escanea esto")
- BÚSQUEDA DE CONTENIDO dentro de archivos (requiere grep, no glob - buscar texto/palabras \
dentro de archivos, no nombres de archivo)
- Código complejo, análisis profundo, arquitectura de sistemas, debugging avanzado, \
configuraciones técnicas avanzadas

Responde SOLO con JSON:
{
  "complexity": "simple" o "complex",
  "category": "accion_directa|compuesto|ambiguo|busqueda_contenido|code|config|debug|analysis|general",
  "reason": "breve explicación"
}"""


def classify(user_input: str) -> Classification:
    """Clasifica una pregunta como simple o compleja.

    Función plana reutilizable fuera del flujo de LangGraph (ej. resolve_turn()).
    """
    llm = get_ollama_llm()

    messages = [
        SystemMessage(content=CLASSIFIER_PROMPT),
        HumanMessage(content=f"Pregunta: {user_input}")
    ]

    try:
        response = llm.invoke(messages)
        result = _extract_json(response.content)

        # Algunos modelos (ej. gemma4:e2b) a veces ponen una de las categorías
        # descritas en el prompt (ej. "ambiguo") en el campo complexity, que
        # solo acepta "simple"/"complex". Cualquier valor que no sea
        # exactamente "simple" cae a "complex" - es el fallback seguro y
        # coincide con la intención real del modelo (las categorías no-simples
        # del prompt son justamente las que definimos como "complejas").
        complexity = result.get("complexity", "simple")
        if complexity != "simple":
            complexity = "complex"

        return Classification(
            complexity=complexity,
            category=result.get("category", "general"),
            reason=result.get("reason", ""),
        )
    except Exception as e:
        return Classification(
            complexity="simple",
            category="general",
            reason=f"Error en clasificación: {str(e)}",
        )


def classifier_node(state: AgentState) -> Dict[str, Any]:
    """Nodo clasificador - determina si la tarea es simple o compleja."""
    classification = classify(state.get("user_input", ""))
    return {
        "classification": classification,
    }


def local_node(state: AgentState) -> Dict[str, Any]:
    """Nodo local - procesa con Ollama (tareas simples)."""
    llm = get_ollama_llm()
    user_input = state.get("user_input", "")
    memory_context = state.get("memory_context", "")
    
    system_prompt = "Eres Aura, un asistente útil y amigable. Responde de forma clara y concisa."
    
    if memory_context:
        system_prompt += f"\n\nContexto previo:\n{memory_context}"
    
    messages = [
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_input)
    ]
    
    try:
        response = llm.invoke(messages)
        return {
            "response": response.content,
            "messages": [AIMessage(content=response.content)],
        }
    except Exception as e:
        error_msg = f"Error en modelo local: {str(e)}"
        return {
            "response": error_msg,
        }


def cloud_node(state: AgentState) -> Dict[str, Any]:
    """Nodo cloud - escala a modelo en la nube (tareas complejas)."""
    user_input = state.get("user_input", "")
    classification = state.get("classification")
    memory_context = state.get("memory_context", "")
    
    # Construir prompt para el modelo en la nube
    system_prompt = "Eres Aura, un asistente experto en tecnología. Proporciona respuestas detalladas y precisas."
    
    if memory_context:
        system_prompt += f"\n\nContexto previo:\n{memory_context}"
    
    # Llamar al modelo en la nube usando el script
    from agent.tools import call_cloud_llm
    
    full_prompt = f"{system_prompt}\n\nPregunta: {user_input}"
    
    tool_result = call_cloud_llm(
        prompt=full_prompt,
        provider=config.cloud.provider,
        model=config.cloud.model
    )
    
    if tool_result.success:
        response_text = tool_result.output
    else:
        # Fallback al modelo local
        response_text = f"⚠️ No se pudo conectar con el modelo en la nube. Usando modelo local.\n\n"
        
        llm = get_ollama_llm()
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_input)
        ]
        
        try:
            local_response = llm.invoke(messages)
            response_text += local_response.content
        except Exception as e:
            response_text += f"Error: {str(e)}"
    
    return {
        "response": response_text,
        "messages": [AIMessage(content=response_text)],
    }


def response_node(state: AgentState) -> Dict[str, Any]:
    """Nodo de respuesta - retorna la respuesta final."""
    response = state.get("response", "")
    return {
        "response": response,
    }


def route_by_complexity(state: AgentState) -> str:
    """Función de routing - determina qué LLM usar."""
    classification = state.get("classification")
    
    if not classification:
        return "simple"
    
    return "simple" if classification.complexity == "simple" else "complex"
