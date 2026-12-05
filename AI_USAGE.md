# AI Usage & Decision Note

> Las partes marcadas con **[COMPLETAR]** solo puedo escribirlas yo (el candidato): reflejan mi revisión personal y no deben rellenarse con IA.

## Herramientas de IA utilizadas y para qué

| Herramienta | Uso |
|---|---|
| Claude Code (Claude Opus, app de escritorio) | Interpretar el enunciado; proponer opciones para cada ambigüedad; escribir el código, los tests y los borradores de estos documentos |
| [COMPLETAR: otras, si usé] | |

No se usó IA en runtime: el producto es determinístico (justificación en README §3).

## Cómo dirigí el proceso

1. **Entender antes de construir.** Pedí una explicación del enunciado. La IA intentó empezar a programar de inmediato; **la detuve** porque todavía no entendía el problema. Recorrimos los datos de ejemplo paso a paso.
2. **Corregí la interpretación de la IA.** La IA leyó la sección 4 como "preguntas para hacerle al equipo". Le aclaré que no hay a quién preguntar antes de entregar: hay que **decidir, justificar y documentar**. Así surgió el método pregunta → decisión → por qué → configurable.
3. **Tomé las 8 decisiones** de producto en un cuestionario (DECISIONES.md). Para cada una la IA propuso 2–3 alternativas con sus trade-offs. **Elegí la opción que la IA marcó como recomendada en las 8**, después de revisar cada trade-off. [COMPLETAR: en cuál dudé y por qué la mantuve o cambié.]
4. **Corregí el alcance.** Aclaré que los ejemplos del enunciado no son el sistema completo de la aerolínea. Eso cambió el diseño: reglas interpretadas desde la política (no R1..R5 a mano), umbrales en configuración y "lo desconocido va a persona".
5. **Generación y verificación.** La IA escribió el código y los tests a partir de esas decisiones; cada test referencia la decisión que prueba.

## Outputs aceptados, rechazados o modificados

| Output | Qué pasó | Cómo lo validé |
|---|---|---|
| Inicio inmediato de la implementación | **Rechazado**: la detuve hasta entender el problema | — |
| Lectura de la sección 4 como "preguntar a stakeholders" | **Corregido** por mí (ver punto 2) | Releyendo el enunciado: entrega sin interacción previa |
| Diseño inicial atado al caso ABC123 | **Modificado** por mi aclaración de alcance | Tests de variación (`test_variations.py`) |
| Primera ejecución del CLI | Falló por la codificación de la consola de Windows; se corrigió | Re-ejecución |
| Test de privacidad de la evidencia humana | **Reforzado**: solo buscaba la palabra "email"; ahora revisa todos los valores sensibles | `test_actions.py` |
| Motor, acciones y 30 tests | Aceptados tras revisión | Tests pasan + demo contrastada contra el análisis manual del caso |
| [COMPLETAR: lo que cambié al revisar el código yo mismo] | | |

**Cómo detecto un output incorrecto de la IA:** el resultado esperado del caso base se fijó *antes* del código (DECISIONES.md); el código tuvo que reproducirlo, no definirlo. Cada decisión tiene un test que la representa.

## Decisiones que tomé personalmente

- Track Backend en Python, motor sin IA en runtime.
- Las 8 decisiones de producto (relevancia, fuentes, conexión mínima, menores, cobros, alojamiento, reembolso, falla 503).
- Que el diseño no dependa de los ejemplos (alcance general, desconocido → persona).
- [COMPLETAR]

## Qué información nunca entregaría a un modelo

- **Datos personales:** nombre, email, teléfono, documento de identidad, tier de fidelización. A un modelo solo le llegarían `passenger_id`, tipo y edad (como hace `privacy.py`).
- **Credenciales, tokens y claves** de las tools.
- **La capacidad de ejecutar escrituras:** ningún modelo puede llamar a `create_rebooking_request`, `create_human_case` ni `notify_passenger`. Solo el código con guardas.
- **Decisiones de elegibilidad o montos:** un modelo puede redactar, pero no decidir qué le corresponde al pasajero.
- **Información interna no necesaria** para la tarea: reglas de pricing, datos de otros pasajeros, logs completos.
