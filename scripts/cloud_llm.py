#!/usr/bin/env python3
"""
Script para llamar a modelos en la nube.
Usado por el agente Aura cuando el modelo local detecta una tarea compleja.

Uso:
    python scripts/cloud_llm.py --provider anthropic --prompt "tu pregunta"
    python scripts/cloud_llm.py --provider deepseek --prompt "tu pregunta"
    python scripts/cloud_llm.py --provider gemini --prompt "tu pregunta"
    python scripts/cloud_llm.py --provider mimo --prompt "tu pregunta"
    python scripts/cloud_llm.py --provider openrouter --prompt "tu pregunta"

Variables de entorno requeridas:
    OPENROUTER_API_KEY: Para usar OpenRouter (acceso a múltiples modelos)
    ANTHROPIC_API_KEY: Para usar Claude directo
    OPENAI_API_KEY: Para usar GPT directo
    DEEPSEEK_API_KEY: Para usar DeepSeek
    GEMINI_API_KEY: Para usar Google Gemini
    MIMO_API_KEY: Para usar Xiaomi Mimo
"""

import argparse
import os
import sys
import json
from pathlib import Path

# Cargar variables de entorno desde .env si existe
env_path = Path(__file__).parent.parent / ".env"
if env_path.exists():
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


def call_openrouter(prompt: str, model: str = "anthropic/claude-sonnet-4") -> str:
    """Llama a la API de OpenRouter (acceso a múltiples modelos)."""
    try:
        import openai
    except ImportError:
        return "Error: Instala openai: pip install openai"
    
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        return "Error: OPENROUTER_API_KEY no configurada"
    
    client = openai.OpenAI(
        api_key=api_key,
        base_url="https://openrouter.ai/api/v1"
    )
    
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=4096
    )
    
    return response.choices[0].message.content


def call_anthropic(prompt: str, model: str = "claude-sonnet-4-20250514") -> str:
    """Llama a la API de Anthropic (Claude)."""
    try:
        import anthropic
    except ImportError:
        return "Error: Instala anthropic: pip install anthropic"
    
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        return "Error: ANTHROPIC_API_KEY no configurada"
    
    client = anthropic.Anthropic(api_key=api_key)
    
    message = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}]
    )
    
    return message.content[0].text


def call_openai(prompt: str, model: str = "gpt-4o") -> str:
    """Llama a la API de OpenAI (GPT)."""
    try:
        import openai
    except ImportError:
        return "Error: Instala openai: pip install openai"
    
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        return "Error: OPENAI_API_KEY no configurada"
    
    client = openai.OpenAI(api_key=api_key)
    
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=4096
    )
    
    return response.choices[0].message.content


def call_deepseek(prompt: str, model: str = "deepseek-chat") -> str:
    """Llama a la API de DeepSeek."""
    try:
        import openai
    except ImportError:
        return "Error: Instala openai: pip install openai"
    
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        return "Error: DEEPSEEK_API_KEY no configurada"
    
    client = openai.OpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com/v1"
    )
    
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=4096
    )
    
    return response.choices[0].message.content


def call_gemini(prompt: str, model: str = "gemini-2.5-pro") -> str:
    """Llama a la API de Google Gemini."""
    try:
        import google.generativeai as genai
    except ImportError:
        return "Error: Instala google-generativeai: pip install google-generativeai"
    
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return "Error: GEMINI_API_KEY no configurada"
    
    genai.configure(api_key=api_key)
    client = genai.GenerativeModel(model)
    
    response = client.generate_content(prompt)
    
    return response.text


def call_mimo(prompt: str, model: str = "mimo-latest") -> str:
    """Llama a la API de Xiaomi Mimo."""
    try:
        import openai
    except ImportError:
        return "Error: Instala openai: pip install openai"
    
    api_key = os.environ.get("MIMO_API_KEY")
    if not api_key:
        return "Error: MIMO_API_KEY no configurada"
    
    client = openai.OpenAI(
        api_key=api_key,
        base_url="https://api.xiaomimimo.com/v1"
    )
    
    response = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=4096
    )
    
    return response.choices[0].message.content


def main():
    parser = argparse.ArgumentParser(description="Llamar a modelos en la nube")
    parser.add_argument(
        "--provider", "-p",
        choices=["openrouter", "anthropic", "openai", "deepseek", "gemini", "mimo"],
        required=True,
        help="Proveedor de modelo en la nube"
    )
    parser.add_argument(
        "--prompt",
        required=True,
        help="Prompt para el modelo"
    )
    parser.add_argument(
        "--model", "-m",
        help="Modelo específico (opcional)"
    )
    
    args = parser.parse_args()
    
    # Modelos por defecto
    default_models = {
        "openrouter": "anthropic/claude-sonnet-4",
        "anthropic": "claude-sonnet-4-20250514",
        "openai": "gpt-4o",
        "deepseek": "deepseek-chat",
        "gemini": "gemini-2.5-pro",
        "mimo": "mimo-latest",
    }
    
    model = args.model or default_models[args.provider]
    
    # Llamar al proveedor
    providers = {
        "openrouter": call_openrouter,
        "anthropic": call_anthropic,
        "openai": call_openai,
        "deepseek": call_deepseek,
        "gemini": call_gemini,
        "mimo": call_mimo,
    }
    
    provider_func = providers.get(args.provider)
    if provider_func:
        result = provider_func(args.prompt, model)
    else:
        result = f"Error: Proveedor desconocido: {args.provider}"
    
    print(result)


if __name__ == "__main__":
    main()
