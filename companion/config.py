"""Umbrales de negocio. Son supuestos (ver DECISIONES.md): se cambian aquí, no en la lógica."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Config:
    # Decisión 1: atraso a partir del cual la modificación es relevante.
    relevant_delay_min: int = 60
    # Decisión 3: tiempo mínimo para hacer una conexión.
    min_connection_min: int = 60
    # Decisión 2: antigüedad máxima de un evento y jerarquía de fuentes (mayor prioridad primero).
    max_event_age_min: int = 60
    source_priority: tuple[str, ...] = ("OPS_CORE", "AIRPORT_FEED", "LEGACY_MIRROR")
    # Decisión 8: reintentos ante resultado indeterminado (503).
    rebook_max_attempts: int = 3
    rebook_backoff_s: float = 0.5
    # Para el hecho "international". Un aeropuerto desconocido = dato desconocido (no se asume).
    airport_country: dict[str, str] = field(
        default_factory=lambda: {"SCL": "CL", "LIM": "PE", "MEX": "MX"}
    )
    # Confianza mínima aceptada para recomendar una opción automáticamente.
    accepted_confidence: tuple[str, ...] = ("HIGH", "MEDIUM")


DEFAULT_CONFIG = Config()
