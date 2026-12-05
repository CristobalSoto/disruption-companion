"""Motor de decisión determinístico: reserva + eventos + políticas + opciones → Assessment.

No ejecuta acciones: solo decide. Las acciones (con sus controles) viven en actions.py.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum

from .conditions import UnsupportedCondition, evaluate
from .config import DEFAULT_CONFIG, Config
from .events import parse_ts, reconcile
from .privacy import redact_passengers
from .tools import ToolError, Tools


class TripStatus(StrEnum):
    DISRUPTED = "DISRUPTED"          # modificación relevante (decisión 1)
    INFORMATIONAL = "INFORMATIONAL"  # cambio menor: puerta, atraso bajo el umbral
    NO_CHANGE = "NO_CHANGE"
    UNVERIFIED = "UNVERIFIED"        # no se puede afirmar qué pasó → no se comunica nada como hecho


class NextStep(StrEnum):
    AUTO_OFFER = "AUTO_OFFER"                            # el pasajero puede aceptar la opción
    HUMAN_APPROVAL_REQUIRED = "HUMAN_APPROVAL_REQUIRED"  # se informa y recomienda; un ejecutivo (persona) aprueba
    HUMAN_REVIEW = "HUMAN_REVIEW"                        # el sistema no puede decidir
    INFORM_ONLY = "INFORM_ONLY"
    NO_ACTION = "NO_ACTION"


REBOOK_ENTITLEMENTS = {"REBOOK_NO_FEE"}
CONFIDENCE_RANK = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
ENTITLEMENT_TEXT = {
    "REBOOK_NO_FEE": "cambio de vuelo sin costo",
    "MEAL_VOUCHER": "un voucher de alimentación",
}


@dataclass
class Assessment:
    booking_id: str
    trip_status: TripStatus = TripStatus.UNVERIFIED
    next_step: NextStep = NextStep.HUMAN_REVIEW
    segments: list[dict] = field(default_factory=list)
    connections: list[dict] = field(default_factory=list)
    facts: dict = field(default_factory=dict)
    policy_version: str | None = None
    entitlements: list[dict] = field(default_factory=list)
    recommended_option: dict | None = None
    valid_options: list[dict] = field(default_factory=list)
    discarded_options: list[dict] = field(default_factory=list)
    options_expire_at: str | None = None
    review_reasons: list[dict] = field(default_factory=list)  # por qué va a persona
    operator_notes: list[str] = field(default_factory=list)      # info para el ejecutivo, no para el pasajero
    discarded_events: list[dict] = field(default_factory=list)
    data_gaps: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    passengers: list[dict] = field(default_factory=list)      # ya redactados
    passenger_message: dict | None = None

    def review(self, code: str, detail=None) -> None:
        self.review_reasons.append({"code": code, "detail": detail})

    @property
    def requires_human(self) -> bool:
        return self.next_step in (NextStep.HUMAN_REVIEW, NextStep.HUMAN_APPROVAL_REQUIRED)

    def to_dict(self) -> dict:
        return asdict(self)


def _at(day: str, hhmm: str) -> datetime:
    return datetime.fromisoformat(f"{day}T{hhmm}")


def _validate_trip(trip: dict) -> list[str]:
    problems = []
    if not trip.get("passengers"):
        problems.append("passengers vacío")
    segments = trip.get("segments") or []
    if not segments:
        problems.append("segments vacío")
    required = ("segment_id", "flight_number", "origin", "destination", "date",
                "scheduled_departure", "scheduled_arrival")
    for s in segments:
        missing = [k for k in required if not s.get(k)]
        if missing:
            problems.append(f"{s.get('segment_id', '?')}: faltan {missing}")
    return problems


def assess(booking_id: str, tools: Tools, config: Config = DEFAULT_CONFIG, *,
           compensation_requested: bool = False) -> Assessment:
    a = Assessment(booking_id=booking_id)

    # 1. Reserva
    try:
        trip = tools.get_trip_context(booking_id)
    except ToolError as e:
        a.review("TRIP_CONTEXT_UNAVAILABLE", e.detail)
        return a
    problems = _validate_trip(trip)
    if problems:
        a.review("TRIP_CONTEXT_INVALID", problems)
        return a
    a.passengers = redact_passengers(trip["passengers"])
    a.data_gaps = list(trip.get("_meta", {}).get("missing_fields", []))
    segments = trip["segments"]
    seg_ids = [s["segment_id"] for s in segments]

    # 2. Eventos (decisión 2)
    try:
        events = tools.get_operational_events(seg_ids)
    except ToolError as e:
        a.review("OPERATIONAL_EVENTS_UNAVAILABLE", e.detail)
        return a
    rec = reconcile(events, seg_ids, config)
    a.discarded_events = rec.discarded
    if rec.conflicts:
        a.review("SOURCE_CONFLICT", [{"segment_id": s.segment_id, "detail": s.conflict_detail}
                                     for s in rec.conflicts])
    if rec.unknown:
        a.review("UNKNOWN_EVENT", rec.unknown)
    if a.review_reasons:
        return a  # no se afirma nada sobre el viaje si los datos no son confiables

    # 3. Impacto: llegada proyectada y conexiones (decisión 3)
    a.assumptions.append("Llegada proyectada = llegada programada + delay_minutes (sin dato real de llegada).")
    timeline = []
    for s in segments:
        st = rec.segments[s["segment_id"]]
        dep = _at(s["date"], s["scheduled_departure"])
        arr = _at(s["date"], s["scheduled_arrival"])
        if arr < dep:
            arr += timedelta(days=1)
        delay = st.delay_minutes
        if st.category == "DELAYED" and not delay and st.new_departure:
            new_dep = _at(s["date"], st.new_departure)
            if new_dep < dep:
                new_dep += timedelta(days=1)
            delay = int((new_dep - dep).total_seconds() // 60)
        row = {
            "segment_id": s["segment_id"], "flight_number": s["flight_number"],
            "origin": s["origin"], "destination": s["destination"], "date": s["date"],
            "status": st.category, "delay_minutes": delay, "gate": st.gate,
            "scheduled_departure": dep, "effective_departure": dep + timedelta(minutes=delay),
            "projected_arrival": arr + timedelta(minutes=delay), "evidence": st.evidence,
        }
        timeline.append(row)

    for prev, nxt in zip(timeline, timeline[1:]):
        scheduled_gap = nxt["scheduled_departure"] - (prev["projected_arrival"]
                                                       - timedelta(minutes=prev["delay_minutes"]))
        if prev["destination"] != nxt["origin"] or scheduled_gap > timedelta(hours=24):
            continue  # no es una conexión (destino distinto o estadía)
        available = int((nxt["effective_departure"] - prev["projected_arrival"]).total_seconds() // 60)
        missed = prev["status"] == "CANCELLED" or available < config.min_connection_min
        a.connections.append({"from": prev["segment_id"], "to": nxt["segment_id"],
                              "airport": nxt["origin"], "available_minutes": available,
                              "min_required": config.min_connection_min, "missed": missed})

    a.segments = [{**r, **{k: r[k].strftime("%Y-%m-%d %H:%M") for k in
                           ("scheduled_departure", "effective_departure", "projected_arrival")}}
                  for r in timeline]

    cancelled = any(r["status"] == "CANCELLED" for r in timeline)
    missed_connection = any(c["missed"] for c in a.connections)
    max_delay = max(r["delay_minutes"] for r in timeline)

    # 4. Relevancia (decisión 1)
    if cancelled or missed_connection or max_delay >= config.relevant_delay_min:
        a.trip_status = TripStatus.DISRUPTED
    elif max_delay > 0 or any(r["gate"] for r in timeline):
        a.trip_status = TripStatus.INFORMATIONAL
        a.next_step = NextStep.INFORM_ONLY
        a.passenger_message = _build_message(a, timeline)
        return a
    else:
        a.trip_status = TripStatus.NO_CHANGE
        a.next_step = NextStep.NO_ACTION
        return a

    # 5. Hechos y políticas
    countries = config.airport_country
    intl_flags = [None if r["origin"] not in countries or r["destination"] not in countries
                  else countries[r["origin"]] != countries[r["destination"]] for r in timeline]
    international = True if any(intl_flags) else (None if None in intl_flags else False)
    a.facts = {
        "delay_minutes": max_delay,
        "missed_connection": missed_connection,
        "cancelled": cancelled,
        "international": international,
        "group_includes_minor": any(p.get("type") in ("CHILD", "INFANT")
                                    or (p.get("age") is not None and p["age"] < 18)
                                    for p in trip["passengers"]),
        "compensation_requested": compensation_requested,
        "passenger_count": len(trip["passengers"]),
    }
    scenario = "CANCELLATION" if cancelled else "DELAY"
    try:
        policy = tools.get_policy_rules(scenario)
    except ToolError as e:
        a.review("POLICY_UNAVAILABLE", e.detail)
        return _finish(a, timeline)
    a.policy_version = policy.get("version")
    superseded = set(policy.get("_meta", {}).get("superseded_versions", []))
    if policy.get("effective_from") and date.fromisoformat(policy["effective_from"]) > date.fromisoformat(segments[0]["date"]):
        a.review("POLICY_NOT_EFFECTIVE", policy.get("version"))
        return _finish(a, timeline)

    for rule in policy.get("rules", []):
        try:
            result = evaluate(rule["condition"], a.facts)
        except UnsupportedCondition:
            a.review("RULE_UNSUPPORTED", rule.get("rule_id"))
            continue
        if result is None:
            a.review("RULE_UNDECIDABLE", rule.get("rule_id"))
        elif result:
            a.entitlements.append({"rule_id": rule["rule_id"], "entitlement": rule["entitlement"],
                                   "requires_human_approval": bool(rule.get("requires_human_approval")),
                                   "policy_version": a.policy_version})

    # 6. Opciones
    rebook_entitled = any(e["entitlement"] in REBOOK_ENTITLEMENTS for e in a.entitlements)
    if rebook_entitled:
        try:
            options_payload = tools.get_eligible_options(trip)
        except ToolError as e:
            a.review("OPTIONS_UNAVAILABLE", e.detail)
            return _finish(a, timeline)
        _evaluate_options(a, options_payload, timeline, superseded, config)

    return _finish(a, timeline)


def _affected_segments(a: Assessment, timeline: list[dict], config: Config) -> dict[str, dict]:
    """Segmentos que hay que reemplazar, con la hora más temprana aceptable para la alternativa."""
    by_id = {r["segment_id"]: r for r in timeline}
    affected: dict[str, dict] = {}
    for r in timeline:
        if r["status"] == "CANCELLED" or r["delay_minutes"] >= config.relevant_delay_min:
            affected[r["segment_id"]] = {"segment": r, "earliest": None}
    for c in a.connections:
        if c["missed"]:
            prev = by_id[c["from"]]
            earliest = prev["projected_arrival"] + timedelta(minutes=config.min_connection_min)
            affected[c["to"]] = {"segment": by_id[c["to"]], "earliest": earliest}
    return affected


def _evaluate_options(a: Assessment, payload: dict, timeline: list[dict],
                      superseded: set[str], config: Config) -> None:
    meta = payload.get("_meta", {})
    if meta.get("retrieved_at") and meta.get("ttl_seconds") is not None:
        a.options_expire_at = (parse_ts(meta["retrieved_at"])
                               + timedelta(seconds=meta["ttl_seconds"])).isoformat()
    no_fee = any(e["entitlement"] == "REBOOK_NO_FEE" for e in a.entitlements)
    affected = _affected_segments(a, timeline, config)
    pax = a.facts["passenger_count"]

    for o in payload.get("options", []):
        reasons = []
        kind = o.get("type")
        if kind == "REFUND":
            reasons.append("REFUND_REQUIRES_HUMAN")  # decisión 7
        elif kind != "REBOOK":
            reasons.append("UNSUPPORTED_OPTION_TYPE")
        else:
            if o.get("policy_ref") in superseded:
                reasons.append("POLICY_SUPERSEDED")
            elif o.get("policy_ref") != a.policy_version:
                reasons.append("POLICY_NOT_VERIFIED")
            if (o.get("seats_available") or 0) < pax:
                reasons.append("INSUFFICIENT_SEATS")  # no se separa al grupo / al menor
            if no_fee and (o.get("fare_difference") or 0) > 0:
                reasons.append("CHARGES_FARE_DIFFERENCE")  # decisión 5
            if o.get("confidence") not in config.accepted_confidence:
                reasons.append("LOW_CONFIDENCE")
            match = next((v for v in affected.values()
                          if v["segment"]["origin"] == o.get("origin")
                          and v["segment"]["destination"] == o.get("destination")), None)
            if match is None:
                reasons.append("ROUTE_MISMATCH")
            elif match["earliest"] and _at(o["date"], o["departure"]) < match["earliest"]:
                reasons.append("MISSES_MIN_CONNECTION")
            else:
                o = {**o, "_replaces": match["segment"]["segment_id"],
                     "_overnight": o.get("date") != match["segment"]["date"]}
        if reasons:
            a.discarded_options.append({"option_id": o.get("option_id"), "reasons": reasons})
        else:
            a.valid_options.append(o)

    a.valid_options.sort(key=lambda o: (o.get("fare_difference") or 0,
                                        CONFIDENCE_RANK.get(o.get("confidence"), 9),
                                        _at(o["date"], o["departure"])))
    if a.valid_options:
        a.recommended_option = a.valid_options[0]


def _finish(a: Assessment, timeline: list[dict]) -> Assessment:
    rebook_entitled = any(e["entitlement"] in REBOOK_ENTITLEMENTS for e in a.entitlements)
    needs_approval = [e for e in a.entitlements if e["requires_human_approval"]]

    if rebook_entitled and not a.recommended_option and not a.review_reasons:
        a.review("NO_VALID_OPTION")

    if a.review_reasons:
        a.next_step = NextStep.HUMAN_REVIEW
    elif needs_approval:
        a.next_step = NextStep.HUMAN_APPROVAL_REQUIRED  # decisión 4
    elif rebook_entitled:
        a.next_step = NextStep.AUTO_OFFER
    else:
        a.next_step = NextStep.INFORM_ONLY

    for e in needs_approval:
        a.operator_notes.append(f"{e['rule_id']}: {e['entitlement']} requiere aprobación humana.")
    if a.recommended_option and a.recommended_option.get("_overnight"):
        a.operator_notes.append("POSSIBLE_ACCOMMODATION_NEED: la opción recomendada implica pernoctar; "
                             "la política no define alojamiento (decisión 6).")
    if a.data_gaps:
        a.operator_notes.append(f"Datos faltantes en la reserva: {a.data_gaps}")

    a.passenger_message = _build_message(a, timeline)
    return a


def _fmt_day(d: datetime) -> str:
    return d.strftime("%d-%m")


def _build_message(a: Assessment, timeline: list[dict]) -> dict | None:
    """Mensaje solo con hechos verificados. Sin datos personales. Con policy_ref si promete algo."""
    if a.trip_status in (TripStatus.UNVERIFIED, TripStatus.NO_CHANGE):
        return None
    lines = []
    for r in timeline:
        route = f"{r['flight_number']} ({r['origin']}→{r['destination']})"
        if r["status"] == "CANCELLED":
            lines.append(f"Tu vuelo {route} del {_fmt_day(r['scheduled_departure'])} fue cancelado.")
        elif r["delay_minutes"] > 0:
            lines.append(f"Tu vuelo {route} tiene un atraso de {r['delay_minutes']} minutos; "
                         f"nueva salida estimada {r['effective_departure']:%H:%M}.")
        if r["gate"]:
            lines.append(f"Puerta de embarque del vuelo {r['flight_number']}: {r['gate']}.")
    by_id = {r["segment_id"]: r for r in timeline}
    for c in a.connections:
        if c["missed"]:
            nxt = by_id[c["to"]]
            lines.append(f"Con este cambio no alcanzarás tu conexión {nxt['flight_number']} "
                         f"({nxt['origin']}→{nxt['destination']}) de las {nxt['scheduled_departure']:%H:%M}.")

    promised = [e for e in a.entitlements if not e["requires_human_approval"]
                and e["entitlement"] in ENTITLEMENT_TEXT]
    promised_texts = list(dict.fromkeys(ENTITLEMENT_TEXT[e["entitlement"]] for e in promised))
    policy_ref = a.policy_version if promised else None
    if promised:
        lines.append(f"Según la política {policy_ref} tienes derecho a: {', '.join(promised_texts)}.")

    o = a.recommended_option
    if o and a.next_step in (NextStep.AUTO_OFFER, NextStep.HUMAN_APPROVAL_REQUIRED):
        lines.append(f"Opción recomendada: vuelo {o['flight_number']} {o['origin']}→{o['destination']} "
                     f"el {_fmt_day(_at(o['date'], o['departure']))} a las {o['departure']}, sin costo.")
    if a.next_step == NextStep.AUTO_OFFER:
        lines.append("Puedes aceptar esta opción desde la app.")
    elif a.next_step == NextStep.HUMAN_APPROVAL_REQUIRED:
        lines.append("Un ejecutivo revisará tu caso con prioridad y confirmará el cambio. No necesitas llamar.")
    elif a.next_step == NextStep.HUMAN_REVIEW:
        lines.append("Un ejecutivo está revisando tu caso y te contactará.")

    return {"booking_id": a.booking_id, "policy_ref": policy_ref, "text": " ".join(lines),
            "evidence": [e for r in timeline for e in r["evidence"]]}
