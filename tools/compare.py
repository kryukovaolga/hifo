"""Compare two HFOApp events files (e.g. MATLAB reference vs hfo_detect).

Usage: python tools/compare.py REFERENCE.txt PORT.txt [--tol-samples N] [-v]

Header lines are ignored. Per channel, events are matched:
  exact   -- same start and end sample
  overlap -- not exact, but the sample ranges overlap (closest one)
  missing -- reference event with no overlapping port event
  extra   -- port event with no overlapping reference event
For exact matches, the largest absolute difference of each numeric column is reported.
Exit code 0 only if every event matches exactly and all values are equal at the printed precision.
Standard library only.
"""

from __future__ import annotations

import argparse
import collections
import math
import sys



def _diff(a: float, b: float) -> float:
    """|a - b|; NaN in both (STE has no PeakZscore) is no difference, NaN in one is infinite."""
    if math.isnan(a) or math.isnan(b):
        return 0.0 if math.isnan(a) and math.isnan(b) else math.inf
    return abs(a - b)

def parse(path):
    events = collections.OrderedDict()
    with open(path, encoding="latin-1") as f:
        for line in f:
            # a truncated HFOApp header can glue the table header onto "Data file: C:"
            parts = [p.strip() for p in line.rstrip("\n").split(",")]
            # 8 columns (HFOApp), or 11 (the port appends Onset(s), Duration(ms), StartTime)
            if len(parts) not in (8, 11) or not parts[0].isdigit():
                continue
            s, e = (int(x) for x in parts[2].split())
            lo, hi = (float(x) for x in parts[7].split())
            events.setdefault(parts[1], []).append({
                "s": s, "e": e, "type": parts[3], "AverageFreq": float(parts[4]),
                "PeakZscore": float(parts[5]), "NoCycles": float(parts[6]), "BPFreq": (lo, hi)})
    return events


def compare(ref, port, verbose=False, tol=0.005):
    cols = ("AverageFreq", "PeakZscore", "NoCycles")
    total = collections.Counter()
    maxdiff = dict.fromkeys(cols, 0.0)
    lines = []
    for ch in list(ref) + [c for c in port if c not in ref]:
        r, p = ref.get(ch, []), port.get(ch, [])
        pkeys = {(e["s"], e["e"]): e for e in p}
        used = set()
        c = collections.Counter()
        details = []
        for ev in r:
            key = (ev["s"], ev["e"])
            if key in pkeys:
                c["exact"] += 1
                used.add(key)
                q = pkeys[key]
                for col in cols:
                    maxdiff[col] = max(maxdiff[col], _diff(ev[col], q[col]))
                if ev["type"] != q["type"]:
                    c["type differs"] += 1
                    details.append(f"    type     {ev['s']}-{ev['e']}  ref '{ev['type']}'  port '{q['type']}'")
                continue
            ov = [q for q in p if q["s"] <= ev["e"] and ev["s"] <= q["e"]]
            if ov:
                q = min(ov, key=lambda q: abs(q["s"] - ev["s"]) + abs(q["e"] - ev["e"]))
                used.add((q["s"], q["e"]))
                c["overlap"] += 1
                details.append(f"    overlap  ref {ev['s']}-{ev['e']}  port {q['s']}-{q['e']}")
            else:
                c["missing"] += 1
                details.append(f"    missing  ref {ev['s']}-{ev['e']}  z={ev['PeakZscore']}  cycles={ev['NoCycles']}")
        for q in p:
            if (q["s"], q["e"]) not in used and not any(q["s"] <= e["e"] and e["s"] <= q["e"] for e in r):
                c["extra"] += 1
                details.append(f"    extra    port {q['s']}-{q['e']}  z={q['PeakZscore']}  cycles={q['NoCycles']}")
        total.update(c)
        lines.append(f"  {ch:8} ref={len(r):4d} port={len(p):4d}  exact={c['exact']:4d} overlap={c['overlap']:3d} "
                     f"missing={c['missing']:3d} extra={c['extra']:3d}"
                     + (f" type-differs={c['type differs']}" if c["type differs"] else ""))
        if verbose:
            lines += details
    n_ref = sum(len(v) for v in ref.values())
    n_port = sum(len(v) for v in port.values())
    lines.append(f"  TOTAL    ref={n_ref:4d} port={n_port:4d}  exact={total['exact']:4d} overlap={total['overlap']:3d} "
                 f"missing={total['missing']:3d} extra={total['extra']:3d}"
                 + (f" type-differs={total['type differs']}" if total["type differs"] else ""))
    lines.append("  max |diff| on exact matches: " + ", ".join(f"{k}={v:.2f}" for k, v in maxdiff.items()))
    ok = (total["exact"] == n_ref == n_port and all(v < tol + 1e-9 for v in maxdiff.values())
          and not total["type differs"])
    return ok, "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reference")
    ap.add_argument("port")
    ap.add_argument("-v", "--verbose", action="store_true", help="list non-exact events")
    ap.add_argument("--tol", type=float, default=0.005,
                    help="max |difference| accepted on numeric columns (default: printed precision)")
    a = ap.parse_args()
    ok, report = compare(parse(a.reference), parse(a.port), a.verbose, a.tol)
    print(report)
    print("RESULT:", "IDENTICAL" if ok else "DIFFERENT")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
