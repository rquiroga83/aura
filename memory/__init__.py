# Memoria persistente en JSON (MemoryManager): interacciones y aprendizajes
# recientes (con tope, se van descartando), preferencias/dispositivos/
# procedimientos permanentes (sin tope, siempre presentes en get_context()).
# Retrieval por recencia + solapamiento de palabras para lo que tiene tope;
# deduplicación por similitud de contenido (difflib) para lo permanente, para
# no fragmentar el mismo hecho bajo distintas keys. Sin grafo ni embeddings -
# no hace falta a esta escala.
