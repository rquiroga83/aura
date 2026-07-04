"""Redacción determinística de credenciales antes de enviar mensajes a la nube.

El LLM local nunca decide qué redactar (los modelos chicos son probabilísticos
e inconsistentes en tareas estructuradas - acá una falla no es una respuesta
rara, es una credencial real filtrada a un proveedor externo). En su lugar,
se escanea el texto con patrones fijos, igual que hacen gitleaks/detect-secrets.
"""

import copy
import re
from typing import Dict, List, Tuple

from logger import get_logger

logger = get_logger("aura.secrets")

# Cada patrón captura el valor sensible en el grupo "value"; el resto de la
# línea (nombre de la variable, comillas, etc.) se conserva para que el LLM
# de nube siga viendo la estructura del archivo sin ver el valor real.
SECRET_PATTERNS: List[Tuple[str, re.Pattern]] = [
    (
        "PRIVATE_KEY",
        re.compile(
            r"(?P<value>-----BEGIN[ A-Z]*PRIVATE KEY-----[\s\S]+?-----END[ A-Z]*PRIVATE KEY-----)"
        ),
    ),
    (
        "AWS_ACCESS_KEY",
        re.compile(r"(?P<value>AKIA[0-9A-Z]{16})"),
    ),
    (
        "JWT",
        re.compile(r"(?P<value>eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)"),
    ),
    (
        "BEARER_TOKEN",
        # value excluye comillas/backslash: si el texto viene embebido en un
        # JSON string (ej. arguments de un tool_call) con comillas escapadas
        # alrededor del token, \S+ se comía el cierre y rompía el JSON.
        re.compile(r"(?i)(Authorization:\s*Bearer\s+)(?P<value>[^\s'\"\\]+)"),
    ),
    (
        "CONNECTION_STRING",
        re.compile(r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s\\]+:)(?P<value>[^@\s\\]+)(?=@)"),
    ),
    (
        "GENERIC_SECRET",
        # quote admite una comilla "cruda" (') o una comilla escapada dentro de
        # un JSON string (\") - si solo se acepta la comilla suelta, un backslash
        # de escape queda sin consumir y el backreference de cierre no calza,
        # partiendo el valor a la mitad y rompiendo el JSON de arguments.
        re.compile(
            r"(?i)(?P<key>\b\w*(password|secret|token|api[_-]?key|access[_-]?key|credential)\w*"
            r"\s*[:=]\s*)(?P<quote>\\?['\"]?)(?P<value>[^\s'\"\\]+)(?P=quote)"
        ),
    ),
]


def redact_secrets(text: str) -> str:
    """Reemplaza credenciales conocidas en `text` por marcadores [REDACTED:CATEGORIA].

    No modifica el resto del texto - conserva estructura (nombres de variables,
    formato del archivo) para que el LLM de nube pueda seguir ayudando sin ver
    el valor real.
    """
    if not text:
        return text

    redacted_count: Dict[str, int] = {}

    def _replace(category: str):
        def _sub(match: re.Match) -> str:
            redacted_count[category] = redacted_count.get(category, 0) + 1
            groups = match.groupdict()
            prefix = groups.get("key") or groups.get("scheme") or ""
            quote = groups.get("quote", "") or ""
            return f"{prefix}{quote}[REDACTED:{category}]{quote}"
        return _sub

    for category, pattern in SECRET_PATTERNS:
        text = pattern.sub(_replace(category), text)

    if redacted_count:
        summary = ", ".join(f"{cat}x{n}" for cat, n in redacted_count.items())
        logger.warning(f"Secretos redactados antes de enviar a nube: {summary}")

    return text


def redact_messages(messages: List[dict]) -> List[dict]:
    """Devuelve una copia nueva de `messages` con credenciales redactadas.

    Nunca muta la lista original - los mensajes reales (con el contenido sin
    redactar) siguen intactos para el camino local y para el historial que
    Aura le devuelve a OpenCode.
    """
    result = []
    for msg in messages:
        msg = copy.deepcopy(msg)

        content = msg.get("content")
        if isinstance(content, str):
            msg["content"] = redact_secrets(content)

        for tool_call in msg.get("tool_calls") or []:
            function = tool_call.get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                function["arguments"] = redact_secrets(arguments)

        result.append(msg)
    return result
