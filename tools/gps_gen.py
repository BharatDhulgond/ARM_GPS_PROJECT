#!/usr/bin/env python3
"""
GPS Trip Computer - test data generator and golden reference model.

Emits:
  out/route_01.nmea   plain NMEA log (one sentence per line)
  asm/gps_log.s       the same log as an armasm DCB block
  out/reference.json  golden values computed in float64, per the interface contract

The assembly program is the source of truth for the dashboard. This model exists
only to verify it.
"""

import argparse
import json
import math
import os
import random
from datetime import datetime, timezone

R_EARTH_KM = 6371.0
KNOTS_TO_KMH = 1.852

# ---------------------------------------------------------------- routes

# Each route is integrated from its own speed profile: the vehicle advances
# v * dt along its heading at every step, so the distance between consecutive
# fixes genuinely matches the speed the sentence reports. Earlier versions
# generated position and speed independently, which does not survive scrutiny.

ROUTES = {
    "city": {
        "name": "route_01",
        "title": "City loop leaving a 1.2 km zone",
        "centre": (12.9716, 77.5946),       # Bangalore
        "radius_km": 1.20,
        "speed_limit_kmh": 80.0,
        "n": 50, "dt": 10,
        "corrupt": [7, 19, 38],
        "seed": 20261128,
    },
    "highway": {
        "name": "route_02",
        "title": "Depot departure onto a highway, 0.8 km zone",
        "centre": (12.9352, 77.6245),       # Koramangala
        "radius_km": 0.80,
        "speed_limit_kmh": 100.0,
        "n": 60, "dt": 10,
        "corrupt": [4, 17, 29, 44, 55],
        "seed": 7731,
    },
    "clean": {
        "name": "route_03",
        "title": "Compliant trip, no alerts",
        "centre": (13.0358, 77.5970),       # Yelahanka
        "radius_km": 2.50,
        "speed_limit_kmh": 90.0,
        "n": 40, "dt": 10,
        "corrupt": [],
        "seed": 9090,
    },
}

TOLERANCES = {"distance_km": 0.01, "speed_kmh": 0.05}

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "out")
ASM = os.path.join(HERE, "asm")


# ---------------------------------------------------------------- geometry

def haversine_km(lat1, lon1, lat2, lon2):
    """Reference distance, float64, full asin form."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH_KM * math.asin(math.sqrt(a))


def offset_km(lat, lon, north_km, east_km):
    dlat = north_km / 111.32
    dlon = east_km / (111.32 * math.cos(math.radians(lat)))
    return lat + dlat, lon + dlon


# ---------------------------------------------------------------- speed profiles

def speed_city(i, n, rng):
    if i < 26:
        return 36.0 + 9.0 * math.sin(i * 0.45) + rng.uniform(-2, 2)
    return 50.0 + (i - 26) * 2.1 + rng.uniform(-1.5, 1.5)


def speed_highway(i, n, rng):
    if i < 14:
        return 20.0 + rng.uniform(-3, 3)            # crawling out of the depot
    k = (i - 14) / float(n - 14)
    return 20.0 + 100.0 * min(1.0, k * 1.45) + rng.uniform(-2.5, 2.5)


def speed_clean(i, n, rng):
    return 46.0 + 16.0 * math.sin(i * 0.33) + rng.uniform(-2.5, 2.5)


SPEEDS = {"city": speed_city, "highway": speed_highway, "clean": speed_clean}


def build_route(key, cfg):
    """Integrate the speed profile along a heading to get the fix positions."""
    rng = random.Random(cfg["seed"])
    c_lat, c_lon = cfg["centre"]
    n, dt = cfg["n"], cfg["dt"]
    speed_fn = SPEEDS[key]

    if key == "city":
        loop_r, loop_steps, out_heading = 0.55, 26, math.radians(42)
    elif key == "highway":
        loop_r, loop_steps, out_heading = 0.0, 0, math.radians(63)
    else:
        loop_r, loop_steps, out_heading = 1.35, n, 0.0

    north = east = 0.0
    phi = 0.0
    if loop_steps:
        north, east = loop_r, 0.0
    else:
        north, east = 0.02, 0.02

    pts = []
    for i in range(n):
        v = max(0.0, speed_fn(i, n, rng))
        pts.append({"index": i + 1, "north": north, "east": east,
                    "speed_kmh": v, "t_s": i * dt})
        step = v * dt / 3600.0                       # km covered before the next fix
        if i < loop_steps:
            phi += step / loop_r                     # arc length around the loop
            north, east = loop_r * math.cos(phi), loop_r * math.sin(phi)
        else:
            north += step * math.cos(out_heading)
            east += step * math.sin(out_heading)

    for p in pts:
        p["lat"], p["lon"] = offset_km(c_lat, c_lon, p["north"], p["east"])
    return pts


# ---------------------------------------------------------------- NMEA

def deg_to_ddmm(value, is_lat):
    hemi = ("N" if value >= 0 else "S") if is_lat else ("E" if value >= 0 else "W")
    v = abs(value)
    d = int(v)
    m = (v - d) * 60.0
    width = 2 if is_lat else 3
    return "%0*d%07.4f" % (width, d, m), hemi


def nmea_checksum(payload):
    cs = 0
    for ch in payload:
        cs ^= ord(ch)
    return cs


def ddmm_str_to_deg(text, hemi):
    """Decode a ddmm.mmmm field back to degrees: what a correct parser sees."""
    dot = text.index(".")
    d = int(text[:dot - 2])
    m = float(text[dot - 2:])
    v = d + m / 60.0
    return -v if hemi in ("S", "W") else v


def build_sentence(p):
    hh = 6 + p["t_s"] // 3600
    mm = (p["t_s"] % 3600) // 60
    ss = p["t_s"] % 60
    time_s = "%02d%02d%02d.00" % (hh, mm, ss)
    lat_s, ns = deg_to_ddmm(p["lat"], True)
    lon_s, ew = deg_to_ddmm(p["lon"], False)
    knots_s = "%05.1f" % (p["speed_kmh"] / KNOTS_TO_KMH)

    # An NMEA sentence quantises what it carries: minutes to four decimals,
    # speed to one decimal of a knot. Fold that back into the point so the
    # reference model is computed from what the log actually encodes, not
    # from the unrounded value the route generator happened to produce.
    if float(lat_s[lat_s.index(".") - 2:]) >= 60.0 or \
       float(lon_s[lon_s.index(".") - 2:]) >= 60.0:
        raise ValueError("minutes rounded up to 60 at point %d" % p["index"])
    p["lat"] = ddmm_str_to_deg(lat_s, ns)
    p["lon"] = ddmm_str_to_deg(lon_s, ew)
    p["speed_kmh"] = float(knots_s) * KNOTS_TO_KMH

    payload = "GPRMC,%s,A,%s,%s,%s,%s,%s,%05.1f,281126,,,A" % (
        time_s, lat_s, ns, lon_s, ew, knots_s, 38.0)
    return "$" + payload + "*%02X" % nmea_checksum(payload)


def corrupt(sentence, mode):
    """Three distinct failure modes, so the validator is exercised properly."""
    body = sentence[1:sentence.index("*")]
    cs = sentence[sentence.index("*") + 1:]
    if mode == 0:
        # payload byte flipped: checksum no longer matches
        i = len(body) // 2
        ch = body[i]
        repl = "9" if ch != "9" else "4"
        body = body[:i] + repl + body[i + 1:]
        return "$" + body + "*" + cs
    if mode == 1:
        # checksum digits themselves wrong
        bad = "%02X" % ((int(cs, 16) ^ 0x5A) & 0xFF)
        return "$" + body + "*" + bad
    # non-hex character in the checksum field
    return "$" + body + "*" + cs[0] + "Z"


# ---------------------------------------------------------------- golden model

def run_reference(pts, corrupt_set, cfg):
    total = 0.0
    max_speed = 0.0
    valid = 0
    bad = 0
    prev = None
    fence_exit_line = 0
    speed_viol_line = 0
    records = []

    for p in pts:
        idx = p["index"]
        if idx in corrupt_set:
            bad += 1
            records.append({
                "index": idx, "valid": False, "lat": 0.0, "lon": 0.0,
                "speed_kmh": 0.0, "segment_distance_km": 0.0,
                "cumulative_distance_km": round(total, 6),
                "inside_geofence": True, "speed_violation": False,
            })
            continue

        valid += 1
        seg = 0.0
        if prev is not None:
            seg = haversine_km(prev[0], prev[1], p["lat"], p["lon"])
            total += seg
        prev = (p["lat"], p["lon"])

        spd = p["speed_kmh"]
        max_speed = max(max_speed, spd)

        d_centre = haversine_km(cfg["centre"][0], cfg["centre"][1],
                                p["lat"], p["lon"])
        inside = d_centre <= cfg["radius_km"]
        if not inside and fence_exit_line == 0:
            fence_exit_line = idx

        viol = spd > cfg["speed_limit_kmh"]
        if viol and speed_viol_line == 0:
            speed_viol_line = idx

        records.append({
            "index": idx, "valid": True,
            "lat": round(p["lat"], 7), "lon": round(p["lon"], 7),
            "speed_kmh": round(spd, 4),
            "segment_distance_km": round(seg, 6),
            "cumulative_distance_km": round(total, 6),
            "inside_geofence": inside,
            "speed_violation": viol,
            "distance_from_centre_km": round(d_centre, 6),
        })

    return {
        "total_distance_km": round(total, 6),
        "max_speed_kmh": round(max_speed, 4),
        "valid_count": valid,
        "corrupted_count": bad,
        "lines_processed": len(pts),
        "geofence_exit_line": fence_exit_line,
        "speed_violation_line": speed_viol_line,
    }, records


# ---------------------------------------------------------------- armasm output

def fingerprint(text):
    """FNV-1a over the log bytes. Any change to any sentence changes this."""
    h = 0x811C9DC5
    for b in text.encode():
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def emit_route(route_key, fp):
    """Route identity, copied to SRAM at start-up and checked by the converter."""
    name = (route_key[:11] + "\0" * 12)[:12]
    return [
        ";  Route identity. The converter compares this against reference.json",
        ";  and refuses to report results if the two have drifted apart.",
        "        EXPORT  ROUTE_SRC",
        "ROUTE_SRC",
        "        DCD     0x%08X                ; FNV-1a of the NMEA log" % fp,
        "        DCB     " + ", ".join("0x%02X" % ord(c) for c in name)
        + "   ; \"%s\"" % route_key,
        "        ALIGN",
        "",
    ]


def emit_expect(summary, tol):
    """Golden values as armasm literals, for the on-target self test."""
    return [
        ";  Expected results, for the self test that runs on the target.",
        ";  Computed by this script in float64 from the log above.",
        "        EXPORT  EXPECT_SRC",
        "EXPECT_SRC",
        "        DCFS    %.6f" % summary["total_distance_km"],
        "        DCFS    %.6f" % summary["max_speed_kmh"],
        "        DCD     %d" % summary["valid_count"],
        "        DCD     %d" % summary["corrupted_count"],
        "        DCD     %d" % summary["lines_processed"],
        "        DCD     %d" % summary["geofence_exit_line"],
        "        DCD     %d" % summary["speed_violation_line"],
        "        DCFS    %.6f" % tol["distance_km"],
        "        DCFS    %.6f" % tol["speed_kmh"],
        "",
    ]


def emit_asm(sentences, path, expect_lines, cfg):
    """
    DCB block. The '$' is emitted as 0x24 rather than inside a string literal:
    armasm treats '$' in a string as a substitution marker.
    """
    lines = [
        "; ---------------------------------------------------------------",
        ";  gps_log.s  -  GENERATED by tools/gps_gen.py, do not hand-edit",
        ";  route '%s': %s" % (cfg["name"], cfg["title"]),
        ";  %d NMEA sentences, %d deliberately corrupted" % (
            len(sentences), len(cfg["corrupt"])),
        "; ---------------------------------------------------------------",
        "",
        "        AREA    GPSLOG, DATA, READONLY",
        "        EXPORT  GPS_LOG",
        "        EXPORT  GPS_LOG_COUNT",
        "",
        "GPS_LOG_COUNT",
        "        DCD     %d" % len(sentences),
        "",
        ";  Run-time configuration, copied into CONFIG at 0x20000004 by init_state.",
        ";  Kept here so the log and the geofence it was built around stay in step.",
        "        EXPORT  CFG_SRC",
        "CFG_SRC",
        "        DCFS    %.6f                ; fence centre latitude  (deg)" % cfg["centre"][0],
        "        DCFS    %.6f                ; fence centre longitude (deg)" % cfg["centre"][1],
        "        DCFS    %.6f                 ; fence radius (km)" % cfg["radius_km"],
        "        DCFS    %.6f                ; speed limit (km/h)" % cfg["speed_limit_kmh"],
        "        DCD     64                       ; trace record capacity",
        "",
    ] + expect_lines + [
        "GPS_LOG",
    ]
    for i, sentence in enumerate(sentences, 1):
        lines.append('        DCB     0x24, "%s", 0x0A        ; %02d'
                     % (sentence[1:], i))
    lines += [
        "        DCB     0x00                    ; end-of-log sentinel",
        "        ALIGN",
        "",
        "        END",
        "",
    ]
    with open(path, "w") as f:
        f.write("\n".join(lines))



# ---------------------------------------------------------------- conditioning

# Margins sized to the arithmetic, not to taste. Distance from the fence
# centre is a single haversine over ~1 km, where float32 against float64
# differs by well under a metre, so 10 m of clearance is ample. Speed is one
# multiply by 1.852, accurate to about 1e-5 km/h, so 0.05 km/h is ample and
# round limits such as 80 or 100 survive untouched.
FENCE_MARGIN_KM = 0.010
SPEED_MARGIN_KMH = 0.05


def well_conditioned(pts, corrupt_set, cfg):
    """
    Push the geofence radius and the speed limit away from any fix that sits
    almost exactly on them.

    A threshold the data grazes is a bad test: float32 on the target and
    float64 in this model can legitimately disagree about which side of it a
    point falls, and the demo then looks broken when nothing is wrong. Both
    thresholds are nudged to the midpoint of the straddling pair so the
    crossing is unambiguous at any sensible precision.
    """
    notes = []
    c_lat, c_lon = cfg["centre"]
    valid = [p for p in pts if p["index"] not in corrupt_set]

    d = [(haversine_km(c_lat, c_lon, p["lat"], p["lon"]), p["index"]) for p in valid]
    r = cfg["radius_km"]
    inside = [x for x, _ in d if x <= r]
    outside = [x for x, _ in d if x > r]
    if inside and outside:
        a, b = max(inside), min(outside)
        if min(r - a, b - r) < FENCE_MARGIN_KM:
            # midway between the straddling pair is the best clearance available
            new_r = round((a + b) / 2, 3)
            notes.append("fence radius %.3f -> %.3f km (nearest fix was %.1f m away, "
                         "now %.0f m)" % (r, new_r, min(abs(r - a), abs(b - r)) * 1000,
                                          min(new_r - a, b - new_r) * 1000))
            cfg["radius_km"] = new_r

    lim = cfg["speed_limit_kmh"]
    under = [p["speed_kmh"] for p in valid if p["speed_kmh"] <= lim]
    over = [p["speed_kmh"] for p in valid if p["speed_kmh"] > lim]
    if under and over:
        a, b = max(under), min(over)
        if min(lim - a, b - lim) < SPEED_MARGIN_KMH:
            new_l = round((a + b) / 2, 2)
            notes.append("speed limit %.1f -> %.2f km/h (nearest speed was %.3f away)"
                         % (lim, new_l, min(abs(lim - a), abs(b - lim))))
            cfg["speed_limit_kmh"] = new_l

    return notes


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(
        description="Generate an NMEA log, the matching gps_log.s and a golden reference.")
    ap.add_argument("--route", choices=sorted(ROUTES), default="city",
                    help="which route profile to build (default: city)")
    ap.add_argument("--seed", type=int, help="override the route's random seed")
    args = ap.parse_args()

    cfg = dict(ROUTES[args.route])
    if args.seed is not None:
        cfg["seed"] = args.seed

    os.makedirs(OUT, exist_ok=True)
    os.makedirs(ASM, exist_ok=True)

    pts = build_route(args.route, cfg)
    corrupt_set = set(cfg["corrupt"])

    sentences = []
    for p in pts:
        sentence = build_sentence(p)
        if p["index"] in corrupt_set:
            sentence = corrupt(sentence, cfg["corrupt"].index(p["index"]) % 3)
        sentences.append(sentence)

    log_name = cfg["name"] + ".nmea"
    log_text = "\n".join(sentences) + "\n"
    with open(os.path.join(OUT, log_name), "w") as f:
        f.write(log_text)
    fp = fingerprint(log_text)

    notes = well_conditioned(pts, corrupt_set, cfg)

    summary, records = run_reference(pts, corrupt_set, cfg)
    emit_asm(sentences, os.path.join(ASM, "gps_log.s"),
             emit_route(args.route, fp) + emit_expect(summary, TOLERANCES), cfg)

    ref = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "route": args.route,
        "title": cfg["title"],
        "fingerprint": "0x%08X" % fp,
        "source_log": log_name,
        "config": {
            "speed_limit_kmh": cfg["speed_limit_kmh"],
            "geofence": {"center_lat": cfg["centre"][0],
                         "center_lon": cfg["centre"][1],
                         "radius_km": cfg["radius_km"]},
            "interval_s": cfg["dt"],
        },
        "summary": summary,
        "records": records,
        "tolerances": TOLERANCES,
    }
    with open(os.path.join(OUT, "reference.json"), "w") as f:
        json.dump(ref, f, indent=2)

    # coherence check: distance between fixes should match speed times interval
    worst = 0.0
    prev = None
    for p, r in zip(pts, records):
        if not r["valid"]:
            prev = None
            continue
        if prev is not None:
            expect = prev["speed_kmh"] * cfg["dt"] / 3600.0
            worst = max(worst, abs(r["segment_distance_km"] - expect))
        prev = p

    print("route            : %s  (%s)" % (args.route, cfg["title"]))
    print("sentences        : %d  (%d corrupted: %s)" % (
        len(sentences), len(corrupt_set), sorted(corrupt_set) or "none"))
    print("geofence         : %.4f, %.4f  r = %.2f km" % (
        cfg["centre"][0], cfg["centre"][1], cfg["radius_km"]))
    print("speed limit      : %.0f km/h" % cfg["speed_limit_kmh"])
    print("total distance   : %.4f km" % summary["total_distance_km"])
    print("max speed        : %.2f km/h" % summary["max_speed_kmh"])
    print("geofence exit    : %s" % (summary["geofence_exit_line"] or "none"))
    print("speed violation  : %s" % (summary["speed_violation_line"] or "none"))
    print("speed/distance   : worst disagreement %.4f km over one interval" % worst)
    for n in notes:
        print("adjusted         : %s" % n)

    # report the tightest clearance that remains, so a marginal case is visible
    clear = min((abs(r["distance_from_centre_km"] - cfg["radius_km"])
                 for r in records if r["valid"]), default=0)
    print("fence clearance  : nearest fix is %.0f m from the boundary" % (clear * 1000))
    print("")
    print("fingerprint      : 0x%08X" % fp)
    print("")
    print("wrote out/%s, out/reference.json, asm/gps_log.s" % log_name)
    print("")
    print("  >> asm/gps_log.s has changed. REBUILD IN KEIL before dumping again,")
    print("     or the converter will reject the dump as stale.")


if __name__ == "__main__":
    main()
