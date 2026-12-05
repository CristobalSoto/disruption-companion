"""Contratos de las tools del enunciado + una implementación mock que los respeta.

En producción, `Tools` se implementaría con clientes HTTP reales; el motor no cambia.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

FIXTURES = Path(__file__).parent / "fixtures"


class ToolError(Exception):
    """Falla de una tool de lectura (timeout, 5xx, no encontrado)."""

    def __init__(self, tool: str, detail: str):
        super().__init__(f"{tool}: {detail}")
        self.tool = tool
        self.detail = detail


@dataclass
class WriteResult:
    status: int
    body: dict[str, Any]


class Tools(Protocol):
    def get_trip_context(self, booking_id: str) -> dict: ...
    def get_operational_events(self, segment_ids: list[str]) -> dict: ...
    def get_eligible_options(self, trip_context: dict) -> dict: ...
    def get_policy_rules(self, scenario: str) -> dict: ...
    def create_rebooking_request(self, option: dict, idempotency_key: str) -> WriteResult: ...
    def create_human_case(self, reason: str, evidence: dict) -> WriteResult: ...
    def notify_passenger(self, message: dict) -> WriteResult: ...


def load_fixture(name: str = "abc123") -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


class MockTools:
    """Simula los sistemas a partir de un fixture. Registra cada llamada para poder auditarla en tests.

    `rebook_script`: lista de códigos HTTP que devolverá create_rebooking_request en orden
    (p. ej. [503, 503] para simular timeouts). Si una clave ya fue procesada, devuelve 409.
    `processed_on_timeout`: si True, un 503 igual deja la solicitud creada (el caso indeterminado real).
    """

    def __init__(self, fixture: dict, rebook_script: list[int] | None = None,
                 processed_on_timeout: bool = False, fail: set[str] | None = None):
        self.data = copy.deepcopy(fixture)
        self.rebook_script = list(rebook_script or [])
        self.processed_on_timeout = processed_on_timeout
        self.fail = fail or set()
        self.calls: list[tuple[str, Any]] = []
        self._requests_by_key: dict[str, str] = {}
        self._seq = 88231

    def _check(self, tool: str) -> None:
        if tool in self.fail:
            raise ToolError(tool, "UPSTREAM_TIMEOUT")

    # --- Lectura ---
    def get_trip_context(self, booking_id: str) -> dict:
        self.calls.append(("get_trip_context", booking_id))
        self._check("get_trip_context")
        trip = self.data["trip_context"]
        if trip.get("booking_id") != booking_id:
            raise ToolError("get_trip_context", "NOT_FOUND")
        return copy.deepcopy(trip)

    def get_operational_events(self, segment_ids: list[str]) -> dict:
        self.calls.append(("get_operational_events", list(segment_ids)))
        self._check("get_operational_events")
        payload = copy.deepcopy(self.data["operational_events"])
        payload["events"] = [e for e in payload["events"] if e.get("segment_id") in segment_ids]
        return payload

    def get_eligible_options(self, trip_context: dict) -> dict:
        self.calls.append(("get_eligible_options", trip_context.get("booking_id")))
        self._check("get_eligible_options")
        return copy.deepcopy(self.data["eligible_options"])

    def get_policy_rules(self, scenario: str) -> dict:
        self.calls.append(("get_policy_rules", scenario))
        self._check("get_policy_rules")
        rules = self.data["policy_rules"].get(scenario)
        if rules is None:
            raise ToolError("get_policy_rules", f"NO_POLICY_FOR_{scenario}")
        return copy.deepcopy(rules)

    # --- Escritura ---
    def create_rebooking_request(self, option: dict, idempotency_key: str) -> WriteResult:
        self.calls.append(("create_rebooking_request", (option.get("option_id"), idempotency_key)))
        if idempotency_key in self._requests_by_key:
            return WriteResult(409, {"error": "DUPLICATE_REQUEST",
                                     "request_id": self._requests_by_key[idempotency_key]})
        status = self.rebook_script.pop(0) if self.rebook_script else 201
        if status == 503:
            if self.processed_on_timeout:
                self._store(idempotency_key)
            return WriteResult(503, {"error": "UPSTREAM_TIMEOUT"})
        if status == 201:
            request_id = self._store(idempotency_key)
            return WriteResult(201, {"request_id": request_id, "status": "PENDING_CONFIRMATION",
                                     "expires_at": "2026-09-15T11:12:00Z"})
        return WriteResult(status, {"error": "UNEXPECTED"})

    def _store(self, key: str) -> str:
        request_id = f"RBK-{self._seq}"
        self._seq += 1
        self._requests_by_key[key] = request_id
        return request_id

    def create_human_case(self, reason: str, evidence: dict) -> WriteResult:
        self.calls.append(("create_human_case", (reason, copy.deepcopy(evidence))))
        return WriteResult(201, {"case_id": "HC-4471", "queue": "DISRUPTION_L2", "sla_minutes": 45})

    def notify_passenger(self, message: dict) -> WriteResult:
        self.calls.append(("notify_passenger", copy.deepcopy(message)))
        if not message.get("policy_ref"):
            return WriteResult(422, {"error": "UNVALIDATED_CONTENT", "detail": "falta policy_ref"})
        return WriteResult(202, {"notification_id": "NT-9912", "channel": "PUSH", "status": "QUEUED"})

    def called(self, tool: str) -> list[Any]:
        return [args for name, args in self.calls if name == tool]
