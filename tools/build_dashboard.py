#!/usr/bin/env python3
"""
Inline a demo dataset into dashboard/template.html and write dashboard.html.

The embedded data is tagged mode="demo", so the page shows its warning banner
and will never be mistaken for assembly output. Loading a real results.json
through the file picker replaces it wholesale.
"""
import json, os, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def demo_from_reference():
    ref = json.load(open(os.path.join(HERE, "out", "reference.json")))
    raw = {}
    path = os.path.join(HERE, "out", ref.get("source_log", "route_01.nmea"))
    if os.path.exists(path):
        for i, line in enumerate(open(path), 1):
            raw[i] = line.rstrip("\r\n")
    recs = []
    for r in ref["records"]:
        recs.append({
            "index": r["index"], "raw": raw.get(r["index"], ""),
            "valid": r["valid"], "parsed": r["valid"],
            "lat": round(r["lat"], 6), "lon": round(r["lon"], 6),
            "speed_kmh": round(r["speed_kmh"], 2),
            "segment_distance_km": round(r["segment_distance_km"], 5),
            "cumulative_distance_km": round(r["cumulative_distance_km"], 5),
            "inside_geofence": r["inside_geofence"],
            "speed_violation": r["speed_violation"],
            "cycles": {"validate": 0, "parse": 0, "haversine": 0, "total": 0},
        })
    return {
        "mode": "demo",
        "meta": {
            "source_log": ref.get("source_log", "synthetic"),
            "route_title": ref.get("title", ""),
            "speed_limit_kmh": ref["config"]["speed_limit_kmh"],
            "geofence": ref["config"]["geofence"],
        },
        "summary": dict(ref["summary"], flags={
            "first_fix": True, "geofence_exit": bool(ref["summary"]["geofence_exit_line"]),
            "overspeed": bool(ref["summary"]["speed_violation_line"]),
            "checksum_fail": bool(ref["summary"]["corrupted_count"]), "complete": True}),
        "records": recs,
        "verification": {"self_test": "NOT_RUN", "total_cycles": 0,
                         "reference": ref["summary"], "tolerances": ref["tolerances"]},
    }


def main():
    tpl = open(os.path.join(HERE, "dashboard", "template.html")).read()
    blob = json.dumps(demo_from_reference(), separators=(",", ":"))
    out = tpl.replace("/*__DEMO_DATA__*/null", blob)
    dst = os.path.join(HERE, "dashboard", "dashboard.html")
    open(dst, "w").write(out)
    print("wrote %s  (%.1f KB)" % (dst, len(out) / 1024))


if __name__ == "__main__":
    sys.exit(main())
