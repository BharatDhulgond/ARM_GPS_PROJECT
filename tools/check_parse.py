#!/usr/bin/env python3
"""
Transliteration of find_field / ascii_to_f32 / ddmm_to_deg / parse_rmc
from gps_parse.s, including the float32 rounding the FPU will apply.
Run against the generated log and compared with reference.json.
"""
import json, os, struct, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
F32 = lambda x: struct.unpack('<f', struct.pack('<f', x))[0]   # force single precision
POW10 = [F32(10.0 ** i) for i in range(10)]


def active_log(here):
    """The log the current reference.json was built from."""
    ref = os.path.join(here, "out", "reference.json")
    if os.path.exists(ref):
        import json as _j
        name = _j.load(open(ref)).get("source_log")
        if name:
            return os.path.join(here, "out", name)
    return os.path.join(here, "out", "route_01.nmea")



def find_field(s, n):
    cur, fld = 0, 0
    while fld != n:
        if cur >= len(s):
            return None
        c = s[cur]; cur += 1
        if c == ',':
            fld += 1
    end = cur
    while end < len(s) and s[end] not in ',*':
        end += 1
    return s[cur:end]


def ascii_to_f32(t):
    if not t:
        return None
    acc, frac, dot, digits = 0, 0, False, 0
    for c in t:
        if c == '.':
            if dot:
                return None
            dot = True
            continue
        if not c.isdigit():
            return None
        acc = acc * 10 + int(c)
        digits += 1
        if dot:
            frac += 1
    if digits == 0 or frac > 9:
        return None
    return F32(F32(float(acc)) / POW10[frac])


def ddmm_to_deg(t, hemi):
    p = t.find('.')
    if p < 3:
        return None
    deg = ascii_to_f32(t[:p - 2])
    mins = ascii_to_f32(t[p - 2:])
    if deg is None or mins is None:
        return None
    v = F32(deg + F32(mins / F32(60.0)))
    return F32(-v) if hemi in ('S', 'W') else v


def parse_rmc(s):
    if (find_field(s, 2) or '')[:1] != 'A':
        return None
    ns = find_field(s, 4)
    lat_t = find_field(s, 3)
    ew = find_field(s, 6)
    lon_t = find_field(s, 5)
    spd_t = find_field(s, 7)
    if not (ns and lat_t and ew and lon_t and spd_t):
        return None
    lat = ddmm_to_deg(lat_t, ns[0])
    lon = ddmm_to_deg(lon_t, ew[0])
    kt = ascii_to_f32(spd_t)
    if lat is None or lon is None or kt is None:
        return None
    return lat, lon, F32(kt * F32(1.852))


def main():
    ref = {r["index"]: r for r in
           json.load(open(os.path.join(HERE, "out", "reference.json")))["records"]}
    lines = open(active_log(HERE)).read().splitlines()

    worst_lat = worst_lon = worst_spd = 0.0
    parsed = 0
    fails = []
    for i, line in enumerate(lines, 1):
        r = ref[i]
        if not r["valid"]:
            continue                      # corrupted lines never reach the parser
        got = parse_rmc(line)
        if got is None:
            fails.append(i); continue
        parsed += 1
        worst_lat = max(worst_lat, abs(got[0] - r["lat"]))
        worst_lon = max(worst_lon, abs(got[1] - r["lon"]))
        worst_spd = max(worst_spd, abs(got[2] - r["speed_kmh"]))

    max_speed = max(parse_rmc(l)[2] for i, l in enumerate(lines, 1)
                    if ref[i]["valid"])

    print("parsed            : %d of %d valid sentences" % (parsed, sum(
        1 for r in ref.values() if r["valid"])))
    print("parse failures    : %s" % (fails or "none"))
    print("worst lat error   : %.3e deg   (%.2f m)" % (worst_lat, worst_lat * 111320))
    print("worst lon error   : %.3e deg   (%.2f m)" % (worst_lon, worst_lon * 108600))
    print("worst speed error : %.4f km/h" % worst_spd)
    print("max speed         : %.4f  (reference %.4f)" % (
        max_speed, json.load(open(os.path.join(HERE, 'out', 'reference.json')))
        ["summary"]["max_speed_kmh"]))

    ok = not fails and worst_lat < 2e-5 and worst_lon < 2e-5 and worst_spd < 0.05
    print("\nRESULT            : %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
