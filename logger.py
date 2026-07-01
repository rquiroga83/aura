"""Sistema de logs con rotación diaria."""

import logging
import sys
from pathlib import Path
from logging.handlers import TimedRotatingFileHandler
from datetime import datetime


def setup_logger(
    name: str = "aura",
    log_dir: str = None,
    level: int = logging.INFO
) -> logging.Logger:
    """Configura un logger con rotación diaria.
    
    Args:
        name: Nombre del logger
        log_dir: Directorio de logs (default: ~/.aura/logs/)
        level: Nivel de logging
        
    Returns:
        Logger configurado
    """
    # Directorio de logs
    if log_dir is None:
        log_dir = Path.home() / ".aura" / "logs"
    else:
        log_dir = Path(log_dir)
    
    log_dir.mkdir(parents=True, exist_ok=True)
    
    # Crear logger
    logger = logging.getLogger(name)
    logger.setLevel(level)
    
    # Evitar duplicar handlers
    if logger.handlers:
        return logger
    
    # Formato de logs
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s:%(funcName)s:%(lineno)d | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Handler para archivo (rotación diaria, mantener 1 día)
    log_file = log_dir / f"{name}.log"
    file_handler = TimedRotatingFileHandler(
        filename=str(log_file),
        when="midnight",
        interval=1,
        backupCount=1,  # Mantener solo 1 día de logs
        encoding="utf-8"
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(formatter)
    
    # Handler para consola
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    
    # Agregar handlers
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    
    return logger


def get_logger(name: str = "aura") -> logging.Logger:
    """Obtiene un logger existente o crea uno nuevo.
    
    Args:
        name: Nombre del logger
        
    Returns:
        Logger
    """
    logger = logging.getLogger(name)
    
    if not logger.handlers:
        return setup_logger(name)
    
    return logger


# Logger principal
logger = setup_logger("aura")
