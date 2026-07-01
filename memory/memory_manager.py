"""Memory Manager - Sistema de memoria persistente para Aura."""

import difflib
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

import sqlite_vec
from sqlite_vec import serialize_float32

from logger import get_logger

logger = get_logger("aura.memory")

# Umbral de similitud (difflib.SequenceMatcher.ratio) para tratar un hecho nuevo
# como duplicado de uno ya guardado. Elegido con casos reales: separa un
# duplicado genuino (ratio 1.0) de un falso-positivo cercano pero distinto
# ("papelera_yazi" vs "papelera_trash", ratio 0.741) sin fusionarlos.
_DUPLICATE_THRESHOLD = 0.85

# Estimación barata de tokens para avisar (sin recortar nada) si el contexto
# de memoria empieza a competir de verdad por espacio con las ~9000 tokens
# que ya consumen las tools de OpenCode en una ventana de 16384.
_CONTEXT_TOKEN_WARNING = 2500

# Dimensión de nomic-embed-text (default). Si se cambia embedding_model por uno
# con otra dimensión, hay que borrar memory.db para que se recree - vec0 fija
# la dimensión al crear la tabla virtual.
_EMBEDDING_DIM = 768


class MemoryManager:
    """Gestiona la memoria persistente del agente.

    Características:
    - Interacciones/aprendizajes recientes (con tope, ranking semántico vía
      embeddings + sqlite-vec) en ~/.aura/memory.db (SQLite)
    - Preferencias/dispositivos/procedimientos permanentes (sin tope, siempre
      en contexto) en ~/.aura/memory.json
    - Deduplicación por similitud de contenido para lo permanente
    """

    def __init__(
        self,
        memory_path: str = None,
        max_interactions: int = 100,
        max_learnings: int = 50,
        embedding_model: str = "nomic-embed-text",
    ):
        """Inicializa el memory manager.

        Args:
            memory_path: Ruta al archivo de memoria (default: ~/.aura/memory.json)
            max_interactions: Máximo de interacciones a retener
            max_learnings: Máximo de aprendizajes a retener
            embedding_model: Modelo de Ollama para generar embeddings semánticos
        """
        if memory_path is None:
            self.memory_path = Path.home() / ".aura" / "memory.json"
        else:
            self.memory_path = Path(memory_path)
        self.db_path = self.memory_path.parent / "memory.db"

        self.max_interactions = max_interactions
        self.max_learnings = max_learnings
        self.embedding_model = embedding_model
        # Tri-estado: None = sin probar todavía, True/False = resultado cacheado
        # del primer intento. Evita reintentar embeddings en cada llamada si
        # Ollama no tiene el modelo disponible.
        self._embeddings_available: Optional[bool] = None

        # Asegurar que el directorio existe
        self.memory_path.parent.mkdir(parents=True, exist_ok=True)

        self._init_db()
        self.memory = self._load()
        self._migrate_json_to_sqlite()

    def _init_db(self):
        """Abre (o crea) la base SQLite para interactions/learnings con soporte vectorial."""
        self.db = sqlite3.connect(str(self.db_path))
        self.db.enable_load_extension(True)
        sqlite_vec.load(self.db)
        self.db.enable_load_extension(False)

        self.db.execute("""
            CREATE TABLE IF NOT EXISTS interactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                task TEXT NOT NULL,
                response TEXT NOT NULL,
                category TEXT NOT NULL,
                complexity TEXT NOT NULL
            )
        """)
        self.db.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS interactions_vec USING vec0(embedding float[{_EMBEDDING_DIM}])"
        )
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS learnings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                text TEXT NOT NULL,
                category TEXT NOT NULL
            )
        """)
        self.db.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS learnings_vec USING vec0(embedding float[{_EMBEDDING_DIM}])"
        )
        self.db.commit()

    def _embed(self, text: str) -> Optional[List[float]]:
        """Genera un embedding semántico del texto, o None si no está disponible.

        Cachea la disponibilidad (no solo los fallos por request): si Ollama no
        tiene el modelo de embeddings, se detecta una sola vez, se loguea un
        solo warning, y no se reintenta en cada llamada por el resto del proceso.
        """
        if self._embeddings_available is False:
            return None
        try:
            import ollama
            response = ollama.embed(model=self.embedding_model, input=text)
            self._embeddings_available = True
            return list(response.embeddings[0])
        except Exception as e:
            if self._embeddings_available is None:
                logger.warning(
                    f"Embeddings semánticos no disponibles ({e}) - usando fallback de recencia"
                )
            self._embeddings_available = False
            return None

    def _migrate_json_to_sqlite(self):
        """Migra interactions/learnings existentes en el JSON a SQLite, una sola vez.

        Si la primera llamada de embed falla a mitad de la migración, se aborta
        por completo sin escribir nada en SQLite ni tocar el JSON - queda todo
        intacto para reintentarlo en un arranque futuro con Ollama disponible.
        """
        old_interactions = self.memory.get('interactions', [])
        old_learnings = self.memory.get('learnings', [])
        if not old_interactions and not old_learnings:
            return

        logger.info(
            f"Migrando {len(old_interactions)} interacciones y {len(old_learnings)} "
            f"aprendizajes de memory.json a memory.db..."
        )

        interaction_embeddings = []
        for item in old_interactions:
            emb = self._embed(item.get('task', ''))
            interaction_embeddings.append(emb)
            if emb is None and self._embeddings_available is False:
                logger.warning("Migración de memoria abortada: embeddings no disponibles, se reintentará en un arranque futuro")
                return

        learning_embeddings = []
        for item in old_learnings:
            emb = self._embed(item.get('text', ''))
            learning_embeddings.append(emb)
            if emb is None and self._embeddings_available is False:
                logger.warning("Migración de memoria abortada: embeddings no disponibles, se reintentará en un arranque futuro")
                return

        for item, emb in zip(old_interactions, interaction_embeddings):
            cur = self.db.execute(
                "INSERT INTO interactions (timestamp, task, response, category, complexity) VALUES (?,?,?,?,?)",
                (
                    item.get('timestamp', datetime.now().isoformat()),
                    item.get('task', ''),
                    item.get('response', ''),
                    item.get('category', 'general'),
                    item.get('complexity', 'simple'),
                )
            )
            if emb is not None:
                self.db.execute(
                    "INSERT INTO interactions_vec(rowid, embedding) VALUES (?, ?)",
                    (cur.lastrowid, serialize_float32(emb))
                )

        for item, emb in zip(old_learnings, learning_embeddings):
            cur = self.db.execute(
                "INSERT INTO learnings (timestamp, text, category) VALUES (?,?,?)",
                (
                    item.get('timestamp', datetime.now().isoformat()),
                    item.get('text', ''),
                    item.get('category', 'general'),
                )
            )
            if emb is not None:
                self.db.execute(
                    "INSERT INTO learnings_vec(rowid, embedding) VALUES (?, ?)",
                    (cur.lastrowid, serialize_float32(emb))
                )

        self.db.commit()

        # Solo vaciar el JSON si la migración llegó hasta acá sin abortar
        self.memory['interactions'] = []
        self.memory['learnings'] = []
        self._save()
        logger.info("Migración de memoria a SQLite completada")

    def _load(self) -> Dict[str, Any]:
        """Carga la memoria desde archivo.

        Returns:
            Diccionario con la memoria
        """
        if self.memory_path.exists():
            try:
                with open(self.memory_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                # Rellenar claves nuevas del schema (ej. "procedures") que no
                # existían cuando se creó este archivo - si no, un archivo viejo
                # rompe con KeyError apenas el código nuevo intenta usarlas.
                for key, default in self._create_empty_memory().items():
                    data.setdefault(key, default)
                return data
            except json.JSONDecodeError:
                return self._create_empty_memory()

        return self._create_empty_memory()

    def _create_empty_memory(self) -> Dict[str, Any]:
        """Crea una estructura de memoria vacía.

        Returns:
            Memoria inicial
        """
        return {
            'version': '1.0',
            'created_at': datetime.now().isoformat(),
            'updated_at': datetime.now().isoformat(),
            # interactions/learnings quedan acá solo por compatibilidad de schema
            # y como buffer de migración - una vez migrados a SQLite (memory.db)
            # se mantienen vacíos, ya no se escriben.
            'interactions': [],
            'learnings': [],
            'preferences': {},
            'devices': {},
            'configs': {},
            'procedures': {}
        }

    def _save(self):
        """Guarda la memoria en archivo."""
        self.memory['updated_at'] = datetime.now().isoformat()

        with open(self.memory_path, 'w', encoding='utf-8') as f:
            json.dump(self.memory, f, indent=2, ensure_ascii=False)

    @staticmethod
    def _is_circular(key: str, value: str) -> bool:
        """Detecta un hecho circular: el value solo repite la key, sin dato real.

        Patrón observado en producción: el modelo llama remember(kind="preference",
        key="impresora_favorita", fact="impresora_favorita") - se guarda "basura"
        en vez del dato real. Ningún matching puede reconstruir el dato perdido,
        así que se rechaza en el origen en vez de intentar repararlo después.
        """
        norm = lambda s: s.strip().lower().replace('_', ' ').replace('-', ' ')
        return norm(key) == norm(str(value))

    @staticmethod
    def _find_similar_key(bucket: Dict[str, Any], new_value: str, value_of) -> Optional[str]:
        """Busca una key existente cuyo valor sea casi idéntico al nuevo (por contenido, no por key).

        La key es lo que el modelo nombra de forma inconsistente entre turnos
        (ej. "impresora_favorita" vs "impres-than-2" para el mismo hecho); el
        contenido es la señal más estable para detectar que es lo mismo.
        """
        new_norm = str(new_value).lower().strip()
        for existing_key, entry in bucket.items():
            existing_norm = str(value_of(entry)).lower().strip()
            ratio = difflib.SequenceMatcher(None, new_norm, existing_norm).ratio()
            if ratio >= _DUPLICATE_THRESHOLD:
                return existing_key
        return None

    def add_interaction(
        self,
        task: str,
        response: str,
        category: str = 'general',
        complexity: str = 'simple'
    ):
        """Registra una interacción en SQLite (con embedding para ranking semántico).

        Args:
            task: Tarea del usuario
            response: Respuesta del agente
            category: Categoría de la tarea
            complexity: Complejidad (simple/complex)
        """
        emb = self._embed(task)
        cur = self.db.execute(
            "INSERT INTO interactions (timestamp, task, response, category, complexity) VALUES (?,?,?,?,?)",
            (datetime.now().isoformat(), task, response, category, complexity)
        )
        if emb is not None:
            self.db.execute(
                "INSERT INTO interactions_vec(rowid, embedding) VALUES (?, ?)",
                (cur.lastrowid, serialize_float32(emb))
            )

        # Mantener solo las últimas N interacciones (mismo comportamiento de
        # siempre, ahora vía SQL en vez de recortar una lista en memoria)
        self.db.execute("""
            DELETE FROM interactions_vec WHERE rowid NOT IN (
                SELECT id FROM interactions ORDER BY timestamp DESC LIMIT ?)
        """, (self.max_interactions,))
        self.db.execute("""
            DELETE FROM interactions WHERE id NOT IN (
                SELECT id FROM interactions ORDER BY timestamp DESC LIMIT ?)
        """, (self.max_interactions,))
        self.db.commit()

    def add_learning(self, learning: str, category: str = 'general'):
        """Registra un aprendizaje en SQLite (con embedding para ranking semántico).

        Args:
            learning: Texto del aprendizaje
            category: Categoría del aprendizaje
        """
        new_norm = learning.lower().strip()
        for (existing_text,) in self.db.execute("SELECT text FROM learnings").fetchall():
            ratio = difflib.SequenceMatcher(None, new_norm, existing_text.lower().strip()).ratio()
            if ratio >= _DUPLICATE_THRESHOLD:
                logger.info(f"add_learning: duplicado (ratio={ratio:.2f}) de '{existing_text}', se ignora")
                return

        emb = self._embed(learning)
        cur = self.db.execute(
            "INSERT INTO learnings (timestamp, text, category) VALUES (?,?,?)",
            (datetime.now().isoformat(), learning, category)
        )
        if emb is not None:
            self.db.execute(
                "INSERT INTO learnings_vec(rowid, embedding) VALUES (?, ?)",
                (cur.lastrowid, serialize_float32(emb))
            )

        # Mantener solo los últimos N aprendizajes
        self.db.execute("""
            DELETE FROM learnings_vec WHERE rowid NOT IN (
                SELECT id FROM learnings ORDER BY timestamp DESC LIMIT ?)
        """, (self.max_learnings,))
        self.db.execute("""
            DELETE FROM learnings WHERE id NOT IN (
                SELECT id FROM learnings ORDER BY timestamp DESC LIMIT ?)
        """, (self.max_learnings,))
        self.db.commit()

    def set_preference(self, key: str, value: Any):
        """Establece una preferencia del usuario.

        Args:
            key: Nombre de la preferencia
            value: Valor de la preferencia
        """
        if isinstance(value, str) and self._is_circular(key, value):
            logger.warning(f"set_preference: hecho circular ignorado (key='{key}', value='{value}')")
            return

        target_key = key
        if isinstance(value, str):
            similar = self._find_similar_key(self.memory['preferences'], value, lambda e: e['value'])
            if similar:
                logger.info(f"set_preference: '{key}' es similar a '{similar}' existente, se actualiza esa key")
                target_key = similar

        self.memory['preferences'][target_key] = {
            'value': value,
            'updated_at': datetime.now().isoformat()
        }
        self._save()

    def add_device(self, name: str, info: Dict[str, Any]):
        """Registra un dispositivo.

        Args:
            name: Nombre del dispositivo
            info: Información del dispositivo
        """
        info_text = info.get('info', '') if isinstance(info, dict) else str(info)

        if isinstance(info_text, str) and self._is_circular(name, info_text):
            logger.warning(f"add_device: hecho circular ignorado (name='{name}', info='{info_text}')")
            return

        target_name = name
        similar = self._find_similar_key(
            self.memory['devices'], info_text,
            lambda e: e['info'].get('info', '') if isinstance(e['info'], dict) else str(e['info'])
        )
        if similar:
            logger.info(f"add_device: '{name}' es similar a '{similar}' existente, se actualiza esa key")
            target_name = similar

        self.memory['devices'][target_name] = {
            'info': info,
            'added_at': self.memory['devices'].get(target_name, {}).get('added_at', datetime.now().isoformat()),
            'updated_at': datetime.now().isoformat()
        }
        self._save()

    def add_procedure(self, key: str, steps: str):
        """Registra un procedimiento (secuencia de pasos para una tarea recurrente).

        A diferencia de add_learning(), nunca se evictúa por antigüedad/cantidad -
        si el usuario pidió explícitamente recordar un procedimiento, se mantiene
        siempre disponible en get_context().

        Args:
            key: Nombre corto del procedimiento (ej. "consultar_papelera_yazi")
            steps: Los pasos/comandos a recordar
        """
        if self._is_circular(key, steps):
            logger.warning(f"add_procedure: hecho circular ignorado (key='{key}', steps='{steps}')")
            return

        target_key = key
        similar = self._find_similar_key(self.memory['procedures'], steps, lambda e: e['steps'])
        if similar:
            logger.info(f"add_procedure: '{key}' es similar a '{similar}' existente, se actualiza esa key")
            target_key = similar

        self.memory['procedures'][target_key] = {
            'steps': steps,
            'updated_at': datetime.now().isoformat()
        }
        self._save()

    def get_devices(self) -> Dict[str, Any]:
        """Obtiene todos los dispositivos registrados.

        Returns:
            Diccionario de dispositivos
        """
        return {
            name: device['info']
            for name, device in self.memory['devices'].items()
        }

    def _semantic_search(
        self, table: str, text_col: str, query_embedding: Optional[List[float]], max_items: int
    ) -> List[tuple]:
        """Busca las entradas más relevantes a la query en la tabla dada (interactions/learnings).

        Si hay embedding de query disponible, usa similitud vectorial (sqlite-vec,
        ya ordenado por distancia). Si no (Ollama sin el modelo de embeddings),
        cae a las más recientes por timestamp.

        Returns:
            Lista de (category, texto) ordenados por relevancia/recencia
        """
        if query_embedding is None:
            return self.db.execute(
                f"SELECT category, {text_col} FROM {table} ORDER BY timestamp DESC LIMIT ?",
                (max_items,)
            ).fetchall()

        return self.db.execute(f"""
            SELECT t.category, t.{text_col}
            FROM {table}_vec v JOIN {table} t ON t.id = v.rowid
            WHERE v.embedding MATCH ? AND k = ?
            ORDER BY distance
        """, (serialize_float32(query_embedding), max_items)).fetchall()

    def get_context(self, query: str = "", max_items: int = 5) -> str:
        """Obtiene contexto relevante para el LLM.

        Args:
            query: Consulta para filtrar contexto relevante
            max_items: Máximo de items a incluir

        Returns:
            Contexto formateado para el LLM
        """
        context_parts = []

        # Agregar dispositivos
        devices = self.get_devices()
        if devices:
            context_parts.append("Dispositivos registrados:")
            for name, info in devices.items():
                context_parts.append(f"  - {name}: {info}")

        # Agregar preferencias
        preferences = self.memory.get('preferences', {})
        if preferences:
            context_parts.append("\nPreferencias del usuario:")
            for key, pref in preferences.items():
                context_parts.append(f"  - {key}: {pref['value']}")

        # Agregar procedimientos - siempre completos, nunca filtrados por
        # relevancia ni recortados por cantidad: si se pidió recordar un
        # procedimiento, tiene que aparecer siempre, no depender de que la
        # pregunta actual comparta significado con la original.
        procedures = self.memory.get('procedures', {})
        if procedures:
            context_parts.append("\nProcedimientos guardados:")
            for key, proc in procedures.items():
                context_parts.append(f"  - {key}: {proc['steps']}")

        # Embedding de la query calculado una sola vez y reutilizado para
        # interactions y learnings (antes se hubiera recomputado dos veces)
        query_embedding = self._embed(query) if query.strip() else None

        relevant_interactions = self._semantic_search('interactions', 'task', query_embedding, max_items)
        if relevant_interactions:
            context_parts.append("\nInteracciones recientes:")
            for category, task in relevant_interactions:
                context_parts.append(f"  - [{category}] {task}")

        relevant_learnings = self._semantic_search('learnings', 'text', query_embedding, max_items)
        if relevant_learnings:
            context_parts.append("\nAprendizajes:")
            for _category, text in relevant_learnings:
                context_parts.append(f"  - {text}")

        context = "\n".join(context_parts) if context_parts else "Sin contexto previo."

        # Aviso barato (sin recortar nada): procedures/preferences no tienen
        # tope, así que en teoría podrían crecer hasta competir de verdad por
        # espacio con las tools de OpenCode en la ventana de contexto.
        estimated_tokens = len(context) // 4
        if estimated_tokens > _CONTEXT_TOKEN_WARNING:
            logger.warning(
                f"get_context: contexto de memoria ~{estimated_tokens} tokens estimados "
                f"(umbral {_CONTEXT_TOKEN_WARNING}) - considerar revisar el crecimiento"
            )

        return context

    def get_stats(self) -> Dict[str, Any]:
        """Obtiene estadísticas de la memoria.

        Returns:
            Diccionario con estadísticas
        """
        interactions_count = self.db.execute("SELECT COUNT(*) FROM interactions").fetchone()[0]
        learnings_count = self.db.execute("SELECT COUNT(*) FROM learnings").fetchone()[0]
        return {
            'interactions': interactions_count,
            'learnings': learnings_count,
            'preferences': len(self.memory.get('preferences', {})),
            'devices': len(self.memory.get('devices', {})),
            'configs': len(self.memory.get('configs', {})),
            'procedures': len(self.memory.get('procedures', {})),
            'created_at': self.memory.get('created_at'),
            'updated_at': self.memory.get('updated_at')
        }
