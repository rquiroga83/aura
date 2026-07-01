"""Herramientas del agente - Ejecución de bash commands y skills."""

import subprocess
from pathlib import Path

from agent.state import ToolExecution


def execute_bash(command: str, timeout: int = 30) -> ToolExecution:
    """Ejecuta un comando bash y retorna el resultado.

    Args:
        command: Comando a ejecutar
        timeout: Timeout en segundos

    Returns:
        ToolExecution con el resultado
    """
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout
        )

        return ToolExecution(
            tool="bash",
            command=command,
            output=result.stdout if result.returncode == 0 else result.stderr,
            success=result.returncode == 0
        )

    except subprocess.TimeoutExpired:
        return ToolExecution(
            tool="bash",
            command=command,
            output=f"Error: Comando excedió timeout de {timeout}s",
            success=False
        )
    except Exception as e:
        return ToolExecution(
            tool="bash",
            command=command,
            output=f"Error: {str(e)}",
            success=False
        )


def call_cloud_llm(
    prompt: str,
    provider: str = "openrouter",
    model: str = None
) -> ToolExecution:
    """Llama a un modelo en la nube.

    Args:
        prompt: Prompt para el modelo
        provider: Proveedor (openrouter, anthropic, openai)
        model: Modelo específico

    Returns:
        ToolExecution con el resultado
    """
    # Ruta al script de cloud_llm
    script_path = Path(__file__).parent.parent / "scripts" / "cloud_llm.py"

    if not script_path.exists():
        return ToolExecution(
            tool="cloud_llm",
            command=f"python {script_path}",
            output="Error: Script cloud_llm.py no encontrado",
            success=False
        )

    # Escapar el prompt para shell
    escaped_prompt = prompt.replace('"', '\\"').replace("'", "\\'")

    command = f'python {script_path} --provider {provider} --prompt "{escaped_prompt}"'

    if model:
        command += f' --model {model}'

    return execute_bash(command, timeout=60)
