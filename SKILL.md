---
name: memory-engine
description: Gestión de memoria de largo plazo para agentes pi 24/7 con taxonomía de ciencia cognitiva (semántica/episódica/procedimental + brief de memoria de trabajo). Usar en apertura (context), durante (capture), y en cierres de sesión (capture + distill), y antes de fiarte de una regla (audit).
---

# memory-engine (skill pi)

El CLI vive en el repo `pi-memory-engine` (`memory.py`, stdlib, un fichero,
vendable). Este skill define CUÁNDO se usa. Raíz de memoria por defecto:
`memory/` dentro del repo donde trabajes.

## Los cuatro tipos (ciencia cognitiva → ficheros)

| tipo | fichero | pregunta |
|------|---------|----------|
| semántica | `memory/semantic/MEMORY.md` | ¿qué sé? (hechos curados con provenance) |
| episódica | `memory/episodic/YYYY-MM-DD.md` | ¿qué pasó? (eventos con evidence pointer) |
| procedimental | `memory/procedural/rules/*.md` | ¿cómo lo hago? (reglas con evidence) |
| memoria de trabajo | `python memory.py context` | brief generado on demand para el system prompt |

## Ritual (cuándo correr cada comando)

1. **Apertura de sesión / arranque de worker:** `python memory.py context --budget 400`
   → pega el brief en el prompt. Es la memoria de trabajo del agente.
2. **Durante:** cuando pase algo con evidencia (un fix, un fallo, una decisión),
   `capture --kind event --text ... --evidence <ruta>`. Sin evidence pointer =
   anécdota (audit la marca).
3. **Cierre de sesión:** capture de lecciones (`--kind lesson`) y hechos nuevos
   (`--kind fact`), luego `distill --days 7` → crea drafts propuestos.
4. **Promoción con gate:** solo humano o PI verifica: `promote <id> --to
   semantic|procedural`. UN AGENTE NO SE PROMUEVE REGLAS A SÍ MISMO sin gate
   (deriva). `verify <id>` para aprobar un draft sin promover aún.
5. **Antes de fiarte de la memoria:** `audit` → reglas sin evidencia, drafts
   viejos, hechos semánticos sin reconfirmar 30 días.

## Reglas duras

- Toda entrada lleva `--evidence <ruta-o-comando>`; si no existe, dilo en el texto.
- Prohibido editar los ficheros de memoria a mano saltándose capture/distill:
  el git diff debe contar la misma historia que los comandos.
- `context` es de SOLO LECTURA: el brief no se escribe de vuelta a ningún store.
