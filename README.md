# Disruption Companion — README de ingeniería

> Caso A · Track Backend. Ejecución, tests y diseño de la capa complementaria: [EVIDENCIA.md](EVIDENCIA.md). Supuestos en detalle: [DECISIONES.md](DECISIONES.md). Uso de IA: [AI_USAGE.md](AI_USAGE.md).
>
> **Sobre la API:** no hay una API desplegada. El enunciado indica que no se espera despliegue, y el track Backend admite un "servicio o función invocable": el slice es la función `assess()` más un CLI, que se ejecutan localmente en segundos (`python -m companion`, sin dependencias). El contrato HTTP que expondría está especificado en EVIDENCIA.md.

## 1. Problema y outcome esperado

El pasajero con un vuelo modificado necesita saber **qué pasó, qué le corresponde y qué hacer**, sin información no verificada ni acciones de alto impacto sin control. El desafío real es **decidir con datos imperfectos**: parciales, contradictorios entre fuentes, que vencen (TTL de 120 s) y con consecuencias implícitas (nadie dice "perdió la conexión").

**Caso base (ABC123):** el atraso de 160 min no activa R1 (≥ 180), pero hace perder la conexión en Lima (llega 20:35, S2 sale 19:05). Corresponde cambio sin costo (R3) y, por viajar un menor, aprobación humana (R5). Se recomienda O1, se descartan O2 (1 asiento, cobra) y O3 (reembolso no verificable), y se crea un caso humano con O1 precargada.

**Métricas:** disrupciones resueltas sin llamar al call center; recomendaciones corregidas por ejecutivos (proxy de error); tiempo hasta la resolución; casos humanos por motivo.

## 2. Supuestos y alcance

Los ejemplos del enunciado son representativos, no el sistema completo. Por eso las reglas se **leen desde la política**, los umbrales viven en `config.py` y **lo desconocido va a una persona**. Supuestos clave: relevante = cancelación, conexión perdida o atraso ≥ 60 min; conexión mínima de 60 min; jerarquía OPS_CORE > AIRPORT_FEED > LEGACY_MIRROR, descartando fuentes degradadas y eventos de más de 60 min; llegada = programada + atraso.

**Implementado:** motor de decisión, acciones controladas, mocks con los contratos del enunciado, 30 tests y un CLI. **Fuera de alcance:** UI y servicio HTTP (especificados), persistencia, políticas distintas de `DELAY` e IA en runtime (diseñada).

## 3. Decisiones y alternativas descartadas

| Decisión | Descartado | Por qué |
|---|---|---|
| Motor determinístico, sin IA para decidir | LLM que decida | Las reglas existen y están versionadas. Un LLM puede inventar derechos, no es reproducible, suma costo y latencia, y exigiría enviarle datos personales |
| Evaluador acotado de condiciones de política | Ifs fijos por regla; `eval()` | Los ifs fijos se rompen con la próxima versión; `eval` es inseguro. Lo no soportado → persona |
| Fuentes sanas en estados distintos → persona; mismo estado con distinto detalle → jerarquía | La más reciente gana; toda diferencia → persona | Lo reciente no es necesariamente confiable; derivar todo saturaría la cola por un sistema ya degradado |
| Recomendar ≠ ejecutar (con R5 se informa, no se reacomoda) | Todo a persona; ejecutar y aprobar después | Informar es reversible; cambiar una reserva no |
| Clave de idempotencia determinística; reintento con la misma clave; 409 = éxito | Clave nueva por intento; sin reintentos | Tras un 503 indeterminado, una clave nueva puede duplicar el cambio |

## 4. Clasificación de pasos

| Paso | Clasificación | Riesgo | Control / fallback |
|---|---|---|---|
| Leer reserva, eventos, política y opciones | Determinístico | Datos parciales o tool caída | Validación; falla → persona |
| Elegir a qué fuente creer | Determinístico | Fuente equivocada | Descartes con motivo; conflicto → persona, sin comunicar |
| Deducir el impacto y evaluar derechos | Determinístico | Llegada estimada; condición nueva | Supuesto registrado; regla no soportada → persona |
| Filtrar opciones | Determinístico | Opción vencida o inválida | Motivo por descarte; TTL antes de ejecutar |
| Entender texto libre / redactar el mensaje | AI-assisted (diseño) | Malinterpretar o prometer de más | Esquema JSON, sin datos personales, validador de hechos → plantilla |
| Reacomodar | Human-controlled (con R5) o lo acepta el pasajero | Duplicado o resultado indeterminado | Guardas, idempotencia, `UNKNOWN` → persona |
| Compensación, reembolso, alojamiento | Human | Pago indebido | Caso con evidencia redactada |
| Agente de IA autónomo | No usado | Costo y variabilidad sin beneficio | Ningún modelo accede a tools de escritura |

## 5. Riesgos y próximos pasos

- **Llegada estimada:** si el vuelo recupera tiempo, se podría declarar una conexión perdida falsa → usar el ETA real.
- **Umbrales sin validar:** → validar con PM y Operaciones, y recalibrar con los casos humanos por motivo.
- **Eventos masivos:** R5 puede saturar la cola humana → priorizar por SLA y agrupar por vuelo.
- **Siguiente iteración:** política `CANCELLATION`, servicio HTTP, persistir el `Assessment` como auditoría, capa de intención con LLM.

## 6. Validación

30 tests (`python -m unittest`) que cubren las 8 decisiones, variaciones que prueban que el motor no depende de ABC123, contratos de error (409, 503, 422) y privacidad (ningún dato sensible en mensajes ni casos). La demo (`python -m companion`) se contrastó contra el resultado esperado, que se fijó en DECISIONES.md **antes** de programar.
