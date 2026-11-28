"""End-to-end smoke test for voice notes: POST real clips to the RUNNING server.

Usage:  python tests/smoke_notes.py
Pass:   gate_en.wav   -> gate_entry record with flat 711, visitor Ramesh, phone 9876543210
        expense_en.wav -> expense record with amount 400
If tests/gate_hi.wav or tests/expense_hi.wav exist (record them yourself), they are sent with
lang=hi and the transcript + record are printed without checks: a native speaker judges them.
"""
import json
import sys
from pathlib import Path

import httpx

URL = "http://127.0.0.1:8765/v1/notes"
HEADERS = {"Origin": "http://127.0.0.1:8765", "Content-Type": "audio/wav"}
HERE = Path(__file__).resolve().parent
results = []


def check(name, ok, info=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ->  {info}" if info else ""))


def post(clip: str, record_type: str, lang: str) -> dict:
    r = httpx.post(f"{URL}?type={record_type}&lang={lang}", content=(HERE / clip).read_bytes(),
                   headers=HEADERS, timeout=300)
    r.raise_for_status()
    note = r.json()
    tr, rec = note.get("transcript", {}), note.get("record", {})
    print(f"\n{clip}: {note['id']}")
    print(f"  transcript ({tr.get('ms')} ms): {tr.get('text') or tr.get('error')}")
    print(f"  record     ({rec.get('ms')} ms, {rec.get('model')}): "
          f"{json.dumps(rec.get('fields') or rec, ensure_ascii=False)}")
    if rec.get("problems"):
        print(f"  problems: {rec['problems']}")
    return note


def main() -> int:
    gate = post("gate_en.wav", "gate_entry", "en")
    fields = (gate.get("record") or {}).get("fields") or {}
    check("gate: flat 711", fields.get("flat") == "711", fields.get("flat"))
    check("gate: visitor Ramesh", "ramesh" in str(fields.get("visitor_name")).lower(), fields.get("visitor_name"))
    check("gate: phone 9876543210", fields.get("phone") == "9876543210", fields.get("phone"))
    check("gate: time_in from capture time", fields.get("time_in") == gate["captured_at"])

    expense = post("expense_en.wav", "expense", "en")
    fields = (expense.get("record") or {}).get("fields") or {}
    check("expense: amount 400", fields.get("amount") == 400, fields.get("amount"))

    for clip, record_type in (("gate_hi.wav", "gate_entry"), ("expense_hi.wav", "expense")):
        if (HERE / clip).exists():
            post(clip, record_type, "hi")
        else:
            print(f"\n(skipped {clip}: record one to try Hindi)")

    print(f"\n{sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
