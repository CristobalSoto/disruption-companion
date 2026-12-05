# Entregable 1 — Evidencia técnica

## Track elegido: Backend / Integración

**Por qué:** el núcleo del problema es decidir qué le corresponde al pasajero a partir de datos parciales, contradictorios y versionados. Ahí está el riesgo (costo, reclamos, incumplir una política), y este track es el que permite demostrar las decisiones con tests. La pantalla tiene menos incertidumbre: si el backend entrega un contrato claro, la UI es una proyección de ese contrato (ver más abajo).

## Cómo ejecutarlo

Requiere solo Python 3.11+. Sin dependencias externas.

```powershell
cd disruption-companion
python -m unittest -v        # 30 tests
python -m companion          # demo del caso ABC123, legible
python -m companion --json   # el Assessment completo (lo que consumiría la UI o el ejecutivo)
```

## Alcance implementado

| Pieza | Archivo | Qué hace |
|---|---|---|
| Contratos + mocks | `companion/tools.py` | `Tools` (Protocol) con las 7 tools del enunciado; `MockTools` respeta sus respuestas (201/409/503/422) y registra cada llamada |
| Reconciliación de fuentes | `companion/events.py` | Descarta eventos degradados, antiguos, sin timestamp o de fuente desconocida (con motivo). Detecta conflictos entre fuentes sanas |
| Evaluador de políticas | `companion/conditions.py` | Interpreta `hecho OP literal`, `hecho` y `AND` con lógica de tres valores. Sin `eval`. Lo no soportado → persona |
| Motor de decisión | `companion/engine.py` | `assess(booking_id, tools)` → `Assessment`: estado del viaje, conexiones, hechos, derechos, opciones válidas/descartadas, siguiente paso, mensaje y notas para el ejecutivo |
| Acciones controladas | `companion/actions.py` | `request_rebooking` (guardas + idempotencia + reintento acotado), `escalate`, `send_notification` |
| Privacidad | `companion/privacy.py` | Solo `passenger_id`, `type` y `age` salen del motor |
| Configuración | `companion/config.py` | Umbrales de negocio (decisiones 1, 2, 3 y 8) |

## Tests disponibles (30)

| Archivo | Qué verifica |
|---|---|
| `test_base_case.py` | Caso ABC123: LEGACY_MIRROR descartado, conexión perdida (llegada 20:35, −90 min), derechos R3+R5, O1 recomendada, O2/O3 descartadas con motivo, aprobación humana por el menor, pernocte anotado para el ejecutivo pero no prometido, mensaje con `policy_ref` y sin datos personales |
| `test_variations.py` | Conflicto entre fuentes sanas → no se comunica nada; mismo estado con distinto detalle → manda la jerarquía; evento desconocido → persona; atraso chico que mantiene la conexión → informativo; atraso bajo el umbral que igual hace perder la conexión → disrupción; solo adultos → oferta automática; sin opción válida, regla no soportada o política reemplazada → persona; tools caídas |
| `test_conditions.py` | Comparaciones, lógica de tres valores, rechazo de `OR` e intentos de inyección |
| `test_actions.py` | Rebooking bloqueado sin aprobación; opción descartada no ejecutable; TTL vencido; 503 seguido de 409 con la **misma** clave = éxito; 503 persistente = `UNKNOWN` + caso humano sin datos personales y sin notificar; notificación bloqueada si no hay verificación |

## Limitaciones conocidas

- **Llegada estimada:** llegada programada + `delay_minutes`. No hay llegada real ni conversión de zonas horarias (se comparan horas locales del mismo aeropuerto).
- **Solo existe la política `DELAY`** en los datos. Una cancelación consulta `CANCELLATION`; al no existir, el caso va a persona.
- **Las políticas solo se evalúan si hay disrupción.** Un cambio informativo con un menor no genera un caso humano (decisión deliberada: evitar inundar la cola).
- **Los mensajes informativos sin `policy_ref` no se envían como push** (el contrato devolvería 422); se muestran en la app.
- **Se reacomoda al grupo completo**; no hay reacomodo parcial por pasajero.
- `compensation_requested` llega como parámetro; en el diseño lo detecta la capa de intención (ver abajo).
- El `Assessment` es el registro auditable, pero no se persiste. En producción se guardaría con la versión de la política y los `event_id` usados.
- Es una función invocable más un CLI, no un servicio HTTP desplegado.

---

## Capa complementaria (no implementada): lo que vería el pasajero

### Contrato que expondría el backend

```
GET  /v1/bookings/{booking_id}/disruption
     Auth: token del pasajero con scope = ese booking_id (mínimo privilegio)
     200 → { trip_status, next_step, message: {text, policy_ref}, segments[],
             recommended_option: {option_id, flight_number, date, departure} | null,
             options_expire_at, human_case: {case_id, sla_minutes} | null }
     (Nunca expone discarded_events, operator_notes ni datos de otros pasajeros.)

POST /v1/bookings/{booking_id}/rebooking   { option_id }
     Header: Idempotency-Key = la generada por el backend para esa opción
     202 → { request_id, status: PENDING_CONFIRMATION }
     403 → { error: APPROVAL_REQUIRED }      (next_step = HUMAN_APPROVAL_REQUIRED)
     409 → { error: OPTION_NOT_VALID }
     410 → { error: OPTIONS_EXPIRED }        (la UI re-consulta GET)
     202 + { status: UNDER_REVIEW }          (resultado indeterminado → caso humano)
```

### Pantalla por estado (`next_step`)

```
┌──────────────────────────────────────────────┐
│ ⚠ Tu viaje cambió                            │
│ LA500 SCL→LIM  · Atrasado 160 min            │
│   Nueva salida 17:10 · Puerta 24             │
│ LA2410 LIM→MEX · ✖ No alcanzarás conexión    │
├──────────────────────────────────────────────┤
│ Tienes derecho a: cambio sin costo           │
│ (Política POL-DELAY-2026-03)                 │
│                                              │
│ Opción recomendada                           │
│ LA2412 LIM→MEX · 16-09 · 08:15 · $0          │
│                                              │
│ [AUTO_OFFER]  → botón "Aceptar este vuelo"   │
│ [HUMAN_APPROVAL_REQUIRED] → "Un ejecutivo    │
│   confirmará tu cambio (≈45 min). No         │
│   necesitas llamar."  Sin botón de aceptar.  │
│ [HUMAN_REVIEW] → "Estamos revisando tu caso" │
│ [UNVERIFIED]  → "Estamos verificando el      │
│   estado de tu vuelo" (sin afirmar nada)     │
└──────────────────────────────────────────────┘
```

Validaciones de la UI: ocultar el botón de aceptar si la opción venció (`options_expire_at`), mostrar solo textos que vienen del backend (la UI no calcula derechos) y no mostrar "confirmado" hasta recibir `request_id`.

---

## Diseño: consulta ambigua o compleja

**Ejemplo:** *"Mi vuelo se atrasó. ¿Llego a México para una reunión mañana a las 10? Si no, quiero que me devuelvan la plata y que me paguen el hotel."*

| Paso | Qué hace | Tipo | Contexto que recibe | Control / fallback |
|---|---|---|---|---|
| 1. Identificar al pasajero | Booking desde la sesión autenticada | Determinístico | Token | Nunca se toma el booking desde el texto libre |
| 2. Entender la intención | Extrae `{intents: [ARRIVAL_CHECK, REFUND_REQUEST, ACCOMMODATION], arrive_by: "mañana 10:00"}` | **AI-assisted** (LLM) | Solo el texto del pasajero, sin datos de la reserva | Salida validada contra un esquema JSON. Intención desconocida o poco clara → pregunta de aclaración o persona |
| 3. Recuperar contexto | `assess()`: reserva, eventos, política, opciones | Determinístico | Tools de lectura | Fuentes caídas o contradictorias → `UNVERIFIED` |
| 4. Decidir | Derechos y opciones. Reembolso → `REFUND_REQUIRES_HUMAN`. "Me paguen" → `compensation_requested=true` → R4 requiere aprobación. Hotel → no está en la política | Determinístico | Hechos + política versionada | Lo que no tiene regla no se promete |
| 5. Responder "¿llego a las 10?" | O1 sale 08:15; la llegada no viene en los datos → no se afirma | Determinístico | `Assessment` | Sin dato, no hay respuesta inventada: "sale a las 08:15; un ejecutivo te confirmará la hora de llegada" |
| 6. Redactar la respuesta | Texto natural a partir de los hechos verificados | **AI-assisted** (LLM) | Solo el `Assessment` redactado (sin nombre, email, documento) | Validador posterior: cada vuelo, hora, monto y política del texto debe existir en el `Assessment`; prohibido prometer hotel, reembolso o dinero sin derecho. Si falla → plantilla determinística |
| 7. Escalar | Reembolso, compensación, hotel y menor | **Humano** | Evidencia redactada (`build_evidence`) | El caso llega con la recomendación precargada para aprobar en un clic |

**¿Por qué no un agente de IA autónomo con las tools?** El orden de los pasos es siempre el mismo, así que un pipeline fijo basta. Un agente de IA agregaría latencia, costo y variabilidad sin decidir nada mejor. Las tools de escritura **nunca** se exponen a un modelo: solo `actions.py`, con sus guardas, puede llamarlas. Donde sí vería valor agentic a futuro: **asistir al ejecutivo** (resumir el caso, buscar alternativas fuera de las opciones candidatas), siempre con un humano aprobando.
