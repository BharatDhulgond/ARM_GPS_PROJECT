#!/usr/bin/env python3
"""
Transliteration of sin_taylor / cos_taylor / haversine / process_fix from
gps_geo.s, every operation forced through float32 so the result matches what
the Cortex-M4 FPU will compute. Runs the whole pipeline over the generated
log and compares with reference.json.
"""
import json, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_parse import parse_rmc, active_log           # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
f = lambda x: struct.unpack('<f', struct.pack('<f', x))[0]
mul = lambda a, b: f(a * b)
add = lambda a, b: f(a + b)
sub = lambda a, b: f(a - b)

SIN_C = [f(-0.000000025052108), f(0.0000027557319), f(-0.00019841270),
         f(0.0083333333), f(-0.16666667), f(1.0)]
COS_C = [f(-0.00000027557319), f(0.000024801587), f(-0.0013888889),
         f(0.041666667), f(-0.5), f(1.0)]
DEG2RAD, HALF, TWO_R = f(0.017453292), f(0.5), f(12742.0)


def horner(coeffs, y):
    acc = coeffs[0]
    for c in coeffs[1:]:
        acc = add(mul(acc, y), c)
    return acc


def sin_taylor(x):
    return mul(x, horner(SIN_C, mul(x, x)))


def cos_taylor(x):
    return horner(COS_C, mul(x, x))


def haversine(lat1, lon1, lat2, lon2):
    phi1 = mul(lat1, DEG2RAD)
    phi2 = mul(lat2, DEG2RAD)
    dphi = mul(mul(sub(lat2, lat1), DEG2RAD), HALF)
    dlam = mul(mul(sub(lon2, lon1), DEG2RAD), HALF)
    s1 = sin_taylor(dphi); a1 = mul(s1, s1)
    s2 = sin_taylor(dlam); a2 = mul(s2, s2)
    c = mul(cos_taylor(phi1), cos_taylor(phi2))
    a = add(a1, mul(a2, c))
    return mul(f(a ** 0.5), TWO_R)


def main():
    ref = json.load(open(os.path.join(HERE, "out", "reference.json")))
    recs = {r["index"]: r for r in ref["records"]}
    cfg = ref["config"]
    g = cfg["geofence"]
    c_lat, c_lon = f(g["center_lat"]), f(g["center_lon"])
    radius, limit = f(g["radius_km"]), f(cfg["speed_limit_kmh"])

    lines = open(active_log(HERE)).read().splitlines()

    total = f(0.0)
    max_spd = f(0.0)
    prev = None
    fence_line = speed_line = 0
    worst_seg = 0.0

    for i, line in enumerate(lines, 1):
        if not recs[i]["valid"]:
            continue
        lat, lon, spd = parse_rmc(line)

        seg = f(0.0) if prev is None else haversine(prev[0], prev[1], lat, lon)
        prev = (lat, lon)
        total = add(total, seg)
        worst_seg = max(worst_seg, abs(seg - recs[i]["segment_distance_km"]))

        if haversine(c_lat, c_lon, lat, lon) > radius and fence_line == 0:
            fence_line = i
        if spd > limit and speed_line == 0:
            speed_line = i
        if spd > max_spd:
            max_spd = spd

    rs = ref["summary"]
    tol = ref["tolerances"]
    rows = [
        ("total_distance_km", total, rs["total_distance_km"], tol["distance_km"]),
        ("max_speed_kmh", max_spd, rs["max_speed_kmh"], tol["speed_kmh"]),
        ("geofence_exit_line", fence_line, rs["geofence_exit_line"], 0),
        ("speed_violation_line", speed_line, rs["speed_violation_line"], 0),
    ]
    ok = True
    print("%-22s %14s %14s %10s" % ("field", "float32", "reference", "verdict"))
    for name, got, want, t in rows:
        good = abs(got - want) <= t
        ok &= good
        print("%-22s %14.5f %14.5f %10s" % (name, got, want, "ok" if good else "OFF"))

    print("\nworst per-segment difference : %.6f km (%.2f m)" % (worst_seg, worst_seg * 1000))
    print("sin/cos spot check           : sin(0.5)=%.8f cos(0.5)=%.8f" % (
        sin_taylor(f(0.5)), cos_taylor(f(0.5))))
    import math
    print("                               true    %.8f         %.8f" % (
        math.sin(0.5), math.cos(0.5)))
    print("\nRESULT : %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
