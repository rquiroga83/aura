"""Servidor FastAPI - API OpenAI-compatible con soporte para tool calling."""

import time
import uuid
import json
import traceback
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse, JSONResponse
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, ToolMessage

from agent.graph import get_agent, process_message, resolve_turn
from api.models import (
    ChatCompletionRequest,
    ChatCompletionResponse,
    ChatChoice,
    ChatMessage,
    ToolCall,
    FunctionCall,
    Usage,
    ChatCompletionChunk,
    ChatCompletionChunkChoice,
    DeltaMessage,
    ModelInfo,
    ModelList,
    HealthResponse,
)
from config import config
from logger import get_logger

# Logger
logger = get_logger("aura.api")

# Tiempo de inicio del servidor
_start_time = time.time()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifecycle manager para FastAPI."""
    logger.info(f"Aura Agent API iniciando en {config.server.host}:{config.server.port}")
    logger.info(f"Modelo local: {config.ollama.model}")
    logger.info(f"Modelo nube: {config.cloud.provider}/{config.cloud.model}")
    
    try:
        agent = get_agent()
        status = agent.get_status()
        logger.info(f"Agente cargado exitosamente: {status}")
    except Exception as e:
        logger.error(f"Error al cargar agente: {e}")
        logger.error(traceback.format_exc())
    
    yield
    
    logger.info("Aura Agent API deteniendo")


app = FastAPI(
    title="Aura Agent API",
    description="API OpenAI-compatible para Aura Agent con routing inteligente y tool calling",
    version="0.2.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Middleware para logging de todas las requests."""
    start_time = time.time()
    request_id = str(uuid.uuid4())[:8]
    
    logger.info(f"[{request_id}] {request.method} {request.url.path}")
    
    try:
        response = await call_next(request)
        process_time = time.time() - start_time
        
        logger.info(
            f"[{request_id}] {request.method} {request.url.path} "
            f"- {response.status_code} - {process_time:.3f}s"
        )
        
        return response
        
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(
            f"[{request_id}] {request.method} {request.url.path} "
            f"- ERROR - {process_time:.3f}s - {str(e)}"
        )
        logger.error(traceback.format_exc())
        
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "message": str(e),
                    "type": "internal_error",
                    "code": "500"
                }
            }
        )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handler global para excepciones no capturadas."""
    logger.error(f"Excepción no capturada: {exc}")
    logger.error(traceback.format_exc())
    
    return JSONResponse(
        status_code=500,
        content={
            "error": {
                "message": str(exc),
                "type": "internal_error",
                "code": "500"
            }
        }
    )


@app.get("/health", response_model=HealthResponse)
async def health_check():
    """Health check endpoint."""
    try:
        agent = get_agent()
        status = agent.get_status()
        
        return HealthResponse(
            status="ok",
            version="0.2.0",
            uptime=time.time() - _start_time,
            agent_status=status
        )
    except Exception as e:
        logger.error(f"Error en health check: {e}")
        return HealthResponse(
            status="error",
            version="0.2.0",
            uptime=time.time() - _start_time,
            agent_status={"error": str(e)}
        )


@app.get("/v1/models", response_model=ModelList)
async def list_models():
    """Lista modelos disponibles (OpenAI-compatible)."""
    models = [
        ModelInfo(id="aura-agent", created=int(_start_time), owned_by="aura"),
        ModelInfo(id="aura-local", created=int(_start_time), owned_by="aura"),
        ModelInfo(id="aura-cloud", created=int(_start_time), owned_by="aura"),
    ]
    
    return ModelList(data=models)


def convert_tools_to_langchain(tools):
    """Convierte herramientas de OpenAI a formato LangChain."""
    if not tools:
        return []
    
    langchain_tools = []
    for tool in tools:
        if tool.type == "function":
            langchain_tools.append({
                "type": "function",
                "function": {
                    "name": tool.function.name,
                    "description": tool.function.description,
                    "parameters": tool.function.parameters.model_dump() if tool.function.parameters else {}
                }
            })
    
    return langchain_tools


def convert_messages_to_langchain(messages):
    """Convierte mensajes de OpenAI a formato LangChain."""
    langchain_messages = []
    
    for msg in messages:
        if msg.role == "system":
            langchain_messages.append(SystemMessage(content=msg.content or ""))
        elif msg.role == "user":
            langchain_messages.append(HumanMessage(content=msg.content or ""))
        elif msg.role == "assistant":
            if msg.tool_calls:
                # Mensaje con tool calls
                tool_calls = []
                for tc in msg.tool_calls:
                    tool_calls.append({
                        "id": tc.id,
                        "name": tc.function.name,
                        "args": json.loads(tc.function.arguments) if tc.function.arguments else {}
                    })
                langchain_messages.append(AIMessage(content=msg.content or "", tool_calls=tool_calls))
            else:
                langchain_messages.append(AIMessage(content=msg.content or ""))
        elif msg.role == "tool":
            # Resultado de una herramienta
            langchain_messages.append(ToolMessage(content=msg.content or "", tool_call_id=msg.tool_call_id or ""))
    
    return langchain_messages


@app.post("/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    """Chat completion endpoint con soporte para tool calling."""
    request_id = str(uuid.uuid4())[:8]
    logger.info(f"[{request_id}] Chat completion - Modelo: {request.model} - Stream: {request.stream} - Tools: {len(request.tools) if request.tools else 0}")
    
    # Si se solicita streaming
    if request.stream:
        return StreamingResponse(
            generate_stream_response(request, request_id),
            media_type="text/event-stream"
        )
    
    try:
        # Convertir mensajes a formato LangChain
        messages = convert_messages_to_langchain(request.messages)
        
        # Obtener el último mensaje del usuario
        user_message = None
        for msg in request.messages:
            if msg.role == "user":
                user_message = msg.content
        
        if not user_message:
            raise HTTPException(status_code=400, detail="No se encontró mensaje del usuario")
        
        logger.info(f"[{request_id}] Mensaje del usuario: {user_message[:100]}...")
        
        # Procesar con el agente (pasar tools si existen)
        tools = convert_tools_to_langchain(request.tools) if request.tools else None
        
        # Si hay mensajes con tool_calls, es una continuación de tool calling
        has_tool_results = any(msg.role == "tool" for msg in request.messages)
        
        if has_tool_results:
            # Continuación de tool calling - enviar resultados al LLM
            logger.info(f"[{request_id}] Continuación de tool calling con resultados")
            response_text = await process_message(
                user_input=user_message,
                messages=messages,
                tools=tools
            )
            
            # Retornar respuesta final
            response_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
            prompt_tokens = sum(len(m.content.split()) if m.content else 0 for m in request.messages)
            completion_tokens = len(response_text.split()) if response_text else 0
            
            return ChatCompletionResponse(
                id=response_id,
                created=int(time.time()),
                model=request.model,
                choices=[
                    ChatChoice(
                        index=0,
                        message=ChatMessage(
                            role="assistant",
                            content=response_text
                        ),
                        finish_reason="stop"
                    )
                ],
                usage=Usage(
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=prompt_tokens + completion_tokens
                )
            )
        else:
            # Primera llamada - el LLM puede decidir usar herramientas
            logger.info(f"[{request_id}] Primera llamada con {len(tools) if tools else 0} herramientas")

            # Preparar mensajes para Ollama
            ollama_messages = []
            for msg in messages:
                if isinstance(msg, SystemMessage):
                    ollama_messages.append({"role": "system", "content": msg.content})
                elif isinstance(msg, HumanMessage):
                    ollama_messages.append({"role": "user", "content": msg.content})
                elif isinstance(msg, AIMessage):
                    ollama_msg = {"role": "assistant", "content": msg.content or ""}
                    if hasattr(msg, 'tool_calls') and msg.tool_calls:
                        ollama_msg["tool_calls"] = []
                        for tc in msg.tool_calls:
                            ollama_msg["tool_calls"].append({
                                "id": tc.get("id", f"call_{uuid.uuid4().hex[:8]}"),
                                "type": "function",
                                "function": {
                                    "name": tc.get("name", ""),
                                    "arguments": json.dumps(tc.get("args", {}))
                                }
                            })
                    ollama_messages.append(ollama_msg)
                elif isinstance(msg, ToolMessage):
                    ollama_messages.append({
                        "role": "tool",
                        "content": msg.content,
                        "tool_call_id": msg.tool_call_id
                    })

            # El agente resuelve el turno: inyecta memoria, agrega/intercepta
            # el tool interno "remember" y llama a Ollama - todo detrás de la API.
            result = resolve_turn(ollama_messages, tools or [], config.ollama.model)
            response_content = result["content"]
            tool_calls = result["tool_calls"]

            response_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
            usage = Usage(
                prompt_tokens=result["prompt_tokens"],
                completion_tokens=result["completion_tokens"],
                total_tokens=result["prompt_tokens"] + result["completion_tokens"]
            )

            if tool_calls:
                # El LLM quiere usar herramientas
                logger.info(f"[{request_id}] LLM quiere usar {len(tool_calls)} herramientas")

                openai_tool_calls = []
                for tc in tool_calls:
                    func = tc.get("function", {})
                    openai_tool_calls.append(
                        ToolCall(
                            id=tc.get("id", f"call_{uuid.uuid4().hex[:8]}"),
                            type="function",
                            function=FunctionCall(
                                name=func.get("name", ""),
                                arguments=json.dumps(func.get("arguments", {}))
                            )
                        )
                    )

                return ChatCompletionResponse(
                    id=response_id,
                    created=int(time.time()),
                    model=request.model,
                    choices=[
                        ChatChoice(
                            index=0,
                            message=ChatMessage(
                                role="assistant",
                                content=response_content or "",
                                tool_calls=openai_tool_calls
                            ),
                            finish_reason="tool_calls"
                        )
                    ],
                    usage=usage
                )
            else:
                # Respuesta normal sin herramientas
                logger.info(f"[{request_id}] Respuesta normal del LLM")

                return ChatCompletionResponse(
                    id=response_id,
                    created=int(time.time()),
                    model=request.model,
                    choices=[
                        ChatChoice(
                            index=0,
                            message=ChatMessage(
                                role="assistant",
                                content=response_content
                            ),
                            finish_reason="stop"
                        )
                    ],
                    usage=usage
                )
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[{request_id}] Error al procesar request: {e}")
        logger.error(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


async def generate_stream_response(request: ChatCompletionRequest, request_id: str):
    """Genera respuesta en formato streaming."""
    try:
        # Convertir mensajes
        messages = convert_messages_to_langchain(request.messages)
        tools = convert_tools_to_langchain(request.tools) if request.tools else None
        
        logger.info(f"[{request_id}] Streaming - Tools recibidos: {len(request.tools) if request.tools else 0}, Tools convertidos: {len(tools) if tools else 0}")
        
        # Obtener mensaje del usuario
        user_message = None
        for msg in request.messages:
            if msg.role == "user":
                user_message = msg.content
        
        if not user_message:
            error_chunk = ChatCompletionChunk(
                id=f"chatcmpl-{uuid.uuid4().hex[:12]}",
                created=int(time.time()),
                model=request.model,
                choices=[ChatCompletionChunkChoice(index=0, delta=DeltaMessage(content="Error: No se encontró mensaje del usuario"), finish_reason="stop")]
            )
            yield f"data: {error_chunk.model_dump_json(exclude_none=True)}\n\n"
            yield "data: [DONE]\n\n"
            return
        
        logger.info(f"[{request_id}] Streaming - Mensaje: {user_message[:100]}...")
        
        # Si hay tools, usar tool calling directo de Ollama
        if tools:
            logger.info(f"[{request_id}] Streaming con tool calling - {len(tools)} herramientas")
            
            # Preparar mensajes para Ollama
            ollama_messages = []
            for msg in request.messages:
                if msg.role == "system":
                    ollama_messages.append({"role": "system", "content": msg.content})
                elif msg.role == "user":
                    ollama_messages.append({"role": "user", "content": msg.content})
                elif msg.role == "assistant":
                    ollama_msg = {"role": "assistant", "content": msg.content or ""}
                    if msg.tool_calls:
                        ollama_msg["tool_calls"] = []
                        for tc in msg.tool_calls:
                            # Convertir arguments de string a diccionario si es necesario
                            args = tc.function.arguments
                            if isinstance(args, str):
                                try:
                                    args = json.loads(args)
                                except:
                                    args = {}

                            ollama_msg["tool_calls"].append({
                                "id": tc.id,
                                "type": "function",
                                "function": {
                                    "name": tc.function.name,
                                    "arguments": args
                                }
                            })
                    ollama_messages.append(ollama_msg)
                elif msg.role == "tool":
                    ollama_messages.append({
                        "role": "tool",
                        "content": msg.content,
                        "tool_call_id": msg.tool_call_id
                    })

            # El agente resuelve el turno: inyecta memoria, agrega/intercepta
            # el tool interno "remember" y llama a Ollama - todo detrás de la API.
            result = resolve_turn(ollama_messages, tools, config.ollama.model)
            response_content = result["content"]
            tool_calls = result["tool_calls"]

            if tool_calls:
                # El LLM quiere usar herramientas
                logger.info(f"[{request_id}] LLM quiere usar {len(tool_calls)} herramientas")

                response_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
                created = int(time.time())

                # Cada tool call va en un único chunk con su "index" - es el campo que
                # usan los clientes (p.ej. ai-sdk de OpenCode) para identificar a qué
                # tool call pertenece cada delta. Sin index, fragmentar en varios chunks
                # hace que el cliente los interprete como tool calls distintas e incompletas.
                for i, tc in enumerate(tool_calls):
                    func = tc.get("function", {})
                    func_name = func.get("name", "")
                    func_args = json.dumps(func.get("arguments", {}))

                    chunk = ChatCompletionChunk(
                        id=response_id,
                        created=created,
                        model=request.model,
                        choices=[
                            ChatCompletionChunkChoice(
                                index=0,
                                delta=DeltaMessage(
                                    role="assistant" if i == 0 else None,
                                    tool_calls=[ToolCall(
                                        index=i,
                                        id=tc.get("id", f"call_{uuid.uuid4().hex[:8]}"),
                                        type="function",
                                        function=FunctionCall(
                                            name=func_name,
                                            arguments=func_args
                                        )
                                    )]
                                ),
                                finish_reason=None
                            )
                        ]
                    )
                    yield f"data: {chunk.model_dump_json(exclude_none=True)}\n\n"

                # Chunk final con finish_reason (sin tool_calls)
                final_chunk = ChatCompletionChunk(
                    id=response_id,
                    created=created,
                    model=request.model,
                    choices=[
                        ChatCompletionChunkChoice(
                            index=0,
                            delta=DeltaMessage(),
                            finish_reason="tool_calls"
                        )
                    ]
                )
                yield f"data: {final_chunk.model_dump_json(exclude_none=True)}\n\n"
                yield "data: [DONE]\n\n"
                
            else:
                # Respuesta normal.
                # Se trocea por caracteres, no por palabras con split()/join(),
                # para no normalizar el whitespace: split() colapsa saltos de
                # línea y " ".join() los reemplaza por un espacio simple, lo
                # que aplasta el formato Markdown (encabezados, listas, tablas)
                # en una sola línea corrida.
                chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
                chunk_size = 80

                for i in range(0, len(response_content), chunk_size):
                    chunk_content = response_content[i:i + chunk_size]

                    chunk = ChatCompletionChunk(
                        id=chunk_id,
                        created=int(time.time()),
                        model=request.model,
                        choices=[ChatCompletionChunkChoice(index=0, delta=DeltaMessage(content=chunk_content), finish_reason=None)]
                    )
                    
                    yield f"data: {chunk.model_dump_json(exclude_none=True)}\n\n"
                
                final_chunk = ChatCompletionChunk(
                    id=chunk_id,
                    created=int(time.time()),
                    model=request.model,
                    choices=[ChatCompletionChunkChoice(index=0, delta=DeltaMessage(), finish_reason="stop")]
                )
                
                yield f"data: {final_chunk.model_dump_json(exclude_none=True)}\n\n"
                yield "data: [DONE]\n\n"
        
        else:
            # Sin tools - usar el agente LangGraph.
            # Mismo criterio que arriba: chunking por caracteres para preservar
            # saltos de línea y no romper el formato Markdown.
            response_text = await process_message(user_input=user_message, messages=messages)

            chunk_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
            chunk_size = 80

            for i in range(0, len(response_text), chunk_size):
                chunk_content = response_text[i:i + chunk_size]

                chunk = ChatCompletionChunk(
                    id=chunk_id,
                    created=int(time.time()),
                    model=request.model,
                    choices=[ChatCompletionChunkChoice(index=0, delta=DeltaMessage(content=chunk_content), finish_reason=None)]
                )
                
                yield f"data: {chunk.model_dump_json(exclude_none=True)}\n\n"
            
            final_chunk = ChatCompletionChunk(
                id=chunk_id,
                created=int(time.time()),
                model=request.model,
                choices=[ChatCompletionChunkChoice(index=0, delta=DeltaMessage(), finish_reason="stop")]
            )
            
            yield f"data: {final_chunk.model_dump_json(exclude_none=True)}\n\n"
            yield "data: [DONE]\n\n"
        
        logger.info(f"[{request_id}] Streaming completado")
        
    except Exception as e:
        logger.error(f"[{request_id}] Error en streaming: {e}")
        logger.error(traceback.format_exc())
        
        error_chunk = ChatCompletionChunk(
            id=f"chatcmpl-{uuid.uuid4().hex[:12]}",
            created=int(time.time()),
            model=request.model,
            choices=[ChatCompletionChunkChoice(index=0, delta=DeltaMessage(content=f"Error: {str(e)}"), finish_reason="stop")]
        )
        yield f"data: {error_chunk.model_dump_json(exclude_none=True)}\n\n"
        yield "data: [DONE]\n\n"


@app.get("/")
async def root():
    """Endpoint raíz."""
    return {
        "name": "Aura Agent API",
        "version": "0.2.0",
        "description": "API OpenAI-compatible con routing inteligente y tool calling",
        "endpoints": {
            "health": "/health",
            "models": "/v1/models",
            "chat": "/v1/chat/completions (soporta tools y stream=true)",
        }
    }
