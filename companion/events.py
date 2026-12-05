"""Decisión 2: reconciliar eventos operacionales de varias fuentes.

1. Se descartan (con motivo) eventos de fuentes degradadas o desconocidas, sin timestamp o antiguos.
2. Por cada fuente se queda su evento más reciente (una fuente que se actualiza no es contradicción).
3. Si fuentes válidas dicen *categorías* distintas (normal / atrasado / cancelado) → CONFLICT (persona).
   Si coinciden en la categoría pero difieren en el detalle (p. ej. minutos), manda la jerarquía.
4. Tipos de evento o estados desconocidos no se adivinan: se reportan para que el caso vaya a persona.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .config import Config

KNOWN_TYPES = {"DELAY", "CANCELLATION", "STATUS", "GATE_CHANGE"}
STATUS_CATEGORY = {
    "ON_TIME": "NORMAL",
    "SCHEDULED": "NORMAL",
    "DELAYED": "DELAYED",
    "CANCELLED": "CANCELLED",
}


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass
class SegmentState:
    segment_id: str
    category: str = "NO_DATA"  # NORMAL | DELAYED | CANCELLED | NO_DATA | CONFLICT
    delay_minutes: int = 0
    new_departure: str | None = None
    gate: str | None = None
    evidence: list[str] = field(default_factory=list)
    conflict_detail: list[dict] = field(default_factory=list)


@dataclass
class Reconciliation:
    segments: dict[str, SegmentState]
    discarded: list[dict]
    unknown: list[dict]

    @property
    def conflicts(self) -> list[SegmentState]:
        return [s for s in self.segments.values() if s.category == "CONFLICT"]


def _category(event: dict) -> str | None:
    if event["type"] == "DELAY":
        return "DELAYED"
    if event["type"] == "CANCELLATION":
        return "CANCELLED"
    return STATUS_CATEGORY.get(event.get("status", ""))  # None = estado desconocido


def reconcile(payload: dict, segment_ids: list[str], config: Config) -> Reconciliation:
    meta = payload.get("_meta", {})
    now = parse_ts(meta["retrieved_at"]) if meta.get("retrieved_at") else None
    degraded = set(meta.get("sources_degraded", []))
    max_age = timedelta(minutes=config.max_event_age_min)
    priority = {source: i for i, source in enumerate(config.source_priority)}

    discarded: list[dict] = []
    unknown: list[dict] = []
    valid: list[dict] = []

    for ev in payload.get("events", []):
        reasons = []
        if ev.get("segment_id") not in segment_ids:
            reasons.append("SEGMENT_NOT_IN_BOOKING")
        if ev.get("type") not in KNOWN_TYPES:
            reasons.append("UNKNOWN_EVENT_TYPE")
        if ev.get("source") not in priority:
            reasons.append("UNKNOWN_SOURCE")
        if ev.get("source") in degraded:
            reasons.append("SOURCE_DEGRADED")
        recorded = ev.get("recorded_at")
        if not recorded or now is None:
            reasons.append("MISSING_TIMESTAMP")
        elif now - parse_ts(recorded) > max_age:
            reasons.append("STALE")

        if "UNKNOWN_EVENT_TYPE" in reasons and "SEGMENT_NOT_IN_BOOKING" not in reasons:
            unknown.append({"event_id": ev.get("event_id"), "type": ev.get("type")})
        if reasons:
            discarded.append({"event_id": ev.get("event_id"), "source": ev.get("source"),
                              "reasons": reasons})
        else:
            valid.append(ev)

    segments = {sid: SegmentState(sid) for sid in segment_ids}
    latest_by_source: dict[tuple[str, str], dict] = {}

    for ev in sorted(valid, key=lambda e: parse_ts(e["recorded_at"])):
        state = segments[ev["segment_id"]]
        if ev["type"] == "GATE_CHANGE":
            state.gate = ev.get("gate")  # informativo; el más reciente gana
            state.evidence.append(ev["event_id"])
            continue
        if _category(ev) is None:
            unknown.append({"event_id": ev["event_id"], "status": ev.get("status")})
            continue
        latest_by_source[(ev["segment_id"], ev["source"])] = ev

    for sid, state in segments.items():
        per_source = {src: ev for (seg, src), ev in latest_by_source.items() if seg == sid}
        if not per_source:
            continue
        categories = {src: _category(ev) for src, ev in per_source.items()}
        if len(set(categories.values())) > 1:
            state.category = "CONFLICT"
            state.conflict_detail = [
                {"source": src, "event_id": per_source[src]["event_id"], "says": cat}
                for src, cat in sorted(categories.items(), key=lambda kv: priority[kv[0]])
            ]
            continue
        winner = per_source[min(per_source, key=priority.__getitem__)]
        state.category = categories[winner["source"]]
        state.evidence.append(winner["event_id"])
        if state.category == "DELAYED":
            state.delay_minutes = int(winner.get("delay_minutes") or 0)
            state.new_departure = winner.get("new_departure")

    return Reconciliation(segments=segments, discarded=discarded, unknown=unknown)
