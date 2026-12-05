"""Demo: python -m companion [BOOKING_ID] [--json]

Corre el caso con los datos mock del enunciado y muestra la decisión, lo descartado y el mensaje.
"""
from __future__ import annotations

import json
import sys

from .engine import assess
from .tools import MockTools, load_fixture


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    booking_id = next((a for a in argv if not a.startswith("--")), "ABC123")
    tools = MockTools(load_fixture())
    a = assess(booking_id, tools)

    if "--json" in argv:
        print(json.dumps(a.to_dict(), ensure_ascii=False, indent=2, default=str))
        return 0

    print(f"Reserva {a.booking_id}: {a.trip_status} -> siguiente paso {a.next_step}\n")
    for s in a.segments:
        print(f"  {s['segment_id']} {s['flight_number']} {s['origin']}->{s['destination']} "
              f"[{s['status']}] atraso={s['delay_minutes']} llegada proyectada={s['projected_arrival']}")
    for c in a.connections:
        print(f"  Conexión {c['from']}->{c['to']} en {c['airport']}: {c['available_minutes']} min "
              f"(mínimo {c['min_required']}) {'PERDIDA' if c['missed'] else 'OK'}")
    print("\nEventos descartados:")
    for e in a.discarded_events:
        print(f"  {e['event_id']} ({e['source']}): {', '.join(e['reasons'])}")
    print("\nDerechos según política:", a.policy_version)
    for e in a.entitlements:
        flag = " (requiere aprobación humana)" if e["requires_human_approval"] else ""
        print(f"  {e['rule_id']}: {e['entitlement']}{flag}")
    print("\nOpciones:")
    if a.recommended_option:
        print(f"  RECOMENDADA {a.recommended_option['option_id']} {a.recommended_option['flight_number']}")
    for d in a.discarded_options:
        print(f"  descartada {d['option_id']}: {', '.join(d['reasons'])}")
    if a.review_reasons:
        print("\nMotivos de revisión humana:", a.review_reasons)
    if a.operator_notes:
        print("\nNotas para el ejecutivo:")
        for n in a.operator_notes:
            print(f"  - {n}")
    if a.passenger_message:
        print(f"\nMensaje al pasajero (policy_ref={a.passenger_message['policy_ref']}):")
        print(f"  {a.passenger_message['text']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
