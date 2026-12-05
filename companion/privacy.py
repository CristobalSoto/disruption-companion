"""Mínimo privilegio: qué datos de pasajeros salen del motor (casos humanos, logs, mensajes, modelos)."""
from __future__ import annotations

# Solo lo necesario para decidir. Nombre, email, teléfono, documento y tier nunca salen.
ALLOWED_PASSENGER_FIELDS = ("passenger_id", "type", "age")
SENSITIVE_FIELDS = ("name", "email", "phone", "document_id", "loyalty_tier")


def redact_passengers(passengers: list[dict]) -> list[dict]:
    return [{k: p[k] for k in ALLOWED_PASSENGER_FIELDS if k in p} for p in passengers]


def sensitive_values(passengers: list[dict]) -> list[str]:
    """Valores que jamás deben aparecer en un texto de salida (se usa en tests)."""
    return [str(p[f]) for p in passengers for f in SENSITIVE_FIELDS if p.get(f)]
