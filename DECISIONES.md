# Disruption Companion — Tabla de decisiones

Base del README de ingeniería. Cada fila es un supuesto tomado sin poder consultar al equipo: se indica por qué, y qué pasa si resulta incorrecto.

**Alcance:** las respuestas de las tools del enunciado son *ejemplos representativos*, no el sistema completo de la aerolínea. Por eso la solución no se diseña a la medida del caso ABC123:
- Los umbrales de negocio viven en configuración (`companion/config.py`), no dentro de la lógica.
- Las condiciones de las políticas se leen e interpretan desde los datos (no se programa "R3" o "R5" a mano), con un evaluador acotado y seguro.
- Todo lo desconocido (tipo de evento, fuente, estado, condición de política o tipo de opción no soportado) **no se adivina**: se descarta con motivo registrado o se deriva a una persona.
- Habrá más decisiones a futuro (otros escenarios: cancelaciones, desvíos, grupos grandes). Esta versión deja explícito dónde se agregan.

**Criterio general:** *¿qué pasa si me equivoco, y se puede deshacer?*
- Informar un dato verificado → automático.
- Recomendar una opción → automático solo si todo está claro.
- Cambiar una reserva o dar dinero → con controles o con aprobación humana.
- Datos contradictorios o faltantes → no adivinar: persona.

## Decisiones de producto

| # | Pregunta | Decisión | Por qué | Si me equivoco / cómo se cambia |
|---|---|---|---|---|
| 1 | ¿Qué es una modificación relevante? | Cancelación, conexión perdida o atraso ≥ 60 min. Cambio de puerta o atraso menor = solo informativo. | Al pasajero le importa la consecuencia, no el atraso en sí. En el caso base el atraso (160 min) no activa R1, pero la conexión perdida sí activa R3. | Umbral configurable (`RELEVANT_DELAY_MIN = 60`). Validar con PM / Operaciones. |
| 2 | ¿Qué hago si las fuentes se contradicen? | Descarto fuentes degradadas y datos de más de 60 min. Entre las restantes: OPS_CORE > AIRPORT_FEED > LEGACY_MIRROR. Si dos fuentes sanas se contradicen → persona. | Gana la fuente más oficial y reciente. El propio sistema marca LEGACY_MIRROR como degradado. | Jerarquía y antigüedad máxima configurables. Validar con el Tech Lead. |
| 3 | ¿Cuánto tiempo mínimo necesita una conexión? | 60 minutos. | Valor conservador: conexión internacional con un menor. Prefiero avisar de más que decir "alcanzas" cuando no alcanza. | Configurable (`MIN_CONNECTION_MIN = 60`). Idealmente, un valor por aeropuerto. |
| 4 | Viaja un menor (R5): ¿qué hace el sistema? | Informa lo ocurrido y recomienda O1, pero **no ejecuta** el cambio: crea un caso humano para que un ejecutivo (persona) apruebe. | Informar es reversible; cambiar una reserva no. La regla pide aprobación antes de actuar, y el pasajero no queda sin respuesta. | Si el negocio prefiere velocidad, se puede permitir la ejecución automática y dejar la aprobación posterior. |
| 5 | El derecho es "sin costo", pero una opción cobra diferencia. | Se descartan las opciones con cobro. | Cobrarle a un pasajero afectado por la aerolínea genera reclamos. (O2 además cae por tener 1 asiento para 2 pasajeros.) | Validar con PM si "sin costo" incluye la diferencia de tarifa. |
| 6 | O1 obliga a pasar la noche en Lima: ¿hotel? | No se le promete nada al pasajero. Se anota "posible necesidad de alojamiento" en el caso humano. | Nunca comunicar un beneficio que no esté respaldado por una regla versionada. | El ejecutivo decide. Pregunta abierta para PM / Legal. |
| 7 | ¿Se ofrece el reembolso (O3)? | No automáticamente. Si el pasajero lo pide → caso humano. | Tarifa no reembolsable, confianza LOW y política (POL-REFUND) no verificada. | Consultar POL-REFUND en una siguiente versión. |
| 8 | El cambio de vuelo responde 503 (resultado indeterminado). | Reintento acotado con la **misma** `idempotency_key` (un 409 = ya existía = éxito). Si sigue fallando → caso humano, y al pasajero nunca se le dice "confirmado". | Una clave nueva podría crear dos cambios de vuelo. Una falla pasajera no debería generar un caso humano. | Número de reintentos y espera configurables. |

## Supuestos técnicos (forzados por los datos)

| Supuesto | Por qué |
|---|---|
| Llegada nueva = llegada programada + `delay_minutes` (17:55 + 160 min = 20:35). | Los datos no traen la llegada real. Las dos horas que se comparan son hora local de LIM. |
| Antes de ejecutar, se vuelven a consultar las opciones si se venció `ttl_seconds` (120 s). | Los asientos pueden agotarse. |
| Las opciones deben tener asientos ≥ pasajeros, y un menor no se separa de su adulto. | Por eso se descarta O2 (1 asiento para 2). |
| Ninguna notificación sale sin `policy_ref` y sin datos verificados. | Es lo que exige `notify_passenger` (422 si falta). |
| Email, teléfono y documento nunca se envían a un modelo de IA ni aparecen en mensajes o casos; se referencian por `passenger_id`. | Mínimo privilegio y protección de datos personales. |
| Falta `change_penalty_amount`: se registra, pero no bloquea, porque aplica cambio sin costo. | Los datos parciales no deben botar el flujo. |

## Resultado esperado del caso base (ABC123)

- **Qué pasó:** S1 (LA500) atrasado 160 min según OPS_CORE. El evento "ON_TIME" de LEGACY_MIRROR se descarta (degradado y antiguo). Puerta nueva: 24.
- **Consecuencia:** llegada estimada a LIM 20:35; S2 sale 19:05 → **conexión perdida** (modificación relevante).
- **Derechos:** R3 → cambio sin costo (POL-DELAY-2026-03). R5 → atención prioritaria, requiere aprobación humana.
- **Opciones:** O1 recomendada. O2 descartada (cobro + 1 asiento). O3 no se ofrece.
- **Siguiente paso:** informar al pasajero + crear caso humano con O1 pre-seleccionada. No se ejecuta el cambio sin aprobación.

## Preguntas abiertas (próximos pasos)

- ¿Existe una jerarquía oficial de fuentes y una antigüedad máxima aceptada? → Tech Lead
- ¿"Sin costo" incluye la diferencia de tarifa? → PM
- ¿Corresponde alojamiento en una conexión perdida con pernocte? → PM / Legal
- ¿Tiempo mínimo de conexión oficial por aeropuerto? → Operaciones
- ¿Cómo medimos el éxito? (contactos evitados al call center, reclamos, tiempo hasta resolución) → PM
