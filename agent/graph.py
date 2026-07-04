"""Grafo de LangGraph para Aura Agent - Versión simplificada."""

import json
from typing import Dict, Any, List, Optional
from langgraph.graph import StateGraph, END

from agent.state import AgentState
from agent.nodes import (
    classifier_node,
    classify,
    local_node,
    cloud_node,
    response_node,
    route_by_complexity,
)
from memory.memory_manager import MemoryManager
from agent.secret_redaction import redact_messages
from config import config
from logger import get_logger

logger = get_logger("aura.agent")


class AuraAgent:
    """Agente Aura - Enrutador inteligente entre LLMs.
    
    Flujo:
    1. CLASSIFIER: Clasifica pregunta (simple/compleja)
    2. LOCAL/CLOUD: Enruta al LLM apropiado
    3. RESPONSE: Retorna la respuesta
    """
    
    def __init__(self):
        self.memory = MemoryManager(
            config.memory.path,
            max_interactions=config.memory.max_interactions,
            max_learnings=config.memory.max_learnings,
            embedding_model=config.memory.embedding_model,
        )
        self.graph = self._build_graph()
    
    def _build_graph(self) -> StateGraph:
        workflow = StateGraph(AgentState)
        
        workflow.add_node("classifier", classifier_node)
        workflow.add_node("local", local_node)
        workflow.add_node("cloud", cloud_node)
        workflow.add_node("response", response_node)
        
        workflow.set_entry_point("classifier")
        
        workflow.add_conditional_edges(
            "classifier",
            route_by_complexity,
            {
                "simple": "local",
                "complex": "cloud",
            }
        )
        
        workflow.add_edge("local", "response")
        workflow.add_edge("cloud", "response")
        workflow.add_edge("response", END)
        
        return workflow.compile()
    
    async def ainvoke(self, user_input: str, messages: list = None, memory_context: str = "") -> Dict[str, Any]:
        initial_state = {
            "user_input": user_input,
            "messages": messages or [],
            "memory_context": memory_context or self.memory.get_context(user_input),
        }

        result = await self.graph.ainvoke(initial_state)
        self._update_memory(user_input, result)

        return result

    def invoke(self, user_input: str, messages: list = None, memory_context: str = "") -> Dict[str, Any]:
        initial_state = {
            "user_input": user_input,
            "messages": messages or [],
            "memory_context": memory_context or self.memory.get_context(user_input),
        }

        result = self.graph.invoke(initial_state)
        self._update_memory(user_input, result)

        return result
    
    def _update_memory(self, user_input: str, result: Dict[str, Any]):
        if not config.memory.enabled:
            return
        
        classification = result.get("classification")
        response = result.get("response", "")
        
        category = classification.category if classification else "general"
        complexity = classification.complexity if classification else "simple"
        
        self.memory.add_interaction(
            task=user_input,
            response=response,
            category=category,
            complexity=complexity
        )
    
    def get_status(self) -> Dict[str, Any]:
        return {
            "graph": "compiled",
            "memory": self.memory.get_stats(),
            "config": {
                "ollama_model": config.ollama.model,
                "cloud_provider": config.cloud.provider,
                "cloud_model": config.cloud.model,
            }
        }


_agent: Optional[AuraAgent] = None


def get_agent() -> AuraAgent:
    global _agent
    if _agent is None:
        _agent = AuraAgent()
    return _agent


async def process_message(user_input: str, messages: list = None, tools: list = None) -> str:
    """Procesa un mensaje del usuario.

    Args:
        user_input: Entrada del usuario
        messages: Historial de mensajes
        tools: Herramientas disponibles (opcional)

    Returns:
        Respuesta del agente
    """
    agent = get_agent()
    result = await agent.ainvoke(user_input=user_input, messages=messages)
    return result.get("response", "Error: No se generó respuesta")


# ============================================
# Turno con tools externas (OpenCode) - memoria interna al agente
# ============================================
#
# El caller HTTP (api/server.py) nunca ve la mecánica de memoria: no arma
# el tool "remember", no la intercepta, no llama a MemoryManager. Solo pasa
# los mensajes/tools recibidos y recibe {"content", "tool_calls", ...} de
# vuelta. Todo lo que pasa entre medio queda detrás de la API.

REMEMBER_TOOL = {
    "type": "function",
    "function": {
        "name": "remember",
        "description": (
            "Guarda un hecho, preferencia, dispositivo o procedimiento para "
            "recordarlo SIEMPRE en conversaciones futuras (nunca se olvida). "
            "Usa kind='procedure' cuando el usuario pida recordar CÓMO hacer "
            "algo (una secuencia de pasos/comandos para una tarea que se repetirá, "
            "ej. 'recuerda cómo vaciar la papelera'). Usa kind='learning' solo "
            "para un hecho suelto de una línea, no un procedimiento. Úsalo "
            "cuando el usuario te pida recordar algo, o mencione una "
            "preferencia/dispositivo que valga la pena guardar. "
            "IMPORTANTE: no dependas solo de que el usuario diga 'recuerda esto' "
            "- si acabás de resolver una tarea de varios pasos que probablemente "
            "se repita (un comando específico, una ruta, una configuración "
            "descubierta), llamá a este tool con kind='procedure' de forma "
            "proactiva, aunque no te lo hayan pedido explícitamente."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["learning", "preference", "device", "procedure"],
                    "description": "Tipo de hecho a guardar",
                },
                "key": {
                    "type": "string",
                    "description": "Nombre corto del hecho (requerido para preference/device/procedure, ej. 'impresora_favorita' o 'vaciar_papelera_yazi')",
                },
                "fact": {
                    "type": "string",
                    "description": "El hecho, valor, o los pasos/comandos a recordar",
                },
            },
            "required": ["kind", "fact"],
        },
    },
}

MAX_REMEMBER_ITERATIONS = 3

# Refuerzo: qwen3:4b-instruct (y modelos chicos en general) tiende a buscar una
# tool con nombre exacto para la tarea (ej. "scan", "print") y si no la
# encuentra entre las ~11 tools de OpenCode, responde con texto explicando que
# "no tiene acceso" en vez de usar "bash" como vía genérica. Confirmado en
# pruebas: con solo la tool "bash" disponible acierta 8/8, con el toolset
# completo falla 0/6 para el mismo pedido (ej. "escanea con scanimage"). Con
# "list" (que sí tiene tool dedicada) no falla nunca, aun con el toolset
# completo - el problema es específico de generalizar "bash" como fallback.
BASH_GUIDANCE_PROMPT = (
    "La tool 'bash' ejecuta CUALQUIER comando del sistema operativo, sin "
    "restricciones - no está limitada a operaciones de archivos. Si el usuario "
    "pide algo para lo que no existe una tool específica (escanear, imprimir, "
    "instalar paquetes, consultar el estado de un dispositivo, o cualquier otro "
    "comando de sistema), usa 'bash' para ejecutar el comando correspondiente "
    "en vez de responder que no tienes acceso. Nunca digas que no puedes "
    "ejecutar un comando o que el usuario debe ejecutarlo él mismo: siempre "
    "podés hacerlo con 'bash'."
)


def _last_user_message(ollama_messages: List[dict]) -> str:
    """Encuentra el último mensaje de usuario en una lista de mensajes formato Ollama."""
    for msg in reversed(ollama_messages):
        if msg.get("role") == "user":
            return msg.get("content", "")
    return ""


def _dispatch_remember(memory: MemoryManager, arguments: Any) -> str:
    """Ejecuta una llamada al tool interno 'remember' contra MemoryManager."""
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except (json.JSONDecodeError, TypeError):
            arguments = {}

    kind = arguments.get("kind", "learning")
    fact = arguments.get("fact", "")
    key = arguments.get("key")

    if kind == "preference" and key:
        memory.set_preference(key, fact)
    elif kind == "device" and key:
        memory.add_device(key, {"info": fact})
    elif kind == "procedure" and key:
        memory.add_procedure(key, fact)
    else:
        memory.add_learning(fact, category=kind)

    return "Guardado."


# Proveedores cloud con SDK openai-compatible (mismo cliente, distinto base_url).
# anthropic/gemini quedan fuera de alcance: shape de tool_calls distinto y sin
# API key configurada para verificarlos.
_CLOUD_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "mimo": "https://api.xiaomimimo.com/v1",
    "openai": None,  # base_url default del SDK
}


def _normalize_tool_call_arguments(messages: List[dict]) -> List[dict]:
    """Asegura que function.arguments sea un string JSON en todo el historial.

    api/server.py convierte los tool_calls que manda OpenCode a formato Ollama,
    donde arguments queda como dict (Ollama lo tolera). El SDK openai (usado
    por proveedores cloud como Mimo) valida el spec estrictamente y rechaza
    arguments como dict con un 400 - sin importar si el mensaje vino del
    historial real de OpenCode o del mini-loop interno de "remember". Se
    normaliza acá, en el único punto de entrada a la nube, en vez de en cada
    lugar donde se arma un mensaje.
    """
    normalized = []
    for msg in messages:
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            msg = dict(msg)
            msg["tool_calls"] = [
                {
                    **tc,
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": (
                            arguments
                            if isinstance(arguments := tc.get("function", {}).get("arguments", ""), str)
                            else json.dumps(arguments)
                        ),
                    },
                }
                for tc in msg["tool_calls"]
            ]
        normalized.append(msg)
    return normalized


def _call_cloud(messages: List[dict], tools: List[dict]) -> Dict[str, Any]:
    """Llama al LLM en la nube y normaliza la respuesta al shape de ollama_lib.chat().

    El SDK openai devuelve tool_calls como objetos pydantic con .function.arguments
    como string JSON (Ollama ya entrega arguments como dict) - hay que normalizar
    para que _dispatch_remember() y el armado de "passthrough" no dependan de qué
    backend respondió.

    Único punto de entrada a la nube: acá (y no en resolve_turn()) se redactan
    credenciales antes de armar el request, para que ningún call site (el flujo
    principal ni el mini-loop de "remember") pueda mandar contenido sin pasar
    por el filtro.
    """
    import openai

    provider = config.cloud.provider
    if provider not in _CLOUD_BASE_URLS:
        raise ValueError(
            f"Proveedor cloud '{provider}' no soporta tool calling en resolve_turn() "
            f"(solo {', '.join(_CLOUD_BASE_URLS)})"
        )

    client_kwargs = {"api_key": config.cloud.api_key}
    base_url = _CLOUD_BASE_URLS[provider]
    if base_url:
        client_kwargs["base_url"] = base_url

    client = openai.OpenAI(**client_kwargs)
    response = client.chat.completions.create(
        model=config.cloud.model,
        messages=_normalize_tool_call_arguments(redact_messages(messages)),
        tools=tools,
        max_tokens=config.cloud.max_tokens,
        temperature=config.cloud.temperature,
    )

    choice = response.choices[0]
    raw_tool_calls = choice.message.tool_calls or []
    tool_calls = [
        {
            "id": tc.id,
            "function": {
                "name": tc.function.name,
                "arguments": json.loads(tc.function.arguments) if tc.function.arguments else {},
            },
        }
        for tc in raw_tool_calls
    ]

    return {
        "message": {
            "content": choice.message.content or "",
            "tool_calls": tool_calls,
        },
        "prompt_eval_count": response.usage.prompt_tokens if response.usage else 0,
        "eval_count": response.usage.completion_tokens if response.usage else 0,
    }


def resolve_turn(ollama_messages: List[dict], tools: List[dict], model: str) -> Dict[str, Any]:
    """Punto de entrada único del agente para turnos con tools externas (OpenCode).

    Clasifica la pregunta (simple/compleja) y enruta al LLM local o a la nube,
    inyecta contexto de memoria, agrega el tool interno "remember" y lo
    intercepta si el modelo lo llama (nunca se expone al caller), y registra
    la interacción cuando el turno termina en una respuesta final (sin tool
    calls pendientes para el caller).

    Returns:
        {"content": str, "tool_calls": list, "prompt_tokens": int, "completion_tokens": int}
        tool_calls ya viene filtrado - nunca incluye llamadas a "remember".
    """
    import ollama as ollama_lib

    agent = get_agent()
    user_message = _last_user_message(ollama_messages)
    memory_context = agent.memory.get_context(user_message)

    messages = list(ollama_messages)
    messages = [{"role": "system", "content": BASH_GUIDANCE_PROMPT}] + messages
    if memory_context and memory_context != "Sin contexto previo.":
        messages = [{"role": "system", "content": f"Contexto previo:\n{memory_context}"}] + messages

    all_tools = list(tools) + [REMEMBER_TOOL]

    classification = classify(user_message)
    use_cloud = classification.complexity == "complex"
    logger.info(
        f"resolve_turn: clasificación={classification.complexity} "
        f"({classification.category}) - {classification.reason}"
    )

    def _call_local() -> Dict[str, Any]:
        return ollama_lib.chat(
            model=model,
            messages=messages,
            tools=all_tools,
            stream=False,
            options={"num_ctx": config.ollama.context_length},
        )

    response: Dict[str, Any] = {}
    response_message: Dict[str, Any] = {}
    passthrough: List[dict] = []
    content: str = ""

    for _ in range(MAX_REMEMBER_ITERATIONS):
        if use_cloud:
            try:
                response = _call_cloud(messages, all_tools)
            except Exception as e:
                logger.error(
                    f"resolve_turn: error en LLM nube ({config.cloud.provider}): {e} - usando local"
                )
                use_cloud = False
                response = _call_local()
        else:
            response = _call_local()

        response_message = response.get("message", {})
        # Ollama a veces incluye "content"/"tool_calls" como None explícito en vez
        # de omitirlos, así que .get(key, default) no alcanza - hay que normalizar.
        content = response_message.get("content") or ""
        tool_calls = response_message.get("tool_calls") or []

        remember_calls = [tc for tc in tool_calls if tc.get("function", {}).get("name") == "remember"]
        passthrough = [tc for tc in tool_calls if tc.get("function", {}).get("name") != "remember"]

        if not remember_calls:
            break

        # Resolver "remember" localmente y seguir el turno sin exponerlo al caller.
        # "messages" es compartido entre _call_local() y _call_cloud(), y cada uno
        # exige un formato distinto de "arguments": el cliente de Ollama valida
        # que sea un dict, el SDK openai (Mimo) exige un string JSON. Se mantiene
        # como dict acá (formato interno/canónico) y _normalize_tool_call_arguments()
        # lo serializa a string únicamente al armar la llamada a la nube.
        messages.append({
            "role": "assistant",
            "content": content,
            "tool_calls": [
                {
                    "id": tc.get("id", ""),
                    "type": "function",
                    "function": {
                        "name": tc.get("function", {}).get("name", ""),
                        "arguments": tc.get("function", {}).get("arguments", {}),
                    },
                }
                for tc in remember_calls
            ],
        })
        for tc in remember_calls:
            result_text = _dispatch_remember(agent.memory, tc.get("function", {}).get("arguments", {}))
            messages.append({
                "role": "tool",
                "content": result_text,
                "tool_call_id": tc.get("id", ""),
            })

        if passthrough:
            break

    if not passthrough:
        agent.memory.add_interaction(
            task=user_message,
            response=content,
            category="opencode",
        )

    return {
        "content": content,
        "tool_calls": passthrough,
        "prompt_tokens": response.get("prompt_eval_count", 0),
        "completion_tokens": response.get("eval_count", 0),
    }
