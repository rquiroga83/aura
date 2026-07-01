#!/usr/bin/env python3
"""
Aura Agent - Entry Point

Modos de ejecución:
  python main.py              # Iniciar servidor API
  python main.py --cli        # Modo CLI interactivo
  python main.py --test       # Probar el agente
"""

import sys
import asyncio
import argparse
import traceback
from pathlib import Path

# Agregar directorio actual al path
sys.path.insert(0, str(Path(__file__).parent))

from config import config
from logger import get_logger

# Logger
logger = get_logger("aura.main")


def run_server():
    """Inicia el servidor FastAPI."""
    import uvicorn
    
    logger.info("Iniciando Aura Agent API...")
    logger.info(f"Host: {config.server.host}")
    logger.info(f"Puerto: {config.server.port}")
    logger.info(f"Modelo local: {config.ollama.model}")
    logger.info(f"Modelo nube: {config.cloud.provider}/{config.cloud.model}")
    
    print(f"🚀 Iniciando Aura Agent API...")
    print(f"   Host: {config.server.host}")
    print(f"   Port: {config.server.port}")
    print(f"   Modelo local: {config.ollama.model}")
    print(f"   Modelo nube: {config.cloud.provider}/{config.cloud.model}")
    print()
    
    uvicorn.run(
        "api.server:app",
        host=config.server.host,
        port=config.server.port,
        reload=config.server.reload,
        log_level="info"
    )


async def run_cli():
    """Ejecuta el agente en modo CLI interactivo."""
    from agent.graph import get_agent
    
    print("╔═══════════════════════════════════════════════════════════╗")
    print("║                                                           ║")
    print("║   █████╗ ██╗   ██╗██████╗  █████╗                        ║")
    print("║  ██╔══██╗██║   ██║██╔══██╗██╔══██╗                       ║")
    print("║  ███████║██║   ██║██████╔╝███████║                       ║")
    print("║  ██╔══██║██║   ██║██╔══██╗██╔══██║                       ║")
    print("║  ██║  ██║╚██████╔╝██║  ██║██║  ██║                       ║")
    print("║  ╚═╝  ╚═╝ ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝                       ║")
    print("║                                                           ║")
    print("║   Asistente de Gestión del Equipo                         ║")
    print("║   Powered by LangGraph + Ollama + Cloud                   ║")
    print("║                                                           ║")
    print("╚═══════════════════════════════════════════════════════════╝")
    print()
    
    logger.info("Iniciando modo CLI interactivo")
    
    agent = get_agent()
    status = agent.get_status()
    
    print(f"📊 Estado del agente:")
    print(f"   Modelo local: {status['config']['ollama_model']}")
    print(f"   Modelo nube: {status['config']['cloud_provider']}/{status['config']['cloud_model']}")
    print(f"   Memoria: {status['memory']['interactions']} interacciones")
    print()
    print("Escribe 'salir' para terminar, 'status' para ver estado")
    print("-" * 50)
    
    while True:
        try:
            user_input = input("\n> ").strip()
            
            if not user_input:
                continue
            
            if user_input.lower() in ["salir", "exit", "quit", "q"]:
                print("\n¡Hasta luego! 👋")
                logger.info("CLI terminado por usuario")
                break
            
            if user_input.lower() == "status":
                status = agent.get_status()
                print(f"\n📊 Estado:")
                print(f"   Memoria: {status['memory']}")
                continue
            
            if user_input.lower() == "clear":
                import os
                os.system("clear" if os.name == "posix" else "cls")
                continue
            
            # Procesar mensaje
            logger.info(f"Procesando mensaje: {user_input[:50]}...")
            print("\n⏳ Procesando...")
            
            result = await agent.ainvoke(user_input)
            
            response = result.get('response', 'Sin respuesta')
            print(f"\n{response}")
            logger.info(f"Respuesta generada: {response[:50]}...")
            
        except KeyboardInterrupt:
            print("\n\n¡Hasta luego! 👋")
            logger.info("CLI terminado por KeyboardInterrupt")
            break
        except EOFError:
            print("\n\n¡Hasta luego! 👋")
            logger.info("CLI terminado por EOFError")
            break
        except Exception as e:
            print(f"\n❌ Error: {e}")
            logger.error(f"Error en CLI: {e}")
            logger.error(traceback.format_exc())


async def run_test():
    """Prueba el agente con mensajes de ejemplo."""
    from agent.graph import get_agent
    
    print("🧪 Probando Aura Agent...")
    print()
    
    logger.info("Iniciando pruebas del agente")
    
    agent = get_agent()
    
    test_messages = [
        "¿Qué impresora tenemos configurada?",
        "Lista archivos en el directorio home",
        "Estado de la memoria del sistema",
        "Configura VPN de WireGuard",
    ]
    
    for msg in test_messages:
        print(f"📝 Test: {msg}")
        print("-" * 40)
        
        try:
            logger.info(f"Probando: {msg}")
            result = await agent.ainvoke(msg)
            response = result.get('response', 'Sin respuesta')
            print(f"✅ Respuesta: {response[:200]}...")
            logger.info(f"Test exitoso: {msg[:30]}...")
            print()
        except Exception as e:
            print(f"❌ Error: {e}")
            logger.error(f"Error en test '{msg[:30]}...': {e}")
            logger.error(traceback.format_exc())
            print()


def main():
    """Función principal."""
    parser = argparse.ArgumentParser(
        description="Aura Agent - Asistente de Gestión del Equipo"
    )
    parser.add_argument(
        "--cli",
        action="store_true",
        help="Ejecutar en modo CLI interactivo"
    )
    parser.add_argument(
        "--test",
        action="store_true",
        help="Probar el agente con mensajes de ejemplo"
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Host del servidor (default: 0.0.0.0)"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Puerto del servidor (default: 8000)"
    )
    
    args = parser.parse_args()
    
    # Actualizar configuración si se proporcionan argumentos
    if args.host:
        config.server.host = args.host
    if args.port:
        config.server.port = args.port
    
    logger.info(f"Arrancando Aura Agent - Modo: {'CLI' if args.cli else 'TEST' if args.test else 'SERVER'}")
    
    # Ejecutar modo seleccionado
    if args.cli:
        asyncio.run(run_cli())
    elif args.test:
        asyncio.run(run_test())
    else:
        run_server()


if __name__ == "__main__":
    main()
