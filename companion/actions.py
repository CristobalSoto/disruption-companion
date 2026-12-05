"""Acciones de escritura con sus controles. El motor decide; aquí se ejecuta solo si los guardas lo permiten."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .config import DEFAULT_CONFIG, Config
from .engine import Assessment, NextStep, TripStatus
from .events import parse_ts
from .tools import Tools


class ActionBlocked(Exception):
    """La acción no está permitida en el estado actual (no es un error técnico)."""


class OptionsExpired(ActionBlocked):
    """Las opciones superaron su TTL: hay que volver a evaluar antes de actuar."""


@dataclass
class RebookingOutcome:
    state: str  # REQUESTED | UNKNOWN | FAILED
    request_id: str | None
    attempts: int
    idempotency_key: str
    human_case_id: str | None = None


def idempotency_key(booking_id: str, option_id: str, passenger_ids: list[str]) -> str:
    """Determinística: el mismo pedido (doble click, reintento, otro worker) produce la misma clave."""
    raw = f"{booking_id}|{option_id}|{','.join(sorted(passenger_ids))}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def build_evidence(a: Assessment) -> dict:
    """Evidencia para el ejecutivo (persona) que atiende el caso. Pasajeros redactados: solo id, tipo y edad."""
    return {
        "booking_id": a.booking_id,
        "trip_status": a.trip_status,
        "next_step": a.next_step,
        "review_reasons": a.review_reasons,
        "operator_notes": a.operator_notes,
        "segments": a.segments,
        "connections": a.connections,
        "entitlements": a.entitlements,
        "policy_version": a.policy_version,
        "recommended_option_id": a.recommended_option and a.recommended_option["option_id"],
        "discarded_options": a.discarded_options,
        "discarded_events": a.discarded_events,
        "passengers": a.passengers,
    }


def escalate(a: Assessment, tools: Tools, reason: str | None = None) -> str | None:
    reason = reason or (a.review_reasons[0]["code"] if a.review_reasons else a.next_step.value)
    result = tools.create_human_case(reason, build_evidence(a))
    return result.body.get("case_id") if result.status == 201 else None


def request_rebooking(a: Assessment, option_id: str, tools: Tools, *, now: datetime,
                      approved_by: str | None = None, config: Config = DEFAULT_CONFIG,
                      sleep: Callable[[float], None] = time.sleep) -> RebookingOutcome:
    # Guardas: qué se puede ejecutar y cuándo
    if a.next_step == NextStep.HUMAN_APPROVAL_REQUIRED and not approved_by:
        raise ActionBlocked("Requiere aprobación de un ejecutivo antes de ejecutar (decisión 4).")
    if a.next_step not in (NextStep.AUTO_OFFER, NextStep.HUMAN_APPROVAL_REQUIRED):
        raise ActionBlocked(f"No se puede cambiar el vuelo con next_step={a.next_step}.")
    option = next((o for o in a.valid_options if o["option_id"] == option_id), None)
    if option is None:
        raise ActionBlocked(f"La opción {option_id} no es válida para este caso.")
    if not a.options_expire_at or now > parse_ts(a.options_expire_at):
        raise OptionsExpired("Opciones vencidas: volver a evaluar antes de ejecutar.")

    key = idempotency_key(a.booking_id, option_id, [p["passenger_id"] for p in a.passengers])
    payload = {k: v for k, v in option.items() if not k.startswith("_")}

    # Decisión 8: reintento acotado, SIEMPRE con la misma clave
    for attempt in range(1, config.rebook_max_attempts + 1):
        result = tools.create_rebooking_request(payload, key)
        if result.status == 201:
            return RebookingOutcome("REQUESTED", result.body["request_id"], attempt, key)
        if result.status == 409 and result.body.get("error") == "DUPLICATE_REQUEST":
            # Ya existía (p. ej. un 503 anterior sí se procesó): es éxito, no error.
            return RebookingOutcome("REQUESTED", result.body.get("request_id"), attempt, key)
        if result.status == 503:
            if attempt < config.rebook_max_attempts:
                sleep(config.rebook_backoff_s * attempt)
            continue
        case_id = escalate(a, tools, reason="REBOOKING_FAILED")
        return RebookingOutcome("FAILED", None, attempt, key, case_id)

    # Resultado indeterminado: no se sabe si se creó. Nunca se informa como confirmado.
    case_id = escalate(a, tools, reason="REBOOKING_OUTCOME_UNKNOWN")
    return RebookingOutcome("UNKNOWN", None, config.rebook_max_attempts, key, case_id)


def send_notification(a: Assessment, tools: Tools) -> str | None:
    """Solo se envían avisos push con hechos verificados y respaldo de política."""
    msg = a.passenger_message
    if a.trip_status == TripStatus.UNVERIFIED or msg is None:
        raise ActionBlocked("No hay información verificada para notificar.")
    if not msg.get("policy_ref"):
        raise ActionBlocked("Mensaje sin policy_ref: se muestra en la app, no se envía como push.")
    result = tools.notify_passenger(msg)
    if result.status == 202:
        return result.body.get("notification_id")
    raise ActionBlocked(f"Notificación rechazada: {result.body}")
