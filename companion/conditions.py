"""Evaluador acotado y seguro de condiciones de política (p. ej. "delay_minutes >= 240 AND international").

- Nunca usa eval(): solo entiende `hecho OP literal`, `hecho` (booleano) y `AND`.
- Lógica de tres valores: si falta un hecho el resultado es None (desconocido), salvo que otra
  cláusula ya sea False. El motor trata None como "no se puede decidir" → persona.
- Cualquier sintaxis no soportada (OR, paréntesis, funciones) lanza UnsupportedCondition → persona.
"""
from __future__ import annotations

import operator
import re

_COMPARISON = re.compile(r"^([a-z_][a-z0-9_]*)\s*(>=|<=|==|!=|>|<)\s*(-?\d+|true|false)$")
_BARE_FLAG = re.compile(r"^([a-z_][a-z0-9_]*)$")
_OPS = {">=": operator.ge, "<=": operator.le, "==": operator.eq,
        "!=": operator.ne, ">": operator.gt, "<": operator.lt}


class UnsupportedCondition(ValueError):
    pass


def _literal(raw: str) -> bool | int:
    if raw == "true":
        return True
    if raw == "false":
        return False
    return int(raw)


def evaluate(condition: str, facts: dict) -> bool | None:
    clauses = re.split(r"\s+AND\s+", condition.strip())
    results: list[bool | None] = []
    for clause in clauses:
        clause = clause.strip()
        if m := _COMPARISON.match(clause):
            name, op, raw = m.groups()
            expected = _literal(raw)
        elif m := _BARE_FLAG.match(clause):
            name, op, expected = m.group(1), "==", True
        else:
            raise UnsupportedCondition(condition)
        actual = facts.get(name)
        results.append(None if actual is None else _OPS[op](actual, expected))

    if any(r is False for r in results):
        return False
    if any(r is None for r in results):
        return None
    return True
