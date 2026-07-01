---
name: memory
description: Gestiona la memoria persistente del proyecto. Usa este skill para recordar y recuperar contexto entre sesiones de opencode.
---

# Skill de Memoria

Este skill gestiona la memoria persistente del proyecto Aura, permitiendo recordar contexto importante entre sesiones de opencode.

## Funcionalidades

### Cargar Memoria
Al inicio de cada sesión, el sistema carga automáticamente el contenido de `.opencode/memory.md`.

### Actualizar Memoria
Cuando el usuario menciona información importante que debe recordarse:

1. Lee el archivo `.opencode/memory.md`
2. Actualiza la sección correspondiente
3. Guarda los cambios

### Ejemplos de Uso

#### Guardar Información
```
Usuario: "Recuerda que estamos usando PostgreSQL como base de datos"
Sistema: Actualiza la sección de Tecnologías en memory.md
```

#### Recuperar Información
```
Usuario: "¿Qué base de datos usamos?"
Sistema: Consulta memory.md y responde "PostgreSQL"
```

#### Listar Tareas Pendientes
```
Usuario: "¿Qué tareas tenemos pendientes?"
Sistema: Lee la sección de Tareas Pendientes de memory.md
```

## Estructura del Archivo de Memoria

El archivo `.opencode/memory.md` está organizado en secciones:

- **Proyecto**: Información básica del proyecto
- **Decisiones de Arquitectura**: Decisiones de diseño importantes
- **Tareas Pendientes**: Tareas que requieren seguimiento
- **Notas de Desarrollo**: Notas técnicas relevantes
- **Preferencias del Usuario**: Preferencias específicas del usuario
- **Contexto del Código**: Información sobre la estructura del código

## Comandos Disponibles

### /memory save [contenido]
Guarda información en la memoria persistente.

### /memory load
Carga y muestra el contenido actual de la memoria.

### /memory clear
Limpia la memoria (usar con precaución).

### /memory search [término]
Busca información específica en la memoria.

## Mejores Prácticas

1. **Sé específico**: Guarda información concreta y útil
2. **Organiza por secciones**: Usa las secciones apropiadas
3. **Mantén actualizado**: Elimina información obsoleta
4. **Sé conciso**: Evita información redundante

## Notas Importantes

- La memoria se carga automáticamente al inicio de cada sesión
- Los cambios en la memoria persisten entre sesiones
- La memoria está disponible para todos los agentes del proyecto
- El archivo de memoria debe mantenerse en `.opencode/memory.md`

---
*Este skill se activa automáticamente cuando el usuario menciona recordar o recuperar información del proyecto.*
