# Aura - Asistente de Gestión del Equipo con IA

## Objetivo

Un agente de IA que funciona como asistente de gestión del equipo, capaz de:

1. **Ejecutar tareas del sistema**: imprimir, escanear, gestionar archivos, consultar estado de dispositivos — vía las tools de OpenCode (bash, edit, read, etc.), no tools propias.
2. **Routing inteligente**: resolver cada pedido con un LLM local (rápido, gratis, corre en la GPU) o escalarlo a un LLM en la nube (Mimo), según qué tan confiable es el modelo local para ese tipo de pedido específico — medido empíricamente, no supuesto.
3. **Integración con OpenCode**: expone una API OpenAI-compatible que OpenCode usa como si fuera cualquier otro proveedor de modelos.
4. **Memoria persistente**: recuerda preferencias, dispositivos y procedimientos indefinidamente, y usa búsqueda semántica (no solo palabras exactas) para traer contexto relevante de interacciones pasadas.

## Arquitectura

Aura es la capa entre OpenCode y los LLMs (local + nube). El diseño central: **toda la inteligencia del agente vive detrás de la API**, en `agent/graph.py::resolve_turn()`. `api/server.py` es transporte HTTP puro — convierte requests OpenAI-compatible y nada más. Ni OpenCode ni el propio código de transporte pueden ver la mecánica interna (memoria, clasificación, el tool `remember`).

```
┌──────────────────────────────────────────────────────────────────┐
│  OpenCode TUI                                                     │
│  POST /v1/chat/completions  (messages + 11 tools: bash/edit/...)  │
└───────────────────────────┬────────────────────────────────────────┘
                             │
                             ▼
┌──────────────────────────────────────────────────────────────────┐
│  api/server.py  — transporte HTTP puro                            │
│  Convierte el request OpenAI-compatible, arma el streaming SSE.    │
│  No conoce MemoryManager, no arma el tool "remember", no clasifica.│
└───────────────────────────┬────────────────────────────────────────┘
                             │  resolve_turn(messages, tools, model)
                             ▼
┌──────────────────────────────────────────────────────────────────┐
│  agent/graph.py :: resolve_turn()                                  │
│                                                                     │
│  1. classify(user_message) → simple | compleja                    │
│     (basado en confiabilidad medida del modelo local, no teoría)  │
│  2. MemoryManager.get_context(query) → contexto semántico          │
│     inyectado como mensaje de sistema                              │
│  3. Agrega el tool interno "remember" a la lista de OpenCode       │
│  4. simple → Ollama local  |  compleja → Mimo (nube)               │
│     si la nube falla → cae a local automáticamente                │
│  5. Si el modelo llama "remember" → se ejecuta contra MemoryManager│
│     localmente, mini-loop invisible para OpenCode (tope 3 vueltas) │
│  6. Si la respuesta final no pide más tools → add_interaction()   │
└───────────────────────────┬────────────────────────────────────────┘
                             │  {"content", "tool_calls" filtrados}
                             ▼
┌──────────────────────────────────────────────────────────────────┐
│  api/server.py devuelve a OpenCode:                                │
│  - tool_calls reales (bash/edit/etc.) → OpenCode los ejecuta       │
│    localmente y reenvía el resultado en el próximo POST            │
│  - o una respuesta de texto final (finish_reason=stop)             │
└──────────────────────────────────────────────────────────────────┘
```

Hay un segundo camino, más chico, para requests **sin** `tools` (`python main.py --cli`, o un POST directo sin herramientas): pasa por `AuraAgent`/LangGraph (`classifier → local/cloud → response`), un grafo más simple sin el tool `remember`. En la práctica, OpenCode siempre manda `tools`, así que `resolve_turn()` es el camino real el 100% del tiempo.

### Routing por complejidad: por confiabilidad medida, no por dificultad percibida

`classify()` (`agent/nodes.py`) no clasifica "fácil vs. difícil" en abstracto — clasifica **qué tan bien le va al modelo local con ese tipo de pedido específico**, medido empíricamente probando categorías reales contra el toolset completo de OpenCode:

| Categoría | Confiabilidad local medida | Va a |
|---|---|---|
| Acción única y directa (list/read/write/glob, o bash con comando explícito) | ~100% | Local |
| Pedido compuesto (dos acciones encadenadas) | ~80-85% | Nube |
| Pedido ambiguo/indirecto (sin verbo de acción claro) | 0% (nunca llama una tool) | Nube |
| Búsqueda de contenido (confundía grep con glob) | 0% (tool equivocada, consistente) | Nube |
| Análisis profundo, arquitectura, debugging avanzado | — | Nube |

Si la llamada a la nube falla (key inválida, red, rate limit), cae a local automáticamente — el usuario nunca ve un error, solo una respuesta potencialmente menos precisa (queda en logs).

### Memoria: dos velocidades, cada una con el mecanismo apropiado

```
┌─────────────────────────────────────────────────────────────┐
│  ~/.aura/memory.json                                          │
│  preferences / devices / procedures  — PERMANENTE, sin tope   │
│  Siempre se incluyen completos en get_context(). Deduplicados │
│  por similitud de contenido (difflib) para no fragmentar el   │
│  mismo hecho bajo distintas keys ("papelera_yazi" vs           │
│  "impres-than-2"). Guarda contra hechos circulares (value      │
│  que solo repite la key).                                      │
└─────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│  ~/.aura/memory.db  (SQLite + sqlite-vec)                      │
│  interactions / learnings  — RECENCIA, con tope (100 / 50)     │
│  Cada entrada se guarda con un embedding (nomic-embed-text,     │
│  vía Ollama). get_context(query) embebe la query una vez y      │
│  busca por similitud coseno (sqlite-vec, ~1-2ms) en vez de      │
│  solapamiento de palabras exactas.                              │
└─────────────────────────────────────────────────────────────┘
```

**Por qué semántica y no solo palabras clave**: `"quiero imprimir algo"` no comparte ninguna palabra con una interacción pasada `"Como imprimo un documento"` ("imprimir" vs "imprimo"), así que el matching por palabras nunca la encontraba. Con embeddings, la similitud coseno entre ambas es 0.72 — la más alta entre las candidatas, correctamente.

**Por qué dos almacenes distintos**: `preferences`/`devices`/`procedures` se leen siempre completos (no se buscan/rankean), así que no se benefician de un índice vectorial — quedan en JSON simple. `interactions`/`learnings` sí se rankean por relevancia y tienen tope, así que SQLite + `sqlite-vec` les da búsqueda vectorial rápida y, de regalo, escritura O(1) por turno en vez de reescribir todo el JSON en cada interacción.

**El tool `remember`** es interno al agente — se agrega a la lista de tools que ve el modelo (además de las de OpenCode), y si el modelo lo llama, Aura lo ejecuta localmente contra `MemoryManager` y sigue el turno con un resultado sintético ("Guardado."). OpenCode nunca ve esta tool call ni su resultado — es indistinguible de una respuesta normal desde afuera. El prompt del tool además empuja al modelo a guardar procedimientos reutilizables **de forma proactiva**, no solo cuando el usuario dice "recuerda esto".

### Redacción de credenciales antes de mandar algo a la nube

Cuando OpenCode ejecuta `read`/`bash`/`grep` sobre un archivo (`.env`, configs, etc.), el resultado queda en el historial de mensajes — y si ese turno (o uno posterior de la misma conversación) se clasifica como "compleja", ese historial completo viajaría tal cual al proveedor de nube. `agent/secret_redaction.py` escanea el contenido con patrones deterministas (no con el LLM — un modelo chico local es probabilístico, y acá una falla no es una respuesta rara, es una credencial real filtrada) antes de que `_call_cloud()` arme el request: llaves privadas, AWS keys, JWT, bearer tokens, connection strings y el patrón genérico `password/secret/token/key=valor`. Cada match se reemplaza por `[REDACTED:CATEGORÍA]`, conservando la estructura del archivo para que el modelo de nube siga pudiendo ayudar (ej. "tu `.env` tiene una API key hardcodeada") sin ver el valor real.

Es un único choke point dentro de `_call_cloud()` (no en cada call site), así que tanto el flujo principal como el mini-loop de `remember` quedan cubiertos sin poder olvidarse. Nunca muta la lista de mensajes original — `_call_local()` y el historial que vuelve a OpenCode conservan el contenido real sin redactar, ya que quedarse en la máquina no necesita protección.

## Ventajas de esta arquitectura

- **Privacidad y costo por defecto**: todo corre local (Ollama) salvo cuando el propio sistema decide, con datos medidos, que hace falta escalar a la nube — no es "todo a la nube" ni "todo local a ciegas".
- **Resiliente en cada capa, sin intervención manual**: nube caída → local. Modelo de embeddings no disponible → recencia simple. Ninguna falla de un componente tira abajo el sistema completo; todas están pensadas y probadas, no son manejo de excepciones genérico.
- **Separación real de responsabilidades**: `api/server.py` no sabe qué es "memoria" ni "remember" ni "clasificación" — son detalles de implementación del agente. Esto significa que cambiar cómo funciona la memoria, agregar un proveedor de nube nuevo, o cambiar el criterio de routing son cambios contenidos en `agent/graph.py`, sin tocar la capa HTTP.
- **Decisiones basadas en medición, no en intuición**: el criterio de routing por complejidad, los umbrales de deduplicación, la elección de modelo local — todo se decidió probando contra casos reales con datos concretos (tasas de éxito, latencias, uso de VRAM), no ajustando a ciegas.
- **Memoria con el mecanismo correcto para cada necesidad**: no todo necesita ser "semántico" ni todo necesita ser "permanente". Los hechos explícitos (preferencias, procedimientos) se guardan para siempre porque el usuario decidió que valen la pena; el historial pasivo de conversación se resume por relevancia semántica y se descarta cuando envejece, porque es ruido de bajo valor por diseño.
- **Sin dependencias pesadas**: `sqlite-vec` (163KB, sin dependencias) en vez de una base vectorial completa; embeddings vía la API que Ollama ya expone, sin levantar un servicio nuevo. El costo de VRAM/latencia de cada pieza se midió antes de adoptarla.
- **Extensible sin reescribir**: agregar un `kind` nuevo al tool `remember`, un proveedor de nube nuevo, o un criterio de clasificación nuevo son cambios chicos y localizados — la arquitectura ya separa "qué hace el agente" de "cómo habla HTTP" y de "qué modelo resuelve esto".
- **La seguridad no depende del criterio del LLM**: la redacción de credenciales antes de la nube es determinista (regex), no una instrucción que el modelo podría ignorar o ejecutar mal — el mismo principio que ya rige el routing y la clasificación (medir y fijar reglas, no confiar en que el modelo "se acuerde").

## Configuración

### Variables de Entorno (.env)

```bash
# Ollama (modelo local)
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=gemma4:e2b
# Ollama usa 4096 tokens de contexto por defecto sin importar lo que soporte
# el modelo - OpenCode envía ~9000 tokens solo en system prompt + tools.
OLLAMA_CONTEXT_LENGTH=16384

# Cloud Provider (solo openrouter/openai/deepseek/mimo soportan tool calling en resolve_turn())
CLOUD_PROVIDER=mimo
CLOUD_MODEL=xiaomi/mimo-v2.5-pro

# API Keys
OPENROUTER_API_KEY=
ANTHROPIC_API_KEY=
DEEPSEEK_API_KEY=
GEMINI_API_KEY=
MIMO_API_KEY=

# Server
AURA_HOST=0.0.0.0
AURA_PORT=8000

# Memoria
# AURA_MEMORY_PATH=/home/USER/.aura/memory.json
# AURA_MEMORY_EMBEDDING_MODEL=nomic-embed-text
```

### OpenCode (opencode.json)

```json
{
  "$schema": "https://opencode.ai/config.json",
  "provider": {
    "aura": {
      "npm": "@ai-sdk/openai-compatible",
      "name": "Aura Agent",
      "options": {
        "baseURL": "http://localhost:8000/v1"
      },
      "models": {
        "aura-agent": {
          "name": "Aura Agent"
        }
      }
    }
  }
}
```

## Código

### Estructura

```
aura/
├── agent/
│   ├── graph.py             # resolve_turn() (routing, memoria, tool "remember"), AuraAgent/LangGraph
│   ├── nodes.py             # classify() + nodos del grafo (classifier, local, cloud, response)
│   ├── state.py             # Estado del agente (AgentState, Classification)
│   ├── secret_redaction.py  # Redacción determinista de credenciales antes de _call_cloud()
│   └── tools.py             # execute_bash, call_cloud_llm (usados por el camino sin-tools)
├── api/
│   ├── server.py          # Servidor principal (transporte HTTP puro)
│   └── models.py          # Modelos Pydantic (schema OpenAI-compatible)
├── memory/
│   └── memory_manager.py  # MemoryManager: JSON (permanente) + SQLite/sqlite-vec (semántico)
├── scripts/
│   └── cloud_llm.py       # Script de completions de texto plano (usado por el camino sin-tools)
├── config.py               # Configuración (Pydantic + .env)
├── main.py                 # Entry point (server / --cli / --test)
├── opencode.json            # Configuración de OpenCode
└── requirements.txt         # Dependencias
```

### Endpoints API

| Endpoint | Método | Descripción |
|----------|--------|-------------|
| `/health` | GET | Health check + estadísticas de memoria |
| `/v1/models` | GET | Lista modelos disponibles |
| `/v1/chat/completions` | POST | Chat completion (soporta tools y stream) |

### Proveedores Cloud Soportados

| Proveedor | Variable de entorno | Tool calling en `resolve_turn()` |
|-----------|---------------------|:---:|
| Mimo (activo) | `MIMO_API_KEY` | ✅ |
| OpenRouter | `OPENROUTER_API_KEY` | ✅ |
| OpenAI | `OPENAI_API_KEY` | ✅ |
| DeepSeek | `DEEPSEEK_API_KEY` | ✅ |
| Anthropic | `ANTHROPIC_API_KEY` | ⚠️ solo en el camino sin-tools (shape de tool_calls distinto) |
| Gemini | `GEMINI_API_KEY` | ⚠️ solo en el camino sin-tools |

## Comandos

```bash
# Iniciar servidor
python main.py

# Modo CLI (camino sin-tools, vía AuraAgent/LangGraph)
python main.py --cli

# Probar
python main.py --test

# Ver logs
tail -f ~/.aura/logs/aura.api.log      # requests HTTP
tail -f ~/.aura/logs/aura.agent.log    # decisiones de clasificación/routing
tail -f ~/.aura/logs/aura.memory.log   # embeddings/deduplicación/migración
```

## Hardware

- **GPU**: NVIDIA RTX 2070 Super (8GB VRAM)
- **RAM**: 62GB
- **CPU**: 24 cores

Modelo local activo (`gemma4:e2b`, 5.1B): ~2.95GB VRAM con contexto de 16384. Modelo de embeddings (`nomic-embed-text`, 137M): ~436MB VRAM adicionales. Ambos corren simultáneos en los 8GB disponibles con margen.

## Limitaciones conocidas

1. **Un modelo local en VRAM a la vez** más el modelo de embeddings (chico, ~436MB) — no hay problema de espacio hoy, pero limita cuánto se puede crecer el modelo principal.
2. **Routing a nube requiere API key** válida para el proveedor configurado.
3. **Modelos locales chicos (4-8B) tienen un techo de confiabilidad real** para tool-calling con toolsets grandes (11+ tools) — no es un bug puntual, es una limitación de capacidad medida en varios modelos probados (ver historial). El routing por complejidad mitiga esto escalando a la nube los casos que el modelo local maneja mal, pero no lo elimina para los casos clasificados "simples" que de todos modos fallan de forma intermitente.
4. **Deduplicación de memoria no es perfecta**: el umbral de similitud (difflib, 0.85) atrapa duplicados casi-exactos, pero un modelo chico puede seguir generando hechos genuinamente corruptos (value que no es el dato real) que ningún matching puede reparar — se mitiga con una guarda específica (`_is_circular`), no con matching más agresivo.

## Historial de decisiones importantes

Resumen condensado de los problemas reales encontrados y cómo se resolvieron (con más detalle en el historial de commits de git):

- **No era un bug de OpenCode.** Se pensó inicialmente que OpenCode no ejecutaba `tool_calls` (Issue #33959). La causa real: dos bugs de serialización en Aura — un `exclude=True` que eliminaba `tool_calls` de todas las respuestas, y falta del campo `index` en el streaming (necesario para que el cliente de OpenCode fusione los fragmentos de una misma tool call).
- **Memoria desconectada del tráfico real.** `MemoryManager` existía desde el principio pero nunca se llamaba desde el camino con tools de OpenCode (que es el único que se usa en la práctica). Se centralizó todo en `resolve_turn()`.
- **Modelo local: de qwen2.5:7b a gemma4:e2b.** Se probaron y midieron qwen2.5:7b (delegaba mal a subagentes, alucinaba tool_calls), qwen3:8b (mejor pero lento e inconsistente), GLM-4-9B y DeepSeek-R1-8B (nunca llamaban tools), qwen3:4b-instruct (buen balance, pero confundía `grep` con `glob` y a veces narraba acciones falsas sin ejecutarlas), hasta `gemma4:e2b` (resuelve ambos problemas del anterior, a costa de ser algo más lento).
- **Routing por complejidad basado en medición, no en teoría.** El clasificador original distinguía "simple vs. difícil" en abstracto; se rediseñó para distinguir "el modelo local puede con esto de forma confiable" vs. no, con categorías derivadas de pruebas reales (pedidos compuestos, ambiguos, búsqueda de contenido).
- **Memoria semántica.** El matching por palabras exactas no encontraba interacciones relacionadas con distinta conjugación/redacción. Se migró a embeddings (`nomic-embed-text` vía Ollama) + `sqlite-vec` para `interactions`/`learnings`, manteniendo `preferences`/`devices`/`procedures` en JSON simple (no se benefician de búsqueda vectorial).
- **Deduplicación real.** El mismo hecho lógico terminaba guardado bajo keys distintas por naming inconsistente del modelo (`"papelera_yazi"` vs `"impres-than-2"`). Se agregó deduplicación por similitud de *contenido* (no de key) y una guarda contra hechos circulares.
- **Redacción de credenciales antes de la nube.** Si OpenCode lee un archivo con secretos (`.env`, configs) y ese turno escala a la nube, el historial completo viajaría con las credenciales en texto plano. Se descartó que el propio LLM local decida qué tapar (mismo problema de fondo que el routing: un modelo chico es probabilístico, y acá una falla filtra una credencial real) a favor de regex deterministas en `agent/secret_redaction.py`, enganchadas en el único punto de entrada a la nube (`_call_cloud()`). Verificado en producción: Mimo recibió y diagnosticó correctamente un `.env` de prueba con un connection string y una API key, sin ver los valores reales en ningún momento.

---

*Última actualización: 2026-07-04*
