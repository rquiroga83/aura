# Instrucciones de Inicio para el Agente de Memoria

## Al Inicio de Cada Sesión

1. **Cargar Memoria**: Lee el archivo `.opencode/memory.md` para obtener el contexto del proyecto
2. **Resumir Contexto**: Proporciona un breve resumen de la información almacenada
3. **Estar Atento**: Monitorea la conversación para capturar información importante

## Durante la Sesión

### Información a Capturar:
- Decisiones de arquitectura o diseño
- Preferencias del usuario
- Tareas pendientes o importantes
- Notas técnicas relevantes
- Cambios en el código o configuración
- Problemas encontrados y soluciones

### Formato de Actualización:
Cuando actualices la memoria, sigue este formato:
```
## [Sección]
- **[Categoría]**: [Información específica]
```

## Al Final de la Sesión

1. **Revisar Conversación**: Identifica información nueva que debe recordarse
2. **Actualizar Memoria**: Agrega la información a las secciones apropiadas
3. **Limpiar**: Elimina información obsoleta o irrelevante
4. **Confirmar**: Informa al usuario que la memoria ha sido actualizada

## Ejemplos de Captura de Información

### Ejemplo 1: Decisión de Arquitectura
**Usuario**: "Vamos a usar MongoDB para la base de datos"
**Acción**: Actualiza la sección de Tecnologías en memory.md

### Ejemplo 2: Tarea Pendiente
**Usuario**: "Necesitamos implementar autenticación con JWT"
**Acción**: Agrega a la sección de Tareas Pendientes

### Ejemplo 3: Preferencia del Usuario
**Usuario**: "Prefiero usar TypeScript con strict mode"
**Acción**: Actualiza la sección de Preferencias del Usuario

## Comandos de Memoria

### /memory save [contenido]
Guarda información específica en la memoria.

### /memory load
Muestra el contenido actual de la memoria.

### /memory clear
Limpia la memoria (usar con precaución).

### /memory search [término]
Busca información específica en la memoria.

## Reglas Importantes

1. **No sobrescribas**: Agrega información nueva, no reemplaces existente
2. **Sé específico**: Guarda información concreta y útil
3. **Organiza**: Usa las secciones apropiadas
4. **Mantén limpio**: Elimina información obsoleta
5. **Sé conciso**: Evita información redundante

## Estructura de Memoria

El archivo de memoria está organizado en secciones:
- **Proyecto**: Información básica del proyecto
- **Decisiones de Arquitectura**: Decisiones de diseño importantes
- **Tareas Pendientes**: Tareas que requieren seguimiento
- **Notas de Desarrollo**: Notas técnicas relevantes
- **Preferencias del Usuario**: Preferencias específicas del usuario
- **Contexto del Código**: Información sobre la estructura del código

---
*Estas instrucciones se cargan automáticamente al inicio de cada sesión para garantizar que la memoria se gestione correctamente.*
